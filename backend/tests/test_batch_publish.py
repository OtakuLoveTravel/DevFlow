import pytest
from sqlalchemy import select,func
from test_api import api_ctx,make_task
from task_center.core.errors import AppError
from task_center.core.security import Principal,principal_for_user
from task_center.models import Task,TaskEvent,AuditEvent,PlanVersion,User,ProjectMember
from task_center.integrations.records import Notification,Conversation,AssistantDraft
from task_center.integrations.staging import stage_one
from task_center.services import TaskService


def publish(client,*tasks):
    return client.post('/api/v1/tasks/batch-publish',json={'tasks':[{'id':task['id'],'expected_version':task['version']} for task in tasks]})


def assert_drafts_unchanged(factory,*tasks):
    with factory() as db:
        for task in tasks:
            current=db.get(Task,task['id']);assert current.status=='draft' and current.version==task['version']
        assert db.scalar(select(func.count()).select_from(PlanVersion))==0
        assert db.scalar(select(func.count()).select_from(Notification))==0
        assert db.scalar(select(func.count()).select_from(TaskEvent).where(TaskEvent.action=='publish'))==0
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action=='task.publish'))==0


@pytest.mark.parametrize('invalid,valid', [
    ({'due_date':'2027-01-08'}, {'due_date':'2027-01-10'}),
    ({'start_date':'2027-01-13'}, {'start_date':None}),
    ({'start_date':'2027-01-14','due_date':'2027-01-13'}, {'due_date':None}),
])
def test_partial_draft_dates_check_final_range(api_ctx, invalid, valid):
    client, login, factory, _ = api_ctx
    login('admin')
    task = make_task(client)
    url = '/api/v1/tasks/' + task['id']
    draft = client.patch(url, json={'expected_version':task['version'],
                         'start_date':'2027-01-10','due_date':'2027-01-12'}).json()
    response = client.patch(url, json={'expected_version':draft['version'], **invalid})
    assert response.status_code == 400 and response.json()['code'] == 'VALIDATION_ERROR'
    assert_drafts_unchanged(factory, draft)
    fixed = client.patch(url, json={'expected_version':draft['version'], **valid}).json()
    assert publish(client, fixed).status_code == 200
    with factory() as db:
        plan = db.scalars(select(PlanVersion)).one()
        assert (plan.start_date, plan.due_date) == (valid.get('start_date','2027-01-10'),
                                                   valid.get('due_date','2027-01-12'))


def test_invalid_legacy_range_stops_single_and_batch_publish_until_corrected(api_ctx):
    client, login, factory, _ = api_ctx
    login('admin')
    good, bad = make_task(client), make_task(client)
    url = '/api/v1/tasks/' + bad['id']
    with factory() as db:
        row = db.get(Task, bad['id'])
        row.start_date, row.due_date = '2027-01-10', '2027-01-08'
        db.commit()
    bad = client.patch(url, json={'expected_version':bad['version'],'title':'待修正'}).json()
    for response in (client.post(url + '/publish', json={'expected_version':bad['version']}),
                     publish(client, good, bad)):
        assert response.status_code == 400 and bad['number'] in response.json()['message']
        assert '2027-01-08' in response.json()['message']
    client.headers['Accept-Language'] = 'en-US'
    english = publish(client, good, bad)
    assert english.status_code == 400 and 'Due date cannot precede start date' in english.json()['message']
    assert bad['number'] in english.json()['message']
    assert_drafts_unchanged(factory, good, bad)
    fixed = client.patch(url, json={'expected_version':bad['version'],'due_date':'2027-01-12'}).json()
    assert publish(client, good, fixed).status_code == 200


def test_member_publishes_selected_owned_drafts_once(api_ctx):
    client,login,factory,_=api_ctx;login('alice')
    tasks=[]
    for title in ['批量甲','批量乙']:
        response=client.post('/api/v1/tasks',json={'title':title,'project_id':'project','owner_team_id':'team','assignee_id':'alice'});assert response.status_code==200;tasks.append(response.json())
    response=publish(client,*tasks);assert response.status_code==200,response.text
    result=response.json();assert result['published']==2 and all(task['status']=='todo' for task in result['tasks'])
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(PlanVersion))==2
        assert db.scalar(select(func.count()).select_from(TaskEvent).where(TaskEvent.action=='publish'))==2
        assert db.scalar(select(func.count()).select_from(Notification))==2
    assert publish(client,*tasks).status_code==409
    with factory() as db:assert db.scalar(select(func.count()).select_from(PlanVersion))==2


def test_bad_version_in_one_item_does_not_publish_any(api_ctx):
    client,login,factory,_=api_ctx;login('admin');first=make_task(client);second=make_task(client)
    response=publish(client,first,{**second,'version':second['version']+1});assert response.status_code==409
    assert_drafts_unchanged(factory,first,second)


