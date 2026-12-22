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


def test_team_roster_includes_zero_task_members_and_applicable_project_members(ext_ctx):
    from task_center.extended import weekly_snapshot
    db,admin,alice,bob,*_=ext_ctx;planned_task(db,admin)
    additional=User(id='project-only',name='项目参与人',password_hash='x',role='member',active=True);db.add(additional);db.flush();db.add(ProjectMember(project_id='project',user_id=additional.id));db.commit()
    team=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07')
    assert team['report_type']=='team' and not team.get('subject_user_id')
    assert {row['user_id'] for row in team['member_analysis']}=={admin.id,alice.id,bob.id,additional.id}
    zero=next(row for row in team['member_analysis'] if row['user_id']==bob.id)
    assert zero['weekly_totals']['total']==0 and 'planned_minutes' not in zero['weekly_totals']


def test_legacy_snapshot_keeps_old_planning_until_explicit_new_revision(ext_ctx):
    from task_center.extended import weekly_snapshot
    from task_center.integrations.records import ReportSnapshot
    from task_center.integrations.reporting import enrich_weekly_report
    db,admin,*_=ext_ctx;task=planned_task(db,admin,'2026-12-07','2026-12-07')
    original=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',[],True)
    stored=db.get(ReportSnapshot,original['snapshot_id'])
    legacy=deepcopy(stored.data)
    legacy['totals']['planned_minutes']=999999
    legacy['tasks'][0]['estimated_minutes']=999999
    stored.data=legacy;db.commit();before=deepcopy(stored.data)
    old=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',snapshot_id=stored.id)
    assert 'planned_minutes' not in old['weekly_totals'] and stored.data==before
    new=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',[],True,recalculate=True)
    assert new['revision']==2 and 'planned_minutes' not in new['weekly_totals']
    assert stored.data==before
