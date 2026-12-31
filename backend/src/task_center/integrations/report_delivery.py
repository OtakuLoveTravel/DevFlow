"""日报、周报与月报共用投递链路。快照生成、邮件入队和 SMTP 结果分别记录。"""
from calendar import monthrange
from collections.abc import Iterator
from datetime import date, datetime, timedelta
import os
import re
from threading import RLock
from urllib.parse import urlencode

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from task_center.core.errors import AppError
from task_center.core.security import Principal, principal_for_user
from task_center.integrations.daily_reporting import DailyScope, render_daily_email
from task_center.integrations.mail import check_account_route, check_recipient_scope, route_account
from task_center.integrations.personal_reporting import check_personal_snapshot, personal_scope
from task_center.integrations.records import Notification, ReportSnapshot, ReportSubscription
from task_center.integrations.reporting import SHANGHAI
from task_center.models import Team, TeamMember, User
from task_center.services import TaskService

# 自动保存和订阅共用此锁。周月报快照和通知可能分两次提交，需串行核对同一期的版本。
REPORT_SNAPSHOT_LOCK = RLock()


def retryable_report(status: str, sent_at: str | None, locked_until: str | None) -> bool:
    return status in ('needs_attention', 'preview', 'failed') and not sent_at and not locked_until


def verified_address(user: User) -> bool:
    return bool(user and user.email_verified and user.email
                and re.fullmatch(r'[^@\s,;<>]+@[^@\s,;<>]+', user.email)
                and not user.email.lower().endswith('.local'))


def self_recipient(db: Session, owner_id: str, team_id: str, report_type: str) -> User:
    """本人订阅不保存邮箱副本，订阅和调度都通过当前账号身份确定唯一收件人。"""
    from task_center.extended import _manager_team, require_complete_team_scope

    owner = db.get(User, owner_id, populate_existing=True)
    if not owner or owner.role == 'viewer':
        raise AppError('FORBIDDEN', '当前账号无订阅权限', 403)
    actor = principal_for_user(owner)
    if report_type == 'personal':
        personal_scope(db, actor, team_id, owner.id)
    else:
        _manager_team(db, actor, team_id)
        require_complete_team_scope(db, actor, team_id)
    if not verified_address(owner):
        raise AppError('RECIPIENT_UNVERIFIED', '请先在系统设置中验证本人的收件邮箱，演示地址不能接收邮件')
    return owner


def sender_issue(db: Session, team_id: str) -> str:
    try:
        check_account_route(db, route_account(db, team_id=team_id), team_id)
    except AppError as exc:
        return f'团队发信邮箱不可用，{exc.message}'
    return ''


def team_recipient(db: Session, team: Team, address: str) -> User:
    user = db.scalar(select(User).filter_by(email=address))
    if not user:
        raise AppError('RECIPIENT_UNVERIFIED', '团队报告收件人必须是已登记的成员')
    if user.role == 'viewer':
        raise AppError('FORBIDDEN', '团队报告仅可发送给对应主管', 403)
    if user.id != team.manager_id and not db.scalar(select(TeamMember.id).where(
            TeamMember.team_id == team.id, TeamMember.user_id == user.id, TeamMember.role.in_(('manager', 'supervisor')))):
        raise AppError('FORBIDDEN', '团队报告仅可发送给对应主管', 403)
    return user


def _next_period(period: date, cadence: str) -> date:
    if cadence == 'monthly':
        return period + timedelta(days=monthrange(period.year, period.month)[1])
    return period + timedelta(days=1 if cadence == 'daily' else 7)