def test_mixed_status_and_permissions_do_not_publish_valid_first_item(api_ctx):
    client,login,factory,_=api_ctx;login('admin');other=make_task(client);login('alice')
    own=client.post('/api/v1/tasks',json={'title':'自己的草稿','project_id':'project','owner_team_id':'team'}).json()
    response=publish(client,own,other);assert response.status_code in (403,404)
    assert_drafts_unchanged(factory,own,other)
    login('admin');assert client.post('/api/v1/tasks/'+other['id']+'/publish',json={'expected_version':other['version']}).status_code==200
    response=publish(client,own,other);assert response.status_code==409
    with factory() as db:assert db.get(Task,own['id']).status=='draft' and db.get(Task,own['id']).version==own['version']


def test_mid_batch_failure_rolls_back_tasks_plans_events_and_notifications(api_ctx,monkeypatch):
    client,login,factory,_=api_ctx;login('admin');first=make_task(client);second=make_task(client);original=TaskService.action;calls=[]
    def fail_second(self,*args,**kwargs):
        result=original(self,*args,**kwargs);calls.append(args[0])
        if len(calls)==2:raise AppError('TEST_FAILURE','模拟第二条发布后失败',409)
        return result
    monkeypatch.setattr(TaskService,'action',fail_second)
    assert publish(client,first,second).status_code==409
    assert calls==[first['id'],second['id']]
    assert_drafts_unchanged(factory,first,second)


@pytest.mark.parametrize('body',[
    {},{'tasks':[]},{'tasks':{}},{'tasks':[None]},
    {'tasks':[{'id':'','expected_version':1}]},
    {'tasks':[{'id':'  ','expected_version':1}]},
    {'tasks':[{'id':'task','expected_version':True}]},
    {'tasks':[{'id':'task','expected_version':0}]},
    {'tasks':[{'id':'task','expected_version':1,'status':'todo'}]},
    {'tasks':[{'id':'task','expected_version':1}]*2},
    {'tasks':[{'id':str(i),'expected_version':1} for i in range(101)]},
    {'tasks':[{'id':'task','expected_version':1}],'action':'publish'},
])
def test_rejects_invalid_or_duplicate_selection_before_writing(api_ctx,body):
    client,login,factory,_=api_ctx;login('admin')
    assert client.post('/api/v1/tasks/batch-publish',json=body).status_code==422
    with factory() as db:assert db.scalar(select(func.count()).select_from(Task))==0


def test_agent_cannot_publish_even_with_admin_role_and_scope(api_ctx):
    client,login,factory,_=api_ctx;login('admin');task=make_task(client)
    with factory() as db:
        agent=Principal('admin','admin','管理员',agent_id='agent',project_ids=['project'],scopes=['tasks:create','tasks:update'])
        with pytest.raises(AppError) as error:TaskService(db,agent).batch_publish_drafts({'tasks':[{'id':task['id'],'expected_version':task['version']}]})
        assert error.value.status==403
    assert_drafts_unchanged(factory,task)


def test_unconfirmed_suggestion_cannot_be_published_as_task(api_ctx):
    client,login,factory,_=api_ctx
    with factory() as db:
        actor=principal_for_user(db.get(User,'alice'));conversation=Conversation(owner_id='alice',project_id='project',owner_team_id='team');db.add(conversation);db.commit()
        proposal=stage_one(db,actor,conversation,None,'not-confirmed-batch',{'title':'待确认'});db.commit()
    login('alice');assert publish(client,proposal).status_code==404
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Task))==0 and not db.get(AssistantDraft,proposal['id']).materialized_task_id


def test_revoked_project_membership_prevents_old_creator_batch_publish(api_ctx):
    client,login,factory,_=api_ctx;login('alice')
    task=client.post('/api/v1/tasks',json={'title':'稍后发布','project_id':'project','owner_team_id':'team'}).json()
    with factory() as db:db.query(ProjectMember).filter_by(project_id='project',user_id='alice').delete();db.commit()
    assert publish(client,task).status_code in (403,404)
    assert_drafts_unchanged(factory,task)


def test_exactly_one_hundred_drafts_can_publish_in_single_batch(api_ctx):
    client,login,factory,_=api_ctx;login('alice')
    with factory() as db:
        service=TaskService(db,principal_for_user(db.get(User,'alice')));db.info['defer_commit']=True
        tasks=[service.create_task({'title':'批量边界'+str(i),'project_id':'project','owner_team_id':'team'}) for i in range(100)]
        db.commit()
    response=publish(client,*tasks);assert response.status_code==200,response.text
    assert response.json()['published']==100
    with factory() as db:assert db.scalar(select(func.count()).select_from(Task).where(Task.status=='todo'))==100
