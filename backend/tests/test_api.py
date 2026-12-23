import io
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine,select
from sqlalchemy.orm import sessionmaker
from task_center.core.database import Base,get_db
from task_center.models import User,Team,TeamMember,Project,ProjectMember,ProjectTeam,Task,File
from task_center.core.security import hash_password

@pytest.fixture
def api_ctx(tmp_path,monkeypatch):
    from task_center.main import app
    from task_center import files
    engine=create_engine(f'sqlite:///{tmp_path}/api.sqlite3',connect_args={'check_same_thread':False})
    Base.metadata.create_all(engine);factory=sessionmaker(engine,expire_on_commit=False)
    (tmp_path/'files').mkdir();monkeypatch.setattr(files,'DATA_DIR',tmp_path)
    import task_center.api as api
    monkeypatch.setattr(api,'DATA_DIR',tmp_path)
    with factory() as db:
        for ident,role in [('admin','admin'),('alice','member'),('bob','member')]:db.add(User(id=ident,email=ident+'@example.local',name=ident,password_hash=hash_password('Test123!'),role=role))
        db.flush();db.add(Team(id='team',name='团队',manager_id='admin'));db.add_all([Project(id='project',name='授权项目'),Project(id='secret',name='保密项目')]);db.flush()
        db.add(ProjectTeam(project_id='project',team_id='team'))
        for ident in ('admin','alice','bob'):
            db.add(ProjectMember(project_id='project',user_id=ident,role='manager' if ident=='admin' else 'member'));db.add(TeamMember(team_id='team',user_id=ident))
        db.commit()
    def override():
        with factory() as db:
            try:yield db
            except Exception:db.rollback();raise
    app.dependency_overrides[get_db]=override
    client=TestClient(app)
    def login(ident):
        result=client.post('/api/v1/auth/login',json={'email':ident+'@example.local','password':'Test123!'})
        assert result.status_code==200,result.text
        client.headers['x-csrf-token']=result.json()['csrf_token']
    yield client,login,factory,tmp_path
    app.dependency_overrides.clear();engine.dispose()

def make_task(c):
    result=c.post('/api/v1/tasks',json={'title':'API缺陷','type':'bug','project_id':'project','owner_team_id':'team','assignee_id':'alice','acceptor_id':'admin','acceptance_criteria':'测试通过','deliverable':'缺陷修复及测试报告'})
    assert result.status_code==200,result.text
    return result.json()

def test_api_login_csrf_and_disabled(api_ctx):
    c,login,factory,_=api_ctx
    assert c.get('/api/v1/tasks').status_code==401
    assert c.post('/api/v1/auth/login',json={'email':'admin@example.local','password':'bad'}).status_code==401
    login('alice');csrf=c.headers.pop('x-csrf-token')
    result=c.post('/api/v1/tasks',json={});assert result.status_code==403 and result.json()['code']=='CSRF_INVALID'
    c.headers['x-csrf-token']=csrf
    with factory() as db:db.get(User,'alice').active=False;db.commit()
    assert c.get('/api/v1/auth/me').status_code==401

def test_api_file_source_and_template_fixed(api_ctx):
    c,login,_,_=api_ctx;login('admin');task=make_task(c)
    source=c.post('/api/v1/files',files={'file':('材料.txt',b'source secret','text/plain')},data={'task_id':task['id'],'kind':'source'})
    assert source.status_code==200,source.text
    template=c.post('/api/v1/files',files={'file':('template.txt',b'template v1','text/plain')},data={'task_id':task['id'],'kind':'template'})
    assert template.status_code==200
    published=c.post(f"/api/v1/tasks/{task['id']}/publish",json={'expected_version':1});assert published.status_code==200,published.text
    late=c.post('/api/v1/files',files={'file':('new.txt',b'template v2','text/plain')},data={'task_id':task['id'],'kind':'template'})
    assert late.status_code==400 and late.json()['code']=='INVALID_TRANSITION'
    login('alice')
    assert c.get(f"/api/v1/files/{source.json()['id']}/download").status_code==404
    result=c.get(f"/api/v1/files/{template.json()['id']}/download");assert result.content==b'template v1'
    login('bob');assert c.get(f"/api/v1/files/{template.json()['id']}/download").status_code==404

