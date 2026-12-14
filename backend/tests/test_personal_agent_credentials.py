import pytest
from sqlalchemy import select,func
from test_api import api_ctx,make_task
from task_center.core.errors import AppError
from task_center.core.security import Principal,principal_for_user
from task_center.models import User,ProjectMember,AuditEvent
from task_center.entrypoints.mcp.models import AgentCredential,TaskLease
from task_center.entrypoints.mcp.service import authenticate,dispatch,issue_credential
from task_center.entrypoints.mcp.api import list_credentials,revoke_credential,rotate_credential


def payload(user='alice',**extra):
    return {'name':'个人Agent','user_id':user,'project_ids':['project'],'scopes':['tasks:read','tasks:create'],**extra}


def test_ordinary_member_issues_permanent_self_credential_and_uses_actual_token(api_ctx,monkeypatch):
    client,login,factory,_=api_ctx;login('alice')
    response=client.post('/api/v1/agent-credentials',json=payload(permanent=True));assert response.status_code==200,response.text
    created=response.json();assert created['user_id']=='alice' and created['permanent'] and created['expires_at'] is None
    from task_center.core import database
    monkeypatch.setattr(database,'SessionLocal',factory)
    projects=dispatch(created['token'],'list_projects',{})['data']
    assert [project['id'] for project in projects['items']]==['project']
    result=dispatch(created['token'],'create_task',{'request_id':'self-credential-create','task':{'title':'本人Token创建','type':'development','project_id':'project','owner_team_id':'team'}})
    assert result['ok'] and result['data']['status']=='draft' and result['data']['created_by']=='alice'
    with factory() as db:
        row=db.get(AgentCredential,created['id']);assert row.token_hash!=created['token'] and row.created_by=='alice'
    listed=client.get('/api/v1/agent-credentials');assert listed.status_code==200
    assert [row['id'] for row in listed.json()]==[created['id']]
    assert not any('token' in row or 'token_hash' in row for row in listed.json())


@pytest.mark.parametrize('role',['member','manager'])
def test_non_admin_cannot_issue_for_other_member_even_if_project_manager(api_ctx,role):
    client,login,factory,_=api_ctx
    with factory() as db:
        db.get(User,'alice').role=role
        db.scalar(select(ProjectMember).where(ProjectMember.user_id=='alice',ProjectMember.project_id=='project')).role='manager'
        db.commit()
    login('alice');response=client.post('/api/v1/agent-credentials',json=payload('bob'))
    assert response.status_code==403,response.text
    with factory() as db:assert db.scalar(select(func.count()).select_from(AgentCredential))==0


def test_member_cannot_grant_project_outside_current_membership(api_ctx):
    client,login,factory,_=api_ctx;login('alice')
    response=client.post('/api/v1/agent-credentials',json=payload(project_ids=['secret']))
    assert response.status_code==403
    with factory() as db:assert db.scalar(select(func.count()).select_from(AgentCredential))==0


def test_admin_created_credentials_belong_to_represented_member_not_issuer(api_ctx):
    client,login,factory,_=api_ctx;login('admin')
    first=client.post('/api/v1/agent-credentials',json=payload('alice')).json()
    other=client.post('/api/v1/agent-credentials',json=payload('bob')).json()
    assert len(client.get('/api/v1/agent-credentials').json())==2
    login('alice');rows=client.get('/api/v1/agent-credentials');assert rows.status_code==200
    assert [row['id'] for row in rows.json()]==[first['id']]
    assert client.post('/api/v1/agent-credentials/'+other['id']+'/rotate',json={}).status_code==404
    assert client.delete('/api/v1/agent-credentials/'+other['id']).status_code==404
    rotated=client.post('/api/v1/agent-credentials/'+first['id']+'/rotate',json={});assert rotated.status_code==200,rotated.text
    assert rotated.json()['expires_at']==first['expires_at'] and rotated.json()['token']!=first['token']
    with factory() as db:
        with pytest.raises(AppError):authenticate(db,first['token'])
        assert authenticate(db,rotated.json()['token'])[1].project_ids==['project']


