"""显式任务管理scope与成员实时权限取交集，不提升自动执行权限。"""
import pytest
from sqlalchemy import select

from test_mcp import mcp_db, new_draft, published_task
from test_api import api_ctx


def call(c, tool, **args):
    from task_center.entrypoints.mcp.service import dispatch
    return dispatch(c['token'],tool,args)['data']


def grant(c):
    from task_center.entrypoints.mcp.models import AgentCredential
    with c['factory']() as db:
        key=db.get(AgentCredential,c['credential_id']);key.scopes=[*key.scopes,'tasks:manage'];db.commit()


def test_old_key_cannot_publish_without_management_scope(mcp_db):
    from task_center.core.errors import AppError
    task=new_draft(mcp_db,human_confirm=False,assignee_id='alice')
    with pytest.raises(AppError) as e:call(mcp_db,'publish_task',request_id='publish',task_id=task['id'],expected_version=task['version'])
    assert e.value.code=='FORBIDDEN'


def test_member_owner_can_publish_edit_and_start_without_confirming_ai(mcp_db):
    grant(mcp_db);t=new_draft(mcp_db,human_confirm=False,assignee_id='alice')
    t=call(mcp_db,'publish_task',request_id='publish',task_id=t['id'],expected_version=t['version'])
    assert t['status']=='todo' and not t['ai_execution_confirmed']
    t=call(mcp_db,'edit_task',request_id='edit',task_id=t['id'],expected_version=t['version'],patch={'title':'人员授权修改的功能'})
    assert t['title']=='人员授权修改的功能'
    t=call(mcp_db,'start_task',request_id='start',task_id=t['id'],expected_version=t['version'])
    assert t['status']=='in_progress' and not t['ai_execution_confirmed']
    assert call(mcp_db,'list_my_tasks')['items']==[]
    rows=call(mcp_db,'list_tasks')['items']
    assert t['id'] in [r['id'] for r in rows]
    from task_center.entrypoints.mcp.tools import TOOL_SCHEMAS
    assert all(set(r['allowed_actions'])<=set(TOOL_SCHEMAS) for r in rows)


def test_edit_revokes_ai_confirmation_and_lease_and_replays_safely(mcp_db):
    from task_center.entrypoints.mcp.models import TaskLease
    grant(mcp_db);t=published_task(mcp_db)
    lease=call(mcp_db,'claim_task',request_id='claim',task_id=t['id'],expected_version=t['version'])
    args={'request_id':'edit','task_id':t['id'],'expected_version':lease['version'],'patch':{'description':'本人确认的新范围'}}
    edited=call(mcp_db,'edit_task',**args)
    assert not edited['ai_execution_confirmed']
    assert call(mcp_db,'edit_task',**args)==edited
    with mcp_db['factory']() as db:assert not db.get(TaskLease,lease['lease_id']).active


def test_executor_without_edit_rights_cannot_modify_or_complete(mcp_db):
    from task_center.core.errors import AppError
    from task_center.models import TaskOwner
    grant(mcp_db);t=published_task(mcp_db)
    with mcp_db['factory']() as db:
        for owner in db.scalars(select(TaskOwner).where(TaskOwner.task_id==t['id'])):owner.user_id='admin'
        db.commit()
    with pytest.raises(AppError) as e:call(mcp_db,'edit_task',request_id='edit',task_id=t['id'],expected_version=t['version'],patch={'title':'越权修改'})
    assert e.value.code=='FORBIDDEN'
    with pytest.raises(AppError) as e:call(mcp_db,'complete_task',request_id='complete',task_id=t['id'],expected_version=t['version'],delivery_id='fake')
    assert e.value.code=='FORBIDDEN'


def test_acceptor_can_complete_latest_delivery_with_agent_audit(mcp_db):
    from task_center.core.security import Principal
    from task_center.models import Delivery,ProjectMember,Task,TaskEvent
    from task_center.services import TaskService
    grant(mcp_db)
    with mcp_db['factory']() as db:
        db.add(ProjectMember(project_id='p1',user_id='bob',role='member'));db.flush()
        service=TaskService(db,mcp_db['admin'])
        t=service.create_task({'title':'由成员甲验收','project_id':'p1','owner_team_id':'team1','type':'development','assignee_id':'bob','acceptor_id':'alice'})
        t=service.action(t['id'],'publish',{'expected_version':t['version']})
        bob=TaskService(db,Principal('bob','member','成员乙'))
        t=bob.action(t['id'],'start',{'expected_version':t['version']})
        t=bob.action(t['id'],'submit',{'expected_version':t['version'],'summary':'真实交付'})
        delivery=db.scalar(select(Delivery).where(Delivery.task_id==t['id']))
        args={'request_id':'complete','task_id':t['id'],'expected_version':t['version'],'delivery_id':delivery.id}
    t=call(mcp_db,'complete_task',**args)
    assert t['status']=='accepted' and t['completed_at']
    assert call(mcp_db,'complete_task',**args)==t
    with mcp_db['factory']() as db:
        events=list(db.scalars(select(TaskEvent).where(TaskEvent.task_id==t['id'],TaskEvent.action=='accept')))
        assert len(events)==1 and events[0].actor_id=='alice'
        assert events[0].details['agent_id']==mcp_db['credential_id']


