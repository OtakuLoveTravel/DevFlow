import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import unquote
from fastapi import Depends, Request
from sqlalchemy import select
from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.models import User, WebSession

@dataclass
class Principal:
    id: str
    role: str
    name: str
    agent_id: str | None = None
    scopes: list[str] = field(default_factory=list)
    project_ids: list[str] = field(default_factory=list)
    delegated_by: str | None = None

def reads_organization(actor):
    """仅授予业务数据的查看范围，不授予管理权或代理权限。"""
    return not actor.agent_id and actor.role in ('admin', 'viewer')


# 按已匹配的路由而非 URL 前缀授权。任务归属、版本和具体动作继续由 TaskService 校验。
_VIEWER_REQUESTS = frozenset({
    ('POST', '/platform-reviews/{ident}'),
    ('POST', '/plugin-pairing/{ident}/approve'), ('POST', '/plugin-pairing/{ident}/deny'),
    ('DELETE', '/agent-credentials/{credential_id}'),
    ('POST', '/auth/locale'), ('POST', '/auth/gender'), ('POST', '/auth/logout'), ('POST', '/auth/password/change'),
    ('POST', '/auth/email/bind/request'), ('POST', '/auth/email/bind/confirm'),
    ('POST', '/auth/email-verification/request'), ('POST', '/auth/email-verification/confirm'),
    ('POST', '/tasks'), ('PATCH', '/tasks/{ident}'), ('POST', '/tasks/{ident}/{action}'),
    ('POST', '/github-references/preview'),
    ('POST', '/tasks/batch-drafts'), ('POST', '/tasks/batch-publish'), ('POST', '/files'),
})


def hash_password(password):
    salt = os.urandom(16)
    return salt.hex() + ":" + hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1).hex()

def verify_password(password, encoded):
    try:
        salt, digest = encoded.split(":")
        return hmac.compare_digest(hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex(), digest)
    except (ValueError, TypeError):
        return False

def principal_for_user(user):
    return Principal(user.id, user.role, user.name)

def require_manager(principal):
    if principal.role not in ("admin", "manager") or principal.agent_id:
        raise AppError("FORBIDDEN", "需要主管权限", 403)

def session_cookie():
    return os.getenv('TASK_CENTER_SESSION_COOKIE') or 'tc_session'


def get_principal(request: Request, db=Depends(get_db)):
    # 仅同进程的、按动作绑定的 MCP 调用可以携带此对象。普通 HTTP 头不能创建它。
    invocation = request.scope.get('devflow.platform')
    if invocation is not None:
        from task_center.entrypoints.mcp.platform import AccountCall
        if not isinstance(invocation, AccountCall):
            raise AppError('UNAUTHENTICATED', '平台授权无效', 401)
        user = invocation.authorize(request, db)
    else:
        token = request.cookies.get(session_cookie(), "")
        session = db.scalar(select(WebSession).where(WebSession.token_hash == hashlib.sha256(token.encode()).hexdigest())) if token else None
        if not session or session.expires_at <= datetime.now(timezone.utc).isoformat():
            raise AppError("UNAUTHENTICATED", "请先登录", 401)
        user = db.get(User, session.user_id)
        if not user or not user.active:
            raise AppError("UNAUTHENTICATED", "账号已禁用", 401)
        # 同源标签页共用 Cookie。客户端只能要求账号仍然匹配，不能用请求头指定身份。
        expected = request.headers.get("x-devflow-account")
        if expected is not None and unquote(expected) != user.id:
            raise AppError("SESSION_CHANGED", "登录账号已变更，请重新打开工作空间", 401)
        if request.method not in ("GET", "HEAD", "OPTIONS") and not hmac.compare_digest(request.headers.get("x-csrf-token", ""), session.csrf):
            raise AppError("CSRF_INVALID", "请求校验失败，请重新登录", 403)
    allowed = {'/api/v1/auth/me', '/api/v1/auth/logout', '/api/v1/auth/password/change'}
    if user.must_change_password and request.url.path not in allowed:
        raise AppError("PASSWORD_CHANGE_REQUIRED", "首次登录请先修改密码", 428)
    if user.role == 'viewer' and request.method not in ('GET', 'HEAD', 'OPTIONS'):
        path = request.scope['route'].path.removeprefix('/api/v1')
        if (request.method, path) not in _VIEWER_REQUESTS:
            raise AppError('FORBIDDEN', '只读成员仅可维护本人创建的任务和登录信息', 403)
    request.state.principal = principal_for_user(user)
    if invocation is not None:
        request.state.principal.delegated_by = invocation.credential_id
    review = request.scope.get('devflow.review')
    if review is not None:
        review.check(request, db, request.state.principal)
    return request.state.principal
