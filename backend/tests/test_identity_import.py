"""身份迁入：无伪邮箱、首次改密、邮箱换绑及安全撤销。"""
import hashlib
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from test_api import api_ctx
from task_center.models import User, WebSession, EmailVerification
from task_center.entrypoints.mcp.models import AgentCredential


def create_person(c, username='张三'):
    result = c.post('/api/v1/users', json={'username': username, 'name': username, 'password': 'Temporary123!'})
    assert result.status_code == 200, result.text
    assert result.json()['email'] is None
    assert result.json()['must_change_password'] is True
    return result.json()


def sign_in(c, identifier, password='Temporary123!'):
    result = c.post('/api/v1/auth/login', json={'identifier': identifier, 'password': password})
    assert result.status_code == 200, result.text
    c.headers['x-csrf-token'] = result.json()['csrf_token']
    return result


def test_import_user_first_password_gate_and_sessions(api_ctx):
    c, login, factory, _ = api_ctx
    login('admin'); person = create_person(c)
    sign_in(c, '张三')
    assert c.get('/api/v1/auth/me').json()['username'] == '张三'
    assert c.get('/api/v1/bootstrap').status_code == 428
    with factory() as db:
        db.add(WebSession(user_id=person['id'], token_hash='old-session', csrf='old', expires_at='2099-01-01'))
        db.add(AgentCredential(id='old-agent', name='旧 Agent', user_id=person['id'], created_by='admin', token_hash='old-agent', expires_at='2099-01-01'))
        db.commit()
    assert c.post('/api/v1/auth/password/change', json={'current_password': 'wrong', 'new_password': 'NewPassword123!'}).status_code == 400
    assert c.post('/api/v1/auth/password/change', json={'current_password': 'Temporary123!', 'new_password': 'x'}).status_code == 400
    result = c.post('/api/v1/auth/password/change', json={'current_password': 'Temporary123!', 'new_password': 'NewPassword123!'})
    assert result.status_code == 200, result.text
    assert result.json()['must_change_password'] is False
    assert c.get('/api/v1/bootstrap').status_code == 200
    with factory() as db:
        assert db.scalar(select(WebSession).where(WebSession.token_hash == 'old-session')) is None
        assert db.get(AgentCredential, 'old-agent').active is False
    assert c.post('/api/v1/auth/login', json={'identifier': '张三', 'password': 'Temporary123!'}).status_code == 401
    sign_in(c, '张三', 'NewPassword123!')


def test_email_binding_preserves_old_address_and_rejects_conflicts(api_ctx, monkeypatch):
    from task_center.integrations import mail
    from task_center.integrations.records import MailAccount
    from task_center.models import Team
    c, login, factory, _ = api_ctx
    login('alice')
    sent = []
    monkeypatch.setattr(mail, 'send_message', lambda *args: sent.append(args))
    with factory() as db:
        user = db.get(User, 'alice'); user.email = 'old@example.com'; user.email_verified = True
        account = MailAccount(id='sender', owner_id='admin', email='sender@example.com', smtp_host='smtp.qq.com', smtp_port=465, security='tls', auth_type='password', secret_env='SMTP_PASSWORD', team_ids=['team'], status='active', verified_at='2026-01-01')
        db.add(account); db.get(Team, 'team').default_mail_account_id = account.id
        db.commit()
    result = c.post('/api/v1/auth/email/bind/request', json={'email': 'NEW@example.com'})
    assert result.status_code == 200, result.text
    assert c.get('/api/v1/auth/me').json()['email'] == 'old@example.com'
    assert c.post('/api/v1/auth/email/bind/request', json={'email': 'next@example.com'}).status_code == 429
    assert c.post('/api/v1/auth/email/bind/confirm', json={'token': 'wrong-token-which-is-long-enough'}).status_code == 400
    token = sent[0][3].split('\n')[1]
    assert c.post('/api/v1/auth/email/bind/confirm', json={'token': token}).status_code == 200
    assert c.get('/api/v1/auth/me').json()['email'] == 'new@example.com'
    assert c.get('/api/v1/auth/me').json()['email_verified'] is True
    assert c.post('/api/v1/auth/email/bind/confirm', json={'token': token}).status_code == 400
    with factory() as db:
        db.add(EmailVerification(user_id='alice', target_email='bob@example.local', token_hash=hashlib.sha256(b'conflict-token-more-than-20').hexdigest(), expires_at=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat()))
        db.add(EmailVerification(user_id='alice', target_email='expired@example.com', token_hash=hashlib.sha256(b'expired-token-more-than-20').hexdigest(), expires_at='2000-01-01'))
        db.commit()
    for token in ('conflict-token-more-than-20', 'expired-token-more-than-20'):
        assert c.post('/api/v1/auth/email/bind/confirm', json={'token': token}).status_code in (400, 409)
    assert c.get('/api/v1/auth/me').json()['email'] == 'new@example.com'


