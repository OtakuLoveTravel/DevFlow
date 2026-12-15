import pytest
from test_mcp import mcp_db, published_task
from task_center.models import User, Task, TaskCollaborator
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.service import dispatch

@pytest.mark.parametrize('role',['member','manager','admin'])
def test_every_role_can_only_read_and_claim_personally_assigned_tasks(mcp_db,role):
    own=published_task(mcp_db,title='本人任务')
    other=published_task(mcp_db,title='其他人的任务')
    unassigned=published_task(mcp_db,title='无人认领任务')
    with mcp_db['factory']() as db:
        db.get(User,'alice').role=role
        db.get(Task,other['id']).assignee_id='admin'
        db.get(Task,unassigned['id']).assignee_id=None
        db.commit()
    listed=dispatch(mcp_db['token'],'list_my_tasks',{})['data']['items']
    assert {r['id'] for r in listed}=={own['id']}
    for task in (other,unassigned):
        for name,args in [('get_task',{}),('list_task_events',{}),('claim_task',{'request_id':'claim-'+task['id'],'expected_version':task['version']})]:
            with pytest.raises(AppError) as error:
                dispatch(mcp_db['token'],name,{'task_id':task['id'],**args})
            assert error.value.status==404
    assert dispatch(mcp_db['token'],'get_task',{'task_id':own['id']})['data']['id']==own['id']


def test_shared_executor_is_visible_but_owner_only_is_not(mcp_db):
    shared=published_task(mcp_db,title='共同执行')
    owner_only=published_task(mcp_db,title='仅任务负责人')
    with mcp_db['factory']() as db:
        for t in (shared,owner_only):db.get(Task,t['id']).assignee_id='admin'
        db.add(TaskCollaborator(task_id=shared['id'],user_id='alice'))
        db.commit()
    listed=dispatch(mcp_db['token'],'list_my_tasks',{})['data']['items']
    assert {r['id'] for r in listed}=={shared['id']}
    assert dispatch(mcp_db['token'],'get_task',{'task_id':shared['id']})['ok']
    with pytest.raises(AppError):dispatch(mcp_db['token'],'get_task',{'task_id':owner_only['id']})


def test_reassignment_revokes_detail_and_file_access_even_for_admin(mcp_db):
    from task_center.models import File
    from task_center.entrypoints.mcp.service import authenticate,authorized_file
    task=published_task(mcp_db,title='改派后失权')
    with mcp_db['factory']() as db:
        db.get(User,'alice').role='admin'
        f=File(id='own-output',task_id=task['id'],kind='output',filename='result.txt',storage_key='result.txt',size=1,content_type='text/plain',created_by='alice',ready=True)
        db.add(f);db.commit()
        credential,actor=authenticate(db,mcp_db['token'])
        assert authorized_file(db,credential,actor,f.id).id==f.id
        db.get(Task,task['id']).assignee_id='admin';db.commit()
        with pytest.raises(AppError):authorized_file(db,credential,actor,f.id)
    with pytest.raises(AppError):dispatch(mcp_db['token'],'get_task',{'task_id':task['id']})


def test_own_created_draft_remains_available(mcp_db):
    from test_mcp import new_draft
    task=new_draft(mcp_db,title='自己创建草稿')
    assert task['id'] in {r['id'] for r in dispatch(mcp_db['token'],'list_my_tasks',{})['data']['items']}
    assert dispatch(mcp_db['token'],'get_task',{'task_id':task['id']})['ok']


def test_successful_claim_replay_rechecks_personal_assignment(mcp_db):
    task=published_task(mcp_db,title='回放重新检查本人归属')
    args={'task_id':task['id'],'request_id':'claim-replay-scope','expected_version':task['version']}
    assert dispatch(mcp_db['token'],'claim_task',args)['ok']
    with mcp_db['factory']() as db:
        db.get(Task,task['id']).assignee_id='admin';db.commit()
    with pytest.raises(AppError) as error:dispatch(mcp_db['token'],'claim_task',args)
    assert error.value.status==404


def test_create_replay_cannot_return_task_after_it_is_assigned_elsewhere(mcp_db):
    args={'request_id':'create-replay-personal','task':{'title':'创建回放','project_id':'p1','owner_team_id':'team1','type':'development'}}
    result=dispatch(mcp_db['token'],'create_task',args)['data']
    with mcp_db['factory']() as db:
        task=db.get(Task,result['id']);task.status='todo';task.assignee_id='admin';db.commit()
    with pytest.raises(AppError) as error:dispatch(mcp_db['token'],'create_task',args)
    assert error.value.status==404