def due_periods(sub: ReportSubscription, current: datetime) -> Iterator[str]:
    """北京时间。月报按当月首日标识，短月取月末，停机补齐，跳过暂停期间。"""
    cadence = sub.cadence
    created = datetime.fromisoformat(sub.created_at)
    start = created.astimezone(SHANGHAI).date() if created.tzinfo else created.date()
    if sub.resumed_on:
        start = max(start, date.fromisoformat(sub.resumed_on))
    if cadence == 'monthly':
        first, last = start.replace(day=1), sub.last_month
    elif cadence == 'weekly':
        first, last = start - timedelta(days=start.weekday()), sub.last_week
    elif cadence == 'daily':
        first, last = start, sub.last_day
    else:
        raise AppError('VALIDATION_ERROR', '报告周期不正确')
    if last:
        previous = date.fromisoformat(last)
        first = max(first, previous if sub.status == 'blocked' else _next_period(previous, cadence))
    clock = datetime.strptime(sub.time, '%H:%M').time()
    period = first
    for _ in range(53):
        if cadence == 'monthly':
            end = monthrange(period.year, period.month)[1]
            run_date = period.replace(day=min(sub.month_day or end, end))
        elif cadence == 'weekly':
            run_date = period + timedelta(days=sub.weekday)
        else:
            run_date = period
        if datetime.combine(run_date, clock, tzinfo=SHANGHAI) > current:
            break
        # 存量周报首次运行仍沿用“补齐本周”的规则。
        initial_week = cadence == 'weekly' and not sub.self_service and not sub.resumed_on
        if (run_date >= start or initial_week) and (cadence != 'daily' or run_date.weekday() < 5):
            yield period.isoformat()
        period = _next_period(period, cadence)


def _report_params(snapshot):
    params = dict(team_id=snapshot.team_id, report_type='personal' if snapshot.subject_user_id else 'team',
                  cadence=snapshot.cadence, date=snapshot.week_start, snapshot_id=snapshot.id)
    if snapshot.subject_user_id:
        params['user_id'] = snapshot.subject_user_id
    return params


def _report_links(params, english):
    from task_center.agent_subscription import public_base

    try:
        base = public_base() if os.getenv('TASK_CENTER_PUBLIC_URL') else None
    except (AppError, ValueError):
        base = None
    if not base:
        return []
    query = urlencode(params)
    return [('Sign in to view this report' if english else '登录后查看本期报告', f'{base}/reports?{query}'),
            ('Download Word report' if english else '下载 Word 分析报告',
             f'{base}/api/v1/reports/stage/export?{query}&format=docx')]


def _report_html(content, links):
    """邮件和 Word 共享标题、摘要和项目条目。报告文字只能作为文本插入。"""
    from html import escape

    parts = ['<div style="max-width:720px;margin:auto;font:15px/1.7 Arial,sans-serif;color:#20252b">',
             f'<h1 style="font-size:24px;text-align:center;margin-bottom:0">{escape(content["title"])}</h1>',
             f'<p style="text-align:center;color:#596572">{escape(content["period"])}</p>',
             f'<p><strong>{escape(content["summary_label"])}</strong>　{escape(content["summary"])}</p>']
    if content.get('progress'):
        parts.append(f'<p>{escape(content["progress"])}</p>')
    for key, label in content['headings'].items():
        parts.append(f'<h2 style="font-size:19px;border-bottom:1px solid #dde3e8">{escape(label)}</h2>')
        groups = content['sections'][key]
        if not groups:
            parts.append(f'<p>{escape(content["empty"])}</p>')
        for index, group in enumerate(groups, 1):
            parts.append(f'<h3 style="font-size:16px;margin-bottom:0">{index}. {escape(group["project_name"])}</h3>')
            parts.append('<ul style="margin-top:4px;padding-left:22px">')
            parts.extend(f'<li>{escape(point)}</li>' for point in group['points'])
            parts.append('</ul>')
    if roles := content.get('contributions'):
        parts.append(f'<h2 style="font-size:19px">{escape(roles["title"])}</h2>')
        parts.append('<table style="width:100%;text-align:left"><tr>')
        parts.extend(f'<th>{escape(label)}</th>' for label in roles['headings'])
        parts.append('</tr>')
        for row in roles['rows']:
            parts.append('<tr>'+''.join(f'<td>{escape(str(value))}</td>' for value in row)+'</tr>')
        parts.append('</table>')
        for name, detail in roles['records']:
            parts.append(f'<p>{escape(roles["headings"][3])} · {escape(name)} · {escape(detail)}</p>')
        parts.append(f'<p>{escape(roles["note"])}</p>')
    parts.append(f'<p style="font-size:13px;color:#596572">{escape(content["note"])}</p>')
    parts.extend(f'<p><a href="{escape(url)}">{escape(label)}</a></p>' for label, url in links)
    return ''.join(parts) + '</div>'


