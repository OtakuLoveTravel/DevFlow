"""SQLite online snapshots plus immutable file manifests and offline verified restore."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
from sqlalchemy import select
from task_center.core.database import DATA_DIR, engine
from task_center.core.errors import AppError
from task_center.integrations.records import BackupManifest, now, uid


def sha256(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''): digest.update(block)
    return digest.hexdigest()


def create_backup(db,actor):
    from task_center.services import serialize
    stamp=uid(); directory=DATA_DIR/'backups'/stamp; directory.mkdir(parents=True)
    sqlite_path=engine.url.database
    target=directory/'database.sqlite3'
    try:
        # Source DB snapshot fixes the reference set; ready files are immutable and not deleted.
        db.commit()
        with sqlite3.connect(sqlite_path) as source,sqlite3.connect(target) as destination:
            source.backup(destination)
            if destination.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise AppError('BACKUP_INVALID','备份数据库完整性检查失败',500)
            rows=destination.execute('SELECT id,storage_key,sha256,size FROM files WHERE ready=1').fetchall()
        manifest={'id':stamp,'created_at':now(),'schema_version':1,'database_sha256':sha256(target),'files':[]}
        for fid,key,expected,size in rows:
            filename=Path(key).name
            if filename!=key: raise AppError('BACKUP_INVALID','文件存储键不安全',500)
            source_file=DATA_DIR/'files'/key
            if not source_file.is_file() or sha256(source_file)!=expected: raise AppError('BACKUP_FILE_MISSING','附件缺失或校验值不一致，备份终止',500)
            (directory/'files').mkdir(exist_ok=True); shutil.copy2(source_file,directory/'files'/key)
            manifest['files'].append({'id':fid,'storage_key':key,'sha256':expected,'size':size})
        (directory/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
        row=BackupManifest(id=stamp,storage_key=stamp,manifest=manifest,created_by=actor.id); db.add(row); db.commit()
        return serialize(row)
    except Exception:
        shutil.rmtree(directory,ignore_errors=True)
        raise


def restore_backup(backup_dir,target_dir):
    """Offline only. Requires a new or empty target and never overwrites a live data volume."""
    backup=Path(backup_dir).resolve(); target=Path(target_dir).resolve()
    if target.exists() and any(target.iterdir()): raise AppError('RESTORE_TARGET_NOT_EMPTY','恢复目标必须是新的空数据目录')
    manifest=json.loads((backup/'manifest.json').read_text())
    database=backup/'database.sqlite3'
    if sha256(database)!=manifest['database_sha256']: raise AppError('BACKUP_INVALID','备份数据库校验不通过')
    with sqlite3.connect(database) as connection:
        if connection.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise AppError('BACKUP_INVALID','数据库完整性校验不通过')
    for row in manifest['files']:
        key=row['storage_key']
        if Path(key).name!=key or sha256(backup/'files'/key)!=row['sha256']: raise AppError('BACKUP_INVALID','附件校验不通过')
    target.mkdir(parents=True,exist_ok=True)
    for folder in ('db','files','tmp','snapshots','backups'): (target/folder).mkdir(exist_ok=True)
    shutil.copy2(database,target/'db'/'task-center.sqlite3')
    for row in manifest['files']: shutil.copy2(backup/'files'/row['storage_key'],target/'files'/row['storage_key'])
    # Export artifacts are regenerable caches; keep original report_data but never
    # leave restored records pointing at files that were intentionally not backed up.
    with sqlite3.connect(target/'db'/'task-center.sqlite3') as restored_db:
        exists=restored_db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='export_jobs'").fetchone()
        if exists:
            restored_db.execute("UPDATE export_jobs SET status='pending',storage_key='',locked_until=NULL,error='' WHERE status IN ('complete','running')")
    return {'restored':True,'files':len(manifest['files']),'backup_id':manifest['id']}


def operation_status(db):
    from task_center.integrations.records import Notification, GenerationRun
    from task_center.services import serialize
    disk=shutil.disk_usage(DATA_DIR); size=sum(p.stat().st_size for p in (DATA_DIR/'files').glob('*') if p.is_file())
    quota=int(os.getenv('TASK_CENTER_MAX_STORAGE_BYTES',str(10*1024**3)))
    notifications=list(db.scalars(select(Notification)).all()); latest=db.scalar(select(BackupManifest).order_by(BackupManifest.created_at.desc()))
    return {'database':'SQLite WAL','storage_bytes':size,'storage_limit_bytes':quota,'storage_warning':size>=quota*.85,'disk_free_bytes':disk.free,'disk_total_bytes':disk.total,'notifications_pending':sum(n.status in ('pending','retry','sending') for n in notifications),'notifications_attention':sum(n.status in ('failed','uncertain','needs_attention') for n in notifications),'latest_backup':serialize(latest) if latest else None,'active_generations':len(list(db.scalars(select(GenerationRun.id).where(GenerationRun.status=='running')))),'audit_retention_days':None,'file_retention_days':None}
