from copy import deepcopy
from sqlalchemy import select
from test_extended import ext_ctx, ext_draft
from task_center.models import Task, Project, WorkLog
from task_center.core.security import principal_for_user
from task_center.effort import backfill, effective_worklogs


def accepted(db, admin, start, finish, **kwargs):
    row=db.get(Task,ext_draft(db,admin)['id']);row.status='accepted';row.start_date=start;row.completed_at=finish
    for key,value in kwargs.items():setattr(row,key,value)
    db.commit();return row


def test_parallel_date_tasks_share_person_day_and_single_task_scope_is_stable(ext_ctx):
    db,admin,*_=ext_ctx
    first=accepted(db,admin,'2026-12-07','2026-12-08')
    second=accepted(db,admin,'2026-12-08','2026-12-09')
    backfill(db,principal_for_user(admin));db.commit()
    together=effective_worklogs(db,[first.id,second.id]);one=effective_worklogs(db,[first.id])
    assert sum(r.minutes for r in together)==3*480
    assert sum(r.minutes for r in one)==720
    assert [vars(w) for w in one]==[vars(w) for w in together if w.task_id==first.id]
    assert sum(r.raw_minutes-r.minutes for r in together)==480
    assert {r.interval_precision for r in together}=={'date_only'}


def test_actual_timestamp_intervals_union_and_split_across_midnight(ext_ctx):
    db,admin,*_=ext_ctx
    first=accepted(db,admin,'2026-12-07','2026-12-08T01:00:00+08:00',actual_start_at='2026-12-07T23:00:00+08:00')
    second=accepted(db,admin,'2026-12-08','2026-12-08T02:00:00+08:00',actual_start_at='2026-12-08T00:00:00+08:00')
    backfill(db,principal_for_user(admin));db.commit();rows=effective_worklogs(db,[first.id,second.id])
    assert sum(r.minutes for r in rows)==180
    assert sum(r.minutes for r in rows if r.work_date=='2026-12-07')==60
    assert sum(r.minutes for r in rows if r.work_date=='2026-12-08')==120
    assert {r.interval_precision for r in rows}=={'exact'}


def test_manual_duration_not_truncated_and_deducted_from_inferred_day(ext_ctx):
    db,admin,alice,*_=ext_ctx
    first=accepted(db,admin,'2026-12-07','2026-12-07')
    second=accepted(db,admin,'2026-12-07','2026-12-07')
    db.add(WorkLog(task_id=first.id,user_id=alice.id,work_date='2026-12-07',minutes=120,note='保留原记录'));db.commit()
    backfill(db,principal_for_user(admin));db.commit();rows=effective_worklogs(db,[first.id,second.id])
    assert sum(r.minutes for r in rows)==480
    assert next(r for r in rows if r.source=='manual').minutes==120
    assert sum(r.minutes for r in rows if r.source=='date_derived')==360


def test_paused_project_does_not_take_allocation_and_other_people_not_deduplicated(ext_ctx):
    db,admin,alice,bob,*_=ext_ctx
    a=accepted(db,admin,'2026-12-07','2026-12-07')
    b=accepted(db,admin,'2026-12-07','2026-12-07',assignee_id=bob.id)
    c=accepted(db,admin,'2026-12-07','2026-12-07')
    db.add(Project(id='paused-allocation',name='暂停',status='paused'));db.flush();c.project_id='paused-allocation';db.commit()
    backfill(db,principal_for_user(admin));db.commit();rows=effective_worklogs(db,[a.id,b.id,c.id])
    assert sum(r.minutes for r in rows)==960
    assert not any(r.task_id==c.id for r in rows)


def test_precise_manual_registration_server_duration_overlap_and_old_logs_kept(ext_ctx):
    from task_center.services import TaskService
    db,admin,alice,*_=ext_ctx;svc=TaskService(db,principal_for_user(alice))
    a=db.get(Task,ext_draft(db,admin)['id']);a.status='todo'
    b=db.get(Task,ext_draft(db,admin)['id']);b.status='todo';db.commit()
    one=svc.log_work(a.id,{'work_date':'2026-12-07','minutes':999,'started_at':'2026-12-07T23:00:00+08:00','ended_at':'2026-12-08T01:00:00+08:00'})
    two=svc.log_work(b.id,{'work_date':'2026-12-08','started_at':'2026-12-08T00:00:00+08:00','ended_at':'2026-12-08T02:00:00+08:00'})
    assert one['minutes']==two['minutes']==120
    assert one['started_at']=='2026-12-07T23:00:00+08:00'
    rows=effective_worklogs(db,[a.id,b.id]);assert sum(r.minutes for r in rows)==180
    assert db.get(WorkLog,one['id']).minutes==120
    assert sum(r.raw_minutes for r in rows)==240