def report_document(snapshot: ReportSnapshot, locale: str):
    """只使用出箱复核通过的快照生成附件和 HTML，不读取当前任务。"""
    from task_center.integrations.mail import ReportDocument
    from task_center.integrations.stage_content import compose_stage
    from task_center.integrations.stage_exports import document_content, word_document
    from task_center.integrations.stage_reporting import period_bounds

    params = _report_params(snapshot)
    data = dict(snapshot.data, **params, week_start=snapshot.week_start, cutoff=snapshot.cutoff,
                subject_user_id=snapshot.subject_user_id, snapshot=True)
    if snapshot.cadence == 'weekly':
        data['start'], data['end'], data['next_end'] = period_bounds('weekly', snapshot.week_start)
        if 'stage' not in data:
            data['stage'] = compose_stage(data)
    english = locale == 'en-US'
    content = document_content(data, locale)
    filename = f"{params['report_type']}-{snapshot.cadence}-{snapshot.week_start}.docx"
    return ReportDocument(filename, word_document(content, english), _report_html(content, _report_links(params, english)))


def report_email(snapshot: ReportSnapshot, locale: str = 'zh-CN') -> str:
    """纯文本预览与登录后打开的报告均绑定到同一份获准快照。"""
    from task_center.integrations.stage_reporting import render_stage_email

    params = _report_params(snapshot)
    data = dict(snapshot.data, **params, week_start=snapshot.week_start, cutoff=snapshot.cutoff,
                subject_user_id=snapshot.subject_user_id, snapshot=True)
    english = locale == 'en-US'
    if snapshot.cadence == 'daily':
        body = render_daily_email(data, locale)
    elif english:
        from task_center.integrations.stage_english import english_stage_email
        body = english_stage_email(data)
    else:
        body = render_stage_email(data)
    links = _report_links(params, english)
    if not links:
        if english:
            return body + '\n\nSign in to DevFlow and open Reports to view this snapshot.'
        return body + '\n\n请登录任务中心，在报告中心查看本期快照。'
    return body + '\n\n' + '\n'.join(f'{label}\n{url}' for label, url in links)


def _period_notice(db: Session, sub: ReportSubscription, user: User, period: str) -> Notification | None:
    """项目范围变化或手工重算可产生新版。同一人、团队、类型、周期以首次投递版本为准。"""
    candidate = db.scalar(
        select(Notification).join(ReportSnapshot, ReportSnapshot.id == Notification.snapshot_id)
        .where(Notification.recipient_user_id == user.id, Notification.team_id == sub.team_id,
               ReportSnapshot.team_id == sub.team_id, ReportSnapshot.cadence == sub.cadence,
               ReportSnapshot.subject_user_id == (user.id if sub.report_type == 'personal' else None),
               ReportSnapshot.week_start == period)
        .order_by(Notification.created_at, Notification.id).limit(1))
    if not candidate and sub.cadence == 'weekly' and sub.report_type == 'team':
        # 最早的手工团队周报尚未保存 snapshot_id。
        candidate = db.scalar(select(Notification).filter_by(
            dedupe_key=f'weekly:{sub.team_id}:{period}:{user.email.lower()}', recipient_user_id=user.id))
    if not candidate and period == (sub.last_month or sub.last_week or sub.last_day):
        # 已有指针的通知丢失快照后不能退化成首投，否则可能重发结果未知的邮件。
        detached = db.scalar(
            select(Notification.id).outerjoin(ReportSnapshot, ReportSnapshot.id == Notification.snapshot_id)
            .where(Notification.subscription_id == sub.id, Notification.recipient_user_id == user.id,
                   Notification.team_id == sub.team_id, ReportSnapshot.id.is_(None)).limit(1))
        if detached:
            raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED', '原投递的报告快照不可用，请核对投递结果', 403)
    return candidate


