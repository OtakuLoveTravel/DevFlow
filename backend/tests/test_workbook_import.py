"""工作簿归档、真实关系、事务与权限回归（临时数据库）。"""
from pathlib import Path
import importlib
import zipfile
import pytest
from openpyxl import Workbook

HEADERS=['产品名','客户','需求（BUG）描述','状态','涉及端','预计完成时间','优先级','任务创建人','说明文档链接','研发','研发人力预估','研发工作量预估（人/天）','预计开始日期','测试','测试完成日期','实际交付日期','交付负责人签字','需求提出日期','预计上线时间','附件_1','附件_2','问题反馈']

def workbook(tmp_path):
    w=Workbook();s=w.active;s.title='需求';s.append(HEADERS)
    s.append(['产品A','客户甲','同名需求','验收通过（流程结束）',None,'2026-01-05','P0','提出者','资料','开发甲,开发乙',2,1.5,'2026-01-01','测试甲','2026-01-03','2026-01-04','签字甲','2025-12-30','2026-01-06'])
    s['I2'].hyperlink='https://example.com/spec'
    s.append(['产品A','客户甲','同名需求','暂不开发'])
    s.cell(4,11,2);s.cell(4,12,3)
    p=tmp_path/'source.xlsx';w.save(p);return p

def importer():return importlib.import_module('task_center.import_workbook')

def test_parse_preserves_raw_links_multiple_people_and_blank_rows(tmp_path):
    parsed=importer().parse_workbook(workbook(tmp_path))
    assert parsed['summary']['valid_rows']==2
    assert parsed['summary']['blank_rows']==1
    assert parsed['summary']['hyperlinks']==1
    first=parsed['records'][0]
    assert len(first['raw']['values'])==22
    assert first['raw']['hyperlinks'][0]['target']=='https://example.com/spec'
    assert first['normalized']['developers']==['开发甲','开发乙']
    assert 'estimated_minutes' not in first['normalized']
    assert first['raw']['values'][HEADERS[11]] == 1.5
    assert first['normalized']['status']=='accepted'
    assert parsed['records'][1]['normalized']['status']=='paused'
    assert parsed['records'][2]['normalized'] is None

def test_rejects_invalid_or_unrecognized_source(tmp_path):
    p=tmp_path/'bad.xlsx';p.write_bytes(b'not a zip')
    with pytest.raises(Exception,match='工作簿'):importer().parse_workbook(p)
    w=Workbook();w.active.append(['陌生列']);w.save(p)
    with pytest.raises(Exception,match='列'):importer().parse_workbook(p)

def database(tmp_path):
    from sqlalchemy import create_engine,event
    from sqlalchemy.orm import Session
    from task_center.core.database import Base
    from task_center.models import User
    from task_center.core.security import Principal
    e=create_engine('sqlite:///'+str(tmp_path/'test.sqlite'))
    event.listen(e,'connect',lambda c,_:c.execute('PRAGMA foreign_keys=ON'))
    Base.metadata.create_all(e);db=Session(e)
    admin=User(name='维护管理员',username='admin',email='admin@test',password_hash='x',role='admin');db.add(admin);db.commit()
    return db,Principal(admin.id,'admin',admin.name)