def test_member_revoke_preserves_identity_and_invalidates_owned_leases(api_ctx):
    client,login,factory,_=api_ctx;login('admin');task=make_task(client)
    credential=client.post('/api/v1/agent-credentials',json=payload(permanent=True)).json()
    with factory() as db:
        db.add(TaskLease(id='own-lease',task_id=task['id'],credential_id=credential['id'],assignee_id='alice',expires_at='2099-01-01T00:00:00+00:00'));db.commit()
    login('alice');response=client.delete('/api/v1/agent-credentials/'+credential['id']);assert response.status_code==200,response.text
    with factory() as db:
        assert db.get(AgentCredential,credential['id']).active is False and db.get(TaskLease,'own-lease').active is False
        audit=db.scalar(select(AuditEvent).where(AuditEvent.action=='agent.credential.revoke'));assert audit.actor_id=='alice'
        with pytest.raises(AppError):authenticate(db,credential['token'])
    assert client.post('/api/v1/agent-credentials/'+credential['id']+'/rotate',json={}).status_code==400


@pytest.mark.parametrize('operation',['list','create','rotate','revoke'])
def test_agent_identity_cannot_manage_even_own_credentials(api_ctx,operation):
    client,login,factory,_=api_ctx;login('admin');credential=client.post('/api/v1/agent-credentials',json=payload()).json()
    with factory() as db:
        actor=Principal('alice','admin','代理',agent_id='agent',project_ids=['project'],scopes=['tasks:read'])
        with pytest.raises(AppError) as error:
            if operation=='list':list_credentials(db,actor)
            elif operation=='create':issue_credential(db,actor,payload())
            elif operation=='rotate':rotate_credential(credential['id'],{},db,actor)
            else:revoke_credential(credential['id'],db,actor)
        assert error.value.status==403


def test_self_credential_runtime_scope_tracks_project_revocation_and_disabled_account(api_ctx):
    client,login,factory,_=api_ctx;login('alice');response=client.post('/api/v1/agent-credentials',json=payload(permanent=True));assert response.status_code==200,response.text
    credential=response.json()
    with factory() as db:
        assert authenticate(db,credential['token'])[1].project_ids==['project']
        db.get(User,'alice').active=False;db.commit()
        assert authenticate(db,credential['token'])[1].project_ids==['project']
        db.query(ProjectMember).filter_by(user_id='alice',project_id='project').delete();db.commit()
        assert authenticate(db,credential['token'])[1].project_ids==[]


def test_admin_grant_loses_scope_when_issuer_loses_admin_role(api_ctx):
    client,login,factory,_=api_ctx;login('admin');created=client.post('/api/v1/agent-credentials',json=payload(permanent=True)).json()
    with factory() as db:
        assert authenticate(db,created['token'])[1].project_ids==['project']
        db.get(User,'admin').role='member';db.commit()
        assert authenticate(db,created['token'])[1].project_ids==[]


def test_member_scope_validation_and_admin_target_membership_still_apply(api_ctx):
    client,login,factory,_=api_ctx;login('alice')
    assert client.post('/api/v1/agent-credentials',json=payload(scopes=['admin:all'])).status_code==400
    login('admin');assert client.post('/api/v1/agent-credentials',json=payload(project_ids=['secret'])).status_code==403
    assert client.patch('/api/v1/users/alice',json={'active':False}).status_code==200
    grant=client.post('/api/v1/agent-credentials',json=payload())
    assert grant.status_code==200,grant.text
    with factory() as db:
        assert authenticate(db,grant.json()['token'])[1].project_ids==['project']
    assert client.post('/api/v1/agent-credentials',json=payload(project_ids=['secret'])).status_code==403


def test_legacy_issuer_does_not_own_other_members_credential(api_ctx):
    client,login,factory,_=api_ctx;login('admin')
    credential=client.post('/api/v1/agent-credentials',json=payload('bob')).json()
    with factory() as db:db.get(AgentCredential,credential['id']).created_by='alice';db.commit()
    login('alice')
    assert client.get('/api/v1/agent-credentials').json()==[]
    assert client.post('/api/v1/agent-credentials/'+credential['id']+'/rotate',json={}).status_code==404
    assert client.delete('/api/v1/agent-credentials/'+credential['id']).status_code==404


@pytest.mark.parametrize('state',['inactive','password_reset'])
def test_stale_human_identity_cannot_manage_credentials(api_ctx,state):
    client,login,factory,_=api_ctx;login('admin');credential=client.post('/api/v1/agent-credentials',json=payload()).json()
    with factory() as db:
        actor=principal_for_user(db.get(User,'alice'))
        if state=='inactive':db.get(User,'alice').active=False
        else:db.get(User,'alice').must_change_password=True
        db.commit()
        with pytest.raises(AppError) as error:rotate_credential(credential['id'],{},db,actor)
        assert error.value.status in (403,428)
