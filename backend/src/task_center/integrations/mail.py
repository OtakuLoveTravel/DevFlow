"""Persistent outbox, authorized account routing and credential-safe SMTP transport."""
import base64
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import os
from pathlib import Path
import re
import smtplib
import socket
import ssl
from urllib.parse import urlparse
import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import func, select, update
from task_center.core.errors import AppError
from task_center.opc.scope import personal_reference
from task_center.integrations.records import MailAccount, Notification, NotificationAttempt, Setting, ReportSnapshot, now, uid

REPORT_PREFIXES = ('weekly:', 'personal:', 'daily:', 'monthly:')


def encryption_key():
    value=os.getenv('TASK_CENTER_MAIL_MASTER_KEY','')
    path=os.getenv('TASK_CENTER_MAIL_MASTER_KEY_FILE','')
    if path:
        value=Path(path).read_text().strip()
    if not value:
        raise AppError('MAIL_MASTER_KEY_MISSING','保存授权码需要数据卷外的邮件加密主密钥；也可只配置环境变量引用')
    try:
        return Fernet(value.encode())
    except (ValueError,TypeError):
        raise AppError('MAIL_MASTER_KEY_INVALID','邮件加密主密钥格式不正确')


def encrypt_secret(value):
    return encryption_key().encrypt(value.encode()).decode()


def secret_value(account):
    value=''
    if account.secret_env: value=os.getenv(account.secret_env,'')
    if not value and account.secret_file:
        try: value=Path(account.secret_file).read_text().strip()
        except OSError: raise AppError('MAIL_SECRET_MISSING','授权密钥文件不可读')
    if not value and account.encrypted_secret:
        try: value=encryption_key().decrypt(account.encrypted_secret.encode()).decode()
        except InvalidToken: raise AppError('MAIL_SECRET_INVALID','无法解密邮箱授权，请重新配置')
    if not value: raise AppError('MAIL_SECRET_MISSING','未配置邮箱授权码或刷新令牌')
    return value


def account_view(account):
    from task_center.services import serialize
    data=serialize(account)
    data.pop('encrypted_secret',None)
    data['configured']=bool(account.secret_env or account.secret_file or account.encrypted_secret)
    return data


def allowed_mail_hosts(db):
    raw=os.getenv('TASK_CENTER_SMTP_ALLOWED_HOSTS','smtp.qq.com,smtp.gmail.com,smtp.office365.com,smtp-mail.outlook.com')
    allowed={s.strip().lower() for s in raw.split(',') if s.strip()}
    extra=db.get(Setting,'mail_policy')
    if extra: allowed.update(extra.value.get('allowed_hosts',[]))
    return allowed


def check_account_route(db, account, team_id, *, allowed_hosts=None):
    from task_center.models import Team, User
    if not account or account.status!='active' or not account.verified_at:
        raise AppError('MAIL_ACCOUNT_UNAVAILABLE','发件账号尚未验证或已失效')
    owner=db.get(User,account.owner_id)
    if not owner: raise AppError('MAIL_ACCOUNT_UNAVAILABLE','邮箱所有者不存在')
    if owner.role!='admin' and (account.secret_env or account.secret_file or account.oauth_client_secret_env): raise AppError('MAIL_ACCOUNT_UNAVAILABLE','部署凭证账号所有者已不再具备管理员授权')
    if team_id and team_id not in account.team_ids: raise AppError('MAIL_ROUTE_FORBIDDEN','发件账号未授权当前团队')
    if account.smtp_host.lower() not in (allowed_mail_hosts(db) if allowed_hosts is None else allowed_hosts): raise AppError('MAIL_HOST_FORBIDDEN','SMTP 出口不在允许名单')


def route_account(db, task=None, team_id=None):
    from task_center.models import Team, Project
    team_id=team_id or (task.owner_team_id if task else None)
    team=db.get(Team,team_id) if team_id else None
    project=db.get(Project,task.project_id) if task else None
    account_id=(project.mail_account_id if project else None) or (team.default_mail_account_id if team else None)
    return db.get(MailAccount,account_id) if account_id else None


