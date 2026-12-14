"""报告订阅与个人周报、日报 REST 适配。"""
import re

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import Principal, get_principal
from task_center.integrations.daily_reporting import DailyScope
from task_center.integrations.personal_reporting import personal_scope, personal_snapshot
from task_center.integrations.records import ReportSubscription, ReportSnapshot, Notification
from task_center.integrations.report_autosave import autosave_report
from task_center.integrations.report_delivery import REPORT_SNAPSHOT_LOCK, retryable_report, self_recipient, sender_issue, team_recipient
from task_center.integrations.reporting import build_excel, build_word
from task_center.models import Team, TeamMember, User
from task_center.services import TaskService, serialize

router = APIRouter()

_SELF_FIELDS = {'self_service', 'team_id', 'report_type', 'cadence', 'weekday', 'month_day', 'time', 'enabled'}


def _validate_mode(body: dict, row: ReportSubscription | None = None) -> bool:
    mode = body.get('self_service', row.self_service if row else body.get('cadence') == 'monthly')
    if type(mode) is not bool:
        raise AppError('VALIDATION_ERROR', '订阅方式不正确')
    if row and mode != row.self_service:
        raise AppError('FORBIDDEN', '不能更改订阅的创建方式', 403)
    if mode and set(body) - _SELF_FIELDS:
        raise AppError('FORBIDDEN', '本人订阅不能指定报告成员、订阅人或收件地址', 403)
    if 'owner_id' in body:
        raise AppError('FORBIDDEN', '不能指定订阅人', 403)
    return mode


