"""按报告主体隔离周报、授权范围与持久邮件队列。"""
from datetime import date, datetime, timedelta
import hashlib
from sqlalchemy import select
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.models import User, Team, TeamMember, ProjectTeam, ProjectMember
from task_center.integrations.records import ReportSnapshot, ReportSubscription, now
from task_center.integrations.reporting import summary, SHANGHAI, in_period, effective_completion_time, display_time, enrich_weekly_report, personal_effort


def personal_scope(db, actor, team_id, user_id):
    """返回交集；项目负责人不能借团队选择读取其他项目成员隐私。"""
    owner=db.get(User,actor.id,populate_existing=True)
    subject=db.get(User,user_id,populate_existing=True)
    team=db.get(Team,team_id)
    if not owner or not subject or not team:
        raise AppError('FORBIDDEN','报告身份或团队已不可用',403)
    membership=db.scalar(select(TeamMember.id).where(TeamMember.team_id==team_id,TeamMember.user_id==user_id))
    if not membership and team.manager_id!=user_id:
        raise AppError('FORBIDDEN','报告成员不属于所选团队',403)
    team_projects=set(db.scalars(select(ProjectTeam.project_id).where(ProjectTeam.team_id==team_id)))
    subject_projects=set(db.scalars(select(ProjectMember.project_id).where(ProjectMember.user_id==user_id)))
    projects=team_projects & subject_projects
    if owner.role=='admin' or (owner.role=='viewer' and not actor.agent_id) or actor.id==user_id:return subject,sorted(projects)
    team_manager=team.manager_id==actor.id or bool(db.scalar(select(TeamMember.id).where(TeamMember.team_id==team_id,TeamMember.user_id==actor.id,TeamMember.role.in_(['manager','supervisor']))))
    roles={p.project_id:p.role for p in db.scalars(select(ProjectMember).where(ProjectMember.user_id==actor.id))}
    permitted={pid for pid in projects if roles.get(pid)=='manager' or (team_manager and pid in roles)}
    if not permitted:raise AppError('FORBIDDEN','仅可管理本人或授权团队项目成员的个人报告',403)
    return subject,sorted(permitted)


def check_personal_snapshot(db, actor, snapshot):
    from task_center.integrations.report_authorization import ReportAccess

    subject, projects = personal_scope(db, actor, snapshot.team_id, snapshot.subject_user_id)
    access = ReportAccess(db, principal_for_user(subject), [snapshot.data])
    access.check_personal(snapshot, set(projects))
    return subject