TASK_MAIL_ACTIONS = {
    'publish': ('任务发布', '请查看完成要求并安排执行。'),
    'replace_dependency': ('任务前置已替换', '请核对当前前置和交付材料，满足全部条件后再继续。'),
    'return_accepted': ('验收后退回', '请查看验收后的退回原因，修改后重新送验。'),
    'reject': ('验收退回', '请查看退回原因，修改后重新送验。'),
    'submit': ('任务送验', '请核对最新交付和验证证据，决定通过或退回。'),
    'reassign': ('任务改派', '你是本次改派后的执行人，请查看任务并接手。'),
}
TASK_MAIL_EN = {
    'publish': ('Task assigned', 'Review the requirements and plan your work.'),
    'replace_dependency': ('Prerequisite changed', 'Check all prerequisites and the evidence before continuing.'),
    'return_accepted': ('Reopened after acceptance', 'Review the reason and resubmit the updated work.'),
    'reject': ('Changes requested', 'Check the feedback and resubmit your work.'),
    'submit': ('Ready for review', 'Review the latest delivery and verification evidence.'),
    'reassign': ('Task reassigned', 'You are now responsible for this task.'),
}
_PAUSED_REVIEW = '任务已暂停，送验通知暂时失效，恢复待验收后重新核对'
_WAITING_REVIEW = '交付暂不可验收，恢复后重新核对本轮通知'


def task_mail_issue(db, account, team_id, user) -> str:
    if not user:
        return '收件账号不存在'
    if not user.email or '@' not in user.email:
        return '收件地址未配置'
    if not user.email_verified or user.email.lower().endswith('.local'):
        return '收件地址未验证或为演示地址'
    if not account:
        return '项目和团队未配置发件账号'
    try:
        check_account_route(db, account, team_id)
    except AppError as exc:
        return exc.message
    return ''


def _task_link(task_id: str) -> str:
    from task_center.agent_subscription import public_base
    try:
        base = public_base() if os.getenv('TASK_CENTER_PUBLIC_URL') else 'http://localhost:8000'
    except (AppError, ValueError):
        return ''
    return f'{base}/tasks/{task_id}'


def _task_message(task, project, action, user, link, *, former=False):
    english = user.locale == 'en-US'
    label, instruction = (TASK_MAIL_EN if english else TASK_MAIL_ACTIONS)[action]
    title = ' '.join(task.title.splitlines())
    if former:
        instruction = ('This task was reassigned. You no longer need to work on it.'
                       if english else '任务已改派给其他成员，你无需继续执行。')
    lines = ([f'Task: {title}', f'Project: {project.name}', f'Due date: {task.due_date or "Not set"}']
             if english else [f'任务：{title}', f'项目：{project.name}', f'截止日期：{task.due_date or "未设置"}'])
    if action in ('publish', 'reassign') and not former:
        priorities = {'urgent': ('紧急', 'Urgent'), 'high': ('高', 'High'),
                      'normal': ('中', 'Normal'), 'low': ('低', 'Low')}
        priority = priorities.get(task.priority, priorities['normal'])[english]
        lines.append(('Priority: ' if english else '优先级：') + priority)
        for zh, en, value in [('任务详情', 'Task details', task.description),
                              ('交付要求', 'Deliverables', task.deliverable),
                              ('验收标准', 'Acceptance criteria', task.acceptance_criteria)]:
            text = (value or '').strip()
            if not text:
                continue
            # 本地路径与凭据所在行留在需要登录的任务页面。
            hidden = 'Sign in to view this line.' if english else '请登录查看此行。'
            text = '\n'.join(hidden if re.search(
                r'(?:^|\s)(?:/[^/\s]+/|[a-z]:[\\/])|tc_agent_|bearer\s+|(?:password|token|密码|密钥)\s*[:=：]',
                line, re.I) else line for line in text.splitlines())
            lines.extend(['', en if english else zh, text])
        if task.require_file:
            lines.extend(['', 'Attach a file when submitting for review.' if english else '送验时须上传附件。'])
    lines.extend(['', instruction, ('View task: ' if english else '查看任务：') + link])
    return f'【{label}】{title}', '\n'.join(lines)


