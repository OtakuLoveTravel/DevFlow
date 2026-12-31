import pytest
from sqlalchemy import select
from test_extended import ext_ctx,ext_draft
from task_center.core.security import principal_for_user
from task_center.core.errors import AppError
from task_center.models import Task,TaskEvent,PlanVersion
from task_center.services import TaskService

INSTRUCTIONS='修复登录状态同步问题；只改登录相关模块，保留现有接口，并运行回归测试后提交结果。'


def authorize(db,admin,task,**changes):
    return TaskService(db,principal_for_user(admin)).action(task['id'],'set_ai_execution',{'expected_version':task['version'],'ai_execution_confirmed':True,'ai_instructions':INSTRUCTIONS,**changes})


def test_default_is_unconfirmed_and_human_confirmation_is_audited(ext_ctx):
    db,admin,alice,*_=ext_ctx;t=ext_draft(db,admin)
    assert t['ai_execution_confirmed'] is False and t['agent_executable'] is False
    confirmed=authorize(db,admin,t)
    assert confirmed['ai_execution_confirmed'] and confirmed['ai_instructions']==INSTRUCTIONS
    assert confirmed['ai_confirmed_by']==admin.id and confirmed['ai_confirmed_at']
    assert confirmed['version']==t['version']+1
    assert db.scalar(select(TaskEvent).where(TaskEvent.task_id==t['id'],TaskEvent.action=='set_ai_execution'))


@pytest.mark.parametrize('changes',[{'ai_instructions':''},{'ai_instructions':'   '},{'ai_instructions':None},{'ai_execution_confirmed':'true'}])
def test_confirmation_rejects_missing_details_and_invalid_boolean_without_writes(ext_ctx,changes):
    db,admin,*_=ext_ctx;t=ext_draft(db,admin)
    with pytest.raises(AppError) as error:authorize(db,admin,t,**changes)
    assert error.value.status==400
    db.rollback();assert db.get(Task,t['id']).version==t['version']


def test_executor_without_management_cannot_confirm_and_remote_cannot_confirm(ext_ctx):
    db,admin,alice,*_=ext_ctx;t=ext_draft(db,admin)
    with pytest.raises(AppError):authorize(db,alice,t)
    db.rollback();db.get(Task,t['id']).execution_mode='remote';db.commit()
    with pytest.raises(AppError) as error:authorize(db,admin,t)
    assert error.value.code=='AGENT_EXECUTION_FORBIDDEN'


def test_formal_task_edit_and_invalidation_are_versioned_and_keep_responsibility(ext_ctx):
    db,admin,*_=ext_ctx;t=ext_draft(db,admin);svc=TaskService(db,principal_for_user(admin))
    t=svc.action(t['id'],'publish',{'expected_version':t['version']});t=authorize(db,admin,t)
    assert 'edit' in t['allowed_actions']
    updated=svc.update_task(t['id'],{'title':'登录修复范围更新','description':'增加新登录分支的兼容处理','due_date':'2026-12-30','expected_version':t['version']})
    assert updated['title']=='登录修复范围更新' and updated['assignee_id']=='alice'
    assert updated['ai_execution_confirmed'] is False and updated['ai_instructions']==INSTRUCTIONS
    assert updated['ai_confirmed_by'] is None
    assert db.scalar(select(PlanVersion).where(PlanVersion.task_id==t['id'],PlanVersion.due_date=='2026-12-30'))
    with pytest.raises(AppError) as error:svc.update_task(t['id'],{'title':'不能覆盖新版本','expected_version':t['version']})
    assert error.value.code=='VERSION_CONFLICT'


@pytest.mark.parametrize('patch',[{'status':'accepted'},{'assignee_id':'bob'},{'ai_execution_confirmed':True},{'ai_instructions':INSTRUCTIONS}])
def test_formal_edit_cannot_change_state_executor_or_self_authorization(ext_ctx,patch):
    db,admin,*_=ext_ctx;t=ext_draft(db,admin);svc=TaskService(db,principal_for_user(admin))
    t=svc.action(t['id'],'publish',{'expected_version':t['version']})
    with pytest.raises(AppError):svc.update_task(t['id'],{'expected_version':t['version'],**patch})
    db.rollback();assert db.get(Task,t['id']).status=='todo'


def test_formal_edit_rejects_deadline_before_existing_start(ext_ctx):
    db,admin,*_=ext_ctx;t=ext_draft(db,admin);row=db.get(Task,t['id']);row.start_date='2026-12-20';db.commit()
    svc=TaskService(db,principal_for_user(admin));t=svc.action(row.id,'publish',{'expected_version':row.version})
    with pytest.raises(AppError) as error:svc.update_task(row.id,{'expected_version':t['version'],'due_date':'2026-12-10'})
    assert error.value.code=='VALIDATION_ERROR'


def test_restricted_published_task_keeps_legacy_fields_on_edit(ext_ctx):
    from task_center.automation import automation
    db, admin, alice, *_ = ext_ctx
    manager = TaskService(db, principal_for_user(admin))
    draft = ext_draft(db, admin)
    key = draft['id']
    fields = {'agent_execution_allowed':False, 'source':{'row':3}}
    db.get(Task, key).fields = fields
    db.commit()
    row = manager.action(key, 'publish', {'expected_version':draft['version']})
    with pytest.raises(AppError) as error:
        manager.update_task(key, dict(title='尝试解除', expected_version=row['version'],
                                      fields={**fields, 'agent_execution_allowed':True}))
    assert error.value.code == 'VALIDATION_ERROR'
    db.rollback()
    edited = manager.update_task(key, dict(title='只修改标题', expected_version=row['version']))
    assert edited['title'] == '只修改标题' and edited['fields'] == fields
    assert not edited['ai_execution_confirmed']
    with pytest.raises(AppError) as error:
        authorize(db, alice, edited)
    assert error.value.code == 'AGENT_EXECUTION_FORBIDDEN'
    db.rollback()
    remedies = automation(db=db, actor=principal_for_user(alice))['tasks'][0]['remedies']
    assert dict(action='detail',label='任务禁止智能执行') in remedies


def test_personal_confirmation_and_revocation_are_isolated(ext_ctx):
    from task_center.automation import automation
    db,admin,alice,bob,*_=ext_ctx
    manager,first,second=[TaskService(db,principal_for_user(u)) for u in (admin,alice,bob)]
    draft=ext_draft(db,admin)
    draft=manager.update_task(draft['id'],{'expected_version':draft['version'],'collaborator_ids':[bob.id]})
    tid=draft['id']
    task=manager.action(tid,'publish',{'expected_version':draft['version']})
    task=authorize(db,admin,task)
    for service in (first,second):
        view=service.get_task(tid)
        assert not view['ai_execution_confirmed'] and 'set_ai_execution' in view['allowed_actions']
    task=authorize(db,alice,task)
    assert first.get_task(tid)['agent_executable']
    assert not second.get_task(tid)['agent_executable']
    assert not automation(db=db,actor=principal_for_user(bob))['tasks'][0]['confirmed']
    task=authorize(db,bob,task,ai_instructions='独立验证接口')
    assert first.get_task(tid)['ai_instructions']==INSTRUCTIONS
    assert second.get_task(tid)['ai_confirmed_by']==bob.id
    task=authorize(db,alice,task,ai_execution_confirmed=False)
    assert not first.get_task(tid)['agent_executable']
    assert second.get_task(tid)['agent_executable']
    manager.update_task(tid,{'title':'执行目标变化','expected_version':task['version']})
    assert not second.get_task(tid)['agent_executable']