def test_admin_reset_once_and_identity_privilege(api_ctx):
    c, login, factory, _ = api_ctx
    login('admin'); person = create_person(c)
    result = c.post('/api/v1/users/'+person['id']+'/reset-password', json={})
    assert result.status_code == 200, result.text
    temp = result.json()['temp_password']
    assert temp == '123456'
    assert 'temp_password' not in c.get('/api/v1/users').text
    login('alice')
    assert c.post('/api/v1/users/'+person['id']+'/reset-password', json={}).status_code == 403
    assert c.patch('/api/v1/users/alice', json={'username': 'admin'}).status_code == 403
    sign_in(c, person['username'], temp)
    assert c.get('/api/v1/bootstrap').status_code == 428


def test_username_login_only_accepts_verified_bound_email(api_ctx):
    c, login, factory, _ = api_ctx
    login('admin')
    response = c.post('/api/v1/users', json={'username': '王五', 'name': '王五', 'email': 'wang@example.com', 'password': 'Temporary123!', 'must_change_password': False})
    assert response.status_code == 200, response.text
    assert c.post('/api/v1/auth/login', json={'identifier': 'wang@example.com', 'password': 'Temporary123!'}).status_code == 401
    with factory() as db:
        db.get(User, response.json()['id']).email_verified = True; db.commit()
    sign_in(c, 'WANG@example.com')
    assert c.post('/api/v1/auth/email-verification/request').json() == {'verified': True}


def test_project_git_and_authorized_customer_bootstrap(api_ctx):
    from task_center.models import Customer, ProjectCustomer
    c, login, factory, _ = api_ctx
    login('admin')
    assert c.patch('/api/v1/projects/project', json={'git_url': 'file:///etc/passwd'}).status_code == 400
    result = c.patch('/api/v1/projects/project', json={'git_url': 'git@example.com:team/repo.git'})
    assert result.status_code == 200 and result.json()['git_url'] == 'git@example.com:team/repo.git'
    with factory() as db:
        db.add_all([Customer(id='visible-client', name='可见客户'), Customer(id='hidden-client', name='保密客户')]); db.flush()
        db.add_all([ProjectCustomer(project_id='project', customer_id='visible-client', git_branch='main'), ProjectCustomer(project_id='secret', customer_id='hidden-client')]); db.commit()
    login('alice')
    data = c.get('/api/v1/bootstrap').json()
    assert [x['id'] for x in data['customers']] == ['visible-client']
    assert len(data['project_customers']) == 1
    project = next(x for x in c.get('/api/v1/projects').json() if x['id'] == 'project')
    assert project['customer_links'][0]['customer_id'] == 'visible-client'


def test_concurrent_binding_only_one_user_can_claim_email(api_ctx):
    from concurrent.futures import ThreadPoolExecutor
    from task_center.core.errors import AppError
    from task_center.core.security import Principal
    from task_center.identity import confirm_binding
    c, login, factory, _ = api_ctx
    expiry = (datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat()
    with factory() as db:
        for ident in ('alice', 'bob'):
            token = ident+'-valid-token-over-twenty-characters'
            db.add(EmailVerification(user_id=ident, target_email='shared@example.com', token_hash=hashlib.sha256(token.encode()).hexdigest(), expires_at=expiry))
        db.commit()
    def bind(ident):
        with factory() as db:
            try:
                confirm_binding(db, Principal(ident, 'member', ident), ident+'-valid-token-over-twenty-characters')
                return 'ok'
            except AppError as exc:
                db.rollback()
                return exc.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(bind, ('alice', 'bob')))
    assert sorted(results) == ['IDENTITY_CONFLICT', 'ok']
    with factory() as db:
        assert len(list(db.scalars(select(User).where(User.email == 'shared@example.com')))) == 1


def test_no_email_legacy_verification_returns_validation(api_ctx):
    c, login, factory, _ = api_ctx
    login('alice')
    with factory() as db:
        db.get(User, 'alice').email = None; db.commit()
    result = c.post('/api/v1/auth/email-verification/request')
    assert result.status_code == 400, result.text
    assert result.json()['code'] == 'VALIDATION_ERROR'


def test_password_change_race_does_not_accept_same_old_password_twice(api_ctx):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from task_center.identity import change_password
    from task_center.core.errors import AppError
    c, login, factory, _ = api_ctx
    barrier = Barrier(2)
    def change(password):
        with factory() as db:
            user = db.get(User, 'alice')
            barrier.wait(timeout=5)
            try:
                change_password(db, user, 'Test123!', password, '')
                return 'ok'
            except AppError as exc:
                db.rollback(); return exc.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(change, ('FirstNewPassword!', 'SecondNewPassword!')))
    assert sorted(results) == ['CONFLICT', 'ok']