@pytest.mark.parametrize('archive', [True, False])
def test_returned_archive_can_repair_reviewer_and_claim(tmp_path, archive):
    from openpyxl import load_workbook
    from sqlalchemy import select
    from task_center.api import patch_user
    from task_center.core.security import principal_for_user
    from task_center.models import User
    from task_center.services import TaskService

    path = workbook(tmp_path)
    book = load_workbook(path)
    book.active['D3'], book.active['Q3'] = '开发完成（等待测试）', '签字甲'
    book.active['J3'] = None
    if archive:
        book.active['P3'] = '2026-01-04'
    book.save(path)
    db, admin = database(tmp_path)
    result = importer().apply_workbook(db, admin, importer().parse_workbook(path), tmp_path/'volume')
    key = result['created_task_ids'][1]
    service = TaskService(db, admin)
    original = service.get_task(key)
    patch_user(original['acceptor_id'], {'role':'viewer'}, admin, db)
    row = service.action(key, 'reject', dict(expected_version=original['version'], reason='补证据'))
    history = service.list_deliveries(key)
    assert bool(history) == archive
    assert row['acceptor_blocked'] and 'reassign' in row['allowed_actions']
    assert not {'claim','claim_start','submit_own'}.intersection(row['allowed_actions'])
    fixed = service.action(key, 'reassign', dict(expected_version=row['version'], reason='更换签字人',
                                                acceptor_id=admin.id))
    assert not fixed.get('acceptor_blocked') and 'claim' in fixed['allowed_actions']
    assert fixed['assignee_id'] is None and fixed['status'] == 'todo' and fixed['progress'] == 0
    assert fixed['source_batch_id'] == original['source_batch_id']
    assert service.list_deliveries(key) == history
    event = next(e for e in service.list_events(key) if e['action'] == 'change_acceptor')
    assert event['details']['old_acceptor_id'] == original['acceptor_id']
    assert event['details']['acceptor_id'] == admin.id
    worker = TaskService(db, principal_for_user(db.scalar(select(User).where(User.username == '开发甲'))))
    claimed = worker.action(key, 'claim', dict(expected_version=fixed['version']))
    assert claimed['assignee_id'] == worker.actor.id and claimed['acceptor_id'] == admin.id
    db.close()


def test_apply_is_idempotent_preserves_admin_and_historical_evidence(tmp_path):
    from sqlalchemy import select,func
    from task_center.models import Task,User,ImportRow,TaskCollaborator,WorkLog,File,ProjectMember,Delivery
    mod=importer();p=mod.parse_workbook(workbook(tmp_path));db,a=database(tmp_path)
    r=mod.apply_workbook(db,a,p,tmp_path/'volume')
    assert len(r['created_task_ids'])==2
    assert len(r['credentials'])==5
    assert db.scalar(select(func.count()).select_from(ImportRow))==3
    assert db.scalar(select(func.count()).select_from(TaskCollaborator))==1
    assert db.scalar(select(func.count()).select_from(WorkLog))==0
    assert db.scalar(select(func.count()).select_from(ProjectMember))==5
    t=db.get(Task,r['created_task_ids'][0]);assert not t.estimated_minutes and t.accepted_at is None
    assert t.actual_release_at is None and t.test_date is None
    assert t.actual_test_at=='2026-01-03T00:00:00+08:00'
    assert db.scalar(select(User).where(User.username=='开发甲')).email is None
    assert db.scalar(select(User).where(User.username=='开发甲')).must_change_password
    assert db.scalar(select(Delivery)).links==['https://example.com/spec']
    assert db.scalar(select(Delivery)).created_at=='2026-01-04T00:00:00+08:00'
    assert all(x.shared for x in db.scalars(select(File)))
    second=mod.apply_workbook(db,a,p,tmp_path/'volume')
    assert second['batch_id']==r['batch_id'] and second['credentials']==[]
    assert db.scalar(select(func.count()).select_from(Task))==2

def test_apply_rollback_and_defer_commit(tmp_path):
    from sqlalchemy import select,func
    from task_center.models import Task,ImportBatch
    m=importer();p=m.parse_workbook(workbook(tmp_path));db,a=database(tmp_path)
    del p['records'][1]['normalized']['title']
    with pytest.raises(KeyError, match='title'):m.apply_workbook(db,a,p,tmp_path/'vol')
    assert db.scalar(select(func.count()).select_from(Task))==0
    assert db.scalar(select(func.count()).select_from(ImportBatch))==0
    p=m.parse_workbook(workbook(tmp_path));db.info['defer_commit']=True
    m.apply_workbook(db,a,p,tmp_path/'vol');db.rollback()
    assert db.scalar(select(func.count()).select_from(Task))==0