def test_api_rejects_bad_upload_and_crossteam_export(api_ctx):
    c,login,_,_=api_ctx;login('admin');task=make_task(c)
    for filename,content in [('bad.docx',b'not zip'),('evil.exe',b'MZ'),('empty.txt',b''),('bad.pdf',b'no pdf')]:
        result=c.post('/api/v1/files',files={'file':(filename,content)},data={'task_id':task['id'],'kind':'source'})
        assert result.status_code==400,result.text
        assert result.json()['code']=='FILE_REJECTED'
    c.post(f"/api/v1/tasks/{task['id']}/publish",json={'expected_version':1});login('bob')
    result=c.get('/api/v1/exports',params={'format':'xlsx','task_id':task['id']})
    assert result.status_code==404 and result.json()['code']=='NOT_FOUND'
    bootstrap=c.get('/api/v1/bootstrap').json();assert 'secret' not in [p['id'] for p in bootstrap['projects']]

def test_api_member_can_create_tasks_but_cannot_escalate_role_or_create_teams(api_ctx):
    c,login,_,_=api_ctx;login('alice')
    result=c.patch('/api/v1/users/alice',json={'role':'admin','email_verified':True});assert result.status_code==403
    assert c.post('/api/v1/teams',json={'name':'hacked'}).status_code==403
    result=c.post('/api/v1/tasks',json={'title':'bad','project_id':'project','owner_team_id':'team'})
    assert result.status_code==200 and result.json()['status']=='draft'

def test_api_workflow_and_detail_history(api_ctx):
    c,login,_,_=api_ctx;login('admin');t=make_task(c)
    t=c.post(f"/api/v1/tasks/{t['id']}/publish",json={'expected_version':t['version']}).json();login('alice')
    t=c.post(f"/api/v1/tasks/{t['id']}/start",json={'expected_version':t['version']}).json()
    t=c.post(f"/api/v1/tasks/{t['id']}/submit",json={'expected_version':t['version'],'summary':'已完成'}).json();login('admin')
    result=c.post(f"/api/v1/tasks/{t['id']}/accept",json={'expected_version':t['version']});assert result.json()['status']=='accepted'
    assert len(c.get(f"/api/v1/tasks/{t['id']}/deliveries").json())==1
    assert len(c.get(f"/api/v1/tasks/{t['id']}/events").json())>=4

def test_project_manager_can_edit_member_profile_not_identity(api_ctx):
    c,login,factory,_=api_ctx
    with factory() as db:
        db.get(User,'bob').role='manager'
        db.scalar(select(ProjectMember).where(ProjectMember.user_id=='bob')).role='manager';db.commit()
    login('bob')
    result=c.patch('/api/v1/users/alice',json={'skills':['Python'],'available':False,'responsibilities':'接口开发'})
    assert result.status_code==200,result.text
    assert result.json()['responsibilities']=='接口开发'
    assert c.patch('/api/v1/users/alice',json={'role':'admin'}).status_code==403

def test_project_collaboration_exposes_only_necessary_progress(api_ctx):
    c,login,_,_=api_ctx;login('admin');t=make_task(c)
    c.post(f"/api/v1/tasks/{t['id']}/publish",json={'expected_version':1});login('bob')
    assert c.get('/api/v1/tasks/'+t['id']).status_code==404
    result=c.get('/api/v1/projects/project/progress');assert result.status_code==200,result.text
    row=next(x for x in result.json()['tasks'] if x['id']==t['id'])
    assert not row['can_open'] and row['status']=='todo'
    assert not {'acceptance_criteria','fields','description','worklogs','deliverable'}&set(row)
    assert c.get('/api/v1/projects/secret/progress').status_code==404

def test_email_verification_cannot_borrow_revoked_deployment_account(api_ctx,monkeypatch):
    from task_center.integrations import mail
    from task_center.integrations.records import MailAccount
    c,login,factory,_=api_ctx;login('alice');sent=[]
    monkeypatch.setattr(mail,'send_message',lambda *args:sent.append(args))
    with factory() as db:
        db.get(User,'alice').email='alice@example.com'
        db.get(User,'bob').role='manager'
        account=MailAccount(id='revoked-reference',owner_id='bob',email='owner@example.com',smtp_host='smtp.qq.com',smtp_port=465,security='tls',auth_type='password',secret_env='SMTP_PASSWORD',team_ids=['team'],status='active',verified_at='2026-12-11T00:00:00+00:00')
        db.add(account);db.get(Team,'team').default_mail_account_id=account.id;db.commit()
    result=c.post('/api/v1/auth/email-verification/request')
    assert result.status_code==400,result.text
    assert result.json()['code']=='MAIL_ACCOUNT_UNAVAILABLE' and sent==[]