def test_admin_initial_email_saved_unverified_without_mail(api_ctx, monkeypatch):
    from task_center.models import AuditEvent
    from task_center.integrations import mail
    c,login,factory,_=api_ctx
    def forbidden_send(*args):raise AssertionError('初始邮箱录入不得发信')
    monkeypatch.setattr(mail,'send_message',forbidden_send)
    login('admin');person=create_person(c)
    result=c.post('/api/v1/users/'+person['id']+'/initial-email',json={'email':'  INITIAL@example.com '})
    assert result.status_code==200,result.text
    assert result.json()['email']=='initial@example.com'
    assert result.json()['email_verified'] is False
    assert 'password_hash' not in result.json()
    with factory() as db:
        assert db.scalar(select(EmailVerification).where(EmailVerification.user_id==person['id'])) is None
        event=db.scalar(select(AuditEvent).where(AuditEvent.action=='user.email.initial',AuditEvent.actor_id=='admin'))
        assert event.details['user_id']==person['id']
    assert c.post('/api/v1/users/'+person['id']+'/initial-email',json={'email':'overwrite@example.com'}).status_code==409
    assert c.post('/api/v1/users/bob/initial-email',json={'email':'overwrite@example.com'}).status_code==409


def test_initial_email_rejects_permissions_conflicts_and_invalid_input(api_ctx):
    import pytest
    from task_center.identity import assign_initial_email
    from task_center.core.security import Principal
    from task_center.core.errors import AppError
    c,login,factory,_=api_ctx
    login('admin');person=create_person(c)
    for email in ('not-an-email', None, ''):
        assert c.post('/api/v1/users/'+person['id']+'/initial-email',json={'email':email}).status_code==400
    assert c.post('/api/v1/users/'+person['id']+'/initial-email',json={'email':'BOB@example.local'}).status_code==409
    assert c.post('/api/v1/users/missing/initial-email',json={'email':'new@example.com'}).status_code==404
    with factory() as db:
        db.get(User,person['id']).email_verified=True;db.commit()
    assert c.post('/api/v1/users/'+person['id']+'/initial-email',json={'email':'new@example.com'}).status_code==409
    login('alice')
    assert c.post('/api/v1/users/'+person['id']+'/initial-email',json={'email':'new@example.com'}).status_code==403
    with factory() as db:
        with pytest.raises(AppError) as error:
            assign_initial_email(db,Principal('admin','admin','admin',agent_id='agent'),person['id'],'new@example.com')
        assert error.value.code=='FORBIDDEN'


def test_initial_email_concurrent_assignment_cannot_overwrite(api_ctx):
    from concurrent.futures import ThreadPoolExecutor
    from task_center.identity import assign_initial_email
    from task_center.core.security import Principal
    from task_center.core.errors import AppError
    from task_center.models import AuditEvent
    c,login,factory,_=api_ctx
    login('admin');person=create_person(c)
    def assign(email):
        with factory() as db:
            try:
                assign_initial_email(db,Principal('admin','admin','admin'),person['id'],email)
                return 'ok'
            except AppError as exc:
                db.rollback();return exc.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(assign,('first@example.com','second@example.com')))
    assert sorted(results)==['IDENTITY_CONFLICT','ok']
    with factory() as db:
        assert len(list(db.scalars(select(AuditEvent).where(AuditEvent.action=='user.email.initial'))))==1


def test_bootstrap_recent_choices_are_personal_visible_and_not_imported(api_ctx):
    from task_center.models import Customer, ProjectCustomer, Task
    c, login, factory, _ = api_ctx
    with factory() as db:
        db.add_all([Customer(id='a',name='客户甲'),Customer(id='b',name='客户乙')])
        db.flush()
        db.add(ProjectCustomer(project_id='project',customer_id='a'))
        def add(name, day, project='project', customer='a', creator='alice', **kwargs):
            db.add(Task(id=name,number=name,title=name,created_by=creator,project_id=project,
                        owner_team_id='team',customer_id=customer,created_at=f'2026-12-{day:02d}T00:00:00+00:00',**kwargs))
        add('first',1,customer='b')
        add('latest',2)
        add('deleted',3,fields={'_discarded_draft': True})
        add('import',4,source_row=10)
        add('inaccessible',5,project='secret')
        add('other',6,creator='admin')
        db.commit()
    login('alice')
    choices=c.get('/api/v1/bootstrap').json()['recent_task_choices']
    assert choices==[{'id':'latest','project_id':'project','customer_id':'a'},
                     {'id':'first','project_id':'project','customer_id':None}]