def test_interval_validation_preserves_legacy_and_rejects_bad_pairs(ext_ctx):
    import pytest
    from task_center.services import TaskService
    from task_center.core.errors import AppError
    db,admin,alice,*_=ext_ctx;t=db.get(Task,ext_draft(db,admin)['id']);t.status='todo';db.commit();svc=TaskService(db,principal_for_user(alice))
    bad=[{'started_at':'2026-12-07T09:00:00+08:00'},
         {'started_at':'2026-12-07T09:00:00','ended_at':'2026-12-07T10:00:00'},
         {'started_at':'2026-12-07T10:00:00+08:00','ended_at':'2026-12-07T09:00:00+08:00'},
         {'started_at':'2026-12-07T09:00:00+08:00','ended_at':'2026-12-08T10:00:00+08:00'},
         {'started_at':'2026-12-08T09:00:00+08:00','ended_at':'2026-12-08T10:00:00+08:00'}]
    for pair in bad:
        with pytest.raises(AppError) as error:svc.log_work(t.id,dict(work_date='2026-12-07',minutes=30,**pair))
        assert error.value.code=='VALIDATION_ERROR'
    old=svc.log_work(t.id,dict(work_date='2026-12-07',minutes=30,note='无法知道真实时段'))
    assert old['started_at'] is None and old['minutes']==30
    row=next(w for w in effective_worklogs(db,[t.id]) if w.id==old['id'])
    assert row.minutes==row.raw_minutes==30 and row.interval_precision=='duration_only'


def test_duplicate_precise_logs_union_without_modifying_original_or_losing_days(ext_ctx):
    from task_center.services import TaskService
    db,admin,alice,*_=ext_ctx;t=db.get(Task,ext_draft(db,admin)['id']);t.status='todo';db.commit();svc=TaskService(db,principal_for_user(alice))
    first=svc.log_work(t.id,dict(work_date='2026-12-07',started_at='2026-12-07T00:00:00+08:00',ended_at='2026-12-08T00:00:00+08:00'))
    second=svc.log_work(t.id,dict(work_date='2026-12-07',started_at='2026-12-07T00:00:00+08:00',ended_at='2026-12-08T00:00:00+08:00'))
    rows=effective_worklogs(db,[t.id]);assert len(rows)==2
    assert sum(w.minutes for w in rows)==1440 and sum(w.deduplicated_minutes for w in rows)==1440
    assert db.get(WorkLog,first['id']).minutes==db.get(WorkLog,second['id']).minutes==1440


def test_exact_nonoverlap_and_different_members_keep_independent_intervals(ext_ctx):
    db,admin,alice,bob,*_=ext_ctx
    tasks=[accepted(db,admin,'2026-12-07',end,actual_start_at=start,assignee_id=user) for start,end,user in [
        ('2026-12-07T09:00:00+08:00','2026-12-07T10:00:00+08:00',alice.id),
        ('2026-12-07T10:00:00+08:00','2026-12-07T11:00:00+08:00',alice.id),
        ('2026-12-07T09:00:00+08:00','2026-12-07T10:00:00+08:00',bob.id)]]
    backfill(db,principal_for_user(admin));db.commit();rows=effective_worklogs(db,[t.id for t in tasks]);assert sum(r.minutes for r in rows)==180


def test_filtered_project_and_single_task_allocations_add_back_to_team(ext_ctx):
    from task_center.integrations.reporting import summary
    db,admin,*_=ext_ctx
    first=accepted(db,admin,'2026-12-07','2026-12-07')
    second=accepted(db,admin,'2026-12-07','2026-12-07')
    backfill(db,principal_for_user(admin));db.commit();actor=principal_for_user(admin)
    both=summary(db,actor,{'task_ids':[first.id,second.id]})
    selected=[summary(db,actor,{'task_ids':[t.id]}) for t in (first,second)]
    assert both['totals']['actual_minutes']==480==sum(r['totals']['actual_minutes'] for r in selected)
    assert both['totals']['deduplicated_minutes']==480
    assert all(r['totals']['actual_minutes']==240 for r in selected)
    assert all({t['id'] for t in r['tasks']}=={t.id} for r,t in zip(selected,(first,second)))


def test_completed_efficiency_uses_deduplicated_lifetime_share(ext_ctx):
    from task_center.integrations.reporting import summary,enrich_weekly_report
    db,admin,*_=ext_ctx
    first=accepted(db,admin,'2026-12-06','2026-12-07',estimated_minutes=480,due_date='2026-12-07')
    second=accepted(db,admin,'2026-12-06','2026-12-07',estimated_minutes=480,due_date='2026-12-07')
    backfill(db,principal_for_user(admin));db.commit();data=summary(db,principal_for_user(admin));data.update(week_start='2026-12-07')
    report=enrich_weekly_report(data);totals=report['weekly_totals']
    assert totals['actual_minutes']==480 and totals['completed_actual_minutes']==960
    assert totals['completion_efficiency']==100
    assert totals['deduplicated_minutes']==480
