"""按报告主体隔离周报、授权范围与持久邮件队列。"""
from datetime import date, datetime, timedelta
from copy import deepcopy
import hashlib
from sqlalchemy import select
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.models import User, Team, TeamMember, ProjectTeam, ProjectMember, Task, File
from task_center.integrations.records import ReportSnapshot, ReportSubscription, Notification, now
from task_center.integrations.reporting import summary, SHANGHAI, in_period, effective_completion_time, display_time, enrich_weekly_report


def personal_scope(db, actor, team_id, user_id):
    """返回交集；项目负责人不能借团队选择读取其他项目成员隐私。"""
    owner=db.get(User,actor.id,populate_existing=True)
    subject=db.get(User,user_id,populate_existing=True)
    team=db.get(Team,team_id)
    if not owner or not owner.active or not subject or not subject.active or not team:
        raise AppError('FORBIDDEN','报告身份或团队已不可用',403)
    membership=db.scalar(select(TeamMember.id).where(TeamMember.team_id==team_id,TeamMember.user_id==user_id))
    if not membership and team.manager_id!=user_id:
        raise AppError('FORBIDDEN','报告成员不属于所选团队',403)
    team_projects=set(db.scalars(select(ProjectTeam.project_id).where(ProjectTeam.team_id==team_id)))
    subject_projects=set(db.scalars(select(ProjectMember.project_id).where(ProjectMember.user_id==user_id)))
    projects=team_projects & subject_projects
    if owner.role=='admin' or actor.id==user_id:return subject,sorted(projects)
    team_manager=team.manager_id==actor.id or bool(db.scalar(select(TeamMember.id).where(TeamMember.team_id==team_id,TeamMember.user_id==actor.id,TeamMember.role.in_(['manager','supervisor']))))
    roles={p.project_id:p.role for p in db.scalars(select(ProjectMember).where(ProjectMember.user_id==actor.id))}
    permitted={pid for pid in projects if roles.get(pid)=='manager' or (team_manager and pid in roles)}
    if not permitted:raise AppError('FORBIDDEN','仅可管理本人或授权团队项目成员的个人周报',403)
    return subject,sorted(permitted)


def check_personal_snapshot(db, actor, snapshot):
    from task_center.services import TaskService
    subject,projects=personal_scope(db,actor,snapshot.team_id,snapshot.subject_user_id)
    subject_svc=TaskService(db,principal_for_user(subject))
    captured=snapshot.data.get('_project_ids',[])
    if not set(captured).issubset(projects):raise AppError('SNAPSHOT_SCOPE_CHANGED','个人周报项目授权已变化',403)
    for item in snapshot.data.get('tasks',[]):
        task=db.get(Task,item['id'])
        if not task or task.project_id not in projects or task.owner_team_id!=snapshot.team_id or not subject_svc.can_access(task):raise AppError('SNAPSHOT_SCOPE_CHANGED','个人周报任务授权已变化',403)
        for attachment in item.get('attachments',[]):
            file=db.get(File,attachment['id'])
            if not file or not subject_svc.file_access(file):raise AppError('SNAPSHOT_SCOPE_CHANGED','个人周报附件授权已变化',403)
    for work in snapshot.data.get('worklogs',[]):
        task=db.get(Task,work['task_id'])
        if not task or task.project_id not in projects or task.owner_team_id!=snapshot.team_id:raise AppError('SNAPSHOT_SCOPE_CHANGED','个人周报工时授权已变化',403)
    return subject


