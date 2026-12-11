import pytest
from sqlalchemy import select
from test_mcp import mcp_db, published_task
from task_center.models import User, Task, TaskCollaborator
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.service import dispatch, issue_credential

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
            assert error.value.status_code==404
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
