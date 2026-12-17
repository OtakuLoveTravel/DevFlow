import csv
from datetime import date

import pytest
from sqlalchemy import select

from task_center import feature04 as f
from task_center import execution_records, records03  # noqa: F401
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.models import ProjectMember, Task
from test_extended import ext_ctx
from test_api import api_ctx, make_task


@pytest.fixture
def ctx(ext_ctx):
    db, admin, alice, *_ = ext_ctx
    db.add(Task(id='t', title='=1+1', number='DF-42', project_id='project',
                owner_team_id='team', assignee_id='alice', created_by='admin',
                status='in_progress', due_date='2026-12-10', created_at='2026-12-01T00:00:00Z'))
    db.commit()
    return db, principal_for_user(admin), principal_for_user(alice)


def test_week_boundary_and_access(ctx):
    db, admin, alice = ctx
    data = f.ActivityInput(kind='ci', event_id='build', evidence_ref='job-1',
                           occurred_at='2026-12-13T16:00:00Z', task_id='t')
    for _ in range(2):
        f.record(data, 'project', alice, db)
    assert not f.report(db, admin, 'project', 'week', date(2026,12,14))['items']
    result = f.report(db, alice, 'project', 'week', date(2026,12,14))
    assert len(result['items'][0]['evidence']) == 1
    assert not f.report(db, alice, 'project', 'week', date(2026,12,13))['items'][0]['evidence']
    db.delete(db.scalar(select(ProjectMember).where(ProjectMember.user_id=='alice')))
    db.commit()
    with pytest.raises(AppError):
        f.report(db, alice, 'project', 'week', date(2026,12,14))


def test_http_webhook_and_correction(ctx, ext_ctx):
    import hashlib
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from fastapi.responses import JSONResponse
    from task_center.models import WebSession
    db, admin, alice = ctx
    db.add(WebSession(user_id=admin.id, token_hash=hashlib.sha256(b'test').hexdigest(),
                      csrf='csrf', expires_at='2099-01-01T00:00:00+00:00'))
    db.commit()
    app = FastAPI()
    app.include_router(f.router)
    @app.exception_handler(AppError)
    def handle(request, exc):
        return JSONResponse({'error':exc.code},status_code=exc.status)
    def session():
        with ext_ctx[4]() as local:
            yield local
    app.dependency_overrides[f.get_db] = session
    client = TestClient(app)
    client.cookies.set('tc_session','test')
    prefix = '/api/v1/feature-04/'
    base = prefix+'project/'
    body = {'name':'demo/repo'}
    assert client.post(base+'source',json=body).status_code == 403
    client.headers['x-csrf-token']='csrf'
    binding = client.post(base+'source',json=body).json()
    url = prefix+'hooks/'+binding['id']
    commits = [{'id':c*40,'timestamp':'2026-12-13T15:59:00Z','message':msg}
               for c,msg in [('a','fix DF-42'),('b','DF-404'),('c','no match')]]
    payload = {'repository':{'full_name':'demo/repo'},'commits':commits}
    assert client.post(url,json=payload).status_code == 403
    headers = {'X-Gitlab-Token':binding['token']}
    for _ in range(2):
        assert client.post(url,json=payload,headers=headers).status_code == 200
    payload['repository']['full_name']='other/repo'
    assert client.post(url,json=payload,headers=headers).status_code == 403
    rows = client.get(base+'activity').json()['items']
    assert len(rows)==3 and sum(bool(r['task_id']) for r in rows)==1
    pending = next(r for r in rows if not r['task_id'])
    fix = base+'activity/'+pending['id']
    correction = {'task_id':'t','version':1,'reason':'核验'}
    assert client.post(fix,json=correction).status_code == 200
    assert client.post(fix,json=correction).status_code == 409
    assert any(r['history'] for r in client.get(base+'activity').json()['items'])
    client.post(base+'source',json={**body,'enabled':False})
    assert client.post(url,json=payload,headers=headers).status_code == 403
    assert db.get(Task,'t').status=='in_progress'
    assert len(client.get(base+'activity').json()['items'])==3


