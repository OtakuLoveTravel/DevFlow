from copy import deepcopy
from sqlalchemy import select, func
from test_extended import ext_ctx, ext_draft
from task_center.models import Task, WorkLog, TaskCollaborator
from task_center.core.security import principal_for_user


def test_backfill_inclusive_split_manual_precedence_and_period(ext_ctx):
    from task_center.effort import backfill, effective_worklogs
    from task_center.integrations.reporting import summary
    db,admin,alice,bob,_,_=ext_ctx
    t=ext_draft(db,admin);task=db.get(Task,t['id']);task.status='accepted';task.start_date='2026-12-06';task.completed_at='2026-12-08'
    db.add(TaskCollaborator(task_id=task.id,user_id=bob.id));db.commit()
    backfill(db,principal_for_user(admin));db.commit()
    rows=effective_worklogs(db,[task.id]);assert len(rows)==6 and sum(w.minutes for w in rows)==1440
    assert {w.source for w in rows}=={'date_derived'}
    backfill(db,principal_for_user(admin));db.commit();assert len(effective_worklogs(db,[task.id]))==6
    report=summary(db,principal_for_user(admin),{'start':'2026-12-07','end':'2026-12-14'})
    assert report['totals']['date_derived_minutes']==960
    db.add(WorkLog(task_id=task.id,user_id=alice.id,work_date='2026-12-07',minutes=30,note='私有'));db.commit()
    rows=effective_worklogs(db,[task.id]);assert sum(w.minutes for w in rows)==750
    own=summary(db,principal_for_user(bob),{'start':'2026-12-07','end':'2026-12-14'})
    assert own['totals']['actual_minutes']==480 and '私有' not in str(own)


def test_invalid_dates_are_recorded_without_fabrication(ext_ctx):
    from task_center.effort import backfill, effective_worklogs
    from task_center.services import TaskService
    db,admin,*_=ext_ctx
    t=ext_draft(db,admin);task=db.get(Task,t['id']);task.status='accepted';task.start_date='2026-12-09';task.completed_at='2026-12-08';db.commit()
    backfill(db,principal_for_user(admin));db.commit()
    assert effective_worklogs(db,[task.id])==[]
    assert TaskService(db,principal_for_user(admin)).get_task(task.id)['effort_reason']=='finish_before_start'


def test_revisions_preserve_snapshot_and_do_not_send(ext_ctx):
    from task_center.effort import backfill, revise_reports
    from task_center.integrations.personal_reporting import personal_snapshot
    from task_center.integrations.records import ReportSnapshot, Notification
    db,admin,alice,*_=ext_ctx;actor=principal_for_user(admin)
    t=ext_draft(db,admin);task=db.get(Task,t['id']);task.status='accepted';task.start_date='2026-12-07';task.completed_at='2026-12-08';db.commit()
    old=personal_snapshot(db,actor,'team','alice','2026-12-07',True);stored=deepcopy(db.get(ReportSnapshot,old['snapshot_id']).data)
    backfill(db,actor);db.commit();revise_reports(db,actor)
    new=personal_snapshot(db,actor,'team','alice','2026-12-07')
    assert new['revision']==2 and new['supersedes_id']==old['snapshot_id']
    assert new['totals']['actual_minutes']==960
    assert db.get(ReportSnapshot,old['snapshot_id']).data==stored
    assert db.scalar(select(func.count()).select_from(Notification))==0

def test_completed_efficiency_uses_lifetime_not_week_only():
    from task_center.integrations.reporting import enrich_weekly_report
    logs=[dict(id=str(i),task_id='t',user_id='u',minutes=480,work_date=d,source='date_derived') for i,d in enumerate(['2026-12-06','2026-12-07'])]
    task=dict(id='t',status='accepted',completed_at='2026-12-07',estimated_minutes=960,worklogs=logs)
    result=enrich_weekly_report(dict(tasks=[task],worklogs=logs,week_start='2026-12-07',totals={},by_member=[]))
    assert result['weekly_totals']['actual_minutes']==480
    assert result['weekly_totals']['completed_actual_minutes']==960
    assert result['weekly_totals']['completion_efficiency']==100


def test_remote_mode_human_claim_and_agent_blocked(ext_ctx):
    from task_center.services import TaskService, agent_executable
    from task_center.core.security import Principal
    db,admin,alice,*_=ext_ctx
    svc=TaskService(db,principal_for_user(admin));t=ext_draft(db,admin)
    changed=svc.action(t['id'],'set_execution_mode',{'expected_version':t['version'],'execution_mode':'remote'})
    assert changed['agent_executable'] is False and changed['execution_mode']=='remote'
    assert agent_executable(db.get(Task,t['id'])) is False