def _refresh_task_message(db, note, user, task, link):
    from task_center.models import Project, TaskCollaborator
    action = note.dedupe_key.split(':')[2]
    if action not in TASK_MAIL_ACTIONS:
        return
    former = action == 'reassign' and task.assignee_id != user.id and not db.scalar(
        select(TaskCollaborator.id).where(TaskCollaborator.task_id == task.id, TaskCollaborator.user_id == user.id))
    note.subject, note.body = _task_message(task, db.get(Project, task.project_id), action, user, link, former=former)


def enqueue_notification(db, task, action: str, recipients=None) -> None:
    """按事件版本和收件人去重，与业务动作一起提交。"""
    from task_center.models import Project, User, TaskCollaborator
    if personal_reference(vars(task)) or task.status == 'draft' or (action == 'publish' and not task.assignee_id):
        return
    executors = [task.assignee_id, *db.scalars(select(TaskCollaborator.user_id).where(
        TaskCollaborator.task_id == task.id))]
    targets = [task.acceptor_id] if action == 'submit' else (executors if recipients is None else recipients)
    if isinstance(targets, str):
        targets = [targets]
    account = route_account(db, task)
    project = db.get(Project, task.project_id)
    link = _task_link(task.id)
    for target in dict.fromkeys(targets):
        if not target:
            continue
        user = target if isinstance(target, User) else db.get(User, target)
        if not user or (user.role == 'viewer' and action in ('publish','reassign','reject','return_accepted','replace_dependency')):
            continue
        email = user.email or ''
        prefix = f'task:{task.id}:{action}:v{task.version}:'
        key = prefix + user.id
        # 旧版键尾为邮箱，补填或修改地址不能让同一成员收到第二封。
        if db.scalar(select(Notification.id).where(Notification.task_id == task.id,
                     Notification.recipient_user_id == user.id, Notification.dedupe_key.startswith(prefix))):
            continue
        issue = task_mail_issue(db, account, task.owner_team_id, user) if link else '平台公开地址配置无效'
        former = action == 'reassign' and user.id not in executors
        if former:
            key += ':former'
        subject, body = _task_message(task, project, action, user, link, former=former)
        db.add(Notification(
            dedupe_key=key, task_id=task.id, team_id=task.owner_team_id,
            account_id=account.id if account else None, recipient=email, recipient_user_id=user.id,
            subject=subject, body=body,
            status='preview' if issue else 'pending', error=issue))
    db.flush()


def resume_ready_reviews(db, tasks, ready) -> None:
    """只重验原来因业务条件受阻而静默的未发通知，不能为历史交付另建队列行。"""
    held = select(Notification.task_id).where(
        Notification.task_id.in_(ready), Notification.status == 'preview',
        Notification.error.in_((_WAITING_REVIEW, _PAUSED_REVIEW)), Notification.attempts == 0,
        Notification.sent_at.is_(None), Notification.locked_until.is_(None))
    for key in set(db.scalars(held)):
        resume_review_notification(db, tasks[key])