def personal_snapshot(db, actor, team_id, user_id=None, week_start=None, generate=False, recalculate=False, snapshot_id=None):
    from task_center.extended import weekly_members
    subject,projects=personal_scope(db,actor,team_id,user_id or actor.id)
    try:
        start=date.fromisoformat(week_start) if week_start else datetime.now(SHANGHAI).date()
        start-=timedelta(days=start.weekday())
    except (ValueError,TypeError):raise AppError('VALIDATION_ERROR','周起始日期不正确')
    end=(start+timedelta(days=7)).isoformat()
    scope_key=hashlib.sha256(','.join(projects).encode()).hexdigest()[:16]
    key=f'personal:{team_id}:{subject.id}:{start.isoformat()}:{scope_key}'
    from task_center.effort import latest_snapshot
    previous=latest_snapshot(db,key)
    snapshot=db.get(ReportSnapshot,snapshot_id) if snapshot_id else (None if recalculate else previous)
    if snapshot_id and (not snapshot or snapshot.snapshot_key.split(":revision:")[0]!=key):raise AppError("NOT_FOUND","报告版本不存在",404)
    revision=(previous.revision+1) if recalculate and previous else 1
    if recalculate and previous:key=f"{key}:revision:{revision}"
    if snapshot:
        check_personal_snapshot(db,actor,snapshot)
        data=deepcopy(snapshot.data)
    else:
        data=summary(db,principal_for_user(subject),{'team_id':team_id,'start':start.isoformat(),'end':end,'personal_user_id':subject.id,'personal_project_ids':projects})
        data['filters']={'team_id':team_id,'user_id':subject.id,'start':start.isoformat(),'end':end}
        active=[t for t in data['tasks'] if t['status'] not in ('draft','cancelled')]
        data['by_member']=[{'user_id':subject.id,'name':subject.name,'tasks':len(active),'accepted':data['totals']['accepted_in_period'],'actual_minutes':data['totals']['actual_minutes'],'planned_minutes':data['totals']['planned_minutes'],'blocked':data['totals']['blocked']}]
        data.update(report_type='personal',subject_user_id=subject.id,subject_user_name=subject.name,team_id=team_id,team_name=db.get(Team,team_id).name,week_start=start.isoformat(),cutoff=now(),snapshot=False)
        weekly_members(data,start.isoformat(),end)
        member=data['members'][0]
        member.update(accepted=[t for t in data['tasks'] if t['status']=='accepted' and in_period(effective_completion_time(t),start.isoformat(),end)],blocked=data['blocked_tasks'],carryover=data['carryover'],next_week=data['next_week'])
        data['_project_ids']=projects
        if generate:
            snapshot=ReportSnapshot(revision=revision,supersedes_id=previous.id if recalculate and previous else None,snapshot_key=key,subject_user_id=subject.id,team_id=team_id,week_start=start.isoformat(),cutoff=data['cutoff'],data=deepcopy(data),created_by=actor.id)
            db.add(snapshot);db.flush();db.commit()
    if snapshot:data.update(snapshot=True,snapshot_id=snapshot.id,cutoff=snapshot.cutoff,revision=snapshot.revision,supersedes_id=snapshot.supersedes_id,recalculation_reason="日期推算投入显式重算" if snapshot.supersedes_id else "")
    data=enrich_weekly_report(data)
    return {k:v for k,v in data.items() if not k.startswith('_')}


def deliver_subscription(db, subscription, week_start):
    from task_center.integrations.mail import route_account
    owner=db.get(User,subscription.owner_id)
    if not subscription.enabled or not owner or not owner.active:raise AppError('FORBIDDEN','订阅已停用或订阅人身份失效',403)
    actor=principal_for_user(owner)
    # Validate the whole selection before capturing any personal data.
    subjects=[personal_scope(db,actor,subscription.team_id,ident)[0] for ident in subscription.subject_user_ids]
    errors=[]
    for subject in subjects:
        report=personal_snapshot(db,actor,subscription.team_id,subject.id,week_start,True)
        key=f'personal:{subscription.id}:{subject.id}:{report["week_start"]}'
        existing=db.scalar(select(Notification).where(Notification.dedupe_key==key))
        account=route_account(db,team_id=subscription.team_id)
        reason=''
        if not subject.email:reason='报告成员尚未配置收件邮箱'
        elif not subject.email_verified:reason='报告成员收件邮箱未验证'
        elif not account or account.status!='active' or not account.verified_at:reason='发信邮箱未配置或未验证'
        if existing:
            if existing.status=='needs_attention':
                existing.recipient=subject.email or '';existing.account_id=account.id if account else None
                existing.error=reason;existing.status='needs_attention' if reason else 'pending'
            if existing.status in ('preview','needs_attention','failed','uncertain'):errors.append(existing.error)
            continue
        totals=report['totals']
        body=f"成员：{subject.name}\n周起始：{report['week_start']}\n快照截止：{display_time(report['cutoff'])}\n本周验收：{totals['accepted_in_period']}\n实际工时：{totals['actual_minutes']} 分钟\n受阻：{totals['blocked']}\n请登录任务中心查看本人完整周报。"
        db.add(Notification(dedupe_key=key,team_id=subscription.team_id,subscription_id=subscription.id,snapshot_id=report['snapshot_id'],recipient=subject.email or '',recipient_user_id=subject.id,account_id=account.id if account else None,subject=f"{subject.name} 个人周报 {report['week_start']}",body=body,status='needs_attention' if reason else 'pending',error=reason))
        if reason:errors.append(f'{subject.name}：{reason}')
    subscription.last_error='；'.join(errors)
    subscription.status='blocked' if errors else 'active'
    db.commit()


def check_personal_delivery(db,note,user):
    sub=db.get(ReportSubscription,note.subscription_id) if note.subscription_id else None
    snapshot=db.get(ReportSnapshot,note.snapshot_id) if note.snapshot_id else None
    owner=db.get(User,sub.owner_id) if sub else None
    if not sub or not sub.enabled or sub.report_type!='personal' or not owner or not owner.active or user.id not in sub.subject_user_ids or not snapshot or snapshot.subject_user_id!=user.id or snapshot.team_id!=sub.team_id or note.team_id!=sub.team_id:
        raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED','个人周报订阅或报告主体已变化',403)
    try:
        check_personal_snapshot(db,principal_for_user(owner),snapshot)
        check_personal_snapshot(db,principal_for_user(user),snapshot)
    except AppError as exc:raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED','个人周报成员或订阅人授权已变化',403) from exc