@pytest.mark.parametrize('role',['member','manager','admin'])
def test_secondary_executor_can_claim_progress_and_submit_without_reassignment(mcp_db,role):
    from task_center.entrypoints.mcp.models import TaskLease
    from task_center.entrypoints.mcp.service import issue_credential
    shared=published_task(mcp_db,title='多执行人领取与送验')
    with mcp_db['factory']() as db:
        db.get(User,'alice').role=role
        db.get(Task,shared['id']).assignee_id='admin'
        db.add(TaskCollaborator(task_id=shared['id'],user_id='alice'));db.commit()
        from task_center.services import TaskService
        TaskService(db,mcp_db['admin']).action(shared['id'],'set_ai_execution',{
            'expected_version':shared['version'],'ai_execution_confirmed':True,'ai_instructions':'主执行人独立授权'})
        main_token=issue_credential(db,mcp_db['admin'],{'name':'主执行人凭证','user_id':'admin','project_ids':['p1'],'scopes':['tasks:read','tasks:claim']})['token']
    token=mcp_db['token'];detail=dispatch(token,'get_task',{'task_id':shared['id']})['data']
    assert 'claim_task' in detail['allowed_actions']
    claim=dispatch(token,'claim_task',{'request_id':'shared-claim','task_id':shared['id'],'expected_version':detail['version']})['data']
    with mcp_db['factory']() as db:
        assert db.get(Task,shared['id']).assignee_id=='admin'
        assert db.get(TaskLease,claim['lease_id']).assignee_id=='alice'
    assert dispatch(token,'get_task',{'task_id':shared['id']})['data']['execution_lease']['owned_by_me']
    with pytest.raises(AppError) as error:
        dispatch(main_token,'claim_task',{'request_id':'main-compete','task_id':shared['id'],'expected_version':claim['version']})
    assert error.value.code=='LEASE_CONFLICT'
    progress=dispatch(token,'update_progress',{'request_id':'shared-progress','task_id':shared['id'],'expected_version':claim['version'],'lease_id':claim['lease_id'],'progress':80,'note':'共同执行人完成开发'})['data']
    renew=dispatch(token,'renew_claim',{'request_id':'shared-renew','task_id':shared['id'],'lease_id':claim['lease_id'],'lease_version':claim['lease_version']})['data']
    assert renew['lease_version']==2
    work=dispatch(token,'log_work',{'request_id':'shared-work','task_id':shared['id'],'lease_id':claim['lease_id'],'work_date':'2026-12-11','minutes':10})['data']
    assert work['user_id']=='alice'
    result=dispatch(token,'submit_result',{'request_id':'shared-submit','task_id':shared['id'],'expected_version':progress['version'],'lease_id':claim['lease_id'],'summary':'共同执行成果','test_evidence':'验证通过'})['data']
    assert result['status']=='pending_review'


def test_removing_secondary_executor_revokes_lease_and_file_access(mcp_db):
    from sqlalchemy import delete
    from task_center.models import File
    from task_center.entrypoints.mcp.service import authenticate,authorized_file
    task=published_task(mcp_db,title='移除共同执行人')
    with mcp_db['factory']() as db:
        db.get(Task,task['id']).assignee_id='admin'
        db.add(TaskCollaborator(task_id=task['id'],user_id='alice'))
        db.add(File(id='shared-output',task_id=task['id'],kind='output',filename='result.txt',storage_key='shared.txt',size=1,content_type='text/plain',text='共享产出',created_by='admin',ready=True));db.commit()
    args={'request_id':'shared-revoke-claim','task_id':task['id'],'expected_version':task['version']}
    claim=dispatch(mcp_db['token'],'claim_task',args)['data']
    assert dispatch(mcp_db['token'],'get_file_text',{'file_id':'shared-output'})['data']['text']=='共享产出'
    with mcp_db['factory']() as db:
        db.execute(delete(TaskCollaborator).where(TaskCollaborator.task_id==task['id'],TaskCollaborator.user_id=='alice'));db.commit()
    for name,params in [('get_task',{'task_id':task['id']}),('claim_task',args),('renew_claim',{'request_id':'removed-renew','task_id':task['id'],'lease_id':claim['lease_id'],'lease_version':1}),('get_file_text',{'file_id':'shared-output'})]:
        with pytest.raises(AppError) as error:dispatch(mcp_db['token'],name,params)
        assert error.value.status==404
    assert task['id'] not in {t['id'] for t in dispatch(mcp_db['token'],'list_my_tasks',{})['data']['items']}