def resume_review_notification(db, task) -> None:
    """恢复待验收时只复用本次送验未尝试的队列行，保持原收件人、发件路由和去重键。"""
    from task_center.models import User

    if not task or task.status != 'pending_review' or not task.acceptor_id:
        return
    note = db.scalar(select(Notification).where(
        Notification.task_id == task.id, Notification.recipient_user_id == task.acceptor_id,
        Notification.dedupe_key.startswith(f'task:{task.id}:submit:'),
        Notification.attempts == 0, Notification.sent_at.is_(None), Notification.locked_until.is_(None),
        (Notification.status == 'pending') |
        ((Notification.status == 'preview') & Notification.error.in_((_PAUSED_REVIEW, _WAITING_REVIEW))),
    ).order_by(Notification.created_at.desc()).limit(1).execution_options(populate_existing=True))
    if not note:
        return
    user = db.get(User, task.acceptor_id, populate_existing=True)
    account = route_account(db, task)
    link = _task_link(task.id)
    if (not link or task_mail_issue(db, account, task.owner_team_id, user)
            or account.id != note.account_id or user.email.lower() != note.recipient.lower()):
        return
    try:
        check_recipient_scope(db, note, user)
    except AppError:
        return
    _refresh_task_message(db, note, user, task, link)
    note.status, note.error, note.next_attempt_at = 'pending', '', None


def prepare_task_retry(db, note: Notification) -> None:
    """人工重试前重新绑定当前项目的发件账号和原成员的已验证地址。"""
    from task_center.models import Task, User
    task = db.get(Task, note.task_id)
    account = route_account(db, task)
    user = db.get(User, note.recipient_user_id) if note.recipient_user_id else None
    issue = task_mail_issue(db, account, task.owner_team_id, user)
    if issue:
        raise AppError('MAIL_TASK_NOT_READY', issue, 409)
    link = _task_link(task.id)
    if not link:
        raise AppError('MAIL_TASK_NOT_READY', '平台公开地址配置无效', 409)
    check_recipient_scope(db, note, user, check_route=False)
    if note.dedupe_key.startswith('task:'):
        _refresh_task_message(db, note, user, task, link)
    note.account_id = account.id
    note.recipient = user.email


@dataclass(frozen=True)
class ReportDocument:
    filename: str
    docx: bytes
    html: str


def send_message(account, recipient, subject, body, *, report: ReportDocument | None = None):
    secret=secret_value(account)
    message=EmailMessage(); message['From']=account.email; message['To']=recipient; message['Subject']=subject; message.set_content(body)
    if report:
        message.add_alternative(report.html, subtype='html')
        message.add_attachment(report.docx, maintype='application',
                               subtype='vnd.openxmlformats-officedocument.wordprocessingml.document',
                               filename=report.filename)
    context=ssl.create_default_context()
    smtp=None; phase='connect'
    try:
        if account.security in ('tls','ssl'):
            smtp=smtplib.SMTP_SSL(account.smtp_host,account.smtp_port,timeout=20,context=context)
        elif account.security=='starttls':
            smtp=smtplib.SMTP(account.smtp_host,account.smtp_port,timeout=20); smtp.ehlo(); smtp.starttls(context=context); smtp.ehlo()
        else: raise AppError('VALIDATION_ERROR','只允许 TLS 或 STARTTLS 发信')
        if account.auth_type=='oauth2':
            token_url=account.oauth_token_url
            host=urlparse(token_url).hostname
            approved={h.strip() for h in os.getenv('TASK_CENTER_OAUTH_ALLOWED_HOSTS','oauth2.googleapis.com,login.microsoftonline.com').split(',')}
            if urlparse(token_url).scheme!='https' or host not in approved: raise AppError('OAUTH_HOST_FORBIDDEN','OAuth token 地址未获批准')
            with httpx.Client(timeout=15) as client:
                response=client.post(token_url,data={'grant_type':'refresh_token','refresh_token':secret,'client_id':account.oauth_client_id,'client_secret':os.getenv(account.oauth_client_secret_env,'')})
                if response.status_code>=400: raise AppError('MAIL_AUTH_FAILED','邮箱 OAuth 授权失效')
                access_token=response.json().get('access_token','')
            if not access_token: raise AppError('MAIL_AUTH_FAILED','OAuth 未返回访问令牌')
            auth=base64.b64encode(f'user={account.email}\x01auth=Bearer {access_token}\x01\x01'.encode()).decode()
            code,_=smtp.docmd('AUTH','XOAUTH2 '+auth)
            if code!=235: raise AppError('MAIL_AUTH_FAILED','邮箱 OAuth 身份验证失败')
        else:
            smtp.login(account.email,secret)
        phase='send'
        smtp.send_message(message)
    except (TimeoutError,socket.timeout,smtplib.SMTPServerDisconnected):
        raise AppError('MAIL_UNCERTAIN' if phase=='send' else 'MAIL_CONNECT_FAILED','邮件发送结果不确定，请主管核对' if phase=='send' else '邮件服务器连接超时',503)
    except smtplib.SMTPAuthenticationError:
        raise AppError('MAIL_AUTH_FAILED','邮箱身份验证失败，请检查授权',503)
    except (smtplib.SMTPException,OSError):
        raise AppError('MAIL_SEND_FAILED','邮件发送失败，请查看邮箱设置和服务器状态',503)
    finally:
        if smtp:
            try: smtp.quit()
            except Exception: smtp.close()


