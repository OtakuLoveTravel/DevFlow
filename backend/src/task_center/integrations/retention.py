"""Admin retention policy and preview-bound maintenance of application-owned data."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import shutil
import sqlite3

from sqlalchemy import delete, func, inspect, select

from task_center.content06 import Revision
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import AgentCredential, AgentUpload
from task_center.integrations import operations as ops
from task_center.integrations.records import (
    AssistantDraft, BackupManifest, DraftRevision, ExportJob, Message, ReportSnapshot, Setting, now,
)
from task_center.models import AuditEvent, Delivery, File, Task, TaskFile
from task_center.opc.snapshot import private_files

POLICY = 'retention_policy'
HISTORY = 'cleanup_history'
DEFAULT = dict(audit_retention_days=None, file_retention_days=None)
logger = logging.getLogger(__name__)


def write_lock(db):
    conn = db.connection()
    if not conn.connection.driver_connection.in_transaction:
        conn.exec_driver_sql('BEGIN IMMEDIATE')


def setting(db, key):
    row = db.get(Setting, key, populate_existing=True)
    return row.value if row else {}


def save(db, actor, values):
    if set(values) != set(DEFAULT) or any(
        n is not None and (type(n) is not int or not 1 <= n <= 36500) for n in values.values()
    ):
        raise AppError('INVALID_RETENTION', '请选择永久保留或填写 1 至 36500 的整数天数')
    write_lock(db)
    due = datetime.now(timezone.utc) + timedelta(days=1)
    db.merge(Setting(key=POLICY, value={**values, 'next_run': due.isoformat()}))
    db.add(AuditEvent(actor_id=actor.id, action='retention.update', details=values))
    db.commit()
    return values


def record(db, actor, mode, **counts):
    entry = dict(created_at=now(), actor=actor, mode=mode, audits=0, files=0, backups=0, bytes=0)
    entry.update(counts)
    history = setting(db, HISTORY).get('entries', [])
    db.merge(Setting(key=HISTORY, value={'entries': [entry, *history[:99]]}))


def status_fields(db):
    policy = setting(db, POLICY)
    sizes = {}
    root = ops.DATA_DIR / 'backups'
    if not root.is_symlink():
        for row in db.scalars(select(BackupManifest)):
            try:
                sizes[row.id] = ops.directory_bytes(ops._registered_directory(root, row))
            except (AppError, OSError):
                sizes[row.id] = None
    latest = ops._latest(db)
    return {
        **{k: policy.get(k) for k in DEFAULT},
        'cleanup_history': setting(db, HISTORY).get('entries', []),
        'backup_bytes': sizes.get(latest.id) if latest else 0,
        'backup_total_bytes': None if root.is_symlink() or None in sizes.values() else sum(sizes.values()),
    }


def snapshot_files(db, backup_id):
    with ops.backup_lock() as root:
        directory = ops._selected(db, root, backup_id)
        path = directory / 'database.sqlite3'
        if path.is_symlink() or not path.is_file():
            raise AppError('BACKUP_INVALID', '备份数据库不可用')
        try:
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as conn:
                conn.row_factory = sqlite3.Row
                files = {r['id']: dict(r, tasks=[]) for r in conn.execute(
                    'SELECT id, filename, size, created_at FROM files WHERE ready=1 ORDER BY created_at DESC'
                )}
                for fid, number, title in conn.execute("""
                    SELECT links.fid, t.number, t.title FROM (
                        SELECT id AS fid, task_id FROM files WHERE task_id IS NOT NULL
                        UNION SELECT file_id, task_id FROM task_files
                        UNION SELECT j.value, d.task_id FROM deliveries d, json_each(d.file_ids) j
                    ) links JOIN tasks t ON t.id=links.task_id ORDER BY t.number
                """):
                    if fid in files:
                        files[fid]['tasks'].append(f'{number} · {title}')
                expected = {f['id']: f['size'] for f in ops._latest(db).manifest['files']}
                if {k: v['size'] for k, v in files.items()} != expected:
                    raise AppError('BACKUP_INVALID', '附件与清单不一致')
                # 完整性核验仍比较全卷。只在返回给团队管理页面前按快照内的归属过滤。
                hidden = private_files(conn)
                return [row for fid, row in files.items() if fid not in hidden]
        except sqlite3.Error as exc:
            raise AppError('BACKUP_INVALID', '无法读取备份附件，请先校验备份') from exc


def unlinked_files(db, cutoff):
    query = select(File).where(
        File.ready.is_(True), File.task_id.is_(None), func.julianday(File.created_at) < func.julianday(cutoff),
        ~select(TaskFile.id).where(TaskFile.file_id == File.id).exists(),
        ~select(AgentUpload.file_id).where(AgentUpload.file_id == File.id).exists(),
    )
    # 0036 起，建单依据在材料批次里，不一定建立 TaskFile。只认系统记录的顶层
    # file_id，不把原文、知识正文或反馈中碰巧出现的编号当成引用。
    if inspect(db.connection()).has_table(Revision.__tablename__):
        material_ids = select(func.json_extract(Revision.body, '$.file_id')).where(
            Revision.kind == 'material', func.json_type(Revision.body, '$.file_id') == 'text')
        query = query.where(File.id.not_in(material_ids))
    candidates = {f.id: f for f in db.scalars(query.order_by(File.id))}
    # Snapshot/export authorization maps can reference files by JSON key as well as value.
    for column in (Task.fields, Delivery.file_ids, Message.file_ids, AssistantDraft.payload,
                   AssistantDraft.legacy_archive, DraftRevision.fields, AgentCredential.source_file_ids,
                   ReportSnapshot.data, ExportJob.report_data):
        if not candidates:
            return
        refs = func.json_tree(column).table_valued('key', 'atom', joins_implicitly=True)
        # Filter inside SQLite instead of transferring every scalar in every report.
        ids = select(func.json_each(json.dumps(list(candidates))).table_valued('value').c.value)
        matches = select(refs.c.key, refs.c.atom).select_from(column.class_).where(
            refs.c.key.in_(ids) | refs.c.atom.in_(ids)
        )
        for key, value in db.execute(matches):
            candidates.pop(key, None)
            candidates.pop(value, None)
    directory = ops.DATA_DIR / 'files'
    if directory.is_symlink():
        return
    for f in candidates.values():
        if not ops.safe_storage_key(f.storage_key):
            continue
        path = directory / f.storage_key
        if (not path.is_symlink() and path.is_file() and path.stat().st_size == f.size
                and ops.sha256(path) == f.sha256):
            yield f, path


def cleanup(db, actor=None, token=None, clock=None):
    automatic = actor is None
    clock = clock or datetime.now(timezone.utc)
    with ops.backup_lock() as root:
        if automatic or token is not None:
            write_lock(db)
        policy = setting(db, POLICY)
        if automatic and not due(policy, clock):
            db.rollback()
            return
        audit_days, file_days = (policy.get(k) for k in DEFAULT)
        audits = []
        if audit_days:
            cutoff = (clock - timedelta(days=audit_days)).isoformat()
            audits = list(db.scalars(select(AuditEvent.id).where(
                func.julianday(AuditEvent.created_at) < func.julianday(cutoff)
            ).order_by(AuditEvent.id)))
        files = list(unlinked_files(db, (clock - timedelta(days=file_days)).isoformat())) if file_days else []
        latest = None if automatic else ops._latest(db)
        backups = list(ops.previous_backups(db, latest.id)) if latest else []
        scope = [actor.id if actor else None, policy, audits, [(f.id, f.storage_key, f.sha256) for f, _ in files],
                 latest.id if latest else None, sorted((b.id, size) for b, _, size in backups)]
        digest = hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()
        counts = dict(audits=len(audits), files=len(files), backups=len(backups),
                      bytes=sum(f.size for f, _ in files) + sum(size for _, _, size in backups))
        if not automatic:
            if token is None:
                return dict(counts, token=digest)
            if token != digest:
                db.rollback()
                raise AppError('CLEANUP_CHANGED', '清理范围已变化，请重新预览', 409)
            if backups:
                ops.verify_latest(db, root, latest.id)
        else:
            db.merge(Setting(key=POLICY, value={**policy, 'next_run': (clock + timedelta(days=1)).isoformat()}))
        for start in range(0, len(audits), 500):
            db.execute(delete(AuditEvent).where(AuditEvent.id.in_(audits[start:start+500])))
        for f, _ in files:
            db.delete(f)
        for row, _, _ in backups:
            db.delete(row)
        db.commit()
        # Only count bytes after physical removal. A failed DB commit keeps all originals.
        removed = dict(audits=len(audits), files=0, backups=0, bytes=0)
        try:
            for f, path in files:
                path.unlink()
                removed['files'] += 1
                removed['bytes'] += f.size
            for _, directory, size in backups:
                shutil.rmtree(directory)
                removed['backups'] += 1
                removed['bytes'] += size
        except OSError as exc:
            logger.exception('清理存储失败')
            raise AppError('CLEANUP_FAILED', '记录已清理，磁盘文件未完全删除，请核对存储', 500) from exc
        finally:
            if any(removed.values()):
                write_lock(db)
                record(db, actor.name if actor else '系统', 'automatic' if automatic else 'manual', **removed)
                db.commit()
        return counts


def due(policy, clock):
    return any(policy.get(k) for k in DEFAULT) and policy.get('next_run', '') <= clock.isoformat()


def run_due(db, clock=None):
    clock = clock or datetime.now(timezone.utc)
    if due(setting(db, POLICY), clock):
        cleanup(db, clock=clock)