def _queue(db: Session, sub: ReportSubscription, user: User, report: dict, period: str) -> str:
    personal = sub.report_type == 'personal'
    if sub.cadence != 'weekly' or personal:
        prefix = 'personal' if sub.cadence == 'weekly' else sub.cadence
        key = f'{prefix}:{report["snapshot_id"]}:{user.id}'
    else:
        key = f'weekly:{sub.team_id}:{period}:{user.email.lower()}'
    note = db.scalar(select(Notification).filter_by(dedupe_key=key))
    if not note and sub.cadence == 'weekly':
        # 旧个人周报键含订阅 ID，旧团队周报键含邮箱。换绑邮箱不能导致重复投递。
        note = db.scalar(select(Notification).filter_by(
            snapshot_id=report['snapshot_id'], team_id=sub.team_id, recipient_user_id=user.id))
    if not note:
        prior = _period_notice(db, sub, user, period)
        if prior:
            return '' if prior.status == 'sent' else '本期已有其他版本的投递记录，请先核对'
    if note and (note.team_id != sub.team_id or note.recipient_user_id != user.id
                 or (note.snapshot_id and note.snapshot_id != report['snapshot_id'])):
        return '已有通知与当前报告范围不符，请核对'
    if note and note.subscription_id and note.subscription_id != sub.id and not sub.self_service and note.status != 'sent':
        previous = db.get(ReportSubscription, note.subscription_id)
        if previous and previous.self_service:
            return '本期已有本人投递记录，代设订阅不能接替'
    if note and note.subscription_id != sub.id and not note.attempts and note.status in ('pending', 'sending'):
        # 原订阅仍有效时保留本期复查，避免出箱前暂停原订阅导致所有副本都跳过本期。
        if note.status == 'sending':
            return '同一报告正在投递，等待核对结果'
        try:
            check_recipient_scope(db, note, user, check_route=False)
        except AppError as exc:
            if exc.code != 'MAIL_RECIPIENT_SCOPE_CHANGED':
                raise
        else:
            return '同一报告已排队，等待核对结果'
    elif note and (note.status not in ('needs_attention','preview') or note.attempts):
        return note.error if note.status in ('needs_attention','failed','uncertain','preview') else ''
    if note and note.recipient and note.recipient.lower() != (user.email or '').lower():
        return '本期已入队的收件地址发生变化，请在报告中心查看快照，新地址从下期生效'
    account = route_account(db, team_id=sub.team_id)
    reason = ''
    if not user.email:
        reason = '报告成员尚未配置收件邮箱'
    elif not verified_address(user):
        reason = '报告成员收件邮箱未验证或为演示地址'
    elif sub.self_service:
        reason = sender_issue(db, sub.team_id)
    elif not account or account.status != 'active' or not account.verified_at:
        reason = '发信邮箱未配置或未验证'
    if note and note.subscription_id != sub.id:
        # 仅允许当前有效订阅接替同一授权快照、同一收件人的未尝试记录。
        if reason:
            return reason
        if (note.team_id != sub.team_id or note.snapshot_id != report['snapshot_id']
                or note.recipient_user_id != user.id):
            return '已有通知与当前报告范围不符，请核对'
        # 与出箱线程竞争同一行，只有未被领取、尚未尝试的原记录能移交。
        moved = db.execute(update(Notification).where(
            Notification.id == note.id, Notification.subscription_id == note.subscription_id,
            Notification.team_id == sub.team_id, Notification.snapshot_id == report['snapshot_id'],
            Notification.recipient_user_id == user.id, Notification.status == note.status,
            Notification.attempts == 0, Notification.locked_until.is_(None), Notification.sent_at.is_(None),
        ).values(subscription_id=sub.id))
        if moved.rowcount != 1:
            return '投递状态已变化，等待重新核对'
        db.refresh(note)
        check_recipient_scope(db, note, user, check_route=False)
    if not note:
        name = user.name if personal else report['team_name']
        title = ('个人' if personal else '团队') + {'daily': '日报', 'weekly': '周报', 'monthly': '月报'}[sub.cadence]
        if user.locale == 'en-US':
            title = ('Personal' if personal else 'Team') + f' {sub.cadence} report'
        name = ' '.join(name.splitlines())
        note = Notification(dedupe_key=key, team_id=sub.team_id, subscription_id=sub.id,
                            snapshot_id=report['snapshot_id'], recipient_user_id=user.id,
                            subject=f'{name} {title} {period}',
                            body=report_email(db.get(ReportSnapshot, report['snapshot_id']), user.locale))
        db.add(note)
    note.recipient = user.email or ''
    note.account_id = account.id if account else None
    note.error = reason
    note.status = 'needs_attention' if reason else 'pending'
    return reason