def test_snapshot_correction_revalidation_and_formats(ctx):
    from io import BytesIO
    from zipfile import ZipFile
    from xml.etree.ElementTree import fromstring
    from openpyxl import load_workbook
    db, admin, alice = ctx
    args = ('project','day',date(2026,12,14))
    assert f.preview(*args,False,alice,db)['items'][0]['missing']
    assert not f.history('project',alice,db)
    data = f.ActivityInput(kind='document', event_id='doc', evidence_ref='ref',
                           occurred_at='2026-12-14T00:00:00Z', task_id='t')
    key = f.record(data,'project',alice,db)['id']
    snap = f.snapshot(*args,False,alice,db)['id']
    assert f.snapshot(*args,False,alice,db)['id']==snap
    assert not f.history('project',admin,db)
    for fmt in ('pptx','docx','xlsx','txt'):
        blob = f.download(*args,fmt,False,snap,False,alice,db).body
        if fmt=='txt':
            assert b'DF-42' in blob
        else:
            with ZipFile(BytesIO(blob)) as archive:
                for name in archive.namelist():
                    if name.endswith(('.xml','.rels')):
                        fromstring(archive.read(name))
            if fmt=='xlsx':
                assert load_workbook(BytesIO(blob)).active['B2'].data_type=='s'
    f.correct(f.Correction(task_id=None,reason='归属错误',version=1),'project',key,alice,db)
    assert not f.history('project',alice,db)
    with pytest.raises(AppError):
        f.download(*args,'docx',False,snap,False,alice,db)


def test_mcp_dispatch_replay_and_scope(ctx, ext_ctx, monkeypatch):
    from task_center.entrypoints.mcp import service
    from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
    db, admin, alice = ctx
    monkeypatch.setattr(service.database,'SessionLocal',ext_ctx[4])
    db.get(Task,'t').ai_confirmations={'alice':{'at':'2026-01-01','instructions':'执行'}}
    credential=AgentCredential(id='agent', name='test', user_id='alice', created_by='admin',
        token_hash=service.token_digest('token'), project_ids=['project'], scopes=['tasks:read','tasks:write'])
    db.add(credential)
    db.flush()
    lease=TaskLease(id='lease',task_id='t',assignee_id='alice',credential_id='agent',expires_at='2099-01-01T00:00:00Z')
    db.add(lease)
    db.commit()
    def call(name, **kwargs):
        return service.dispatch('token',name,kwargs)['data']
    data=dict(source='manual',event_id='a'*40,task_id='t',occurred_at='2026-12-14T12:00:00Z',
              evidence_ref='commit',lease_id='lease',expected_version=1,request_id='key')
    first=call('link_git_commit',**data)
    assert first==call('link_git_commit',**data)
    assert first==call('record_activity',**data,kind='git')
    with pytest.raises(AppError):
        call('link_git_commit',**{**data,'event_id':'b'*40})
    for name,param,cadence,day in [('daily','day','day','2026-12-14'),('weekly','week_start','week','2026-12-14'),
                                   ('monthly','month_start','month','2026-12-01')]:
        assert call('get_'+name+'_report',project_id='project',**{param:day})==f.report(
            db,alice,'project',cadence,date.fromisoformat(day))
        exported = call('get_'+name+'_report',project_id='project',format='csv',**{param:day})
        rows = list(csv.DictReader(exported['content'].splitlines()))
        assert exported['filename'] == f'devflow-report-{cadence}-{day}.csv'
        assert exported['mime_type'] == 'text/csv;charset=utf-8'
        assert len(rows) == 1 and rows[0]['title'] == "'=1+1" and rows[0]['scope'] == 'personal'
        assert rows[0]['number'] == 'DF-42' and rows[0]['evidence_kinds'] == 'git'
        assert 'https://' not in exported['content'] and 'aaaaaa' not in exported['content']
        with pytest.raises(AppError):
            call('get_'+name+'_report',project_id='private',format='csv',**{param:day})
        with pytest.raises(AppError):
            call('get_'+name+'_report',project_id='project',team=True,format='csv',**{param:day})
    credential.scopes = [*credential.scopes, 'workspace:read']
    member = db.scalar(select(ProjectMember).filter_by(project_id='project',user_id='alice'))
    member.role = 'manager'
    db.commit()
    rows = list(csv.DictReader(call('get_weekly_report',project_id='project',week_start='2026-12-14',
                                    team=True,format='csv')['content'].splitlines()))
    assert len(rows) == 1 and rows[0]['number'] == 'DF-42' and rows[0]['scope'] == 'team'
    member.role = 'member'
    db.commit()
    with pytest.raises(AppError):
        call('get_weekly_report',project_id='project',week_start='2026-12-14',team=True,format='csv')
    with pytest.raises(AppError):
        call('get_project_risks',project_id='project',as_of='2026-12-14')
    lease.active=False
    db.commit()
    with pytest.raises(AppError):
        call('link_git_commit',**data)
    credential.task_types=['bug']
    db.commit()
    assert not call('get_daily_report',project_id='project',day='2026-12-14')['items']
    assert 'DF-42' not in call('get_daily_report',day='2026-12-14',format='csv')['content']