def _values(db: Session, actor: Principal, body: dict, self_service: bool) -> dict:
    team_id = body.get('team_id')
    if not isinstance(team_id, str) or not team_id:
        raise AppError('VALIDATION_ERROR', '请选择团队')
    report_type = body.get('report_type', 'team' if 'recipients' in body else 'personal')
    if report_type not in ('personal', 'team'):
        raise AppError('VALIDATION_ERROR', '报告类型不正确')
    cadence = body.get('cadence', 'weekly')
    if cadence not in ('daily', 'weekly', 'monthly'):
        raise AppError('VALIDATION_ERROR', '请选择日报、周报或月报')
    if cadence == 'monthly' and not self_service:
        raise AppError('FORBIDDEN', '月报请由本人订阅', 403)
    weekday, month_day = body.get('weekday', 4), body.get('month_day', 0)
    time, enabled = body.get('time', '17:30'), body.get('enabled', True)
    if (type(weekday) is not int or not 0 <= weekday <= 6
            or type(month_day) is not int or not 0 <= month_day <= 31
            or not isinstance(time, str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', time)
            or type(enabled) is not bool):
        raise AppError('VALIDATION_ERROR', '请检查发送日期、时间及启用状态，月报可选 1 至 31 日或月末')
    values = dict(self_service=self_service, cadence=cadence, team_id=team_id, report_type=report_type,
                  weekday=weekday, month_day=month_day, time=time, enabled=enabled)
    if self_service:
        self_recipient(db, actor.id, team_id, report_type)
        return dict(values, subject_user_ids=[actor.id] if report_type == 'personal' else [], recipients=[])

    # 旧版日、周报接口仍按原有的成员交集与团队主管权限维护代设订阅。
    recipients = body.get('recipients', [])
    if not isinstance(recipients, list) or any(
            not isinstance(r, str) or not re.fullmatch(r'[^@\s]+@[^@\s]+', r) for r in recipients):
        raise AppError('VALIDATION_ERROR', '收件人须为邮箱地址数组')
    if report_type == 'personal':
        if recipients:
            raise AppError('FORBIDDEN', '个人报告只能投递给报告成员本人的已验证邮箱', 403)
        subjects = body.get('subject_user_ids', [actor.id])
        if not isinstance(subjects, list) or not 1 <= len(subjects) <= 500 or any(
                not isinstance(u, str) or not u for u in subjects):
            raise AppError('VALIDATION_ERROR', '请选择报告成员（最多500人）')
        subjects = list(dict.fromkeys(subjects))
        for ident in subjects:
            personal_scope(db, actor, team_id, ident)
    else:
        from task_center.extended import _manager_team
        team = _manager_team(db, actor, team_id)
        subjects = []
        if 'recipients' not in body:
            manager = db.get(User, team.manager_id)
            if not manager or not manager.email:
                raise AppError('VALIDATION_ERROR', '团队负责人未配置邮箱，请指定主管收件地址')
            recipients = [manager.email]
        for address in recipients:
            team_recipient(db, team, address)
    return dict(values, subject_user_ids=subjects, recipients=recipients)


def _can_manage(db: Session, actor: Principal, row: ReportSubscription) -> bool:
    if actor.role == 'viewer':
        return False
    if row.self_service:
        # 本人撤权或换绑邮箱后仍可暂停，重新开启时重新核对权限。
        return row.owner_id == actor.id
    if actor.role == 'admin':
        return True
    try:
        if row.report_type == 'personal':
            for ident in row.subject_user_ids:
                if ident == actor.id and row.owner_id != actor.id:
                    return False
                personal_scope(db, actor, row.team_id, ident)
        else:
            from task_center.extended import _manager_team
            _manager_team(db, actor, row.team_id)
        return True
    except AppError:
        return False


@router.get('/report-subscriptions/options')
def subscription_options(db=Depends(get_db), actor=Depends(get_principal)) -> dict:
    from task_center.extended import _manager_team, require_complete_team_scope

    if actor.role == 'viewer':
        return {'personal_team_ids': [], 'team_ids': []}
    memberships = select(TeamMember.team_id).where(TeamMember.user_id == actor.id)
    personal = list(db.scalars(select(Team.id).where(
        (Team.manager_id == actor.id) | Team.id.in_(memberships)).order_by(Team.id)))
    teams = []
    if actor.role in ('admin', 'manager'):
        candidates = db.scalars(select(Team.id).order_by(Team.id)) if actor.role == 'admin' else personal
        for ident in candidates:
            try:
                _manager_team(db, actor, ident)
                require_complete_team_scope(db, actor, ident)
            except AppError:
                continue
            teams.append(ident)
    return {'personal_team_ids': personal, 'team_ids': teams}


@router.get('/report-subscriptions')
def list_subscriptions(db=Depends(get_db),actor=Depends(get_principal)) -> list[dict]:
    rows = {s.id:dict(serialize(s), deliveries=[]) for s in db.scalars(select(ReportSubscription)) if _can_manage(db,actor,s)}
    if not rows:
        return []
    # 不返回报告正文或其他期次的收件地址。一次查询读取最近一期的逐人状态。
    stmt = (select(Notification.subscription_id, Notification.id, Notification.status, Notification.error,
                   Notification.recipient_user_id, Notification.sent_at, Notification.locked_until,
                   ReportSnapshot.week_start.label('period'), ReportSnapshot.subject_user_id, Notification.recipient,
                   User.email.label('current_email'), User.email_verified)
            .join(ReportSnapshot, ReportSnapshot.id == Notification.snapshot_id)
            .join(ReportSubscription, ReportSubscription.id == Notification.subscription_id)
            .join(User, User.id == Notification.recipient_user_id)
            .where(Notification.subscription_id.in_(rows),
                   Notification.team_id == ReportSubscription.team_id,
                   ReportSubscription.team_id == ReportSnapshot.team_id,
                   ReportSubscription.cadence == ReportSnapshot.cadence,
                   ReportSnapshot.week_start == func.coalesce(ReportSubscription.last_month,
                                                               ReportSubscription.last_day, ReportSubscription.last_week)))
    for item in db.execute(stmt).mappings():
        row = rows[item['subscription_id']]
        # 订阅可在同一期切换类型、主体或收件人。旧投递的 ID、状态也受当前范围限制。
        if row['report_type'] == 'personal':
            if item['subject_user_id'] != item['recipient_user_id'] or item['subject_user_id'] not in row['subject_user_ids']:
                continue
        elif item['subject_user_id'] is not None:
            continue
        elif row['self_service']:
            if item['recipient_user_id'] != actor.id:
                continue
        elif item['recipient'] not in row['recipients'] or item['current_email'] != item['recipient']:
            continue
        delivery = {key: item[key] for key in (
            'subscription_id', 'id', 'status', 'error', 'recipient_user_id', 'sent_at', 'period')}
        if row['self_service']:
            delivery['can_retry'] = bool(
                row['enabled'] and item['email_verified'] and item['current_email']
                and item['current_email'].lower() == item['recipient'].lower()
                and retryable_report(item['status'], item['sent_at'], item['locked_until']))
        row['deliveries'].append(delivery)
    return list(rows.values())


def _existing(db: Session, actor: Principal, values: dict, row: ReportSubscription | None = None) -> ReportSubscription | None:
    if not values['self_service']:
        return None
    other = db.scalar(select(ReportSubscription).filter_by(
        self_service=True, owner_id=actor.id, team_id=values['team_id'],
        report_type=values['report_type'], cadence=values['cadence']))
    if not other or other == row:
        return None
    if row or any(getattr(other, key) != value for key, value in values.items()):
        raise AppError('SUBSCRIPTION_EXISTS', '已有相同团队、类型及周期的本人订阅，请编辑原订阅', 409)
    return other


def _save(db: Session, row: ReportSubscription) -> dict:
    row.last_error = sender_issue(db, row.team_id) if row.self_service and row.enabled else ''
    row.status = 'blocked' if row.last_error else ('active' if row.enabled else 'disabled')
    db.add(row)
    db.commit()
    return serialize(row)


@router.post('/report-subscriptions')
def add_subscription(body: dict, db=Depends(get_db), actor=Depends(get_principal)) -> dict:
    if actor.role == 'viewer':
        raise AppError('FORBIDDEN', '只读成员无权管理订阅', 403)
    mode = _validate_mode(body)
    if mode:
        TaskService(db, actor).write_lock()
    values = _values(db, actor, body, mode)
    existing = _existing(db, actor, values)
    if existing:
        db.commit()
        return serialize(existing)
    return _save(db, ReportSubscription(owner_id=actor.id, **values))


@router.patch('/report-subscriptions/{subscription_id}')
def change_subscription(subscription_id: str, body: dict, db=Depends(get_db), actor=Depends(get_principal)) -> dict:
    TaskService(db, actor).write_lock()
    row = db.get(ReportSubscription, subscription_id, populate_existing=True)
    if not row or not _can_manage(db, actor, row):
        raise AppError('NOT_FOUND', '未找到可管理的订阅', 404)
    mode = _validate_mode(body, row)
    if set(body) == {'enabled'} and body['enabled'] is False:
        row.enabled, row.status = False, 'disabled'
        db.commit()
        return serialize(row)
    merged = dict(serialize(row), **body)
    if merged['report_type'] != row.report_type:
        if merged['report_type'] == 'personal' and 'recipients' not in body:
            merged['recipients'] = []
        elif merged['report_type'] == 'team' and 'recipients' not in body:
            merged.pop('recipients')
    values = _values(db, actor, merged, mode)
    _existing(db, actor, values, row)
    scope_changed = any(getattr(row, key) != values[key] for key in (
        'team_id', 'subject_user_ids', 'report_type', 'cadence', 'recipients'))
    if scope_changed or (not row.enabled and values['enabled']):
        from task_center import extended
        row.resumed_on = extended.datetime.now(extended.SHANGHAI).date().isoformat()
    if scope_changed:
        row.last_week = row.last_day = row.last_month = None
    for key, value in values.items():
        setattr(row, key, value)
    return _save(db, row)


@router.get('/reports/personal')
def get_personal(team_id:str,user_id:str|None=None,week_start:str|None=None,snapshot_id:str|None=None,db=Depends(get_db),actor=Depends(get_principal)):
    return personal_snapshot(db,actor,team_id,user_id,week_start,snapshot_id=snapshot_id)


@router.post('/reports/personal/generate')
def generate_personal(body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    if not isinstance(body.get('team_id'),str):raise AppError('VALIDATION_ERROR','请选择团队')
    if body.get('user_id') is not None and not isinstance(body['user_id'],str):raise AppError('VALIDATION_ERROR','成员格式不正确')
    with REPORT_SNAPSHOT_LOCK:
        return personal_snapshot(db,actor,body['team_id'],body.get('user_id'),body.get('week_start'),True)


@router.get('/reports/personal/export')
def export_personal(team_id:str,user_id:str|None=None,week_start:str|None=None,format:str='xlsx',db=Depends(get_db),
                    actor=Depends(get_principal),snapshot_id:str|None=None) -> Response:
    if format not in ('xlsx','docx'):raise AppError('VALIDATION_ERROR','周报只支持 Word 或 Excel 导出')
    report=personal_snapshot(db,actor,team_id,user_id,week_start,snapshot_id=snapshot_id)
    if not report.get('snapshot'):raise AppError('SNAPSHOT_NOT_FOUND','请先生成固定个人周报快照',404)
    content=build_excel(report) if format=='xlsx' else build_word(report)
    mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if format=='xlsx' else 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    return Response(content,media_type=mime,headers={'Content-Disposition':f'attachment; filename="personal-{report["week_start"]}.{format}"','X-Content-Type-Options':'nosniff'})


@router.get('/reports/personal/history')
def personal_history(team_id:str,user_id:str|None=None,db=Depends(get_db),actor=Depends(get_principal)):
    from task_center.core.security import principal_for_user
    from task_center.integrations.report_authorization import ReportAccess, history_rows

    subject, projects = personal_scope(db, actor, team_id, user_id or actor.id)
    snapshots = history_rows(db, team_id, subject.id, 'weekly')
    if not snapshots:
        return []
    access = ReportAccess(db, principal_for_user(subject), (s.data for s in snapshots))
    projects = set(projects)
    result = []
    for snapshot in snapshots:
        try:
            access.check_personal(snapshot, projects)
        except AppError:
            continue
        name = snapshot.data['subject_user_name'] if snapshot.data['_has_subject_name'] else subject.name
        result.append(dict(snapshot_id=snapshot.id, week_start=snapshot.week_start, cutoff=snapshot.cutoff,
                           subject_user_id=subject.id, subject_user_name=name,
                           report_type='personal', revision=snapshot.revision, supersedes_id=snapshot.supersedes_id))
    return result


@router.get('/reports/daily')
def get_daily(team_id: str, date: str | None = None, report_type: str = 'personal', user_id: str | None = None,
              snapshot_id: str | None = None, db=Depends(get_db), actor=Depends(get_principal)) -> dict:
    return DailyScope(db, actor, team_id, report_type, user_id).report(date, snapshot_id)


@router.post('/reports/daily/generate')
def generate_daily(body: dict, db=Depends(get_db), actor=Depends(get_principal)) -> dict:
    with REPORT_SNAPSHOT_LOCK:
        scope = DailyScope(db, actor, body.get('team_id'), body.get('report_type', 'personal'), body.get('user_id'))
        report = scope.report(body.get('date'), generate=True)
        db.commit()
    return report


@router.post('/reports/daily/autosave')
def autosave_daily(body: dict, db=Depends(get_db), actor=Depends(get_principal)) -> dict:
    return autosave_report(db, actor, body, daily=True)


@router.get('/reports/daily/history')
def daily_history(team_id: str, report_type: str = 'personal', user_id: str | None = None,
                  db=Depends(get_db), actor=Depends(get_principal)) -> list[dict]:
    return DailyScope(db, actor, team_id, report_type, user_id).history()
