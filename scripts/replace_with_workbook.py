#!/usr/bin/env python3
"""完整备份旧卷并建立新的Excel导入卷；永远不切换或删除活动目录。"""
import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys

ROOT=Path(__file__).resolve().parents[1]


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def private_json(path,value):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w',encoding='utf-8') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2);stream.write('\n');stream.flush();os.fsync(stream.fileno())


def backup_volume(existing,backup):
    database=existing/'db'/'task-center.sqlite3'
    if not database.is_file():raise ValueError('旧卷SQLite数据库不存在')
    backup.mkdir(mode=0o700)
    # SQLite snapshot comes first; uploaded ready files are immutable. Copy every
    # other old-volume artifact too, without carrying an inconsistent WAL pair.
    (backup/'db').mkdir(mode=0o700)
    with sqlite3.connect(database.as_uri()+'?mode=ro',uri=True) as source,sqlite3.connect(backup/'db'/'task-center.sqlite3') as dest:
        source.backup(dest)
        if dest.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('旧卷数据库备份完整性失败')
    for path in existing.iterdir():
        if path.name=='db':
            for other in path.iterdir():
                if other.name in ('task-center.sqlite3','task-center.sqlite3-wal','task-center.sqlite3-shm'):continue
                if other.is_dir():shutil.copytree(other,backup/'db'/other.name,symlinks=True)
                else:shutil.copy2(other,backup/'db'/other.name,follow_symlinks=False)
        elif path.is_dir():shutil.copytree(path,backup/path.name,symlinks=True)
        else:shutil.copy2(path,backup/path.name,follow_symlinks=False)
    with sqlite3.connect(backup/'db'/'task-center.sqlite3') as connection:
        for key,expected in connection.execute('SELECT storage_key,sha256 FROM files WHERE ready=1'):
            if Path(key).name!=key or digest(backup/'files'/key)!=expected:
                raise ValueError('旧卷已就绪附件缺失或SHA-256不符')
    manifest={str(p.relative_to(backup)):digest(p) for p in backup.rglob('*') if p.is_file() and not p.is_symlink()}
    private_json(backup/'offline-backup-manifest.json',manifest)
    return backup/'db'/'task-center.sqlite3'


