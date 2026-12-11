"""账号身份规则；调用方负责认证与提交事务。"""
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update, func, or_
from sqlalchemy.exc import IntegrityError

from task_center.core.errors import AppError
from task_center.core.security import hash_password, verify_password
from task_center.models import User, WebSession, EmailVerification, AuditEvent
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease


def normalize_email(value, *, optional=False):
    if value is None or value == '':
        if optional:
            return None
        raise AppError('VALIDATION_ERROR', '请输入有效邮箱')
    if not isinstance(value, str) or len(value) > 254:
        raise AppError('VALIDATION_ERROR', '请输入有效邮箱')
    value = value.strip().lower()
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', value):
        raise AppError('VALIDATION_ERROR', '请输入有效邮箱')
    return value


def normalize_username(value):
    if value is None or value == '':
        return None
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 100 or '@' in value or any(ord(c) < 32 for c in value):
        raise AppError('VALIDATION_ERROR', '账号须为1至100个字符且不能含@或控制字符')
    return value.strip()


def identity_available(db, *, username=None, email=None, exclude=None):
    conditions = []
    if username:
        conditions.append(User.username == username)
    if email:
        conditions.append(func.lower(User.email) == email)
    if not conditions:
        return
    query = select(User.id).where(or_(*conditions))
    if exclude:
        query = query.where(User.id != exclude)
    if db.scalar(query):
        raise AppError('IDENTITY_CONFLICT', '账号或邮箱已存在', 409)


def commit_identity(db):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError('IDENTITY_CONFLICT', '账号或邮箱已存在', 409)


def revoke_credentials(db, user_id, *, keep_session_hash=None):
    sessions = db.query(WebSession).filter(WebSession.user_id == user_id)
    if keep_session_hash:
        sessions = sessions.filter(WebSession.token_hash != keep_session_hash)
    sessions.delete(synchronize_session=False)
    ids = select(AgentCredential.id).where(AgentCredential.user_id == user_id)
    db.query(TaskLease).filter(TaskLease.credential_id.in_(ids)).update({'active': False}, synchronize_session=False)
    db.query(AgentCredential).filter(AgentCredential.user_id == user_id).update({'active': False}, synchronize_session=False)
    db.query(EmailVerification).filter(EmailVerification.user_id == user_id).delete(synchronize_session=False)


def change_password(db, user, current_password, new_password, session_hash):
    if not isinstance(current_password, str) or not verify_password(current_password, user.password_hash):
        raise AppError('VALIDATION_ERROR', '当前密码错误')
    if not isinstance(new_password, str) or not 8 <= len(new_password) <= 1024 or new_password == current_password:
        raise AppError('VALIDATION_ERROR', '新密码须为8至1024位且与当前密码不同')
    old_hash = user.password_hash
    new_hash = hash_password(new_password)
    changed = db.execute(update(User).where(User.id == user.id, User.password_hash == old_hash).values(password_hash=new_hash, must_change_password=False))
    if changed.rowcount != 1:
        db.rollback()
        raise AppError('CONFLICT', '密码已变更，请重新登录', 409)
    revoke_credentials(db, user.id, keep_session_hash=session_hash)
    db.add(AuditEvent(actor_id=user.id, action='user.password.change', details={'user_id': user.id}))
    db.commit(); db.refresh(user)
    return user


def request_binding(db, actor, email):
    from task_center.services import TaskService
    from task_center.integrations.mail import route_account, send_message, check_account_route
    email = normalize_email(email)
    if email.endswith('.local') or email.endswith('@test'):
        raise AppError('EMAIL_NOT_DELIVERABLE', '演示邮箱不能实际发信，请绑定真实邮箱')
    identity_available(db, email=email, exclude=actor.id)
    account = None
    for team_id in TaskService(db, actor).team_ids():
        candidate = route_account(db, team_id=team_id)
        if candidate and candidate.status == 'active' and candidate.verified_at:
            check_account_route(db, candidate, team_id)
            account = candidate
            break
    if account is None:
        raise AppError('MAIL_NOT_CONFIGURED', '团队尚无已验证的可用发信账号，暂不能发送验证邮件', 503)
    # Reserve the rate-limit slot atomically, without holding a write lock during SMTP.
    db.commit()
    if db.bind.dialect.name == 'sqlite':
        db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    now = datetime.now(timezone.utc)
    recent = db.scalar(select(EmailVerification).where(EmailVerification.user_id == actor.id, EmailVerification.expires_at > (now + timedelta(minutes=14)).isoformat()))
    if recent:
        raise AppError('RATE_LIMITED', '请一分钟后再请求验证', 429)
    token = secrets.token_urlsafe(32)
    row = EmailVerification(user_id=actor.id, target_email=email, token_hash=hashlib.sha256(token.encode()).hexdigest(), expires_at=(now + timedelta(minutes=15)).isoformat())
    db.query(EmailVerification).filter(EmailVerification.user_id == actor.id).delete(synchronize_session=False)
    db.add(row); db.commit()
    try:
        send_message(account, email, '研发任务中心：验证收件邮箱', '请在任务中心邮箱验证入口输入此验证码（15分钟有效）：\n'+token+'\n若非本人操作，请忽略。')
    except Exception:
        db.query(EmailVerification).filter(EmailVerification.id == row.id).delete(synchronize_session=False)
        db.commit()
        raise
    return {'sent': True, 'expires_in_seconds': 900}


def confirm_binding(db, actor, token, *, legacy=False):
    if not isinstance(token, str) or not 20 <= len(token) <= 100:
        raise AppError('VALIDATION_ERROR', '邮箱验证码格式不正确')
    db.commit()
    if db.bind.dialect.name == 'sqlite':
        db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    row = db.scalar(select(EmailVerification).where(EmailVerification.user_id == actor.id, EmailVerification.token_hash == hashlib.sha256(token.encode()).hexdigest()))
    if not row or row.expires_at <= datetime.now(timezone.utc).isoformat():
        raise AppError('VALIDATION_ERROR', '邮箱验证码错误或已过期')
    user = db.get(User, actor.id)
    email = row.target_email or (user.email if legacy else None)
    if not email:
        raise AppError('VALIDATION_ERROR', '验证码没有对应邮箱，请重新申请')
    identity_available(db, email=email.lower(), exclude=actor.id)
    user.email = email.lower(); user.email_verified = True
    db.query(EmailVerification).filter(EmailVerification.user_id == actor.id).delete(synchronize_session=False)
    db.add(AuditEvent(actor_id=actor.id, action='user.email.bind', details={'user_id': actor.id}))
    commit_identity(db)
    return {'verified': True}
