"""Admin-only recovery points, independent of the single rotating online backup."""
import hashlib
import json
import os
import re
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import text

from task_center import restore_isolation
from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal
from task_center.integrations import operations as ops
from task_center.integrations.records import Setting, uid
from task_center.models import AuditEvent
from task_center.opc.snapshot import team_counts

router = APIRouter(prefix='/api/v1/operations/recovery')
REGISTRY = 'recovery_points_v1'
BUSINESS = ('tasks', 'deliveries', 'files', 'report_snapshots')


class Policy(BaseModel):
    keep: int = Field(ge=1, le=30, strict=True)


def config(database):
    base = Path(__file__).resolve().parents[2]
    cfg = Config(str(base / 'alembic.ini'))
    cfg.set_main_option('script_location', str(base / 'migrations').replace('%', '%%'))
    cfg.set_main_option('sqlalchemy.url', 'sqlite:///' + str(database).replace('%', '%%'))
    return cfg


def head():
    return ScriptDirectory.from_config(config(':memory:')).get_current_head()


def _admin(actor):
    if actor.role != 'admin' or actor.agent_id:
        raise AppError('FORBIDDEN', '仅组织管理员可管理恢复点', 403)


def _free(path):
    return shutil.disk_usage(path).free


def _check_space(path, size):
    if _free(path) < size:
        raise AppError('NO_SPACE', '可用空间不足，请先扩容再试', 409)


def _estimate(db):
    pages = db.scalar(text('PRAGMA page_count')) * db.scalar(text('PRAGMA page_size'))
    files = sum(ops.directory_bytes(ops.DATA_DIR / name) for name in ('files', 'imports'))
    return (pages + files) * 2 + 16 * 1024**2


def _registry(db):
    row = db.get(Setting, REGISTRY, populate_existing=True)
    return row.value if row else {'keep': 3, 'points': []}


def _signing():
    key = Path(os.environ.get('TASK_CENTER_PLUGIN_SIGNING_KEY_FILE', ops.DATA_DIR/'.signing/plugins.ed25519'))
    try:
        return (key.is_absolute() and not key.parent.is_symlink() and not key.is_symlink()
                and key.is_file() and key.stat().st_size == 32 and not key.stat().st_mode & 0o077
                and os.access(key, os.R_OK))
    except OSError:
        return False


