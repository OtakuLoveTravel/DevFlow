"""SQLite online snapshots plus immutable file manifests and offline verified restore."""
from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from task_center.core.database import DATA_DIR, engine
from task_center.core.errors import AppError
from task_center.integrations.records import BackupManifest, now, uid
from task_center.opc.snapshot import private_files, team_counts


logger = logging.getLogger(__name__)


def sha256(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''): digest.update(block)
    return digest.hexdigest()


def safe_storage_key(value):
    return isinstance(value,str) and bool(value) and len(value)<=255 and value not in ('.','..') and not any(c in value for c in ('/','\\','\0')) and Path(value).name==value


def import_source_rows(connection):
    exists=connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='import_batches'").fetchone()
    if not exists:return []
    return connection.execute('SELECT id,source_storage_key,source_sha256 FROM import_batches').fetchall()


def checked_import_manifest(connection,manifest):
    rows=import_source_rows(connection)
    expected={(ident,key,digest) for ident,key,digest in rows}
    sources=manifest.get('import_sources',[])
    if not isinstance(sources,list):raise AppError('BACKUP_INVALID','导入来源清单格式无效')
    try:actual={(r['batch_id'],r['storage_key'],r['sha256']) for r in sources}
    except (KeyError,TypeError):raise AppError('BACKUP_INVALID','导入来源清单格式无效')
    if actual!=expected or len(actual)!=len(sources):raise AppError('BACKUP_INVALID','备份缺少完整的导入原件清单，不能作为完整数据卷恢复')
    return sources


@contextmanager
def backup_lock():
    """Serialize creation, preview and rotation across workers without locking SQLite."""
    root = DATA_DIR / "backups"
    root.mkdir(mode=0o700, exist_ok=True)
    if root.is_symlink():
        raise AppError("BACKUP_INVALID", "备份目录不能是符号链接")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise AppError("BACKUP_BUSY", "正在备份或试恢复，请稍后重试", 409) from exc
        yield root
    finally:
        os.close(fd)


def _latest(db):
    return db.scalar(select(BackupManifest).order_by(
        BackupManifest.created_at.desc(), BackupManifest.id.desc()
    ).limit(1).execution_options(populate_existing=True))


def _summary(row):
    from task_center.services import serialize
    if row is None:
        return None
    manifest = dict(row.manifest)
    files = manifest.get("files", [])
    if files:
        # 不能按当前库过滤历史文件。原始清单只用于运维校验，不把个人文件标识传给网页。
        try:
            root = DATA_DIR / "backups"
            path = _registered_directory(root, row) / "database.sqlite3"
            if root.is_symlink() or path.is_symlink() or not path.is_file():
                raise AppError("BACKUP_INVALID", "备份数据库不可用")
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
                hidden = private_files(conn)
            files = manifest["files"] = [item for item in files if item["id"] not in hidden]
        except (AppError, OSError, sqlite3.Error, KeyError, TypeError):
            # 目录轮换或无法复核时不回退到原始清单。附件明细和试恢复仍分别报错。
            manifest.pop("files", None)
            files = None
    return {**serialize(row), "manifest": manifest, "file_count": len(files) if files is not None else None,
            "import_source_count": len(manifest.get("import_sources", []))}


def latest_backup(db):
    return _summary(_latest(db))


def _read_manifest(directory):
    path = directory / "manifest.json"
    if directory.is_symlink() or path.is_symlink() or not path.is_file():
        raise AppError("BACKUP_INVALID", "备份清单不存在或路径无效")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise AppError("BACKUP_INVALID", "无法读取备份清单") from exc
    if (not isinstance(manifest, dict) or not isinstance(manifest.get("id"), str)
            or not isinstance(manifest.get("files"), list)
            or not isinstance(manifest.get("import_sources", []), list)):
        raise AppError("BACKUP_INVALID", "备份清单格式无效")
    return manifest


def _registered_directory(root, row):
    # Only directories created by this application, never arbitrary storage keys.
    if row.id != row.storage_key or not re.fullmatch(r"[0-9a-f]{32}", row.id):
        raise AppError("BACKUP_INVALID", "备份标识无效")
    directory = root / row.id
    if _read_manifest(directory) != row.manifest or row.manifest.get("id") != row.id:
        raise AppError("BACKUP_INVALID", "备份清单与所选记录不符")
    return directory