def test_non_admin_cannot_apply(tmp_path):
    from task_center.core.security import Principal
    m=importer();p=m.parse_workbook(workbook(tmp_path));db,a=database(tmp_path)
    with pytest.raises(Exception,match='管理员'):m.apply_workbook(db,Principal(a.id,'member',a.name),p,tmp_path/'vol')

def test_source_estimate_only_kept_in_original_archive(tmp_path):
    from openpyxl import load_workbook
    p=workbook(tmp_path);w=load_workbook(p);w.active['L2']=-32758;w.save(p)
    parsed=importer().parse_workbook(p)
    assert parsed['records'][0]['raw']['values'][HEADERS[11]]==-32758
    assert 'estimated_minutes' not in parsed['records'][0]['normalized']
    assert not any('负值' in x for x in parsed['records'][0]['warnings'])


def test_embedded_dispimg_maps_exact_original_and_archives_orphan(tmp_path):
    from openpyxl import load_workbook
    p=workbook(tmp_path);w=load_workbook(p);w.active['T2']='=_xlfn.DISPIMG("ID_A",1)';w.save(p)
    with zipfile.ZipFile(p,'a') as z:
        z.writestr('xl/cellimages.xml','<cellImages xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><pic><cNvPr name="ID_A"/><blip r:embed="rId1"/></pic></cellImages>')
        z.writestr('xl/_rels/cellimages.xml.rels','<Relationships><Relationship Id="rId1" Target="media/image1.png"/></Relationships>')
        z.writestr('xl/media/image1.png',b'original');z.writestr('xl/media/orphan.png',b'orphan')
    parsed=importer().parse_workbook(p)
    assert parsed['records'][0]['images']==[{'cell':'T2','image_id':'ID_A','zip_media':'xl/media/image1.png'}]
    from sqlalchemy import select,func
    from task_center.models import File,TaskFile
    db,a=database(tmp_path);importer().apply_workbook(db,a,parsed,tmp_path/'vol')
    assert db.scalar(select(func.count()).select_from(File))==2
    assert db.scalar(select(func.count()).select_from(TaskFile))==1
    assert all(f.shared for f in db.scalars(select(File)))

def test_legacy_named_account_is_reused_without_reset(tmp_path):
    from sqlalchemy import select,func
    from task_center.models import User
    m=importer();p=m.parse_workbook(workbook(tmp_path));db,a=database(tmp_path)
    old=User(name='开发甲',email='old@test',password_hash='preserved',role='member');db.add(old);db.commit();old_id=old.id
    result=m.apply_workbook(db,a,p,tmp_path/'vol')
    assert db.get(User,old_id).password_hash=='preserved'
    assert len(result['credentials'])==4
    assert db.scalar(select(func.count()).select_from(User).where(User.name=='开发甲'))==1


def test_changed_source_is_rejected_before_writes(tmp_path):
    from sqlalchemy import select,func
    from task_center.models import Task
    m=importer();path=workbook(tmp_path);p=m.parse_workbook(path);db,a=database(tmp_path)
    path.write_bytes(b'replaced')
    with pytest.raises(Exception,match='变化'):m.apply_workbook(db,a,p,tmp_path/'vol')
    assert db.scalar(select(func.count()).select_from(Task))==0