def _check_task_notice(db, note, task, user, action: str) -> None:
    """发送与人工重试均须确认通知对应的动作仍有意义。"""
    from task_center.models import Delivery, Project, TaskCollaborator, TaskEvent

    phases = {'publish': ('todo',), 'reassign': ('todo', 'in_progress'),
              'replace_dependency': ('todo', 'in_progress'),
              'reject': ('in_progress',), 'return_accepted': ('in_progress','todo'), 'submit': ('pending_review',)}
    if action not in phases:
        return
    stale = AppError('MAIL_TASK_STALE', '任务阶段、分工或交付版本已变化，通知已失效', 409)
    if user.role == 'viewer' and action != 'submit':
        raise stale
    paused_review = (action == 'submit' and task.status == 'paused'
                     and (task.fields or {}).get('_paused_from') == 'pending_review')
    project_paused = db.get(Project, task.project_id).status == 'paused'
    if (task.status not in phases[action] and not paused_review) or (project_paused and action != 'submit'):
        raise stale
    # 同一人可能被改派回来，同一阶段也可能在下一轮交付中重现。
    # 进展和登记测试不会替代送验，不能简单按任务总版本作废。
    replaced_by = ['cancel', 'accept', 'submit', 'reject', 'return_accepted', 'replace_dependency']
    pause_at = None
    if action != 'submit':
        replaced_by.extend(('pause', 'reassign'))
    else:
        pause_at = db.scalar(select(TaskEvent.created_at).where(
            TaskEvent.task_id == task.id, TaskEvent.action == 'pause', TaskEvent.created_at > note.created_at,
        ).order_by(TaskEvent.created_at.desc()).limit(1))
        if pause_at:
            replaced_by.append('reassign')
    if db.scalar(select(TaskEvent.id).where(TaskEvent.task_id == task.id,
                 TaskEvent.action.in_(replaced_by), TaskEvent.created_at > note.created_at).limit(1)):
        raise stale
    if action in ('submit', 'reject', 'return_accepted'):
        delivery = db.scalar(select(Delivery).where(Delivery.task_id == task.id)
                             .order_by(Delivery.version.desc()).limit(1))
        if (delivery and delivery.created_at > note.created_at) or (not delivery and action == 'submit'):
            raise stale
    if action == 'submit':
        if task.acceptor_id != user.id:
            raise stale
        if pause_at:
            # 任务总版本在暂停、恢复和登记测试时都会递增。送验事件记录了真正要核对的交付版本。
            submitted = db.scalar(select(TaskEvent).where(
                TaskEvent.task_id == task.id, TaskEvent.action == 'submit', TaskEvent.created_at <= note.created_at,
            ).order_by(TaskEvent.created_at.desc()).limit(1))
            if (not submitted or (submitted.details or {}).get('delivery_id') != delivery.id
                    or (submitted.details or {}).get('delivery_version') != delivery.version):
                raise stale
            if paused_review:
                if note.attempts:
                    raise stale
                raise AppError('MAIL_TASK_STALE', _PAUSED_REVIEW, 409, {'paused_review': True})
            resumed = db.scalar(select(TaskEvent).where(
                TaskEvent.task_id == task.id, TaskEvent.action == 'resume', TaskEvent.created_at > pause_at,
            ).order_by(TaskEvent.created_at.desc()).limit(1))
            if not resumed or (resumed.details or {}).get('resumed_to') != 'pending_review':
                raise stale
            if note.attempts:
                # 暂停期的预检记录不消耗尝试次数。只有全部尝试都在这次恢复后开始，
                # 才能沿用正常的连接失败重试。缺少可核对记录时仍按旧通知处理。
                since_resume = db.scalar(select(func.count(NotificationAttempt.id)).where(
                    NotificationAttempt.notification_id == note.id,
                    NotificationAttempt.created_at > resumed.created_at,
                    NotificationAttempt.status.in_(('retry', 'failed', 'needs_attention', 'uncertain'))))
                if since_resume != note.attempts:
                    raise stale
        elif paused_review:
            raise stale
        # 已经入队不代表仍能验收。出箱和人工重试都复用收件人当前的动作判断。
        from task_center.review_rounds import routes
        if project_paused or not any(person == user.id and kind == 'review'
                                     for _, person, kind in routes(db, {task.id:task})):
            if note.attempts:
                raise stale
            raise AppError('MAIL_TASK_STALE', _WAITING_REVIEW, 409, {'paused_review': True})
        return
    executor = task.assignee_id == user.id or bool(db.scalar(select(TaskCollaborator.id).where(
        TaskCollaborator.task_id == task.id, TaskCollaborator.user_id == user.id)))
    former = action == 'reassign' and note.dedupe_key.endswith(':former')
    if action == 'reassign' and not executor and not former:
        # 存量键以邮箱或用户 ID 结尾，按本轮改派的原执行人核对。
        event = db.scalar(select(TaskEvent).where(TaskEvent.task_id == task.id, TaskEvent.action == 'reassign')
                          .order_by(TaskEvent.created_at.desc()).limit(1))
        former = bool(event and event.details.get('old_assignee_id') == user.id)
    if executor == former:
        raise stale


