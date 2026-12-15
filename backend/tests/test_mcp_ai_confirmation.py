import pytest
from test_mcp import mcp_db,new_draft,published_task
from task_center.models import Task
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.service import dispatch
from task_center.services import TaskService

INSTRUCTIONS='修复登录问题，仅改登录模块，完成自动化和手工回归后提交修复与验证记录。'


def confirm(context,task,confirmed=True):
    with context['factory']() as db:
        return TaskService(db,context['alice']).action(task['id'],'set_ai_execution',{'expected_version':db.get(Task,task['id']).version,'ai_execution_confirmed':confirmed,'ai_instructions':INSTRUCTIONS})


def test_subscription_only_returns_confirmed_tasks_and_cannot_guess_unconfirmed(mcp_db):
    own=new_draft(mcp_db,title='未确认',human_confirm=False)
    ready=new_draft(mcp_db,title='已确认',human_confirm=False);confirm(mcp_db,ready)
    rows=dispatch(mcp_db['token'],'list_my_tasks',{'status':['draft']})['data']['items']
    assert [t['id'] for t in rows]==[ready['id']]
    with pytest.raises(AppError) as error:dispatch(mcp_db['token'],'get_task',{'task_id':own['id']})
    assert error.value.status==404
    result=dispatch(mcp_db['token'],'get_task',{'task_id':ready['id']})['data']
    assert result['ai_instructions']==INSTRUCTIONS


def test_revoke_confirmation_invalidates_execution_lease_and_replay(mcp_db):
    task=published_task(mcp_db,title='确认后执行')
    task=confirm(mcp_db,task)
    args={'task_id':task['id'],'request_id':'lease-with-confirmation','expected_version':task['version']}
    assert dispatch(mcp_db['token'],'claim_task',args)['ok']
    confirm(mcp_db,task,False)
    for name,data in [('get_task',{'task_id':task['id']}),('claim_task',args)]:
        with pytest.raises(AppError):dispatch(mcp_db['token'],name,data)


def test_agent_cannot_supply_confirmation_and_created_draft_does_not_self_confirm(mcp_db):
    task=new_draft(mcp_db,title='只能生成未确认草稿',human_confirm=False)
    assert task['ai_execution_confirmed'] is False
    with pytest.raises(AppError):dispatch(mcp_db['token'],'create_task',{'request_id':'bad-ai-authorize','task':{'title':'不能自授权','project_id':'p1','owner_team_id':'team1','type':'development','ai_execution_confirmed':True,'ai_instructions':INSTRUCTIONS}})


def test_agent_cannot_change_scope_after_human_confirmation(mcp_db):
    task=new_draft(mcp_db,title='人工确认后不能扩范围')
    with pytest.raises(AppError) as error:
        dispatch(mcp_db['token'],'update_task',{'request_id':'cannot-rewrite-approved-goal','task_id':task['id'],'expected_version':task['version'],'patch':{'title':'改成删除其他业务模块'}})
    assert error.value.status==403
    with mcp_db['factory']() as db:
        stored=db.get(Task,task['id']);assert stored.title==task['title'] and stored.ai_execution_confirmed


def test_explicit_file_grant_does_not_bypass_unconfirmed_task_gate(mcp_db):
    from task_center.models import File
    from task_center.entrypoints.mcp.service import issue_credential
    task=new_draft(mcp_db,title='未确认文件',human_confirm=False)
    with mcp_db['factory']() as db:
        db.add(File(id='unconfirmed-source',task_id=task['id'],filename='source.txt',kind='source',storage_key='source-unconfirmed',created_by='admin',ready=True,text='人工未授权给Agent执行的详细材料'));db.commit()
        credential=issue_credential(db,mcp_db['admin'],{'name':'显式文件授权仍受任务确认限制','user_id':'alice','project_ids':['p1'],'scopes':['files:read','tasks:read'],'source_file_ids':['unconfirmed-source']})
    with pytest.raises(AppError) as error:dispatch(credential['token'],'get_file_text',{'file_id':'unconfirmed-source'})
    assert error.value.code=='NOT_FOUND'


def test_personal_opt_in_does_not_unlock_peer_or_interrupt_their_lease(mcp_db):
    from task_center.models import ProjectMember
    from task_center.core.security import Principal
    from task_center.entrypoints.mcp.service import issue_credential, lease_is_current
    from task_center.entrypoints.mcp.models import TaskLease
    with mcp_db['factory']() as db:
        db.add(ProjectMember(project_id='p1', user_id='bob', role='member'))
        db.commit()
        key=issue_credential(db,mcp_db['admin'],dict(name='乙',user_id='bob',project_ids=['p1'],
                                                   scopes=['tasks:read','tasks:claim','tasks:write']))
    task=published_task(mcp_db,collaborator_ids=['bob'])
    tid=task['id']
    assert not dispatch(key['token'],'list_my_tasks',{})['data']['items']
    with pytest.raises(AppError):
        dispatch(key['token'],'get_task',{'task_id':tid})
    result=dispatch(mcp_db['token'],'claim_task',dict(task_id=tid,request_id='take',expected_version=task['version']))['data']
    with mcp_db['factory']() as db:
        service=TaskService(db,Principal('bob','member','乙'))
        for enabled in (True,False):
            service.action(tid,'set_ai_execution',dict(ai_execution_confirmed=enabled,ai_instructions='本人核对数据',
                                                        expected_version=db.get(Task,tid).version))
            assert lease_is_current(db,db.get(TaskLease,result['lease_id']),db.get(Task,tid))
            assert bool(dispatch(key['token'],'list_my_tasks',{})['data']['items']) == enabled
    assert dispatch(mcp_db['token'],'get_task',{'task_id':tid})['data']['ai_instructions']!='本人核对数据'
