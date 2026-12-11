"""周报计划投入按成员区间去重，不把估时或负责人关系当作执行投入。"""
from copy import deepcopy
from sqlalchemy import select
from test_extended import ext_ctx,ext_draft
from task_center.models import Task,TaskCollaborator,Project,ProjectMember,ProjectTeam,TeamMember,User
from task_center.core.security import principal_for_user


def planned_task(db,admin,start='2026-12-07',due='2026-12-08',**fields):
    task=db.get(Task,ext_draft(db,admin)['id']);task.status='todo';task.start_date=start;task.due_date=due;task.estimated_minutes=999999
    for key,value in fields.items():setattr(task,key,value)
    db.commit();return task


def test_planned_parallel_days_union_and_filter_stable(ext_ctx):
    from task_center.effort import planned_worklogs
    db,admin,*_=ext_ctx;a=planned_task(db,admin);b=planned_task(db,admin,'2026-12-08','2026-12-09')
    all_rows=planned_worklogs(db,[a.id,b.id]);one=planned_worklogs(db,[a.id])
    assert sum(row.minutes for row in all_rows)==3*480
    assert sum(row.minutes for row in one)==720
    assert [vars(row) for row in one]==[vars(row) for row in all_rows if row.task_id==a.id]
    assert {row.source for row in all_rows}=={'plan_derived'}
    assert sum(row.deduplicated_minutes for row in all_rows)==480


def test_weekly_plans_clip_period_and_efficiency_matches_completed_lifetime(ext_ctx):
    from task_center.effort import backfill
    from task_center.integrations.reporting import summary,enrich_weekly_report
    db,admin,*_=ext_ctx;a=planned_task(db,admin,'2026-12-06','2026-12-08',status='accepted',completed_at='2026-12-08');b=planned_task(db,admin,'2026-12-07','2026-12-08',status='accepted',completed_at='2026-12-08')
    backfill(db,principal_for_user(admin));db.commit()
    report=summary(db,principal_for_user(admin),{'team_id':'team','start':'2026-12-07','end':'2026-12-14'});report['week_start']='2026-12-07'
    result=enrich_weekly_report(report);totals=result['weekly_totals']
    assert report['totals']['planned_minutes']==960
    assert totals['planned_minutes']==960 and totals['completed_planned_minutes']==1440
    assert totals['efficiency_numerator_minutes']==totals['efficiency_denominator_minutes']==1440
    assert totals['completion_efficiency']==100
    assert sum(task['period_planned_minutes'] for task in result['task_details'])==960
    assert all(task['estimated_minutes']==999999 for task in result['task_details'])


def test_personal_owner_does_not_receive_other_executors_planned_hours(ext_ctx):
    from task_center.integrations.personal_reporting import personal_snapshot
    db,admin,alice,*_=ext_ctx;planned_task(db,admin)
    own=personal_snapshot(db,principal_for_user(admin),'team',admin.id,'2026-12-07')
    worker=personal_snapshot(db,principal_for_user(admin),'team',alice.id,'2026-12-07')
    assert own['weekly_totals']['planned_minutes']==0 and own['planned_entries']==[]
    assert worker['weekly_totals']['planned_minutes']==960
    assert all(row['user_id']==alice.id for row in worker['planned_entries'])


def test_missing_reverse_and_unassigned_plans_do_not_fall_back_to_estimate(ext_ctx):
    from task_center.integrations.reporting import summary,enrich_weekly_report
    db,admin,*_=ext_ctx
    tasks=[planned_task(db,admin,None,'2026-12-08'),planned_task(db,admin,'2026-12-09','2026-12-08'),planned_task(db,admin,'2026-12-07','2026-12-08',assignee_id=None)]
    report=summary(db,principal_for_user(admin),{'team_id':'team','start':'2026-12-07','end':'2026-12-14'});report['week_start']='2026-12-07';result=enrich_weekly_report(report)
    assert result['weekly_totals']['planned_minutes']==0
    assert {row['planning_issue'] for row in result['task_details']}=={'missing_start','end_before_start','unassigned'}
    assert result['weekly_totals']['missing_plan']==3


def test_team_roster_includes_zero_task_members_and_applicable_project_members(ext_ctx):
    from task_center.extended import weekly_snapshot
    db,admin,alice,bob,*_=ext_ctx;planned_task(db,admin)
    additional=User(id='project-only',name='项目参与人',password_hash='x',role='member',active=True);db.add(additional);db.flush();db.add(ProjectMember(project_id='project',user_id=additional.id));db.commit()
    team=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07')
    assert team['report_type']=='team' and not team.get('subject_user_id')
    assert {row['user_id'] for row in team['member_analysis']}=={admin.id,alice.id,bob.id,additional.id}
    zero=next(row for row in team['member_analysis'] if row['user_id']==bob.id)
    assert zero['weekly_totals']['total']==0 and zero['weekly_totals']['planned_minutes']==0