def test_admin_routes_preview_apply_credentials_once_and_source(tmp_path,monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from fastapi.responses import JSONResponse
    from task_center.core.errors import AppError
    from task_center.core.database import get_db
    from task_center.core.security import get_principal,Principal
    from task_center import imports
    db,a=database(tmp_path);monkeypatch.setattr(imports,'DATA_DIR',tmp_path/'vol')
    app=FastAPI();app.include_router(imports.router)
    @app.exception_handler(AppError)
    async def error(_,e):return JSONResponse({'code':e.code},status_code=e.status)
    app.dependency_overrides[get_db]=lambda:db;app.dependency_overrides[get_principal]=lambda:a
    with TestClient(app) as c:
        data=workbook(tmp_path).read_bytes()
        r=c.post('/api/v1/imports/preview',files={'file':('source.xlsx',data)});assert r.status_code==200
        batch=r.json()['id'];base='/api/v1/imports/'+batch
        assert c.get(base+'?limit=101').status_code==422
        assert c.get(base+'?limit=2').json()['total']==3
        r=c.post(base+'/apply');assert r.status_code==200 and 'credentials' not in r.json()
        assert c.post(base+'/apply').json()['idempotent']
        r=c.get(base+'/credentials');assert len(r.json()['credentials'])==5
        assert r.headers['cache-control']=='no-store'
        assert c.get(base+'/credentials').status_code==410
        assert c.get(base+'/source').content==data
        app.dependency_overrides[get_principal]=lambda:Principal(a.id,'member','member')
        for url in ['/api/v1/imports',base,base+'/source',base+'/credentials']:
            assert c.get(url).status_code==403
        assert c.post(base+'/apply').status_code==403
        assert c.post('/api/v1/imports/preview',files={'file':('source.xlsx',data)}).status_code==403

def test_offline_stage_keeps_admin_and_connections_backs_up_without_switch(tmp_path):
    import os,subprocess,sys,json
    from sqlalchemy import select
    from task_center.models import User
    from task_center.integrations.records import Setting,MailAccount
    db,a=database(tmp_path);db.add(Setting(key='llm',value={'model':'preserved'}));db.add(MailAccount(id='mail',owner_id=a.id,email='mail@test',team_ids=['old-team']));db.commit();db.close()
    old=tmp_path/'existing';(old/'db').mkdir(parents=True)
    import shutil
    shutil.copy2(tmp_path/'test.sqlite',old/'db'/'task-center.sqlite3');(old/'files').mkdir();(old/'files'/'archive').write_bytes(b'old-volume')
    output=tmp_path/'staged';source=workbook(tmp_path)
    root=Path(__file__).resolve().parents[2]
    result=subprocess.run([sys.executable,str(root/'scripts'/'replace_with_workbook.py'),'--source',str(source),'--output',str(output),'--existing-data',str(old)],cwd=root,env={**os.environ,'PYTHONPATH':str(root/'backend'/'src')},capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    info=json.loads(result.stdout)
    assert info['counts']['tasks']==2 and info['counts']['users']==6
    assert (Path(info['backup'])/'files'/'archive').read_bytes()==b'old-volume'
    assert (old/'files'/'archive').read_bytes()==b'old-volume'
    credential=Path(info['credentials_file']);assert credential.stat().st_mode & 0o777==0o600
    assert 'temp_password' not in result.stdout
    import sqlite3
    with sqlite3.connect(output/'db'/'task-center.sqlite3') as c:
        assert c.execute('select id,email,username,password_hash from users where role="admin"').fetchone()==(a.id,None,'admin','x')
        assert c.execute('select count(*) from web_sessions').fetchone()[0]==0
        assert json.loads(c.execute('select team_ids from mail_accounts').fetchone()[0])!=['old-team']
        assert json.loads(c.execute('select value from settings where key="llm"').fetchone()[0])=={'model':'preserved'}


@pytest.mark.parametrize('priority,expected',[('P0','urgent'),('P1','normal'),('P2','low')])
def test_source_priority_mapping(tmp_path,priority,expected):
    from openpyxl import load_workbook
    path=workbook(tmp_path);book=load_workbook(path);book.active['G2']=priority;book.save(path)
    assert importer().parse_workbook(path)['records'][0]['normalized']['priority']==expected

def test_source_real_name_does_not_reuse_maintenance_admin(tmp_path):
    from sqlalchemy import select
    from task_center.models import User
    m=importer();db,a=database(tmp_path)
    admin=db.get(User,a.id);admin.name='开发甲';db.commit()
    result=m.apply_workbook(db,a,m.parse_workbook(workbook(tmp_path)),tmp_path/'vol')
    assert len(result['credentials'])==5
    assert db.scalar(select(User).where(User.username=='开发甲')).role=='member'
    assert db.get(User,a.id).username=='admin'

def test_import_defaults_chinese_initial_login_and_source_creator_ownership(tmp_path):
    from sqlalchemy import select
    from task_center.models import Task,TaskOwner,User
    parsed=importer().parse_workbook(workbook(tmp_path));db,a=database(tmp_path)
    result=importer().apply_workbook(db,a,parsed,tmp_path/'volume')
    task=db.scalar(select(Task).where(Task.source_row==2));creator=db.scalar(select(User).where(User.username=='提出者'))
    assert list(db.scalars(select(TaskOwner.user_id).where(TaskOwner.task_id==task.id)))==[creator.id]
    assert task.completed_at.startswith('2026-01-04') and task.accepted_at is None
    assert all(row['temp_password']=='123456' for row in result['credentials'])


@pytest.mark.parametrize('developers,archive,claimable', [
    (None, False, True), (None, True, True), ('开发甲', False, False), ('开发甲,开发乙', True, False),
    ('仅共同执行人', False, False),
])
def test_return_imported_review_to_claim_queue_only_when_unstaffed(tmp_path, developers, archive, claimable):
    from openpyxl import load_workbook
    from sqlalchemy import select
    from task_center.core.security import principal_for_user
    from task_center.inbox import get_notifications
    from task_center.integrations.records import Notification
    from task_center.models import ARCHIVED_DELIVERY, Delivery, Task, TaskEvent, User
    from task_center.services import TaskService

    path = workbook(tmp_path)
    book = load_workbook(path)
    book.active['D3'], book.active['Q3'] = '开发完成（等待测试）', '签字甲'
    book.active['J3'] = '开发甲,开发乙' if developers == '仅共同执行人' else developers
    if archive:
        book.active['P3'] = '2026-01-04'
    book.save(path)
    db, admin = database(tmp_path)
    result = importer().apply_workbook(db, admin, importer().parse_workbook(path), tmp_path/'volume')
    key = result['created_task_ids'][1]
    if developers == '仅共同执行人':
        db.get(Task, key).assignee_id = None
        db.commit()
    service = TaskService(db, admin)
    original = service.get_task(key)
    row = service.action(key, 'reject', dict(expected_version=original['version'], reason='补完整材料'))
    assert row['return_reason'] == '补完整材料' and row['source_batch_id'] == original['source_batch_id']
    assert (row['status'],row['progress']) == (('todo',0) if claimable else ('in_progress',90))
    assert row['assignee_id'] == original['assignee_id'] and row['collaborator_ids'] == original['collaborator_ids']
    assert list(db.scalars(select(Delivery.summary).where(Delivery.task_id == key))) == ([ARCHIVED_DELIVERY] if archive else [])
    event = db.scalar(select(TaskEvent).where(TaskEvent.task_id == key, TaskEvent.action == 'reject'))
    assert event.details['office_after']['needs_claim'] is claimable
    assert event.details['historical_without_delivery'] is (not archive)
    if claimable:
        assert row['actual_start_at'] is None and 'claim' in row['allowed_actions']
        assert not db.scalar(select(Notification.id).where(Notification.task_id == key))
        worker = TaskService(db, principal_for_user(db.scalar(select(User).where(User.username == '开发甲'))))
        assert key in {t['id'] for t in worker.list_tasks(dict(mine=True, include_unassigned=True))}
        claimed = worker.action(key, 'claim', dict(expected_version=row['version']))
        assert claimed['assignee_id'] == worker.actor.id and not claimed['collaborator_ids']
        assert 'claim' not in claimed['allowed_actions'] and 'start' in claimed['allowed_actions']
        actions = {n['next_action'] for n in get_notifications(db, worker.actor)['items'] if n['task_id'] == key}
        assert 'start' in actions and 'submit' not in actions
        started = worker.action(key, 'start', dict(expected_version=claimed['version']))
        assert started['return_reason'] == '补完整材料' and 'submit' in started['allowed_actions']


def test_imported_review_without_delivery_preserves_audit_and_version_checks(tmp_path):
    from openpyxl import load_workbook
    from sqlalchemy import select
    from task_center.core.errors import AppError
    from task_center.core.security import principal_for_user
    from task_center.models import AuditEvent, Delivery, Task, TaskEvent, TaskReview, User
    from task_center.services import TaskService

    path = workbook(tmp_path)
    sheet = load_workbook(path)
    sheet.active['D3'] = '开发完成（等待测试）'
    sheet.active['J3'] = '开发甲'
    sheet.active['Q3'] = '签字甲'
    sheet.save(path)
    db, admin = database(tmp_path)
    result = importer().apply_workbook(db, admin, importer().parse_workbook(path), tmp_path/'volume')
    task_id = result['created_task_ids'][1]
    task = db.get(Task, task_id)
    assert task.progress == 100
    task.progress = 0  # 已导入的旧记录
    db.commit()
    reviewer = TaskService(db, principal_for_user(db.get(User, task.acceptor_id)))
    developer = TaskService(db, principal_for_user(db.get(User, task.assignee_id)))
    version = task.version
    assert reviewer.get_task(task_id)['progress'] == 100
    assert task.progress == 0
    for actor, extra, code in [
        (developer, {}, 'FORBIDDEN'),
        (reviewer, {'expected_version': version + 1}, 'VERSION_CONFLICT'),
        (reviewer, {'delivery_version': 1}, 'VERSION_CONFLICT'),
        (reviewer, {'delivery_id': 'missing'}, 'VERSION_CONFLICT'),
    ]:
        with pytest.raises(AppError) as error:
            actor.action(task_id, 'accept', {'expected_version': version, **extra})
        assert error.value.code == code
        db.rollback()
    accepted = reviewer.action(task_id, 'accept', {'expected_version': version, 'reason': '核对旧台账及实际成果'})
    assert accepted['status'] == 'accepted' and accepted['version'] == version + 1
    assert accepted['completed_at'] == accepted['accepted_at'] and accepted['accepted_at']
    assert db.get(Task, task_id).progress == 100
    assert db.scalar(select(Delivery).where(Delivery.task_id == task_id)) is None
    assert db.scalar(select(TaskReview).where(TaskReview.task_id == task_id)) is None
    event = db.scalar(select(TaskEvent).where(TaskEvent.task_id == task_id, TaskEvent.action == 'accept'))
    assert event.actor_id == task.acceptor_id
    assert event.details == {'delivery_id': None, 'reason': '核对旧台账及实际成果', 'historical_without_delivery': True}
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == 'task.accept')).details == {'task_id': task_id, **event.details}


@pytest.mark.parametrize('source_status,keep_batch', [('', False), ('开发完成', False), ('暂不开发', True)])
def test_missing_delivery_requires_imported_pending_review(tmp_path, source_status, keep_batch):
    from task_center.core.errors import AppError
    from task_center.models import Task
    from task_center.services import TaskService

    db, admin = database(tmp_path)
    result = importer().apply_workbook(db, admin, importer().parse_workbook(workbook(tmp_path)), tmp_path/'volume')
    task = db.get(Task, result['created_task_ids'][1])
    task.status = 'pending_review'
    task.source_status = source_status
    if not keep_batch:
        task.source_batch_id = None
    db.commit()
    with pytest.raises(AppError) as error:
        TaskService(db, admin).action(task.id, 'accept', {'expected_version': task.version})
    assert error.value.code == 'INVALID_TRANSITION'