def schedule_fingerprint(sub: ReportSubscription) -> tuple:
    """仅包含影响周期和投递范围的配置，不包含调度过程中正常推进的状态。"""
    return (sub.owner_id, sub.self_service, sub.enabled, sub.team_id, sub.report_type, sub.cadence,
            sub.time, sub.weekday, sub.month_day, sub.created_at, sub.resumed_on,
            tuple(sub.subject_user_ids or ()), tuple(sub.recipients or ()))


def record_period_error(db: Session, sid: str, expected: tuple, period: str, exc: AppError) -> bool:
    """只将失败记到原计划、原期次，后续月份按各自的授权快照继续处理。"""
    db.rollback()
    db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    sub = db.get(ReportSubscription, sid, populate_existing=True)
    if not sub or not sub.enabled or schedule_fingerprint(sub) != expected:
        db.rollback()
        return False
    sub.last_error, sub.status = exc.message, 'blocked'
    if sub.self_service:
        snapshots = select(ReportSnapshot.id).filter_by(
            team_id=sub.team_id, cadence=sub.cadence, week_start=period,
            subject_user_id=sub.owner_id if sub.report_type == 'personal' else None)
        db.execute(update(Notification).where(
            Notification.subscription_id == sid, Notification.snapshot_id.in_(snapshots),
            Notification.recipient_user_id == sub.owner_id, Notification.attempts == 0,
            Notification.locked_until.is_(None), Notification.sent_at.is_(None),
            Notification.status.in_(('pending', 'preview', 'needs_attention')),
        ).values(status='needs_attention', error=exc.message))
    db.commit()
    return True


def deliver_period(db: Session, sub: ReportSubscription, period: str) -> None:
    with REPORT_SNAPSHOT_LOCK:
        _deliver_period(db, sub, period)


def _delivery_report(db: Session, actor: Principal, sub: ReportSubscription, period: str,
                     user_id: str | None, prior: Notification | None) -> dict:
    """首投前刷新本人订阅。任何已有通知都只读取其原授权版本，代设首投沿用已保存版。"""
    from task_center.integrations.stage_reporting import stage_report

    snapshot_id = prior.snapshot_id if prior else None
    if prior and not snapshot_id:
        from task_center.integrations.weekly_mail import weekly_mail_snapshot
        snapshot_id = weekly_mail_snapshot(db, prior).id
    options = dict(snapshot_id=snapshot_id, generate=prior is None, refresh=sub.self_service and prior is None)
    if sub.cadence == 'daily':
        return DailyScope(db, actor, sub.team_id, sub.report_type, user_id).report(period, **options)
    return stage_report(db, actor, sub.team_id, sub.report_type, sub.cadence,
                        user_id=user_id, date=period, **options)


