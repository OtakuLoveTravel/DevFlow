import pytest
from sqlalchemy import select
from test_api import api_ctx,make_task
from task_center.models import Task,User,ProjectMember
from task_center.services import TaskService
from task_center.core.security import Principal,principal_for_user
from task_center.core.errors import AppError
from task_center.integrations.records import Conversation
from task_center.integrations.staging import stage_one

def create(c,**extra):
    return c.post('/api/v1/tasks',json={'title':'成员创建任务','project_id':'project','owner_team_id':'team',**extra})

def test_member_creates_edits_and_publishes_own_draft(api_ctx):
    c,login,_,_=api_ctx;login('alice');result=create(c);assert result.status_code==200,result.text
    task=result.json();assert {'edit','publish'}<=set(task['allowed_actions'])
    edited=c.patch('/api/v1/tasks/'+task['id'],json={'description':'本人补充','expected_version':task['version']});assert edited.status_code==200
    result=c.post('/api/v1/tasks/'+task['id']+'/publish',json={'expected_version':edited.json()['version']});assert result.status_code==200,result.text
    assert result.json()['status']=='todo' and result.json()['acceptor_id']=='alice'

def test_creator_can_publish_after_selecting_another_owner(api_ctx):
    c,login,_,_=api_ctx;login('alice');result=create(c,owner_ids=['bob']);assert result.status_code==200,result.text
    task=result.json();assert 'publish' in task['allowed_actions']
    assert c.patch('/api/v1/tasks/'+task['id'],json={'description':'创建者维护草稿','expected_version':task['version']}).status_code==200
    task=c.get('/api/v1/tasks/'+task['id']).json()
    result=c.post('/api/v1/drafts/publish',json={'task_ids':[task['id']],'versions':{task['id']:task['version']}})
    assert result.status_code==200 and result.json()[0]['ok'],result.text

def test_member_cannot_create_in_ungranted_project_or_manage_other_draft(api_ctx):
    c,login,_,_=api_ctx;login('admin');other=make_task(c);login('alice')
    assert create(c,project_id='secret').status_code==403
    assert c.patch('/api/v1/tasks/'+other['id'],json={'title':'越权','expected_version':other['version']}).status_code in (403,404)
    assert c.post('/api/v1/tasks/'+other['id']+'/publish',json={'expected_version':other['version']}).status_code in (403,404)

def test_member_authoring_keeps_optimistic_version_checks(api_ctx):
    c,login,_,_=api_ctx;login('alice');result=create(c);assert result.status_code==200,result.text
    task=result.json();assert c.post('/api/v1/tasks/'+task['id']+'/publish',json={'expected_version':task['version']+1}).status_code==409
    assert c.get('/api/v1/tasks/'+task['id']).json()['status']=='draft'

def test_member_can_confirm_assistant_suggestion_then_publish(api_ctx):
    c,login,factory,_=api_ctx
    with factory() as db:
        actor=principal_for_user(db.get(User,'alice'));conv=Conversation(owner_id='alice',project_id='project',owner_team_id='team');db.add(conv);db.commit()
        row=stage_one(db,actor,conv,None,'member-proposal',{'title':'成员助手建议'});db.commit();cid=conv.id
    login('alice');result=c.post('/api/v1/drafts/confirm',json={'draft_ids':[row['id']],'versions':{row['id']:row['version']}})
    assert result.status_code==200,result.text
    task=result.json()[0]['task'];assert task['status']=='draft'
    result=c.post('/api/v1/drafts/publish',json={'task_ids':[task['id']],'versions':{task['id']:task['version']}})
    assert result.status_code==200 and result.json()[0]['ok'],result.text

def test_agent_create_scope_does_not_grant_publish(api_ctx):
    _,_,factory,_=api_ctx
    with factory() as db:
        actor=Principal('alice','member','alice',agent_id='agent',project_ids=['project'],scopes=['tasks:create'])
        svc=TaskService(db,actor);task=svc.create_task({'title':'Agent建议','project_id':'project','owner_team_id':'team'})
        assert 'publish' not in task['allowed_actions']
        with pytest.raises(AppError) as error:svc.action(task['id'],'publish',{'expected_version':task['version']})
        assert error.value.status==403

def test_revoked_project_membership_blocks_old_creator(api_ctx):
    c,login,factory,_=api_ctx;login('alice');result=create(c);assert result.status_code==200,result.text
    task=result.json()
    with factory() as db:db.query(ProjectMember).filter_by(project_id='project',user_id='alice').delete();db.commit()
    assert c.post('/api/v1/tasks/'+task['id']+'/publish',json={'expected_version':task['version']}).status_code in (403,404)

def test_member_can_upload_private_assistant_material_and_task_source(api_ctx):
    c,login,_,_=api_ctx;login('alice')
    uploaded=c.post('/api/v1/files',files={'file':('说明.txt',b'member material')},data={'kind':'source'})
    assert uploaded.status_code==200,uploaded.text
    ident=uploaded.json()['id'];assert c.get('/api/v1/files/'+ident+'/download').status_code==200
    login('bob');assert c.get('/api/v1/files/'+ident+'/download').status_code==404
    login('alice');task=create(c).json()
    uploaded=c.post('/api/v1/files',files={'file':('任务.txt',b'task material')},data={'kind':'source','task_id':task['id'],'shared':'true'})
    assert uploaded.status_code==200,uploaded.text