def check_recipient_scope(db,note,user, *, check_route=True):
    from task_center.models import Team,TeamMember,Task
    if note.dedupe_key.startswith(REPORT_PREFIXES):
        if (user.email or '').lower().endswith('.local'):
            raise AppError('RECIPIENT_UNVERIFIED','演示邮箱不能接收报告邮件')
        if check_route and note.account_id:
            route = route_account(db, team_id=note.team_id)
            if not route or route.id != note.account_id:
                raise AppError('MAIL_ROUTE_FORBIDDEN', '报告发件账号路由已变更，请核实后重试', 403)
    if note.dedupe_key.startswith(('daily:', 'personal:', 'monthly:')) or (note.dedupe_key.startswith('weekly:') and note.subscription_id):
        from task_center.integrations.report_delivery import check_report_delivery
        check_report_delivery(db,note,user)
        return
    if not note.dedupe_key.startswith('weekly:'):
        if note.task_id:
            from task_center.services import TaskService
            from task_center.core.security import principal_for_user
            task=db.get(Task,note.task_id); service=TaskService(db,principal_for_user(user))
            if not task or not service.project_access(task.project_id): raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED','收件人的项目权限已失效',403)
            action=note.dedupe_key.split(':')[2] if note.dedupe_key.startswith('task:') else ''
            if check_route and note.account_id:
                route = route_account(db, task)
                if not route or route.id != note.account_id:
                    raise AppError('MAIL_ROUTE_FORBIDDEN', '发件账号路由已变更，请核实后重试', 403)
            if user.email and user.email.lower().endswith('.local'):
                raise AppError('RECIPIENT_UNVERIFIED', '演示地址不发送业务邮件', 403)
            _check_task_notice(db, note, task, user, action)
            if action != 'reassign' and not service.can_access(task):
                raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED', '收件人已不再参与当前任务', 403)
        return
    from task_center.services import TaskService
    from task_center.core.security import principal_for_user
    team=db.get(Team,note.team_id)
    member=db.scalar(select(TeamMember).where(TeamMember.team_id==note.team_id,TeamMember.user_id==user.id))
    if user.role not in ('admin','manager') or not team or not (team.manager_id==user.id or (member and member.role=='manager')):
        raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED','收件人已不再是对应团队主管',403)
    from task_center.integrations.weekly_mail import weekly_mail_snapshot
    snapshot=weekly_mail_snapshot(db,note)
    svc=TaskService(db,principal_for_user(user))
    from task_center.integrations.reporting import check_weekly_authorization
    try:
        from task_center.extended import require_complete_team_scope
        require_complete_team_scope(db,principal_for_user(user),note.team_id)
        check_weekly_authorization(db,principal_for_user(user),snapshot.data)
    except AppError: raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED','周报附件或字段权限已变化',403)
    for item in snapshot.data.get('tasks',[]):
        if not svc.can_access(db.get(Task,item['id'])): raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED','收件人不再拥有周报完整项目范围',403)
    for work in snapshot.data.get('worklogs',[]):
        task=db.get(Task,work.get('task_id'))
        if not task or not svc.project_access(task.project_id): raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED','周报工时范围授权已变化',403)


