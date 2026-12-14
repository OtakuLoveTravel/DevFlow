"""本人或完整团队的当期快照。自动保存与定时投递共用版本，保存本身不发信。"""
from datetime import datetime

from sqlalchemy import case, select
from sqlalchemy.orm import Session

from task_center.core.errors import AppError
from task_center.core.security import Principal, principal_for_user
from task_center.integrations.daily_reporting import DailyScope
from task_center.integrations.records import Notification, ReportSnapshot, ReportSubscription
from task_center.integrations.report_delivery import REPORT_SNAPSHOT_LOCK
from task_center.integrations.reporting import SHANGHAI
from task_center.integrations.stage_reporting import period_bounds, stage_report
from task_center.models import User
from task_center.services import TaskService


def _subscription(db, owner, team, scope, cadence):
    """只汇总本人当前计划的最近一期，不修改调度状态，也不回传地址或错误正文。"""
    sub = ReportSubscription
    period = {'daily': sub.last_day, 'weekly': sub.last_week, 'monthly': sub.last_month}[cadence]
    # 换绑邮箱后的旧通知仍属于当前账号，按收件人身份定位，不用新邮箱匹配原地址。
    issue = (select(1).select_from(Notification)
             .join(ReportSnapshot, ReportSnapshot.id == Notification.snapshot_id)
             .where(Notification.subscription_id == sub.id, Notification.recipient_user_id == sub.owner_id,
                    Notification.team_id == sub.team_id, ReportSnapshot.team_id == sub.team_id,
                    ReportSnapshot.cadence == sub.cadence, ReportSnapshot.week_start == period,
                    ReportSnapshot.subject_user_id == (sub.owner_id if scope == 'personal' else None),
                    Notification.status.in_(('needs_attention', 'failed', 'uncertain', 'preview')))
             .correlate(sub).exists())
    status = case((sub.enabled.is_(True) & period.is_not(None) & issue, 'blocked'), else_=sub.status).label('status')
    row = db.execute(select(sub.enabled, status, sub.time, sub.weekday, sub.month_day).where(
        sub.self_service.is_(True), sub.owner_id == owner, sub.team_id == team,
        sub.report_type == scope, sub.cadence == cadence)).mappings().first()
    return dict(row) if row else None


def autosave_report(db: Session, actor: Principal, body: dict, *, daily: bool = False) -> dict:
    if set(body) - {'team_id', 'report_type', 'user_id', 'date', 'cadence'}:
        raise AppError('VALIDATION_ERROR', '自动保存只接受报告范围、周期和日期')
    scope, team, uid = body.get('report_type', 'personal'), body.get('team_id'), body.get('user_id')
    cadence = body.get('cadence', 'daily' if daily else 'weekly')
    if daily and cadence != 'daily':
        raise AppError('VALIDATION_ERROR', '日报周期不正确')
    if scope == 'personal' and uid is not None and uid != actor.id:
        raise AppError('FORBIDDEN', '代查其他成员报告时不能自动保存', 403)
    if actor.agent_id:
        raise AppError('FORBIDDEN', '只有登录用户可以自动保存报告', 403)

    with REPORT_SNAPSHOT_LOCK:
        # 等待中的请求可能跨越午夜或遇到撤权。获取锁后再校验身份与当前业务周期。
        TaskService(db, actor).write_lock()
        user = db.get(User, actor.id, populate_existing=True)
        if not user or not user.active or user.must_change_password or user.role == 'viewer':
            raise AppError('FORBIDDEN', '当前身份已失效，请重新登录', 403)
        actor = principal_for_user(user)
        today = datetime.now(SHANGHAI).date().isoformat()
        day = body.get('date', today)
        if daily:
            current = day == today
        else:
            current = period_bounds(cadence, day)[0] == period_bounds(cadence, today)[0]
        if not current:
            raise AppError('REPORT_PERIOD_CHANGED', '仅自动保存当期报告，请核对所选日期', 409)
        if daily:
            report = DailyScope(db, actor, team, scope, uid).report(day, generate=True, refresh=True)
        else:
            try:
                report = stage_report(db, actor, team, scope, cadence, uid, day, generate=True, refresh=True,
                                      refresh_reason='自动保存，按最新工作记录生成')
            except AppError as exc:
                if scope != 'team' or exc.code != 'SNAPSHOT_SCOPE_INCOMPLETE':
                    raise
                # 有限管理权限只能预览项目交集。不得用历史全队快照代替或保存部分内容。
                report = stage_report(db, actor, team, scope, cadence, uid, day)
        db.commit()
    return dict(report, subscription=_subscription(db, actor.id, team, scope, cadence) if report['snapshot'] else None)