def test_plan_cache_reused_across_snapshot_commits_but_invalidated_by_plan_changes(ext_ctx):
    from task_center.effort import planned_worklogs
    db,admin,*_=ext_ctx;task=planned_task(db,admin);first=planned_worklogs(db,[task.id]);cache=db.info['planned_worklogs_cache']
    db.commit();planned_worklogs(db,[task.id]);assert db.info['planned_worklogs_cache'] is cache
    task.due_date='2026-12-09';db.commit();second=planned_worklogs(db,[task.id])
    assert sum(row.minutes for row in first)==960 and sum(row.minutes for row in second)==1440


def test_cross_project_and_people_plan_union_does_not_merge_different_people(ext_ctx):
    from task_center.effort import planned_worklogs
    db,admin,alice,bob,*_=ext_ctx
    db.add(Project(id='other-plan',name='另一项目'));db.flush();db.add_all([ProjectTeam(project_id='other-plan',team_id='team'),ProjectMember(project_id='other-plan',user_id=admin.id,role='manager'),ProjectMember(project_id='other-plan',user_id=alice.id)]);db.commit()
    a=planned_task(db,admin,'2026-12-07','2026-12-07');b=planned_task(db,admin,'2026-12-07','2026-12-07',project_id='other-plan');c=planned_task(db,admin,'2026-12-07','2026-12-07',assignee_id=bob.id)
    together=planned_worklogs(db,[a.id,b.id,c.id]);single=planned_worklogs(db,[b.id])
    assert sum(row.minutes for row in together)==960
    assert sum(row.minutes for row in single)==240
    assert [vars(row) for row in single]==[vars(row) for row in together if row.task_id==b.id]


def test_shared_plans_are_attributed_only_to_executors_and_member_sum_matches_team(ext_ctx):
    from task_center.integrations.reporting import summary,enrich_weekly_report
    db,admin,alice,bob,*_=ext_ctx;a=planned_task(db,admin,'2026-12-07','2026-12-07');db.add(TaskCollaborator(task_id=a.id,user_id=bob.id));db.commit()
    report=summary(db,principal_for_user(admin),{'team_id':'team','start':'2026-12-07','end':'2026-12-14'});report['week_start']='2026-12-07';report=enrich_weekly_report(report)
    members={row['user_id']:row for row in report['member_analysis']}
    assert report['weekly_totals']['planned_minutes']==480
    assert members[alice.id]['weekly_totals']['planned_minutes']==members[bob.id]['weekly_totals']['planned_minutes']==240
    assert members[admin.id]['weekly_totals']['planned_minutes']==0
    assert sum(row['weekly_totals']['planned_minutes'] for row in members.values())==480
    for ident,row in members.items():assert all(plan['user_id']==ident for task in row['task_details'] for plan in task['planned_entries'])


def test_legacy_snapshot_keeps_old_planning_until_explicit_new_revision(ext_ctx):
    from task_center.extended import weekly_snapshot
    from task_center.integrations.records import ReportSnapshot
    from task_center.integrations.reporting import enrich_weekly_report
    db,admin,*_=ext_ctx;task=planned_task(db,admin,'2026-12-07','2026-12-07')
    original=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',[],True)
    stored=db.get(ReportSnapshot,original['snapshot_id']);legacy=deepcopy(stored.data);legacy['totals'].pop('planning_basis',None);legacy.pop('planned_entries',None)
    for row in legacy['tasks']:
        for key in ('planned_entries','planning_basis','period_planned_minutes','planned_minutes','planning_issue'):row.pop(key,None)
    stored.data=legacy;db.commit();before=deepcopy(stored.data)
    old=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',snapshot_id=stored.id)
    assert old['weekly_totals']['planned_minutes']==999999 and stored.data==before
    new=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',[],True,recalculate=True)
    assert new['revision']==2 and new['weekly_totals']['planned_minutes']==480
    assert stored.data==before


def test_export_planned_metrics_and_detail_use_same_date_deduplicated_values(ext_ctx):
    from io import BytesIO
    from openpyxl import load_workbook
    from task_center.extended import weekly_snapshot
    from task_center.integrations.reporting import build_excel
    db,admin,*_=ext_ctx;planned_task(db,admin,'2026-12-07','2026-12-07')
    report=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07');book=load_workbook(BytesIO(build_excel(report)))
    assert list(book['周报任务明细'].values)[1][6]==480
    assert sum(row[3] for row in list(book['计划分摊明细'].values)[1:])==report['weekly_totals']['planned_minutes']