def test_new_draft_shared_source_attachment_download_follows_task_access(api_ctx):
    c,login,_,_=api_ctx;login('admin');task=make_task(c)
    uploaded=c.post('/api/v1/files',files={'file':('需求说明.txt','需求附件'.encode(),'text/plain')},data={'task_id':task['id'],'kind':'source','shared':'true','sensitive':'false'})
    assert uploaded.status_code==200,uploaded.text
    file_id=uploaded.json()['id']
    assert c.get(f'/api/v1/files/{file_id}/download').content=='需求附件'.encode()
    assert any(row['id']==file_id for row in c.get("/api/v1/files",params={"task_id":task["id"]}).json())
    assert c.post(f"/api/v1/tasks/{task['id']}/publish",json={'expected_version':1}).status_code==200
    login('alice');assert c.get(f'/api/v1/files/{file_id}/download').content=='需求附件'.encode()
    login('bob');assert c.get(f'/api/v1/files/{file_id}/download').status_code==404


def test_language_negotiation_keeps_error_contract(api_ctx):
    client, *_ = api_ctx
    for header, language, message in [
        ('fr, en-GB;q=0.9, zh;q=0.1', 'en-US', 'Please sign in.'),
        ('zh-TW, en;q=0.5', 'zh-CN', '请先登录'),
        ('en;q=0', 'zh-CN', '请先登录'),
        ('en;q=invalid', 'zh-CN', '请先登录'),
    ]:
        result = client.get('/api/v1/auth/me', headers={'Accept-Language': header})
        assert result.status_code == 401 and result.json()['code'] == 'UNAUTHENTICATED'
        assert result.json()['message'] == message
        assert result.headers['content-language'] == language
        assert result.json()['request_id'] == result.headers['x-request-id']


def test_language_preference_only_updates_self(api_ctx):
    client, login, factory, _ = api_ctx
    login('alice')
    path = '/api/v1/auth/locale'
    assert client.post(path, json={'locale':'en-US'}, headers={'X-CSRF-Token':'wrong'}).status_code == 403
    assert client.post(path, json={'locale':['en-US']}).status_code == 422
    assert client.post(path, json={'locale':'en-US', 'user_id':'bob'}).status_code == 422
    for _ in range(2):
        assert client.post(path, json={'locale':'en-US'}).json() == {'locale':'en-US'}
    assert client.get('/api/v1/auth/me').json()['locale'] == 'en-US'
    with factory() as db:
        assert db.get(User, 'bob').locale is None
    assert all('locale' not in u for u in client.get('/api/v1/bootstrap').json()['users'])


def test_account_gender_and_visible_office(api_ctx):
    client, login, factory, _ = api_ctx
    login('alice')
    path = '/api/v1/auth/gender'
    assert client.get('/api/v1/auth/me').json()['gender'] is None
    assert client.post(path, json={'gender': 'female'}, headers={'X-CSRF-Token': 'wrong'}).status_code == 403
    for invalid in [{'gender': 'other'}, {'gender': []}, {'gender': 'male', 'user_id': 'bob'}]:
        assert client.post(path, json=invalid).status_code == 422
    assert client.post(path, json={'gender': 'female'}).json() == {'gender': 'female'}
    assert client.get('/api/v1/bootstrap').json()['user']['gender'] == 'female'
    assert client.patch('/api/v1/users/bob', json={'gender': 'male'}).status_code == 403
    login('admin')
    assert client.post('/api/v1/users', json={'name': 'Test', 'gender': 'male'}).json()['gender'] == 'male'
    assert client.patch('/api/v1/users/bob', json={'gender': False}).status_code == 422
    assert client.patch('/api/v1/users/bob', json={'gender': 'male'}).json()['gender'] == 'male'
    login('alice')
    desks = client.get('/api/v1/team-flow').json()['desks']
    genders = {d['id']: d['profile'].get('gender') for d in desks}
    assert genders == {'admin': None, 'alice': 'female', 'bob': 'male'}
    assert client.post(path, json={'gender': None}).json()['gender'] is None
    with factory() as db:
        assert db.get(User, 'alice').gender is None
        assert db.get(User, 'bob').gender == 'male'