def test_management_replay_checks_current_membership(mcp_db):
    from task_center.models import ProjectMember
    from task_center.core.errors import AppError
    grant(mcp_db);t=new_draft(mcp_db,human_confirm=False,assignee_id='alice')
    args={'request_id':'publish','task_id':t['id'],'expected_version':t['version']}
    call(mcp_db,'publish_task',**args)
    with mcp_db['factory']() as db:
        db.delete(db.scalar(select(ProjectMember).where(ProjectMember.project_id=='p1',ProjectMember.user_id=='alice')));db.commit()
    with pytest.raises(AppError):call(mcp_db,'publish_task',**args)


def test_management_does_not_bypass_versions_or_change_request_parameters(mcp_db):
    from task_center.core.errors import AppError
    grant(mcp_db);t=new_draft(mcp_db,human_confirm=False,assignee_id='alice')
    args={'request_id':'publish','task_id':t['id'],'expected_version':t['version']}
    published=call(mcp_db,'publish_task',**args)
    with pytest.raises(AppError) as e:call(mcp_db,'edit_task',request_id='stale',task_id=t['id'],expected_version=t['version'],patch={'title':'过时'})
    assert e.value.code=='VERSION_CONFLICT'
    with pytest.raises(AppError) as e:call(mcp_db,'publish_task',**{**args,'expected_version':published['version']})
    assert e.value.code=='IDEMPOTENCY_KEY_REUSED'


def test_management_replay_rechecks_revoked_task_owner_rights(mcp_db):
    from task_center.models import TaskOwner
    from task_center.core.errors import AppError
    grant(mcp_db);t=new_draft(mcp_db,human_confirm=False,assignee_id='alice')
    args={'request_id':'publish','task_id':t['id'],'expected_version':t['version']}
    call(mcp_db,'publish_task',**args)
    with mcp_db['factory']() as db:
        for owner in db.scalars(select(TaskOwner).where(TaskOwner.task_id==t['id'])):db.delete(owner)
        db.commit()
    with pytest.raises(AppError) as e:call(mcp_db,'publish_task',**args)
    assert e.value.code=='FORBIDDEN'


def test_management_cannot_change_ai_controls_or_ungranted_task_type(mcp_db):
    from task_center.entrypoints.mcp.models import AgentCredential
    from task_center.core.errors import AppError
    grant(mcp_db);t=new_draft(mcp_db,human_confirm=False,assignee_id='alice')
    with mcp_db['factory']() as db:
        key=db.get(AgentCredential,mcp_db['credential_id']);key.task_types=['development'];db.commit()
    with pytest.raises(AppError) as e:call(mcp_db,'edit_task',request_id='type',task_id=t['id'],expected_version=t['version'],patch={'type':'bug'})
    assert e.value.code=='FORBIDDEN'
    with pytest.raises(AppError) as e:call(mcp_db,'edit_task',request_id='confirm',task_id=t['id'],expected_version=t['version'],patch={'ai_execution_confirmed':True})
    assert e.value.code=='VALIDATION_ERROR'


def test_credential_scope_addition_preserves_key_and_live_lease(mcp_db):
    from task_center.core.security import Principal
    from task_center.entrypoints.mcp.models import AgentCredential,TaskLease
    from task_center.entrypoints.mcp.service import update_credential_scopes,authenticate
    t=published_task(mcp_db)
    lease=call(mcp_db,'claim_task',request_id='claim',task_id=t['id'],expected_version=t['version'])
    with mcp_db['factory']() as db:
        key=db.get(AgentCredential,mcp_db['credential_id']);before=key.token_hash;scopes=list(key.scopes)
        result=update_credential_scopes(db,Principal('alice','member','成员甲'),key.id,{'scopes':[*scopes,'tasks:manage'],'expected_scopes':scopes})
        assert 'token' not in result and key.token_hash==before
        assert db.get(TaskLease,lease['lease_id']).active
        assert authenticate(db,mcp_db['token'])[0].id==key.id
        update_credential_scopes(db,Principal('alice','member','成员甲'),key.id,{'scopes':['tasks:read'],'expected_scopes':key.scopes})
        assert not db.get(TaskLease,lease['lease_id']).active