def process_outbox():
    from task_center.core.database import SessionLocal
    from task_center.models import User
    current=now()
    with SessionLocal() as db:
        # A crash after SMTP acceptance is ambiguous. Never automatically resend.
        db.execute(update(Notification).where(
            Notification.status == 'sending', Notification.locked_until < current,
        ).values(status='uncertain', locked_until=None, error='发送期间服务中断，请核对后人工处理'))
        db.commit()
        ids=list(db.scalars(select(Notification.id).where(Notification.status.in_(['pending','retry']), (Notification.next_attempt_at.is_(None)) | (Notification.next_attempt_at<=current)).limit(10)))
    for note_id in ids:
        with SessionLocal() as db:
            locked=(datetime.now(timezone.utc)+timedelta(minutes=2)).isoformat()
            result=db.execute(update(Notification).where(Notification.id==note_id,Notification.status.in_(['pending','retry'])).values(status='sending',locked_until=locked))
            db.commit()
            if result.rowcount!=1: continue
            note=db.get(Notification,note_id); account=db.get(MailAccount,note.account_id) if note.account_id else None
            smtp_started = False
            attempt_started_at = now()
            count_attempt = True
            paused_review = False
            try:
                check_account_route(db,account,note.team_id)
                user=db.get(User,note.recipient_user_id) if note.recipient_user_id else db.scalar(select(User).where(User.email==note.recipient))
                if not user or not user.email_verified or not user.email or user.email.lower()!=note.recipient.lower(): raise AppError('RECIPIENT_UNVERIFIED','收件人邮箱已变更或未验证')
                check_recipient_scope(db,note,user)
                if note.task_id and note.dedupe_key.startswith('task:'):
                    from task_center.models import Task
                    link = _task_link(note.task_id)
                    if not link:
                        raise AppError('MAIL_TASK_NOT_READY', '平台公开地址配置无效', 409)
                    _refresh_task_message(db, note, user, db.get(Task, note.task_id), link)
                snapshot = None
                if note.dedupe_key.startswith(REPORT_PREFIXES):
                    from task_center.integrations.report_delivery import report_document, report_email
                    from task_center.integrations.weekly_mail import weekly_mail_snapshot
                    # 最早的团队周报可能没有 snapshot_id，仅为这些旧记录按完整键定位。
                    snapshot = (weekly_mail_snapshot(db, note) if note.dedupe_key.startswith('weekly:')
                                else db.get(ReportSnapshot, note.snapshot_id))
                    note.body = report_email(snapshot, user.locale)
                    if user.locale == 'en-US':
                        period = {'daily': 'Daily', 'weekly': 'Weekly', 'monthly': 'Monthly'}[snapshot.cadence]
                        scope = 'personal' if snapshot.subject_user_id else 'team'
                        note.subject = f'{period} {scope} report · {snapshot.week_start}'
                # Per-account bounded rate: at most 30 emails in a rolling minute.
                cutoff=(datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat()
                recent=db.scalars(select(Notification.id).where(Notification.account_id==account.id,Notification.sent_at>=cutoff)).all()
                if len(recent)>=30: raise AppError('MAIL_RATE_LIMIT','当前邮箱达到发信频率上限',429)
                document = report_document(snapshot, user.locale or 'zh-CN') if snapshot is not None else None
                db.commit()
                # 网络调用可能跨过又一次暂停与恢复，核对时按实际尝试开始时间判断。
                attempt_started_at = now()
                smtp_started = True
                if document:
                    send_message(account, note.recipient, note.subject, note.body, report=document)
                else:
                    send_message(account, note.recipient, note.subject, note.body)
                status='sent'; error=''
            except AppError as exc:
                error=exc.message
                # 订阅授权在出箱前失效时留下核验历史，不消耗尚未发生的 SMTP 尝试。
                if (not smtp_started and exc.code == 'MAIL_RECIPIENT_SCOPE_CHANGED'
                        and note.dedupe_key.startswith(REPORT_PREFIXES)):
                    count_attempt = False
                if not smtp_started and exc.code == 'MAIL_TASK_STALE' and (exc.details or {}).get('paused_review'):
                    count_attempt = False
                    paused_review = True
                if exc.code=='MAIL_UNCERTAIN': status='uncertain'
                elif exc.code=='MAIL_TASK_STALE': status='preview'
                elif exc.code in ('MAIL_AUTH_FAILED','MAIL_ACCOUNT_UNAVAILABLE','RECIPIENT_UNVERIFIED','MAIL_ROUTE_FORBIDDEN','MAIL_HOST_FORBIDDEN','MAIL_SECRET_MISSING','MAIL_SECRET_INVALID','MAIL_RECIPIENT_SCOPE_CHANGED'): status='needs_attention'
                else: status='retry' if note.attempts<4 else 'failed'
            except Exception:
                status='failed'; error='通知处理失败，请管理员检查日志'
            attempts = note.attempts + int(count_attempt)
            retry_at = (datetime.now(timezone.utc) + timedelta(minutes=min(60, 2**attempts))).isoformat() if status == 'retry' else None
            # 只允许仍持有本次领取锁的线程提交结果，迟到的 SMTP 返回不能覆盖人工核对或新尝试。
            completed = db.execute(update(Notification).where(
                Notification.id == note_id, Notification.status == 'sending', Notification.locked_until == locked,
            ).values(status=status, error=error, locked_until=None, attempts=attempts,
                     next_attempt_at=retry_at, sent_at=now() if status == 'sent' else None))
            detail = error if completed.rowcount else '本次领取已过期，迟到的结果未覆盖当前状态'
            db.add(NotificationAttempt(notification_id=note_id, status=status, detail=detail,
                                       created_at=attempt_started_at))
            if completed.rowcount and paused_review:
                # 恢复可能恰在核对与写回之间。清除本次预检读到的旧角色、前置和项目缓存。
                from task_center.models import Task
                task_id = note.task_id
                db.flush()
                db.expire_all()
                resume_review_notification(db, db.get(Task, task_id))
            db.commit()