def _legacy_team_reports(db: Session, actor: Principal, sub: ReportSubscription, period: str,
                         errors: list[str]) -> dict[str, tuple[str, dict]]:
    """代设团队订阅按收件人锁定版本。新版范围失效不应阻断其他已获准的投递。"""
    from task_center.extended import _manager_team, require_complete_team_scope

    team = _manager_team(db, actor, sub.team_id)
    require_complete_team_scope(db, actor, sub.team_id)
    versions, targets = {}, {}
    for address in dict.fromkeys(sub.recipients):
        try:
            user = team_recipient(db, team, address)
            prior = _period_notice(db, sub, user, period)
            key = (prior.snapshot_id or prior.id) if prior else None
            if key not in versions:
                versions[key] = _delivery_report(db, actor, sub, period, None, prior)
            targets[address] = (user.id, versions[key])
        except AppError as exc:
            errors.append(exc.message)
    if not sub.recipients:
        # 保留旧版只生成团队快照、不发邮件的计划。
        _delivery_report(db, actor, sub, period, None, None)
    return targets


def _deliver_period(db: Session, sub: ReportSubscription, period: str) -> None:
    schedule = schedule_fingerprint(sub)
    db.refresh(sub)
    if schedule != schedule_fingerprint(sub):
        return
    owner = db.get(User, sub.owner_id, populate_existing=True)
    if not sub.enabled or not owner or owner.role == 'viewer':
        raise AppError('FORBIDDEN', '订阅已停用或订阅人身份失效', 403)
    personal = sub.report_type == 'personal'
    if sub.self_service:
        if sub.recipients or sub.subject_user_ids != ([owner.id] if personal else []):
            raise AppError('FORBIDDEN', '本人订阅的报告主体或收件人已变化', 403)
        owner = self_recipient(db, owner.id, sub.team_id, sub.report_type)
    elif sub.cadence == 'monthly':
        raise AppError('FORBIDDEN', '月报请由本人订阅', 403)
    actor = principal_for_user(owner)
    if sub.cadence == 'daily':
        # 日报的版本与通知在同一事务提交，禁止 SQLite 在首个 SAVEPOINT 释放时提前提交快照。
        TaskService(db, actor).write_lock()
    subjects = [personal_scope(db, actor, sub.team_id, uid)[0] for uid in sub.subject_user_ids] if personal else [None]
    errors = []
    for subject in subjects:
        if personal or sub.self_service:
            try:
                prior = _period_notice(db, sub, subject or owner, period)
                report = _delivery_report(db, actor, sub, period, subject.id if subject else None, prior)
            except AppError as exc:
                # 旧批量代设按成员复查版本。一个成员的历史授权失效不阻断其他成员。
                if len(subjects) == 1 or exc.code not in ('SNAPSHOT_SCOPE_CHANGED', 'MAIL_RECIPIENT_SCOPE_CHANGED'):
                    raise
                errors.append(f'{subject.name}：{exc.message}')
                report = None
        else:
            targets = _legacy_team_reports(db, actor, sub, period, errors)
        # 周、月快照可以独立提交。排队前重新读取订阅，避免覆盖同时发生的暂停或改期。
        TaskService(db, actor).write_lock()
        db.refresh(sub)
        if schedule != schedule_fingerprint(sub):
            db.rollback()
            return
        if sub.self_service:
            recipients = [(self_recipient(db, sub.owner_id, sub.team_id, sub.report_type), report)]
        elif personal:
            recipients = [(subject, report)] if report is not None else []
        else:
            recipients = []
            for address, (recipient_id, selected) in targets.items():
                try:
                    user = team_recipient(db, db.get(Team, sub.team_id), address)
                    if user.id != recipient_id:
                        errors.append('报告收件人身份已变化，请重新核对')
                        continue
                    recipients.append((user, selected))
                except AppError as exc:
                    errors.append(exc.message)
        for user, selected in recipients:
            reason = _queue(db, sub, user, selected, period)
            if reason:
                errors.append(f'{user.name}：{reason}')
    sub.last_error = '；'.join(errors)
    sub.status = 'blocked' if errors else 'active'
    if sub.cadence == 'daily':
        sub.last_day = period
    elif sub.cadence == 'monthly':
        sub.last_month = period
    else:
        sub.last_week = period
    db.commit()