def test_agent_cannot_grant_its_own_management_scope(mcp_db):
    from task_center.entrypoints.mcp.service import authenticate,update_credential_scopes
    from task_center.core.errors import AppError
    with mcp_db['factory']() as db:
        key,actor=authenticate(db,mcp_db['token'])
        with pytest.raises(AppError) as e:update_credential_scopes(db,actor,key.id,{'scopes':[*key.scopes,'tasks:manage'],'expected_scopes':key.scopes})
        assert e.value.code=='FORBIDDEN'


def test_credential_scope_edit_rejects_stale_or_foreign_member(mcp_db):
    from task_center.core.security import Principal
    from task_center.entrypoints.mcp.service import update_credential_scopes
    from task_center.core.errors import AppError
    with mcp_db['factory']() as db:
        with pytest.raises(AppError) as e:update_credential_scopes(db,Principal('bob','admin','伪造角色'),mcp_db['credential_id'],{'scopes':['tasks:manage'],'expected_scopes':[]})
        assert e.value.code=='NOT_FOUND'
        with pytest.raises(AppError) as e:update_credential_scopes(db,Principal('alice','member','成员甲'),mcp_db['credential_id'],{'scopes':['tasks:read'],'expected_scopes':[]})
        assert e.value.code=='VERSION_CONFLICT'


def test_management_scope_does_not_replace_read_scope(mcp_db):
    from task_center.entrypoints.mcp.models import AgentCredential
    from task_center.core.errors import AppError
    with mcp_db['factory']() as db:
        key=db.get(AgentCredential,mcp_db['credential_id']);key.scopes=['tasks:manage'];db.commit()
    with pytest.raises(AppError) as e:call(mcp_db,'list_tasks')
    assert e.value.code=='FORBIDDEN'


def test_browser_scope_edit_uses_member_session_and_keeps_key(api_ctx):
    client,login,factory,_=api_ctx
    login('alice')
    created=client.post('/api/v1/agent-credentials',json={'name':'本人任务管理','user_id':'alice','project_ids':['project'],'scopes':['tasks:read','tasks:create']})
    assert created.status_code==200,created.text
    key=created.json()
    response=client.patch(f"/api/v1/agent-credentials/{key['id']}/scopes",json={'scopes':['tasks:read','tasks:create','tasks:manage'],'expected_scopes':key['scopes']})
    assert response.status_code==200,response.text
    assert 'token' not in response.json()
    login('bob')
    response=client.patch(f"/api/v1/agent-credentials/{key['id']}/scopes",json={'scopes':['tasks:read'],'expected_scopes':response.json()['scopes']})
    assert response.status_code==404


def test_member_edit_respects_human_rights_but_execution_keeps_draft_lock(mcp_db):
    from task_center.services import TaskService
    from task_center.core.security import Principal
    from task_center.core.errors import AppError
    grant(mcp_db);t=new_draft(mcp_db)
    with mcp_db['factory']() as db:
        t=TaskService(db,Principal('alice','member','成员甲')).update_task(t['id'],{'expected_version':t['version'],'title':'人工锁定标题'})
        t=TaskService(db,mcp_db['alice']).action(t['id'],'set_ai_execution',{'expected_version':t['version'],'ai_execution_confirmed':True,'ai_instructions':'依据人工确认要求实现并验证。'})
    with pytest.raises(AppError) as e:
        call(mcp_db,'update_task',request_id='execution-lock',task_id=t['id'],expected_version=t['version'],patch={'title':'执行入口不可覆盖'})
    assert e.value.code=='FIELD_LOCKED'
    result=call(mcp_db,'edit_task',request_id='member-edit-lock',task_id=t['id'],expected_version=t['version'],patch={'title':'本人管理权限修改'})
    assert result['title']=='本人管理权限修改' and not result['ai_execution_confirmed']


def test_member_management_discovery_marks_mutations_as_writes(mcp_db):
    import asyncio
    from types import SimpleNamespace
    from task_center.entrypoints.mcp.server import _list_tools,get_mcp_server
    grant(mcp_db)
    ctx=SimpleNamespace(request=SimpleNamespace(headers={'authorization':'Bearer '+mcp_db['token']}))
    tools=asyncio.run(_list_tools(ctx,None));rows={t.name:t for t in tools.tools}
    assert rows['list_tasks'].annotations.read_only_hint is True
    for name in ['publish_task','edit_task','start_task','complete_task']:
        assert rows[name].annotations.read_only_hint is False
    assert 'tasks:manage' in get_mcp_server().instructions