def _managed_files(directory, manifest):
    """An extra file may be a manual copy. Leave the whole directory for the operator."""
    allowed = {"database.sqlite3", "manifest.json", "files", "imports"}
    # Older SQLite builds may leave an empty WAL and shared-memory index.
    wal, shm = directory / "database.sqlite3-wal", directory / "database.sqlite3-shm"
    if wal.exists() or shm.exists():
        database = directory / "database.sqlite3"
        if (wal.is_symlink() or shm.is_symlink() or database.is_symlink()
                or not wal.is_file() or wal.stat().st_size or not shm.is_file()
                or shm.stat().st_size != 32768 or sha256(database) != manifest.get("database_sha256")):
            return False
        allowed.update((wal.name, shm.name))
    for name, field in (("files", "files"), ("imports", "import_sources")):
        for item in manifest.get(field, []):
            key = item.get("storage_key") if isinstance(item, dict) else None
            if not safe_storage_key(key):
                return False
            allowed.add(f"{name}/{key}")
    for path in directory.rglob("*"):
        relative = path.relative_to(directory).as_posix()
        if path.is_symlink() or relative not in allowed:
            return False
        if relative in ("files", "imports"):
            if not path.is_dir():
                return False
        elif not path.is_file():
            return False
    return True


def directory_bytes(directory):
    return sum(path.stat().st_size for path in directory.rglob("*")
               if not path.is_symlink() and path.is_file())


def previous_backups(db, keep):
    for row in db.scalars(select(BackupManifest).where(BackupManifest.id != keep)).all():
        try:
            directory = _registered_directory(DATA_DIR / "backups", row)
            if not _managed_files(directory, row.manifest):
                logger.warning("备份目录含有清单外文件，已跳过清理")
                continue
        except (AppError, OSError):
            logger.warning("无法安全清理旧备份，已保留其记录")
            continue
        yield row, directory, directory_bytes(directory)


def _prune_previous(db, keep):
    """Run after the new backup has been checked and its registry commit has succeeded."""
    if _latest(db).id != keep:
        raise AppError("BACKUP_CHANGED", "最新备份已变更，请刷新后再试", 409)
    directories = []
    for row, directory, size in previous_backups(db, keep):
        directories.append((directory, size))
        db.delete(row)

    if directories:
        # Fail closed on a busy/failing registry. A retry can still inspect every original.
        db.commit()
    removed = 0
    freed = 0
    for directory, size in directories:
        try:
            shutil.rmtree(directory)
            removed += 1
            freed += size
        except OSError:
            logger.warning("旧备份目录未完全清理，请管理员核对存储")
    if removed:
        from task_center.integrations.retention import record, write_lock
        from task_center.models import User
        write_lock(db)
        owner = db.get(User, _latest(db).created_by)
        record(db, owner.name if owner else "系统", "rotation", backups=removed, bytes=freed)
        db.commit()
    return removed


def _integrity(connection):
    if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise AppError("BACKUP_INVALID", "备份数据库完整性检查失败", 500)
    if connection.execute("PRAGMA foreign_key_check").fetchone():
        raise AppError("BACKUP_INVALID", "备份数据库外键检查失败", 500)


def _copy_checked(source, target, expected, size, label, code="BACKUP_INVALID"):
    if not safe_storage_key(source.name) or source.parent.is_symlink() or source.is_symlink() or not source.is_file():
        raise AppError(code, f"{label}缺失或路径无效")
    if source.stat().st_size != size or sha256(source) != expected:
        raise AppError(code, f"{label}大小或校验值不符")
    target.parent.mkdir(exist_ok=True, mode=0o700)
    shutil.copy2(source, target)
    if target.stat().st_size != size or sha256(target) != expected:
        raise AppError(code, f"复制后的{label}校验失败")


def _write_snapshot(directory):
    target = directory / "database.sqlite3"
    # The SQLite backup includes the current WAL and fixes the reference set before copying files.
    with closing(sqlite3.connect(engine.url.database)) as source, closing(sqlite3.connect(target)) as destination:
        source.backup(destination)
        _integrity(destination)
        rows = destination.execute("SELECT id,storage_key,sha256,size FROM files WHERE ready=1").fetchall()
        import_rows = import_source_rows(destination)
    manifest = {"id": directory.name, "created_at": now(), "schema_version": 2,
                "database_sha256": sha256(target), "files": [], "import_sources": []}
    for fid, key, expected, size in rows:
        if not safe_storage_key(key):
            raise AppError("BACKUP_INVALID", "文件存储键不安全", 500)
        _copy_checked(DATA_DIR / "files" / key, directory / "files" / key,
                      expected, size, "附件", "BACKUP_FILE_MISSING")
        manifest["files"].append({"id": fid, "storage_key": key, "sha256": expected, "size": size})
    copied = {}
    for batch_id, key, expected in import_rows:
        if not safe_storage_key(key) or key.endswith(".credentials.json"):
            raise AppError("BACKUP_INVALID", "导入原件存储键不安全", 500)
        if key in copied and copied[key] != expected:
            raise AppError("BACKUP_INVALID", "导入原件清单存在冲突", 500)
        source = DATA_DIR / "imports" / key
        if source.is_symlink() or not source.is_file():
            raise AppError("BACKUP_SOURCE_MISSING", "导入原件缺失或路径无效", 500)
        size = source.stat().st_size
        if key not in copied:
            _copy_checked(source, directory / "imports" / key, expected, size, "导入原件", "BACKUP_SOURCE_MISSING")
            copied[key] = expected
        manifest["import_sources"].append({"batch_id": batch_id, "storage_key": key,
                                            "sha256": expected, "size": size})
    path = directory / "manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    path.chmod(0o600)
    if _read_manifest(directory) != manifest:
        raise AppError("BACKUP_INVALID", "备份清单写入校验失败", 500)
    return manifest