def test_migration_roundtrip():
    import importlib.util
    from pathlib import Path
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine, inspect
    path = Path(__file__).parents[1] / 'migrations/versions/0034_feature04.py'
    spec = importlib.util.spec_from_file_location('migration04', path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with create_engine('sqlite://').begin() as conn:
        migration.op = Operations(MigrationContext.configure(conn))
        migration.upgrade()
        migration.upgrade()
        for model in (f.Activity, f.Source, f.Brief, f.RiskSetting):
            assert set(model.__table__.columns.keys())=={c['name'] for c in inspect(conn).get_columns(model.__tablename__)}
        migration.downgrade()
        assert not inspect(conn).get_table_names()


def test_native_and_out_of_order_ci(ctx):
    db,admin,alice=ctx
    name='demo/repo'
    f.bind(f.Binding(name=name),'project',admin,db)
    tasks=f.visible(db,admin,'project',write=True)
    for day in [12,10,12]:
        run=dict(id=day,conclusion='failure',updated_at=f'2026-12-{day}T08:00:00Z',status='completed',
                 head_commit={'message':'DF-42'})
        payload=dict(repository=dict(full_name=name),workflow_run=run)
        for data in f.incoming(payload,name):
            f.save(db,admin,'project',data,tasks,hook=True)
    db.commit()
    rows=f.timeline('project',alice,db)['items']
    assert [r['evidence_ref'] for r in rows]==['ci-12','ci-10']
    assert all(r['automated'] and r['number']=='DF-42' for r in rows)
    assert any(r['rule']=='failure' and r['basis']=='CI × 2'
               for r in f.get_risks('project',date(2026,12,14),admin,db)['items'])
    payload=dict(project=dict(path_with_namespace=name),object_kind='merge_request',
                 object_attributes=dict(id=22,title='DF-42',updated_at='2026-12-12 08:00:00 UTC'))
    event,=f.incoming(payload,name)
    assert event.kind=='merge' and event.occurred_at.utcoffset().total_seconds()==0


def test_review_only_excluded_and_team_protected(ctx):
    db,admin,alice=ctx
    task=db.get(Task,'t')
    task.acceptor_id='admin'
    task.accepted_at='2026-12-14T00:00:00Z'
    task.status='accepted'
    db.commit()
    args=('project','week',date(2026,12,14))
    assert not f.report(db,admin,*args)['items']
    assert f.report(db,admin,*args,True)['standup']['accepted']==['DF-42']
    with pytest.raises(AppError):
        f.report(db,alice,*args,True)


def test_project_and_evidence_isolation(ctx):
    from task_center.models import Project
    db,admin,alice=ctx
    db.add(Project(id='private',name='unseen'))
    db.flush()
    db.add(Task(id='secret',number='DF-100',title='hidden',project_id='private',owner_team_id='team',
                status='in_progress',created_by='admin',assignee_id='admin'))
    db.commit()
    data=f.ActivityInput(kind='document',event_id='ref',evidence_ref='report',message='DF-100',
                         occurred_at='2026-12-10T09:00:00Z')
    pending=f.record(data,'project',admin,db)
    assert not pending['task_id'] and not f.timeline('project',alice,db)['items']
    with pytest.raises(AppError):
        f.correct(f.Correction(task_id='secret',version=1,reason='跨项目'),'project',pending['id'],admin,db)
    with pytest.raises(AppError):
        f.record(data.model_copy(update={'task_id':'secret'}),'project',admin,db)
    with pytest.raises(AppError):
        f.timeline('private',alice,db)


def test_manager_mcp_top_three_and_drilldown(ctx,ext_ctx,monkeypatch):
    from task_center.entrypoints.mcp import service
    from task_center.entrypoints.mcp.models import AgentCredential
    db,admin,alice=ctx
    monkeypatch.setattr(service.database,'SessionLocal',ext_ctx[4])
    db.add(AgentCredential(id='manager', name='brief', user_id='admin', created_by='admin',
        token_hash=service.token_digest('managed'), project_ids=['project'], scopes=['tasks:manage','tasks:read']))
    for i in range(4):
        db.add(Task(id=f'b{i}',title='blocked',number=f'DF-{i}',project_id='project',
            owner_team_id='team',status='todo',assignee_id='alice',blocked_reason='等待',
            created_at='2026-12-10T00:00:00Z',created_by='admin'))
    db.commit()
    params={'project_id':'project','as_of':'2026-12-15'}
    top=service.dispatch('managed','get_project_risks',params)['data']
    full=service.dispatch('managed','get_project_risks',{**params,'expand':True})['data']
    web=f.get_risks('project',date(2026,12,15),admin,db)
    assert len(top['items'])==3
    assert top['total'] == len(full['items']) == 5 and top['expand']['arguments']=={**params,'expand':True}
    assert top['items'][0]['source']=='task_record'
    assert top['items']==full['items'][:3] and full['items']==web['items']
    assert set(full['tasks'])==set(web['tasks'])


def test_published_commit_to_human_acceptance(api_ctx):
    from task_center.integrations.reporting import SHANGHAI
    from datetime import datetime
    client,login,*_=api_ctx
    login('admin')
    task=make_task(client)
    base='/api/v1/feature-04/project/'
    path='/api/v1/tasks/'+task['id']+'/'
    def action(name,current,**body):
        res=client.post(path+name,json={'expected_version':current['version'],**body})
        assert res.status_code==200,res.text
        return res.json()
    task=action('publish',task)
    login('alice')
    task=action('start',task)
    stamp=datetime.now(SHANGHAI)
    event=dict(kind='git',event_id='a'*40,message='修复 '+task['number'],
               occurred_at=stamp.isoformat(),evidence_ref='https://example.invalid/commit')
    for _ in range(2):
        result=client.post(base+'activity',json=event)
        assert result.json()['task_id']==task['id']
    params={'day':str(stamp.date()),'cadence':'day'}
    current = client.get(base+'report',params=params).json()
    assert current['items'][0]['status']=='in_progress'
    assert current['standup']['in_progress']==[task['number']]
    task=action('submit',task,summary='已验证')
    login('admin')
    team=client.get(base+'report',params={**params,'team':True}).json()
    assert team['standup']['submitted']==[task['number']] and not team['standup']['accepted']
    assert action('accept',task)['status']=='accepted'
    login('alice')
    for cadence in ['day','week','month']:
        data=client.get(base+'report',params={**params,'cadence':cadence}).json()
        assert data['standup']['accepted']==[task['number']]
        proof=[e for e in data['items'][0]['evidence'] if e['kind']=='git']
        assert len(proof)==1 and proof[0]['ref']==event['evidence_ref']


def test_native_build_and_deployment_events():
    repo = {'repository':dict(full_name='dev/app')}
    build, = f.incoming(dict(repo,object_kind='build',build_id=42,build_status='failed',
        build_finished_at='2026-12-14 02:00:00 UTC',commit=dict(message='DF-42')), 'dev/app')
    assert (build.kind,build.outcome,build.message)==('build','failed','DF-42')
    status, = f.incoming(dict(repo,deployment=dict(ref='DF-42'),deployment_status=dict(
        id=12,state='success',created_at='2026-12-14T12:00:00Z')), 'dev/app')
    assert status.kind=='deploy' and status.outcome=='succeeded' and 'DF-42' in status.message


def test_ci_check_run_and_review_comment(ctx):
    db,admin,_=ctx
    name='demo/repo'
    f.bind(f.Binding(name=name),'project',admin,db)
    tasks=f.visible(db,admin,'project',write=True)
    check=dict(id=100,status='completed',conclusion='failure',completed_at='2026-12-10T15:31:00Z',
               name='Build DF-42',html_url='https://example.invalid/checks/100')
    repo=dict(full_name=name)
    assert not list(f.incoming(dict(repository=repo,check_run={**check,'status':'in_progress'}), name))
    for _ in range(2):
        data, = f.incoming(dict(repository=repo,check_run=check),name)
        assert data.kind=='ci' and data.outcome=='failed'
        f.save(db,admin,'project',data,tasks,hook=True)
    review, = f.incoming(dict(repository=repo,pull_request=dict(title='DF-42',id=1),
                    comment=dict(id=101,created_at='2026-12-10T16:31:00Z')),name)
    assert review.kind=='review'
    f.save(db,admin,'project',review,tasks,hook=True)
    db.commit()
    assert len(f.timeline('project',admin,db)['items'])==2


def test_report_links_and_proof_details(ctx):
    from task_center.integrations.brief_export import export
    db,_,alice=ctx
    f.record(f.ActivityInput(event_id='test',task_id='t',kind='ci',outcome='failed',
             evidence_ref='ci-1',occurred_at='2026-12-10T16:00:00Z'),'project',alice,db)
    report=f.report(db,alice,'project','day',date(2026,12,11))
    item,=report['items']
    assert item['url']=='/tasks/t'
    proof=export(report,'txt').decode()
    assert '持续集成' in proof and '失败' in proof and 'ci-1' in proof
    assert '2026-12-11 00:00:00' in proof