def check_report_delivery(db: Session, note: Notification, user: User) -> None:
    """投递前复核订阅、报告主体、收件人和订阅发起人的当前授权。"""
    from task_center.extended import _manager_team, require_complete_team_scope
    from task_center.integrations.reporting import check_weekly_authorization

    sub = db.get(ReportSubscription, note.subscription_id) if note.subscription_id else None
    snapshot = db.get(ReportSnapshot, note.snapshot_id) if note.snapshot_id else None
    owner = db.get(User, sub.owner_id) if sub else None
    error = AppError('MAIL_RECIPIENT_SCOPE_CHANGED', '报告订阅、收件人或项目授权已变化，请核对', 403)
    if (not sub or not sub.enabled or not owner or owner.role == 'viewer' or not snapshot or snapshot.team_id != sub.team_id
            or note.team_id != sub.team_id or sub.cadence != snapshot.cadence or user.id != note.recipient_user_id):
        raise error
    personal = sub.report_type == 'personal'
    if sub.self_service:
        if (owner.id != user.id or sub.recipients or sub.subject_user_ids != ([owner.id] if personal else [])
                or not verified_address(user) or note.recipient.lower() != user.email.lower()):
            raise error
        if snapshot.cadence in ('daily', 'monthly'):
            if note.dedupe_key != f'{snapshot.cadence}:{snapshot.id}:{user.id}':
                raise error
        elif personal:
            # 已有的旧键按原订阅、收件人和报告周命名，保留未尝试通知的接替能力。
            if note.dedupe_key != f'personal:{snapshot.id}:{user.id}' and not (
                    note.dedupe_key.startswith('personal:') and note.dedupe_key.endswith(f':{user.id}:{snapshot.week_start}')):
                raise error
        elif not note.dedupe_key.startswith(f'weekly:{sub.team_id}:{snapshot.week_start}:'):
            raise error
    elif snapshot.cadence == 'monthly':
        raise error
    if personal:
        if snapshot.subject_user_id != user.id or user.id not in sub.subject_user_ids:
            raise error
    elif snapshot.subject_user_id or (not sub.self_service and user.email not in sub.recipients):
        raise error
    try:
        if not personal and not sub.self_service:
            team_recipient(db, db.get(Team, sub.team_id), user.email)
        for person in {owner, user}:
            actor = principal_for_user(person)
            if snapshot.cadence == 'daily':
                if not personal:
                    _manager_team(db, actor, sub.team_id)
                scope = DailyScope(db, actor, sub.team_id, sub.report_type, snapshot.subject_user_id)
                if not scope.allows(snapshot):
                    raise error
            elif personal:
                check_personal_snapshot(db, actor, snapshot)
            else:
                _manager_team(db, actor, sub.team_id)
                projects = require_complete_team_scope(db, actor, sub.team_id)
                if not set(snapshot.data.get('_team_project_ids', [])).issubset(projects):
                    raise error
                check_weekly_authorization(db, actor, snapshot.data)
    except AppError as exc:
        raise error from exc


def prepare_report_retry(db: Session, note: Notification) -> None:
    user = db.get(User, note.recipient_user_id) if note.recipient_user_id else None
    if not verified_address(user):
        raise AppError('RECIPIENT_UNVERIFIED', '报告收件人邮箱无效或尚未验证')
    if note.recipient and user.email.lower() != note.recipient.lower():
        raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED', '收件地址已变化，请先核对订阅', 403)
    check_recipient_scope(db, note, user, check_route=False)
    account = route_account(db, team_id=note.team_id)
    check_account_route(db, account, note.team_id)
    note.account_id = account.id
    note.recipient = user.email
