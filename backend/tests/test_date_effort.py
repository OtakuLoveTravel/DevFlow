from test_extended import ext_ctx, ext_draft
from task_center.models import Task, WorkLog
from task_center.core.security import principal_for_user


def test_remote_mode_human_claim_and_agent_blocked(ext_ctx):
    from task_center.services import TaskService, agent_executable
    from task_center.core.security import Principal
    db,admin,alice,*_=ext_ctx
    svc=TaskService(db,principal_for_user(admin));t=ext_draft(db,admin)
    changed=svc.action(t['id'],'set_execution_mode',{'expected_version':t['version'],'execution_mode':'remote'})
    assert changed['agent_executable'] is False and changed['execution_mode']=='remote'
    assert agent_executable(db.get(Task,t['id'])) is False

def test_retired_correction_cannot_change_source_or_completion(ext_ctx):
    import pytest
    from task_center.core.errors import AppError
    from task_center.services import TaskService
    db,admin,*_=ext_ctx
    task=db.get(Task,ext_draft(db,admin)['id'])
    task.status='accepted'
    task.completed_at='2026-12-01'
    task.accepted_at='2026-12-11T00:00:00+00:00'
    task.fields={'source':{'raw':'unchanged'}}
    db.commit()
    with pytest.raises(AppError):
        TaskService(db,principal_for_user(admin)).action(task.id,'correct_effort_dates',
            {'expected_version':task.version,'start_date':'2026-12-04','completed_at':'2026-12-05','reason':'重算'})
    db.rollback()
    assert task.completed_at=='2026-12-01' and task.fields['source']['raw']=='unchanged'
    assert task.accepted_at=='2026-12-11T00:00:00+00:00'

def test_paused_tasks_and_projects_excluded_from_all_statistics(ext_ctx):
    from task_center.integrations.reporting import summary
    from task_center.models import Project
    db,admin,*_=ext_ctx;t=ext_draft(db,admin);task=db.get(Task,t['id']);task.status='paused';db.add(WorkLog(task_id=task.id,user_id='alice',work_date='2026-12-08',minutes=60));db.commit()
    result=summary(db,principal_for_user(admin),{'start':'2026-12-07','end':'2026-12-14'})
    assert result['totals']['total']==0 and 'actual_minutes' not in result['totals']
    task.status='todo';db.get(Project,task.project_id).status='paused';db.commit()
    result=summary(db,principal_for_user(admin));assert result['tasks']==[] and 'worklogs' not in result

def test_remote_unassigned_task_human_claim_still_allowed(ext_ctx):
    from task_center.services import TaskService
    db,admin,alice,*_=ext_ctx;t=ext_draft(db,admin);task=db.get(Task,t['id']);task.status='todo';task.assignee_id=None;task.execution_mode='remote';db.commit()
    result=TaskService(db,principal_for_user(alice)).action(task.id,'claim',{'expected_version':task.version})
    assert result['assignee_id']=='alice' and result['agent_executable'] is False


def test_builtin_assistant_remote_rechecks_before_cached_write_replay(ext_ctx):
    import pytest
    from types import SimpleNamespace
    from task_center.integrations.assistant import execute_tool
    from task_center.integrations.records import Conversation
    from task_center.services import TaskService
    from task_center.core.errors import AppError
    db,admin,alice,*_=ext_ctx;t=ext_draft(db,admin);task=db.get(Task,t['id']);task.status='in_progress';db.commit()
    conversation=Conversation(owner_id=alice.id,project_id='project',owner_team_id='team');db.add(conversation);db.commit()
    tool={'name':'update_progress','arguments':{'task_id':task.id,'expected_version':task.version,'progress':30}}
    actor=principal_for_user(alice);run=SimpleNamespace(logical_id='remote-cache')
    execute_tool(db,actor,conversation,run,tool);db.commit()
    TaskService(db,principal_for_user(admin)).action(task.id,'set_execution_mode',{'expected_version':task.version,'execution_mode':'remote'})
    with pytest.raises(AppError) as error:execute_tool(db,actor,conversation,run,tool)
    assert error.value.code=='AGENT_EXECUTION_FORBIDDEN'