def create_backup(db, actor):
    with backup_lock() as root:
        db.commit()
        stamp = uid()
        directory = root / stamp
        directory.mkdir(mode=0o700)
        try:
            manifest = _write_snapshot(directory)
            row = BackupManifest(id=stamp, storage_key=stamp, manifest=manifest, created_by=actor.id)
            db.add(row)
            db.commit()
        except Exception:
            db.rollback()
            shutil.rmtree(directory, ignore_errors=True)
            raise
        # A later cleanup error must never remove the newly committed, recoverable snapshot.
        result = _summary(row)
        try:
            previous = db.scalar(select(func.count()).select_from(BackupManifest).where(BackupManifest.id != stamp))
            if _prune_previous(db, stamp) != previous:
                result["cleanup_pending"] = True
        except (AppError, OSError, sqlite3.Error, SQLAlchemyError):
            db.rollback()
            logger.warning("新备份已创建，旧备份清理未完成")
            result["cleanup_pending"] = True
        return result


def _verified_manifest(backup):
    manifest = _read_manifest(backup)
    database = backup / "database.sqlite3"
    if (database.is_symlink() or not database.is_file()
            or sha256(database) != manifest.get("database_sha256")):
        raise AppError("BACKUP_INVALID", "备份数据库校验不通过")
    for suffix in ("-wal", "-journal"):
        extra = backup / (database.name + suffix)
        if extra.is_symlink() or (extra.exists() and extra.stat().st_size):
            raise AppError("BACKUP_INVALID", "备份数据库存在未合并的日志")
    # Read-only, including on a read-only mount. Never create WAL or SHM in the backup.
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)) as connection:
        _integrity(connection)
        checked_import_manifest(connection, manifest)
        expected = set(connection.execute("SELECT id,storage_key,sha256,size FROM files WHERE ready=1"))
        try:
            files = {(r["id"], r["storage_key"], r["sha256"], r["size"]) for r in manifest["files"]}
        except (KeyError, TypeError) as exc:
            raise AppError("BACKUP_INVALID", "附件清单格式无效") from exc
        if files != expected or len(files) != len(manifest["files"]):
            raise AppError("BACKUP_INVALID", "备份附件清单与数据库不符")
    return manifest