@pytest.mark.parametrize('scope', [{}, {'project_ids':[]}])
def test_default_projects_follow_membership_changes(mcp_db,scope):
    from task_center.entrypoints.mcp.service import issue_credential, authenticate
    from task_center.models import ProjectMember
    from task_center.core.security import Principal
    from task_center.core.errors import AppError
    with mcp_db['factory']() as db:
        args={'user_id':'alice','name':'测试','scopes':['tasks:read'],**scope}
        member=Principal('alice','member','成员甲')
        dynamic=[issue_credential(db,actor,args) for actor in [member,mcp_db['admin']]]
        fixed=issue_credential(db,member,{**args,'project_ids':['p1']})
        assert not fixed['all_projects']
        assert all(key['all_projects'] and key['project_ids']==['p1'] for key in dynamic)
        with pytest.raises(AppError):
            issue_credential(db,mcp_db['admin'],{**args,'project_ids':['p2']})
        db.add(ProjectMember(project_id='p2',user_id='alice',role='member'))
        db.commit()
        assert authenticate(db,fixed['token'])[1].project_ids==['p1']
        for key in dynamic:
            credential, actor=authenticate(db,key['token'])
            assert sorted(actor.project_ids)==credential.project_ids==['p1','p2']
        db.query(ProjectMember).filter_by(project_id='p1',user_id='alice').delete()
        db.commit()
        for key in dynamic:
            assert authenticate(db,key['token'])[1].project_ids==['p2']
        assert authenticate(db,fixed['token'])[1].project_ids==[]
        assert issue_credential(db,member,{**args,'project_ids':['p2']})['project_ids']==['p2']


def test_all_projects_from_empty_membership_includes_new_project(mcp_db):
    from task_center.entrypoints.mcp.service import issue_credential, authenticate
    from task_center.models import Project, ProjectMember, User

    with mcp_db['factory']() as db:
        db.query(ProjectMember).filter_by(user_id='alice').delete()
        admin = mcp_db['admin']
        args = dict(user_id='alice', name='全部项目', scopes=['tasks:read'])
        delegated = issue_credential(db, admin, args)
        own = issue_credential(db, admin, {**args, 'user_id':'admin'})
        assert authenticate(db, delegated['token'])[1].project_ids == []
        db.add(Project(id='future', name='后续新增项目'))
        db.commit()
        assert 'future' in authenticate(db, own['token'])[1].project_ids
        assert authenticate(db, delegated['token'])[1].project_ids == []
        db.add(ProjectMember(project_id='future', user_id='alice', role='member'))
        db.commit()
        assert authenticate(db, delegated['token'])[1].project_ids == ['future']
        db.get(User, admin.id).role = 'member'
        db.commit()
        assert authenticate(db, delegated['token'])[1].project_ids == []


def test_all_projects_pages_across_legacy_null_dates(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    from task_center.models import Project
    with mcp_db['factory']() as db:
        db.get(Project, 'p1').created_at = None
        db.commit()
        key = issue_credential(db, mcp_db['admin'], dict(user_id='admin', name='分页', scopes=['tasks:read']))
    first = dispatch(key['token'], 'list_projects', {'limit': 1})['data']
    assert [p['id'] for p in first['items']] == ['p1']
    second = dispatch(key['token'], 'list_projects', {'limit': 1, 'cursor': first['next_cursor']})['data']
    assert [p['id'] for p in second['items']] == ['p2']
    assert second['next_cursor'] is None


def test_authorize_all_projects_preserves_token_and_scopes(mcp_db):
    from task_center.core.errors import AppError
    from task_center.entrypoints.mcp.service import authorize_all_projects, authenticate, issue_credential
    with mcp_db['factory']() as db:
        admin = mcp_db['admin']
        key = issue_credential(db, admin, dict(user_id='admin', name='本机', project_ids=['p1'], scopes=['tasks:read']))
        with pytest.raises(AppError, match='授权范围已改变'):
            authorize_all_projects(db, admin, key['id'], ['p2'])
        with pytest.raises(AppError):
            authorize_all_projects(db, admin, mcp_db['credential_id'], ['p1'])
        authorize_all_projects(db, admin, key['id'], ['p1'])
        current, actor = authenticate(db, key['token'])
        assert current.all_projects and current.scopes == ['tasks:read']
        assert set(actor.project_ids) == {'p1', 'p2'}
        with pytest.raises(AppError):
            authorize_all_projects(db, admin, key['id'], ['p1'])
