"""项目/任务负责人及未分配任务认领的服务与HTTP回归。"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest
from sqlalchemy import select
from test_core import ctx, draft
from test_api import api_ctx
from test_mcp import mcp_db, published_task
from task_center.models import ProjectMember, Task, User
from task_center.core.security import principal_for_user
from task_center.core.errors import AppError
from task_center.services import TaskService


def unassigned(db, admin):
    svc=TaskService(db,principal_for_user(admin))
    t=svc.create_task(dict(title='待认领',project_id='project',owner_team_id='team',acceptor_id='admin',acceptance_criteria='可核对',deliverable='成果'))
    return svc.action(t['id'],'publish',{'expected_version':t['version']})


def test_task_owners_default_creator_and_manage_only_authorized_project(ctx):
    db,admin,a,b,_=ctx;svc=TaskService(db,principal_for_user(admin));t=draft(db,admin)
    assert t['owner_ids']==['admin']
    t=svc.update_task(t['id'],{'owner_ids':['alice','bob'],'expected_version':t['version']})
    assert set(t['owner_ids'])=={'alice','bob'} and set(t['owner_names'])=={'甲','乙'}
    owner=TaskService(db,principal_for_user(b))
    assert owner.manages(db.get(Task,t['id']))
    assert owner.list_tasks({'mine':True})==[]
    assert owner.list_tasks()[0]['id']==t['id']
    t=owner.action(t['id'],'publish',{'expected_version':t['version']})
    assert t['assignee_id']=='alice'
    db.query(ProjectMember).filter_by(project_id='project',user_id='bob').delete();db.commit()
    assert owner.list_tasks()==[]
    with pytest.raises(AppError):owner.get_task(t['id'])


def test_unassigned_visible_claim_requires_version_and_preserves_publish_rules(ctx):
    db,admin,a,b,_=ctx;t=unassigned(db,admin);svc=TaskService(db,principal_for_user(a))
    assert svc.get_task(t['id'])['status']=='todo'
    assert 'claim' in svc.get_task(t['id'])['allowed_actions']
    assert 'start' not in svc.get_task(t['id'])['allowed_actions']
    with pytest.raises(AppError) as exc:svc.action(t['id'],'claim',{'expected_version':0})
    assert exc.value.code=='VERSION_CONFLICT'
    claimed=svc.action(t['id'],'claim',{'expected_version':t['version']})
    assert claimed['assignee_id']=='alice' and claimed['status']=='todo'
    assert TaskService(db,principal_for_user(b)).list_tasks()==[]
    with pytest.raises(AppError):svc.action(t['id'],'claim',{'expected_version':claimed['version']})


def test_atomic_claim_only_one_member_wins(ctx):
    db,admin,a,b,factory=ctx;t=unassigned(db,admin);barrier=Barrier(2)
    def claim(user):
        with factory() as session:
            barrier.wait()
            try:TaskService(session,principal_for_user(user)).action(t['id'],'claim',{'expected_version':t['version']});return 'ok'
            except AppError as exc:session.rollback();return exc.code
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(claim,[a,b]))
    assert results.count('ok')==1,results
    db.expire_all();assert db.get(Task,t['id']).assignee_id in {'alice','bob'}


def test_project_manager_ids_member_role_and_last_manager_guard(api_ctx):
    c,login,factory,_=api_ctx;login('admin')
    p=c.patch('/api/v1/projects/project',json={'manager_ids':['alice','bob']})
    assert p.status_code==200,p.text
    assert set(p.json()['manager_ids'])=={'alice','bob'}
    with factory() as db:assert db.get(User,'alice').role=='member'
    login('alice');data=c.get('/api/v1/bootstrap').json()
    assert 'project' in data['user']['managed_project_ids']
    assert c.patch('/api/v1/projects/project',json={'manager_ids':['alice']}).status_code==200
    assert c.patch('/api/v1/projects/project',json={'manager_ids':[]}).status_code==400
    assert c.post('/api/v1/projects/project/members',json={'user_id':'alice','role':'member'}).status_code==400
    assert c.patch('/api/v1/projects/secret',json={'manager_ids':['alice']}).status_code==403


def test_task_owner_ids_reject_nonmembers_and_empty(ctx):
    db,admin,a,b,_=ctx;svc=TaskService(db,principal_for_user(admin));t=draft(db,admin)
    for ids in ([],['unknown'],['alice',3]):
        with pytest.raises(AppError) as exc:svc.update_task(t['id'],{'owner_ids':ids,'expected_version':t['version']})
        assert exc.value.code=='VALIDATION_ERROR';db.rollback()


def test_mcp_cannot_claim_unassigned_task(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    t=published_task(mcp_db,assignee_id=None)
    args={'task_id':t['id'],'request_id':'claim-open','expected_version':t['version']}
    with pytest.raises(AppError) as error:
        dispatch(mcp_db['token'],'claim_task',args)
    assert error.value.status==404
    with mcp_db['factory']() as db:
        assert db.get(Task,t['id']).assignee_id is None


def test_workspace_status_private_complete_projects_and_atomic_batch(api_ctx):
    c,login,factory,_=api_ctx;login('alice')
    status=c.get('/api/v1/workspaces/status')
    assert status.status_code==200,status.text
    assert status.json()['missing_count']==1 and [p['project_id'] for p in status.json()['projects']]==['project']
    bad=c.put('/api/v1/workspaces/batch',json={'items':[{'project_id':'project','local_directory':'/tmp/alice'},{'project_id':'secret','local_directory':'/tmp/secret'}]})
    assert bad.status_code==404
    assert c.get('/api/v1/workspaces').json()==[]
    good=c.put('/api/v1/workspaces/batch',json={'items':[{'project_id':'project','local_directory':'/tmp/alice'}]})
    assert good.status_code==200,good.text
    status=c.get('/api/v1/workspaces/status').json()
    assert status['missing_count']==0 and status['projects'][0]['local_directory']=='/tmp/alice'
    login('bob');assert c.get('/api/v1/workspaces/status').json()['missing_count']==1
    assert c.get('/api/v1/workspaces').json()==[]


def test_member_project_manager_creates_project_and_customer(api_ctx):
    c,login,factory,_=api_ctx;login('admin')
    c.patch('/api/v1/projects/project',json={'manager_ids':['alice']})
    login('alice')
    created=c.post('/api/v1/projects',json={'name':'新项目','manager_ids':['alice','bob']})
    assert created.status_code==200,created.text
    assert set(created.json()['manager_ids'])=={'alice','bob'}
    assert c.post('/api/v1/customers',json={'name':'新客户'}).status_code==200


def test_set_owners_all_states_never_changes_executor_or_progress(ctx):
    db,admin,a,b,_=ctx;svc=TaskService(db,principal_for_user(admin));t=draft(db,admin)
    t=svc.action(t['id'],'publish',{'expected_version':1})
    t=svc.action(t['id'],'set_owners',{'expected_version':t['version'],'owner_ids':['bob']})
    assert t['owner_ids']==['bob'] and t['assignee_id']=='alice' and t['progress']==0 and t['status']=='todo'
    t=TaskService(db,principal_for_user(b)).action(t['id'],'cancel',{'expected_version':t['version'],'reason':'取消'})
    t=svc.action(t['id'],'set_owners',{'expected_version':t['version'],'owner_ids':['alice']})
    assert t['status']=='cancelled' and t['owner_ids']==['alice']


def test_accept_records_completed_time_separately_from_plan(ctx):
    db,admin,a,b,_=ctx;svc=TaskService(db,principal_for_user(admin));t=draft(db,admin)
    t=svc.action(t['id'],'publish',{'expected_version':1})
    t=svc.action(t['id'],'start',{'expected_version':t['version']})
    t=svc.action(t['id'],'submit',{'expected_version':t['version'],'summary':'已交付'})
    t=svc.action(t['id'],'accept',{'expected_version':t['version']})
    assert t['completed_at'] and t['completed_at']==t['accepted_at'] and t['due_date']=='2026-12-20'


def test_workflow_migration_preserves_owners_and_source_completion(tmp_path):
    import json
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine
    root=Path(__file__).resolve().parents[1];cfg=Config(str(root/'alembic.ini'))
    cfg.set_main_option('script_location',str(root/'migrations'));cfg.set_main_option('sqlalchemy.url',f'sqlite:///{tmp_path}/migration.sqlite3')
    command.upgrade(cfg,'0008');engine=create_engine(cfg.get_main_option('sqlalchemy.url'))
    with engine.begin() as c:
        c.exec_driver_sql("INSERT INTO users (id,email,name,password_hash,role) VALUES ('u','u@test','保留','x','member')")
        c.exec_driver_sql("INSERT INTO teams (id,name,manager_id) VALUES ('t','团队','u')")
        c.exec_driver_sql("INSERT INTO projects (id,name) VALUES ('p','项目')")
        for ident,status,day in [('done','accepted','2026-12-02'),('missing','accepted',''),('open','todo','2026-12-03')]:
            c.exec_driver_sql('INSERT INTO tasks (id,number,title,project_id,owner_team_id,created_by,status,fields) VALUES (?,?,?,?,?,?,?,?)',(ident,ident,ident,'p','t','u',status,json.dumps({'source':{'raw':{'values':{'实际交付日期':day}}}})))
    command.upgrade(cfg,'0009')
    with engine.connect() as c:
        assert c.exec_driver_sql('SELECT count(*) FROM task_owners WHERE user_id="u"').scalar()==3
        assert c.exec_driver_sql('SELECT completed_at FROM tasks WHERE id="done"').scalar()=='2026-12-02T00:00:00+08:00'
        assert c.exec_driver_sql('SELECT completed_at FROM tasks WHERE id="missing"').scalar() is None
        assert c.exec_driver_sql('SELECT completed_at FROM tasks WHERE id="open"').scalar() is None
        assert c.exec_driver_sql('SELECT accepted_at FROM tasks WHERE id="done"').scalar() is None
    engine.dispose()


def test_project_manager_can_issue_own_agent_but_cannot_represent_another_member(ctx):
    from task_center.entrypoints.mcp.service import issue_credential
    db,admin,a,b,_=ctx
    db.scalar(select(ProjectMember).where(ProjectMember.user_id=='bob')).role='manager';db.commit()
    result=issue_credential(db,principal_for_user(b),{'name':'受控执行','user_id':'bob','project_ids':['project'],'scopes':['tasks:read']})
    assert result['token'] and result['user_id']=='bob'
    with pytest.raises(AppError) as denied:
        issue_credential(db,principal_for_user(b),{'name':'不可代建','user_id':'alice','project_ids':['project'],'scopes':['tasks:read']})
    assert denied.value.status==403


def test_new_user_defaults_name_initial_password_and_reset_revokes(api_ctx):
    from task_center.core.security import verify_password
    from task_center.models import WebSession
    c,login,factory,_=api_ctx;login('admin')
    response=c.post('/api/v1/users',json={'name':'新成员'})
    assert response.status_code==200,response.text
    user=response.json();assert user['username']=='新成员' and user['must_change_password']
    with factory() as db:assert verify_password('123456',db.get(User,user['id']).password_hash)
    reset=c.post('/api/v1/users/alice/reset-password')
    assert reset.status_code==200 and reset.json()['temp_password']=='123456'


def test_disable_login_keeps_last_project_manager_and_permissions(api_ctx):
    c,login,factory,_=api_ctx;login('admin')
    c.patch('/api/v1/projects/project',json={'manager_ids':['alice']})
    response=c.patch('/api/v1/users/alice',json={'active':False})
    assert response.status_code==200,response.text
    assert not response.json()['active'] and response.json()['available']
    assert c.post('/api/v1/auth/login',json={'email':'alice@example.local','password':'Test123!'}).status_code==401
    with factory() as db:
        assert db.scalar(select(ProjectMember.role).filter_by(project_id='project',user_id='alice'))=='manager'
    assert c.patch('/api/v1/projects/project',json={'manager_ids':['alice']}).status_code==200
    assert c.patch('/api/v1/users/alice',json={'active':True}).status_code==200
    login('alice')
    assert c.get('/api/v1/bootstrap').json()['user']['managed_project_ids']==['project']


@pytest.mark.parametrize('status',['draft','in_progress','pending_review','paused','accepted','cancelled'])
def test_claim_rejects_non_todo_without_side_effects(ctx,status):
    db,admin,a,b,_=ctx;task=unassigned(db,admin);row=db.get(Task,task['id']);row.status=status;db.commit()
    with pytest.raises(AppError) as error:TaskService(db,principal_for_user(a)).action(row.id,'claim',{'expected_version':row.version})
    assert error.value.code in ('NOT_FOUND','INVALID_TRANSITION')
    db.rollback();db.refresh(row);assert row.status==status and row.assignee_id is None


def test_project_manager_member_can_list_rotate_and_revoke_credential(api_ctx):
    c,login,factory,_=api_ctx;login('admin')
    c.patch('/api/v1/projects/project',json={'manager_ids':['alice']});login('alice')
    created=c.post('/api/v1/agent-credentials',json={'name':'本人代理','user_id':'alice','project_ids':['project'],'scopes':['tasks:read']})
    assert created.status_code==200,created.text
    ident=created.json()['id']
    rows=c.get('/api/v1/agent-credentials');assert rows.status_code==200,rows.text
    assert ident in [r['id'] for r in rows.json()]
    assert c.post('/api/v1/agent-credentials/'+ident+'/rotate',json={}).status_code==200
    assert c.delete('/api/v1/agent-credentials/'+ident).status_code==200


def test_mcp_owner_without_executor_relationship_cannot_read_or_execute(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    with mcp_db['factory']() as db:db.add(ProjectMember(project_id='p1',user_id='bob'));db.commit()
    t=published_task(mcp_db,assignee_id='bob')
    with pytest.raises(AppError) as error:dispatch(mcp_db['token'],'get_task',{'task_id':t['id']})
    assert error.value.status==404
    rows=dispatch(mcp_db['token'],'list_my_tasks',{})['data']['items']
    assert t['id'] not in [r['id'] for r in rows]
    with pytest.raises(AppError) as exc:dispatch(mcp_db['token'],'claim_task',{'task_id':t['id'],'expected_version':t['version'],'request_id':'owner-cannot-execute'})
    assert exc.value.status==404