def test_correction_keeps_source_and_actual_acceptance(ext_ctx):
    from task_center.services import TaskService
    db,admin,*_=ext_ctx;t=ext_draft(db,admin);task=db.get(Task,t['id']);task.status='accepted';task.completed_at='2026-12-01';task.accepted_at='2026-12-11T00:00:00+00:00';task.fields={'source':{'raw':'unchanged'}};db.commit()
    result=TaskService(db,principal_for_user(admin)).action(task.id,'correct_effort_dates',{'expected_version':task.version,'start_date':'2026-12-07','completed_at':'2026-12-08','reason':'核对来源日期'})
    assert result['actual_minutes']==960
    assert result['accepted_at']=='2026-12-11T00:00:00+00:00' and result['fields']['source']['raw']=='unchanged'

def test_paused_tasks_and_projects_excluded_from_all_statistics(ext_ctx):
    from task_center.integrations.reporting import summary,enrich_weekly_report
    from task_center.models import Project
    db,admin,*_=ext_ctx;t=ext_draft(db,admin);task=db.get(Task,t['id']);task.status='paused';db.add(WorkLog(task_id=task.id,user_id='alice',work_date='2026-12-08',minutes=60));db.commit()
    result=summary(db,principal_for_user(admin),{'start':'2026-12-07','end':'2026-12-14'})
    assert result['totals']['total']==0 and result['totals']['actual_minutes']==0
    task.status='todo';db.get(Project,task.project_id).status='paused';db.commit()
    result=summary(db,principal_for_user(admin));assert result['tasks']==[] and result['worklogs']==[]

def test_remote_unassigned_task_human_claim_still_allowed(ext_ctx):
    from task_center.services import TaskService
    db,admin,alice,*_=ext_ctx;t=ext_draft(db,admin);task=db.get(Task,t['id']);task.status='todo';task.assignee_id=None;task.execution_mode='remote';db.commit()
    result=TaskService(db,principal_for_user(alice)).action(task.id,'claim',{'expected_version':task.version})
    assert result['assignee_id']=='alice' and result['agent_executable'] is False


def test_beijing_dates_and_stable_integer_remainder(ext_ctx):
    from task_center.effort import backfill,effective_worklogs
    db,admin,alice,bob,*_=ext_ctx;t=ext_draft(db,admin);task=db.get(Task,t['id']);task.status='accepted';task.actual_start_at='2026-12-06T16:00:00Z';task.completed_at='2026-12-07T15:59:59Z';db.add_all([TaskCollaborator(task_id=task.id,user_id=bob.id),TaskCollaborator(task_id=task.id,user_id=admin.id)]);db.commit()
    backfill(db,principal_for_user(admin));rows=effective_worklogs(db,[task.id])
    assert len(rows)==3 and sum(w.minutes for w in rows)==1440 and {w.work_date for w in rows}=={'2026-12-07'}
    assert {w.interval_precision for w in rows}=={'exact'}

def test_backfill_invalidates_precomputed_exports(ext_ctx):
    from task_center.effort import backfill
    from task_center.integrations.records import ExportJob
    db,admin,*_=ext_ctx;t=ext_draft(db,admin);task=db.get(Task,t['id']);task.status='accepted';task.start_date='2026-12-07';task.completed_at='2026-12-07'
    job=ExportJob(owner_id=admin.id,format='xlsx',filters={},task_ids=[task.id],report_data={},status='complete');db.add(job);db.commit()
    backfill(db,principal_for_user(admin));assert job.status=='stale'

def test_builtin_assistant_remote_rechecks_before_cached_write_replay(ext_ctx):
    import pytest
    from types import SimpleNamespace
    from task_center.integrations.assistant import execute_tool
    from task_center.integrations.records import Conversation
    from task_center.services import TaskService
    from task_center.core.errors import AppError
    db,admin,alice,*_=ext_ctx;t=ext_draft(db,admin);task=db.get(Task,t['id']);task.status='in_progress';db.commit()
    conversation=Conversation(owner_id=alice.id,project_id='project',owner_team_id='team');db.add(conversation);db.commit()
    tool={'name':'log_work','arguments':{'task_id':task.id,'work_date':'2026-12-11','minutes':30}}
    actor=principal_for_user(alice);run=SimpleNamespace(logical_id='remote-cache')
    execute_tool(db,actor,conversation,run,tool);db.commit()
    TaskService(db,principal_for_user(admin)).action(task.id,'set_execution_mode',{'expected_version':task.version,'execution_mode':'remote'})
    with pytest.raises(AppError) as error:execute_tool(db,actor,conversation,run,tool)
    assert error.value.code=='AGENT_EXECUTION_FORBIDDEN'