@router.get('')
def status(db=Depends(get_db), actor=Depends(get_principal)):
    _admin(actor)
    current = None
    if db.scalar(text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'")):
        current = db.scalar(text('SELECT version_num FROM alembic_version'))
    required = _estimate(db)
    return {**_registry(db), 'revision': current, 'target': head(), 'signing_ready': _signing(),
            'space_ready': _free(ops.DATA_DIR) >= required, 'required_bytes': required}


def _digest(conn):
    result = {}
    for table in BUSINESS:
        digest = hashlib.sha256()
        count = 0
        # 0043 给历史任务追加默认 0。旧卷按等价的字段和默认值校验，已有列仍逐值比对。
        fields = '*'
        if table=='tasks' and not any(row[1]=='recorded_by_self' for row in conn.execute('PRAGMA table_info(tasks)')):
            fields = '*, 0 AS recorded_by_self'
        # 0046 仅为原交付追加空归属。已升级的卷仍逐值核验，包括所有代录信息。
        if table=='deliveries' and not any(row[1]=='attribution' for row in conn.execute('PRAGMA table_info(deliveries)')):
            fields = '*, NULL AS attribution'
        for row in conn.execute(f'SELECT {fields} FROM {table} ORDER BY id'):
            digest.update(json.dumps(row, separators=(',', ':')).encode() + b'\n')
            count += 1
        result[table] = {'count': count, 'sha256': digest.hexdigest()}
    return result


def restore(source, target, upgrade=False, expected_hash=None, *, target_backend=None):
    """Publish a new quarantined volume only after the whole drill passes."""
    source, target = Path(source).absolute(), Path(target).absolute()
    if target.exists() or target.is_symlink() or target.resolve().is_relative_to(source.resolve()):
        raise AppError('INVALID_TARGET', '恢复目标须为独立且尚不存在的新目录')
    if expected_hash is not None and ops.sha256(source/'manifest.json') != expected_hash:
        raise AppError('INVALID_POINT', '清单摘要与可信记录不符')
    ops._verified_manifest(source)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _check_space(target.parent, ops.directory_bytes(source) * (2 if upgrade else 1) + 8 * 1024**2)
    with closing(sqlite3.connect((source/'database.sqlite3').as_uri() + '?mode=ro&immutable=1', uri=True)) as old:
        expected = _digest(old)
    with TemporaryDirectory(dir=target.parent) as scratch:
        stage = Path(scratch)/'volume'
        result = ops.restore_backup(source, stage)
        if expected_hash is not None and ops.sha256(source/'manifest.json') != expected_hash:
            raise AppError('INVALID_POINT', '清单摘要与可信记录不符')
        database = stage/'db/task-center.sqlite3'
        if upgrade:
            command.upgrade(config(database), 'head')
        with closing(sqlite3.connect(database)) as conn, conn:
            if upgrade:
                # A migration may introduce new tables or enabled defaults.
                for table, count in restore_isolation.isolate_copy(conn).items():
                    counts = result['quarantined']
                    counts[table] = counts.get(table, 0) + count
            ops._integrity(conn)
            result['business'] = _digest(conn)
            if expected != result['business']:
                raise AppError('DIGEST_CHANGED', '业务表摘要发生变化，请人工复核迁移')
            result['revision'] = None
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name='alembic_version'").fetchone():
                result['revision'] = conn.execute('SELECT version_num FROM alembic_version').fetchone()[0]
            from task_center.opc.restore_guard import compatible
            compatible(conn,target_backend,result['revision'])
        stage.rename(target)
    return result


def _point(root, entry):
    ident = entry['id']
    if not re.fullmatch('[0-9a-f]{32}', ident):
        raise AppError('INVALID_POINT', '恢复点标识无效')
    path = root / ident
    manifest = ops._read_manifest(path)
    if manifest['id'] != ident or ops.sha256(path/'manifest.json') != entry['manifest_sha256']:
        raise AppError('INVALID_POINT', '恢复点清单已改变')
    return path, manifest


def _root():
    root = ops.DATA_DIR / 'recovery'
    if root.is_symlink():
        raise AppError('INVALID_POINT', '恢复点目录无效')
    root.mkdir(mode=0o700, exist_ok=True)
    return root


@router.post('')
def create(policy: Policy, db=Depends(get_db), actor=Depends(get_principal)):
    _admin(actor)
    with ops.backup_lock():
        _check_space(ops.DATA_DIR, _estimate(db))
        root = _root()
        previous = _registry(db)['points']
        ident = uid()
        with TemporaryDirectory(dir=root) as scratch:
            stage = Path(scratch)/ident
            stage.mkdir(mode=0o700)
            manifest = ops._write_snapshot(stage)
            restore(stage, Path(scratch)/'drill')
            point = {'id': ident, 'created_at': manifest['created_at'],
                     'bytes': ops.directory_bytes(stage), 'manifest_sha256': ops.sha256(stage/'manifest.json')}
            stage.rename(root/ident)
        points = [point, *previous]
        db.merge(Setting(key=REGISTRY, value={'keep': policy.keep, 'points': points[:policy.keep]}))
        db.add(AuditEvent(actor_id=actor.id, action='recovery.create', details={'id': ident, 'keep': policy.keep}))
        db.commit()
        pending = 0
        for old in points[policy.keep:]:
            try:
                directory, meta = _point(root, old)
                if not ops._managed_files(directory, meta):
                    pending += 1
                    continue
                shutil.rmtree(directory)
            except (AppError, OSError):
                pending += 1
        return {**point, 'cleanup_pending': pending}


@router.post('/{ident}/preview')
def preview(ident: str, db=Depends(get_db), actor=Depends(get_principal)):
    _admin(actor)
    with ops.backup_lock():
        entry = next((p for p in _registry(db)['points'] if p['id'] == ident), None)
        if not entry:
            raise AppError('NOT_FOUND', '恢复点不存在', 404)
        directory, _ = _point(_root(), entry)
        with TemporaryDirectory(dir=ops.DATA_DIR) as scratch:
            drill = Path(scratch)/'drill'
            result = restore(directory, drill, expected_hash=entry['manifest_sha256'])
            database = drill/'db/task-center.sqlite3'
            with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as conn:
                counts = team_counts(conn)
            if any(counts[key] != result['business'][key]['count'] for key in BUSINESS):
                result['business_scope'] = 'team'
                result['business'] = {key: {'count': counts[key]} for key in BUSINESS}
                result['files'] = counts['ready_files']
        db.add(AuditEvent(actor_id=actor.id, action='recovery.preview', details={'id': ident}))
        db.commit()
        return result