def stage(source,output,existing):
    source=source.resolve();output=output.resolve();existing=existing.resolve()
    if output==existing or existing in output.parents or output in existing.parents:
        raise ValueError('新旧卷必须位于互不包含的目录')
    if output.exists():raise ValueError('暂存输出目录必须不存在，禁止覆盖已有目录')
    if not source.is_file():raise ValueError('源工作簿不存在')
    output.parent.mkdir(parents=True,exist_ok=True)
    output.mkdir(mode=0o700)
    # All application imports see only the new output volume.
    os.environ['TASK_CENTER_DATA_DIR']=str(output)
    os.environ['TASK_CENTER_DATABASE_URL']='sqlite:///'+str(output/'db'/'task-center.sqlite3')
    os.environ['TASK_CENTER_SEED_DEMO']='0'
    sys.path.insert(0,str(ROOT/'backend'/'src'))
    from task_center.import_workbook import parse_workbook,apply_workbook
    parsed=parse_workbook(source)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup=output.parent/(output.name+'.old-volume-backup-'+stamp)
    snapshot=backup_volume(existing,backup)
    with sqlite3.connect(snapshot) as old:
        old.row_factory=sqlite3.Row
        admins=[dict(x) for x in old.execute("SELECT * FROM users WHERE role='admin' AND active=1")]
        preferred=[x for x in admins if x.get('username')=='admin']
        if len(preferred)==1:admin=preferred[0]
        elif len(admins)==1:admin=admins[0]
        else:raise ValueError('维护管理员不唯一，需先核对旧卷维护身份')
        tables={x[0] for x in old.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        settings=[dict(x) for x in old.execute('SELECT * FROM settings')] if 'settings' in tables else []
        mails=[dict(x) for x in old.execute('SELECT * FROM mail_accounts WHERE owner_id=?',(admin['id'],))] if 'mail_accounts' in tables else []
    from alembic import command
    from alembic.config import Config
    cfg=Config(str(ROOT/'backend'/'alembic.ini'));cfg.set_main_option('script_location',str(ROOT/'backend'/'migrations'));cfg.set_main_option('sqlalchemy.url',os.environ['TASK_CENTER_DATABASE_URL']);command.upgrade(cfg,'head')
    from sqlalchemy import create_engine,event,select,func,text
    from sqlalchemy.orm import Session
    from task_center.models import User,Team,Task,Project,Customer,ImportRow,File
    from task_center.integrations.records import Setting,MailAccount
    from task_center.core.security import Principal
    engine=create_engine(os.environ['TASK_CENTER_DATABASE_URL'])
    event.listen(engine,'connect',lambda c,_:c.execute('PRAGMA foreign_keys=ON'))
    credentials_dir=ROOT/'.agent-tmp'/'kdocs-import';credentials_dir.mkdir(parents=True,exist_ok=True)
    credential_path=credentials_dir/('bootstrap_credentials-'+stamp+'.json')
    with Session(engine) as db:
        allowed={c.name for c in User.__table__.columns}
        preserved={k:v for k,v in admin.items() if k in allowed}
        # SQLite raw rows encode JSON fields as text.
        for key in ('skills',):
            if isinstance(preserved.get(key),str):preserved[key]=json.loads(preserved[key])
        preserved.update(username='admin',email=None,email_verified=False,must_change_password=False,role='admin',active=True)
        db.add(User(**preserved))
        for setting in settings:db.add(Setting(key=setting['key'],value=json.loads(setting['value']) if isinstance(setting['value'],str) else setting['value']))
        db.flush();db.info['defer_commit']=True
        result=apply_workbook(db,Principal(admin['id'],'admin',admin['name']),parsed,output)
        team=db.scalar(select(Team).where(Team.name=='成都研发部'))
        for mail in mails:
            values={k:v for k,v in mail.items() if k in MailAccount.__table__.columns.keys()};values['team_ids']=[team.id]
            db.add(MailAccount(**values))
        if mails:team.default_mail_account_id=mails[0]['id']
        db.flush()
        if db.execute(text('PRAGMA foreign_key_check')).all():raise ValueError('暂存卷外键对账失败')
        counts={m.__tablename__:db.scalar(select(func.count()).select_from(m)) for m in (Task,Project,Customer,User,ImportRow,File)}
        if counts['tasks']!=parsed['summary']['valid_rows'] or counts['import_rows']!=parsed['summary']['source_rows']:raise ValueError('暂存任务或源行数量不匹配')
        private_json(credential_path,result['credentials'])
        # The staged app supports the same one-time administrator retrieval route.
        api_credentials=output/'imports'/(result['batch_id']+'.credentials.json')
        try:
            private_json(api_credentials,result['credentials']);db.commit()
        except Exception:
            credential_path.unlink(missing_ok=True);api_credentials.unlink(missing_ok=True);raise
        summary={'staged':True,'switched':False,'output':str(output),'backup':str(backup),'credentials_file':str(credential_path),'batch_id':result['batch_id'],'counts':counts,'source_sha256':parsed['source_sha256'],'foreign_key_violations':0}
        private_json(output/'stage-manifest.json',summary)
    engine.dispose()
    return summary


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',required=True,type=Path);parser.add_argument('--output',required=True,type=Path);parser.add_argument('--existing-data',required=True,type=Path)
    args=parser.parse_args()
    try:print(json.dumps(stage(args.source,args.output,args.existing_data),ensure_ascii=False,indent=2))
    except Exception as exc:
        message = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        print('暂存失败：'+message,file=sys.stderr);sys.exit(1)
