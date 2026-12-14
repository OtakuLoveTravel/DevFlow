import pytest
from sqlalchemy import select
from test_api import api_ctx
from task_center.models import User, Team, ProjectTeam, AuditEvent


@pytest.mark.parametrize('email',['alice@example.local',' ALICE@example.local '])
def test_admin_changes_role_with_unchanged_email_from_older_client(api_ctx,email):
    client,login,factory,_=api_ctx;login('admin')
    with factory() as db:
        user=db.get(User,'alice');original_password=user.password_hash;user.email_verified=True;db.commit()
    response=client.patch('/api/v1/users/alice',json={'role':'manager','email':email})
    assert response.status_code==200,response.text
    assert response.json()['role']=='manager' and response.json()['email']=='alice@example.local'
    with factory() as db:
        user=db.get(User,'alice');assert user.password_hash==original_password and user.email_verified
        event=db.scalar(select(AuditEvent).where(AuditEvent.action=='user.update'))
        assert event and event.details['fields']==['role']


@pytest.mark.parametrize('email',['new@example.local',None,''])
def test_admin_cannot_change_or_clear_bound_email_with_role_edit(api_ctx,email):
    client,login,factory,_=api_ctx;login('admin')
    response=client.patch('/api/v1/users/alice',json={'role':'manager','email':email})
    assert response.status_code==400 and '验证码绑定' in response.json()['message']
    with factory() as db:assert db.get(User,'alice').role=='member' and db.get(User,'alice').email=='alice@example.local'


@pytest.mark.parametrize('ident',['alice','bob'])
def test_member_cannot_change_self_or_other_roles(api_ctx,ident):
    client,login,factory,_=api_ctx;login('alice')
    response=client.patch('/api/v1/users/'+ident,json={'role':'admin'})
    assert response.status_code==403
    with factory() as db:assert db.get(User,ident).role=='member'


def test_only_active_organization_admin_cannot_be_demoted(api_ctx):
    client,login,factory,_=api_ctx;login('admin')
    with factory() as db:db.get(User,'bob').role='admin';db.get(User,'bob').active=False;db.commit()
    response=client.patch('/api/v1/users/admin',json={'role':'member'})
    assert response.status_code==400 and '最后一位' in response.json()['message']
    with factory() as db:assert db.get(User,'admin').role=='admin'


def test_admin_can_transfer_role_when_other_active_admin_remains(api_ctx):
    client,login,factory,_=api_ctx;login('admin')
    assert client.patch('/api/v1/users/bob',json={'role':'admin'}).status_code==200
    response=client.patch('/api/v1/users/admin',json={'role':'manager'})
    assert response.status_code==200 and response.json()['role']=='manager'


@pytest.mark.parametrize('active',[False,0,None,'false'])
def test_last_admin_cannot_be_deactivated_with_boolean_or_coerced_values(api_ctx,active):
    client,login,factory,_=api_ctx;login('admin')
    response=client.patch('/api/v1/users/admin',json={'active':active})
    assert response.status_code==400
    with factory() as db:assert db.get(User,'admin').active


def test_project_member_sees_authorized_project_teams_without_secret_teams(api_ctx):
    client,login,factory,_=api_ctx
    with factory() as db:
        db.add_all([Team(id='cross-team',name='跨团队项目',manager_id='admin'),Team(id='secret-team',name='未授权团队',manager_id='admin')]);db.flush()
        db.add_all([ProjectTeam(project_id='project',team_id='cross-team'),ProjectTeam(project_id='secret',team_id='secret-team')]);db.commit()
    login('alice')
    assert {row['id'] for row in client.get('/api/v1/teams').json()}=={'team','cross-team'}
    assert {row['id'] for row in client.get('/api/v1/bootstrap').json()['teams']}=={'team','cross-team'}

def test_create_profile_with_login_disabled_remains_assignable(api_ctx):
    c, login, _, _ = api_ctx
    login('admin')
    user = dict(name='仅分工成员', username='login-paused', password='Test123!',
                role='member', active=False, available=True)
    created = c.post('/api/v1/users', json=user)
    assert created.status_code == 200, created.text
    profile = created.json()
    assert not profile['active'] and profile['available']
    assert c.post('/api/v1/auth/login', json={'identifier': user['username'], 'password': user['password']}).status_code == 401
    assert c.post('/api/v1/projects/project/members', json={'user_id': profile['id']}).status_code == 200
    task = c.post('/api/v1/tasks', json=dict(title='日常排班', project_id='project', owner_team_id='team',
                                              assignee_id=profile['id'])).json()
    assert task['assignee_id'] == profile['id']
    assert c.post('/api/v1/users', json={'name':'异常标记','active':'false'}).status_code == 400


def test_disabling_login_invalidates_old_session_even_after_reenable(api_ctx):
    c, login, _, _ = api_ctx
    login('alice')
    previous = c.cookies.get('tc_session')
    login('admin')
    for enabled in (False, True):
        assert c.patch('/api/v1/users/alice', json={'active':enabled}).status_code == 200
    c.cookies.clear()
    c.cookies.set('tc_session',previous)
    assert c.get('/api/v1/auth/me').status_code == 401
    login('alice')
    assert c.get('/api/v1/auth/me').status_code == 200