def restore_backup(backup_dir, target_dir):
    """Restore only to a new or empty directory. Never replace an existing volume."""
    backup = Path(backup_dir).absolute()
    target = Path(target_dir).absolute()
    if (target.is_symlink() or target.resolve().is_relative_to(backup.resolve())
            or (target.exists() and (not target.is_dir() or any(target.iterdir())))):
        raise AppError("RESTORE_TARGET_NOT_EMPTY", "恢复目标必须是独立的新目录或空目录")
    manifest = _verified_manifest(backup)
    sources = manifest.get("import_sources", [])
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Do not publish a partial volume if verification or copying fails.
    with TemporaryDirectory(dir=target.parent, prefix=".restore-") as tmp:
        stage = Path(tmp)
        for name in ("db", "files", "imports", "tmp", "snapshots", "backups"):
            (stage / name).mkdir(mode=0o700)
        for name, rows in (("files", manifest["files"]), ("imports", sources)):
            for row in rows:
                key = row["storage_key"]
                if not safe_storage_key(key) or (name == "imports" and key.endswith(".credentials.json")):
                    raise AppError("BACKUP_INVALID", "附件或导入原件存储键不安全")
                _copy_checked(backup / name / key, stage / name / key, row["sha256"], row.get("size"),
                              "附件" if name == "files" else "导入原件")
        restored = stage / "db" / "task-center.sqlite3"
        shutil.copyfile(backup / "database.sqlite3", restored)
        if sha256(restored) != manifest["database_sha256"]:
            raise AppError("BACKUP_INVALID", "恢复数据库校验失败")
        with closing(sqlite3.connect(restored)) as connection, connection:
            tables = {name for name, in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "export_jobs" in tables:
                connection.execute("UPDATE export_jobs SET status='pending',storage_key='',locked_until=NULL,"
                                   "error='' WHERE status IN ('complete','running')")
            if "backup_manifests" in tables:
                connection.execute("DELETE FROM backup_manifests")
            # Apply the same rules even when called from the legacy offline CLI.
            from task_center.restore_isolation import isolate_copy
            quarantined = isolate_copy(connection)
            _integrity(connection)
        os.replace(stage, target)
    return {"restored": True, "files": len(manifest["files"]), "import_sources": len(sources),
            "backup_id": manifest["id"], "quarantined": quarantined}


def _selected(db, root, backup_id):
    row = _latest(db)
    if not row or row.id != backup_id:
        raise AppError("BACKUP_CHANGED", "所选备份已变更，请刷新后选择最新备份", 409)
    return _registered_directory(root, row)


def preview_restore(db, backup_id):
    """Exercise the same restore path without starting the app, scheduler or mail sender."""
    with backup_lock() as root:
        directory = _selected(db, root, backup_id)
        try:
            with TemporaryDirectory(dir=DATA_DIR, prefix=".preview-") as tmp:
                target = Path(tmp) / "volume"
                result = restore_backup(directory, target)
                with closing(sqlite3.connect((target / "db/task-center.sqlite3").as_uri() + "?mode=ro", uri=True)) as db_copy:
                    _integrity(db_copy)
                    counts = team_counts(db_copy)
                    mixed = (counts["ready_files"] != result["files"] or any(
                        counts[key] != db_copy.execute(f"SELECT count(*) FROM {key}").fetchone()[0]
                        for key in ("projects", "tasks", "report_snapshots")))
                return {"verified": True, "backup_id": backup_id, "files": counts["ready_files"],
                        "import_sources": result["import_sources"],
                        **({"business_scope":"team"} if mixed else {}),
                        **{key: counts[key] for key in ("tasks", "projects", "users", "report_snapshots")}}
        except (OSError, sqlite3.Error) as exc:
            raise AppError("RESTORE_FAILED", "试恢复失败，请检查备份完整性和磁盘剩余空间", 500) from exc


def retain_latest_backup(db, backup_id):
    """Explicit maintenance for upgrades. Require the operator's exact, verified selection."""
    with backup_lock() as root:
        verify_latest(db, root, backup_id)
        return _prune_previous(db, backup_id)


def verify_latest(db, root, backup_id):
    directory = _selected(db, root, backup_id)
    manifest = _verified_manifest(directory)
    for name, key in (("files", "files"), ("imports", "import_sources")):
        for item in manifest.get(key, []):
            storage_key = item["storage_key"]
            if not safe_storage_key(storage_key) or (name == "imports" and storage_key.endswith(".credentials.json")):
                raise AppError("BACKUP_INVALID", "备份清单中的文件路径无效")
            path = directory / name / storage_key
            if (path.parent.is_symlink() or path.is_symlink() or not path.is_file()
                    or path.stat().st_size != item.get("size") or sha256(path) != item["sha256"]):
                raise AppError("BACKUP_INVALID", "文件校验失败，已保留原备份")



def operation_status(db):
    from task_center.integrations.retention import status_fields
    from task_center.integrations.records import Notification, GenerationRun
    disk = shutil.disk_usage(DATA_DIR)
    size = sum(p.stat().st_size for p in (DATA_DIR / "files").glob("*") if p.is_file())
    quota = int(os.getenv("TASK_CENTER_MAX_STORAGE_BYTES", str(10 * 1024**3)))
    by_status = dict(db.execute(select(Notification.status, func.count()).group_by(Notification.status)).all())
    return {
        "database": "SQLite WAL", "storage_bytes": size, "storage_limit_bytes": quota,
        "storage_warning": size >= quota * .85, "disk_free_bytes": disk.free, "disk_total_bytes": disk.total,
        "notifications_pending": sum(by_status.get(status, 0) for status in ("pending", "retry", "sending")),
        "notifications_attention": sum(by_status.get(status, 0) for status in ("failed", "uncertain", "needs_attention")),
        "latest_backup": latest_backup(db),
        "active_generations": db.scalar(select(func.count()).select_from(GenerationRun).where(GenerationRun.status == "running")),
        **status_fields(db),
    }