def personal_snapshot(db, actor, team_id, user_id=None, week_start=None, generate=False, recalculate=False, snapshot_id=None, refresh_reason='', *, with_details=True):
    from task_center.extended import weekly_members
    if actor.role=='viewer' and generate:raise AppError('FORBIDDEN','只读成员不能保存报告',403)
    subject,projects=personal_scope(db,actor,team_id,user_id or actor.id)
    try:
        start=date.fromisoformat(week_start) if week_start else datetime.now(SHANGHAI).date()
        start-=timedelta(days=start.weekday())
    except (ValueError,TypeError):raise AppError('VALIDATION_ERROR','周起始日期不正确')
    end=(start+timedelta(days=7)).isoformat()
    scope_key=hashlib.sha256(','.join(projects).encode()).hexdigest()[:16]
    key=f'personal:{team_id}:{subject.id}:{start.isoformat()}:{scope_key}'
    from task_center.effort import latest_snapshot
    previous=None if snapshot_id else latest_snapshot(db,key)
    # 老版按负责人关联，可能包含代验收或缺少转派前的工作。只在默认视图重新预览，
    # 明确选择的历史版本仍按发布时的事实复核。新版本在保存时追加。
    legacy = previous and not previous.data.get('execution_scope')
    if legacy and not recalculate:
        refresh_reason = '按本人执行记录重新统计'
    recalculate = recalculate or bool(refresh_reason)
    snapshot=db.get(ReportSnapshot,snapshot_id) if snapshot_id else (None if recalculate else previous)
    # 历史快照按生成时捕获的项目范围复核。新增项目不会令旧版本失效。
    if snapshot_id and (not snapshot or snapshot.cadence != 'weekly' or snapshot.team_id != team_id
                        or snapshot.subject_user_id != subject.id or snapshot.week_start != start.isoformat()):
        raise AppError("NOT_FOUND","报告版本不存在",404)
    revision=(previous.revision+1) if recalculate and previous else 1
    if recalculate and previous:key=f"{key}:revision:{revision}"
    if snapshot:
        check_personal_snapshot(db,actor,snapshot)
        data=dict(snapshot.data)
        data['tasks']=[personal_effort(task, subject.id) for task in data.get('tasks', [])]
    else:
        data=summary(db,principal_for_user(subject),{'team_id':team_id,'start':start.isoformat(),'end':end,'personal_user_id':subject.id,'personal_project_ids':projects})
        data['filters']={'team_id':team_id,'user_id':subject.id,'start':start.isoformat(),'end':end}
        active=[t for t in data['tasks'] if t['status'] not in ('draft','cancelled')]
        data['by_member']=[{'user_id':subject.id,'name':subject.name,'tasks':len(active),'accepted':data['totals']['accepted_in_period'],'actual_minutes':data['totals']['actual_minutes'],'planned_minutes':data['totals']['planned_minutes'],'blocked':data['totals']['blocked']}]
        data.update(report_type='personal',subject_user_id=subject.id,subject_user_name=subject.name,team_id=team_id,team_name=db.get(Team,team_id).name,week_start=start.isoformat(),cutoff=now(),snapshot=False)
        data['execution_scope']='weekly_executors_v1'
        data['_project_ids']=projects
        if generate:
            if refresh_reason and previous:
                from task_center.integrations.reporting import same_report_facts
                if same_report_facts(previous.data, data):
                    return personal_snapshot(db, actor, team_id, subject.id, week_start, snapshot_id=previous.id, with_details=with_details)
                data['recalculation_reason'] = refresh_reason
            snapshot=ReportSnapshot(revision=revision,supersedes_id=previous.id if recalculate and previous else None,snapshot_key=key,subject_user_id=subject.id,team_id=team_id,week_start=start.isoformat(),cutoff=data['cutoff'],data=dict(data),created_by=actor.id)
            db.add(snapshot);db.flush();db.commit()
    if snapshot:data.update(snapshot=True,snapshot_id=snapshot.id,cutoff=snapshot.cutoff,revision=snapshot.revision,supersedes_id=snapshot.supersedes_id,recalculation_reason=data.get('recalculation_reason', "日期推算投入显式重算" if snapshot.supersedes_id else ""))
    if actor.id != subject.id and any(t.get('attachments') or t.get('source_file_ids') or
                                      t.get('template_file_ids') or any(d.get('file_ids') for d in t.get('deliveries', []))
                                      for t in data['tasks']):
        from task_center.integrations.report_authorization import ReportAccess
        data = ReportAccess(db, actor, [data]).visible_materials(data)
    if with_details:
        weekly_members(data,start.isoformat(),end)
        member=data['members'][0]
        member.update(accepted=[t for t in data['tasks'] if t['status']=='accepted' and in_period(effective_completion_time(t),start.isoformat(),end)],blocked=data['blocked_tasks'],carryover=data['carryover'],next_week=data['next_week'])
        data=enrich_weekly_report(data)
    return {k:v for k,v in data.items() if not k.startswith('_')}


def deliver_subscription(db, subscription, week_start):
    from task_center.integrations.report_delivery import deliver_period
    deliver_period(db,subscription,week_start)


def check_personal_delivery(db,note,user):
    sub=db.get(ReportSubscription,note.subscription_id) if note.subscription_id else None
    snapshot=db.get(ReportSnapshot,note.snapshot_id) if note.snapshot_id else None
    owner=db.get(User,sub.owner_id) if sub else None
    if not sub or not sub.enabled or sub.report_type!='personal' or sub.cadence!='weekly' or not owner or owner.role=='viewer' or user.id not in sub.subject_user_ids or not snapshot or snapshot.cadence!=sub.cadence or snapshot.subject_user_id!=user.id or snapshot.team_id!=sub.team_id or note.team_id!=sub.team_id:
        raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED','个人周报订阅或报告主体已变化',403)
    try:
        check_personal_snapshot(db,principal_for_user(owner),snapshot)
        check_personal_snapshot(db,principal_for_user(user),snapshot)
    except AppError as exc:raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED','个人周报成员或订阅人授权已变化',403) from exc
