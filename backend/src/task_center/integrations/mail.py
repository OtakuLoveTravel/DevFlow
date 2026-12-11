"""Persistent outbox, authorized account routing and credential-safe SMTP transport."""
import base64
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import os
from pathlib import Path
import smtplib
import socket
import ssl
from urllib.parse import urlparse
import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select, update
from task_center.core.errors import AppError
from task_center.integrations.records import MailAccount, Notification, NotificationAttempt, Setting, ReportSnapshot, now, uid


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


def check_account_route(db, account, team_id):
    from task_center.models import Team, User
    if not account or account.status!='active' or not account.verified_at:
        raise AppError('MAIL_ACCOUNT_UNAVAILABLE','发件账号尚未验证或已失效')
    owner=db.get(User,account.owner_id)
    if not owner or not owner.active: raise AppError('MAIL_ACCOUNT_UNAVAILABLE','邮箱所有者已停用')
    if owner.role!='admin' and (account.secret_env or account.secret_file or account.oauth_client_secret_env): raise AppError('MAIL_ACCOUNT_UNAVAILABLE','部署凭证账号所有者已不再具备管理员授权')
    if team_id and team_id not in account.team_ids: raise AppError('MAIL_ROUTE_FORBIDDEN','发件账号未授权当前团队')
    if account.smtp_host.lower() not in allowed_mail_hosts(db): raise AppError('MAIL_HOST_FORBIDDEN','SMTP 出口不在允许名单')


def route_account(db, task=None, team_id=None):
    from task_center.models import Team, Project
    team_id=team_id or (task.owner_team_id if task else None)
    team=db.get(Team,team_id) if team_id else None
    project=db.get(Project,task.project_id) if task else None
    account_id=(project.mail_account_id if project else None) or (team.default_mail_account_id if team else None)
    return db.get(MailAccount,account_id) if account_id else None


def enqueue_notification(db, task, action, recipients=None):
    """Only flush: caller owns the surrounding task transaction."""
    from task_center.models import User,TaskCollaborator
    account=route_account(db,task)
    targets=recipients if recipients is not None else list(dict.fromkeys(([task.assignee_id] if task.assignee_id else [])+list(db.scalars(select(TaskCollaborator.user_id).where(TaskCollaborator.task_id==task.id)))))
    if isinstance(targets,(str,bytes)): targets=[targets]
    for target in targets:
        user=target if isinstance(target,User) else db.get(User,str(target))
        email=user.email if user else str(target)
        if not email or '@' not in email: continue
        key=f'task:{task.id}:{action}:v{task.version}:{email.lower()}'
        if db.scalar(select(Notification).where(Notification.dedupe_key==key)): continue
        eligible=bool(account and account.status=='active' and account.verified_at and user and user.email_verified)
        link=os.getenv('TASK_CENTER_PUBLIC_URL','http://localhost:8000').rstrip('/')+'/tasks/'+task.id
        note=Notification(dedupe_key=key,task_id=task.id,team_id=task.owner_team_id,account_id=account.id if account else None,recipient=email,recipient_user_id=user.id if user else None,subject=f'[{action}] {task.number} {task.title}',body=f'工单：{task.number} {task.title}\n状态：{task.status}\n请在任务中心查看标准并处理：{link}\n本邮件不附原附件或交付文件。',status='pending' if eligible else 'preview',error='' if eligible else '发件账号或收件地址未验证，仅预览')
        db.add(note)
    db.flush()


def send_message(account,recipient,subject,body):
    secret=secret_value(account)
    message=EmailMessage(); message['From']=account.email; message['To']=recipient; message['Subject']=subject; message.set_content(body)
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


def check_recipient_scope(db,note,user):
    from task_center.models import Team,TeamMember,Task
    if note.dedupe_key.startswith('personal:'):
        from task_center.integrations.personal_reporting import check_personal_delivery
        check_personal_delivery(db,note,user)
        return
    if not note.dedupe_key.startswith('weekly:'):
        if note.task_id:
            from task_center.services import TaskService
            from task_center.core.security import principal_for_user
            task=db.get(Task,note.task_id); service=TaskService(db,principal_for_user(user))
            if not task or not service.project_access(task.project_id): raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED','收件人的项目权限已失效',403)
            action=note.dedupe_key.split(':')[2] if note.dedupe_key.startswith('task:') else ''
            if action!='reassign' and not service.can_access(task): raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED','收件人已不再参与当前任务',403)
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
        abandoned=db.scalars(select(Notification).where(Notification.status=='sending',Notification.locked_until<current)).all()
        for note in abandoned: note.status='uncertain'; note.error='发送期间服务中断，请核对后人工处理'
        db.commit()
        ids=list(db.scalars(select(Notification.id).where(Notification.status.in_(['pending','retry']), (Notification.next_attempt_at.is_(None)) | (Notification.next_attempt_at<=current)).limit(10)))
    for note_id in ids:
        with SessionLocal() as db:
            locked=(datetime.now(timezone.utc)+timedelta(minutes=2)).isoformat()
            result=db.execute(update(Notification).where(Notification.id==note_id,Notification.status.in_(['pending','retry'])).values(status='sending',locked_until=locked))
            db.commit()
            if result.rowcount!=1: continue
            note=db.get(Notification,note_id); account=db.get(MailAccount,note.account_id) if note.account_id else None
            try:
                check_account_route(db,account,note.team_id)
                user=db.get(User,note.recipient_user_id) if note.recipient_user_id else db.scalar(select(User).where(User.email==note.recipient))
                if not user or not user.active or not user.email_verified or not user.email or user.email.lower()!=note.recipient.lower(): raise AppError('RECIPIENT_UNVERIFIED','收件人邮箱已变更、未验证或账号已停用')
                check_recipient_scope(db,note,user)
                from task_center.integrations.weekly_mail import queued_weekly_email
                note.body=queued_weekly_email(db,note)
                # Per-account bounded rate: at most 30 emails in a rolling minute.
                cutoff=(datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat()
                recent=db.scalars(select(Notification.id).where(Notification.account_id==account.id,Notification.sent_at>=cutoff)).all()
                if len(recent)>=30: raise AppError('MAIL_RATE_LIMIT','当前邮箱达到发信频率上限',429)
                db.commit()
                send_message(account,note.recipient,note.subject,note.body)
                status='sent'; error=''
            except AppError as exc:
                error=exc.message
                if exc.code=='MAIL_UNCERTAIN': status='uncertain'
                elif exc.code in ('MAIL_AUTH_FAILED','MAIL_ACCOUNT_UNAVAILABLE','RECIPIENT_UNVERIFIED','MAIL_ROUTE_FORBIDDEN','MAIL_HOST_FORBIDDEN','MAIL_SECRET_MISSING','MAIL_SECRET_INVALID','MAIL_RECIPIENT_SCOPE_CHANGED'): status='needs_attention'
                else: status='retry' if note.attempts<4 else 'failed'
            except Exception:
                status='failed'; error='通知处理失败，请管理员检查日志'
            note=db.get(Notification,note_id); note.status=status; note.error=error; note.attempts+=1; note.locked_until=None
            note.next_attempt_at=(datetime.now(timezone.utc)+timedelta(minutes=min(60,2**note.attempts))).isoformat() if status=='retry' else None
            if status=='sent': note.sent_at=now()
            db.add(NotificationAttempt(notification_id=note.id,status=status,detail=error)); db.commit()
