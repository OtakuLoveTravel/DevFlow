"""Single-process, short-lived device grants. Only credential digests survive restart."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
from ipaddress import ip_address, ip_network
import math
import secrets
from threading import Lock
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from task_center.agent_subscription import public_base
from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import Principal, get_principal, session_cookie
from task_center.entrypoints.mcp.tools import PLATFORM_SCOPE
from task_center.entrypoints.mcp.service import WORKSPACE_READ, human_credential_actor, issue_credential
from task_center.models import WebSession
from task_center.services import TaskService

router = APIRouter(prefix='/api/v1/plugin-pairing', tags=['插件设备授权'])
TTL = 600
INTERVAL = 3
MAX_GRANTS = 256
_lock = Lock()
_display_secret = secrets.token_bytes(32)
_starts: deque[tuple[float, str]] = deque()
_polls: deque[float] = deque()


class Body(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')


class Start(Body):
    client: Literal['codex', 'claude', 'codebuddy', 'codebuddy-ide', 'cursor']
    native_approval_key: str | None = Field(default=None,pattern=r'^04[a-f0-9]{128}$')


class Approval(Body):
    project_ids: list[str] = Field(max_length=500)
    all_projects: bool = False
    can_create: bool
    can_dispatch: bool = False
    can_work: bool = False
    can_claim: bool = False
    can_decide: bool = False
    can_author: bool = False
    can_platform: bool = False
    can_read_workspace: bool = False
    can_confirm_natively: bool = False
    native_approval_fingerprint: str | None = Field(default=None,pattern=r'^[a-f0-9]{24}$')
    trust_http: bool

    @model_validator(mode='after')
    def validate_selection(self):
        if (self.can_decide or self.can_author or self.can_claim) and not self.can_work:
            raise ValueError('直接操作需同时授权对话处理')
        if self.can_platform:
            if not self.all_projects or self.project_ids:
                raise ValueError('平台操作必须单独选择本人全部可见范围')
            if not self.can_work and any((self.can_create,self.can_dispatch,self.can_read_workspace,
                                         self.can_confirm_natively)):
                raise ValueError('独立平台授权不能混用任务权限')
            if not self.can_work:
                return self
        if self.all_projects:
            if self.project_ids or not (self.can_create and self.can_dispatch and self.can_work):
                raise ValueError('全部项目需选择全部插件功能并留空项目列表')
        elif not self.project_ids:
            raise ValueError('请至少选择一个项目')
        return self


class Poll(Body):
    id: str = Field(min_length=1, max_length=128)
    device_code: str = Field(min_length=1, max_length=128, repr=False)


@dataclass
class Grant:
    client: str
    device_hash: bytes
    deadline: float
    status: str = 'pending'
    next_poll: float = 0
    redeeming: bool = False
    user_id: str = ''
    session_hash: str = ''
    base: str = ''
    projects: tuple[str, ...] = ()
    all_projects: bool = False
    can_create: bool = False
    can_dispatch: bool = False
    can_work: bool = False
    can_claim: bool = False
    can_decide: bool = False
    can_author: bool = False
    can_platform: bool = False
    can_read_workspace: bool = False
    native_approval_key: str | None = None
    can_confirm_natively: bool = False
    native_http_confirmed: bool = False
    native_origin: str = ''


_grants: dict[str, Grant] = {}


def _display_code(ident):
    # Comparison only. Neither this code nor the public URL can redeem a grant.
    digest = hmac.digest(_display_secret, ident.encode(), 'sha256')
    alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    code = ''.join(alphabet[b % len(alphabet)] for b in digest[:8])
    return code[:4] + '-' + code[4:]


def _origin(trust_http):
    base = public_base()
    url = urlsplit(base)
    if url.scheme == 'https' or url.hostname == 'localhost':
        return base
    try:
        ip = ip_address(url.hostname)
    except ValueError:
        ip = None
    if ip and ip.is_loopback:
        return base
    if ip and any(ip in ip_network(net) for net in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')):
        if trust_http:
            return base
        raise AppError('HTTP_CONFIRMATION_REQUIRED', '请明确确认内网 HTTP 明文传输风险', 403)
    raise AppError('HTTPS_REQUIRED', '插件授权须使用 HTTPS 或受信内网地址', 403)


def _limited():
    raise AppError('RATE_LIMITED', '请求过于频繁，请稍后重试', 429)


@router.post('/start')
def start(data: Start, request: Request):
    base=_origin(True)  # No credential is issued here. Approval separately checks consent.
    if data.native_approval_key:
        from task_center.native_approval import lan_http, matching_origin, public_key
        if not matching_origin(request,base) or not (base.startswith('https://') or lan_http(base)) or data.client!='codex':
            raise AppError('FORBIDDEN','本机本人确认仅支持 HTTPS 或可信内网 HTTP Codex 配对',403)
        public_key(data.native_approval_key)
    peer = request.client.host if request.client else 'unknown'
    with _lock:
        now = monotonic()
        for key in [k for k, g in _grants.items() if g.deadline <= now]:
            del _grants[key]
        while _starts and _starts[0][0] <= now - 60:
            _starts.popleft()
        if len(_grants) >= MAX_GRANTS or len(_starts) >= 60 or sum(p == peer for _, p in _starts) >= 12:
            _limited()
        _starts.append((now, peer))
        ident, secret = secrets.token_urlsafe(24), secrets.token_urlsafe(32)
        _grants[ident] = Grant(data.client, hashlib.sha256(secret.encode()).digest(), now + TTL,
                               native_approval_key=data.native_approval_key,native_origin=base if data.native_approval_key else '')
        return dict(id=ident, device_code=secret, user_code=_display_code(ident), expires_in=TTL, interval=INTERVAL)


def _browser_grant(ident, actor):
    grant = _grants.get(ident)
    if not grant or grant.deadline <= monotonic() or grant.user_id and grant.user_id != actor.id:
        return None
    return grant


@router.get('/{ident}')
def inspect(ident: str, request:Request, actor=Depends(get_principal)):
    with _lock:
        grant = _browser_grant(ident, actor)
        if not grant:
            return dict(client=None, user_code=None, status='expired', expires_in=0)
        from task_center.native_approval import fingerprint, matching_origin
        extra={}
        if grant.native_approval_key and grant.native_origin==public_base() and matching_origin(request,grant.native_origin):
            extra={'native_approval':True,'native_approval_fingerprint':fingerprint(grant.native_approval_key)}
        return dict(client=grant.client, user_code=_display_code(ident), status=grant.status,
                    expires_in=max(0, math.ceil(grant.deadline - monotonic())),**extra)


def _pending(ident, actor):
    grant = _browser_grant(ident, actor)
    if not grant or grant.status != 'pending':
        raise AppError('PAIRING_CLOSED', '配对请求已处理或过期', 409)
    return grant


@router.post('/{ident}/approve')
def approve(ident: str, data: Approval, request: Request, actor=Depends(get_principal), db=Depends(get_db)):
    base = _origin(data.trust_http)
    actor = human_credential_actor(db, actor, allow_viewer=data.can_platform and not data.can_work)
    projects = tuple(dict.fromkeys(data.project_ids))
    if not set(projects) <= {p['id'] for p in TaskService(db, actor).get_visible_projects()}:
        raise AppError('FORBIDDEN', '请选择本人获准访问的项目', 403)
    with _lock:
        grant = _pending(ident, actor)
        if (data.can_decide or data.can_author or data.can_claim) and grant.client != 'codex':
            raise AppError('FORBIDDEN', '仅支持 Codex 配对委托', 403)
        if grant.client == 'cursor' and (data.can_dispatch or data.can_work or data.can_read_workspace):
            raise AppError('FORBIDDEN', 'Cursor 试验版仅支持读取和可选的草稿创建权限', 403)
        if data.can_confirm_natively:
            from task_center.native_approval import fingerprint, lan_http, matching_origin
            if not grant.native_approval_key or grant.native_origin!=base or not matching_origin(request,base):
                raise AppError('FORBIDDEN','本机本人确认不在原配对地址',403)
            if base.startswith('http://'):
                if (not lan_http(base) or not data.trust_http or not hmac.compare_digest(
                        fingerprint(grant.native_approval_key),data.native_approval_fingerprint or '')):
                    raise AppError('FORBIDDEN','内网 HTTP 须由本人确认明文传输并核对插件显示的本机公钥指纹',403)
                grant.native_http_confirmed=True
        grant.can_confirm_natively=data.can_confirm_natively
        grant.user_id = actor.id
        grant.session_hash = hashlib.sha256(request.cookies[session_cookie()].encode()).hexdigest()
        if data.all_projects and grant.client != 'codex' and not (data.can_platform and not data.can_work):
            raise AppError('FORBIDDEN', '仅 Codex 支持动态项目授权', 403)
        grant.can_platform = data.can_platform
        grant.all_projects = data.all_projects
        grant.projects = projects
        grant.base = base
        grant.can_create = data.can_create
        grant.can_dispatch = data.can_dispatch
        grant.can_work = data.can_work
        grant.can_claim = data.can_claim
        grant.can_decide = data.can_decide
        grant.can_author = data.can_author
        grant.can_read_workspace = data.can_read_workspace
        grant.status = 'approved'
        return {'status': grant.status}


@router.post('/{ident}/deny')
def deny(ident: str, data: Body, actor=Depends(get_principal)):
    with _lock:
        grant = _pending(ident, actor)
        grant.status = 'denied'
        grant.user_id = actor.id
        return {'status': grant.status}


def _redeem(db, grant):
    # Lock SQLite before re-reading the original login and current project membership.
    db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    session = db.scalar(select(WebSession).where(WebSession.token_hash == grant.session_hash))
    if grant.deadline <= monotonic():
        return {'status':'expired'}
    if (not session or session.user_id != grant.user_id or
            session.expires_at <= datetime.now(timezone.utc).isoformat() or grant.base != public_base()):
        return {'status':'denied'}
    actor = human_credential_actor(db, Principal(grant.user_id, '', ''),
                                   allow_viewer=grant.can_platform and not grant.can_work)
    scopes = ['tasks:read', 'workbench:read'] + (['tasks:create'] if grant.can_create else [])
    if grant.can_dispatch:
        scopes.append('tasks:dispatch')
    if grant.can_read_workspace:
        scopes.append(WORKSPACE_READ)
    if grant.can_author:
        scopes.append('workbench:author')
    if grant.can_decide:
        scopes.append('workbench:decide')
    if grant.can_claim:
        scopes.append('workbench:claim')
    if grant.can_work:
        scopes.extend(['workbench:execute', 'tasks:claim', 'tasks:write', 'results:submit', 'files:read', 'files:write'])
    if grant.can_platform:
        scopes = [*scopes, PLATFORM_SCOPE] if grant.can_work else [PLATFORM_SCOPE]
    credential = issue_credential(db, actor, dict(account_access=grant.can_platform, name=f'DevFlow · {grant.client}', user_id=actor.id,
                                                 project_ids=list(grant.projects), scopes=scopes, expires_in_days=90),
                                  interactive=grant.can_work, all_projects=grant.all_projects,
                                  workspace_read=grant.can_read_workspace, paired=True)
    if grant.can_confirm_natively and grant.native_approval_key:
        from task_center.native_approval import register
        register(db,credential['id'],grant.native_approval_key,allow_http=grant.native_http_confirmed)
        db.commit()
    return dict(status='connected', token=credential['token'], credential_id=credential['id'],
                expires_at=credential['expires_at'])


@router.post('/poll')
def poll(data: Poll, db=Depends(get_db)):
    digest = hashlib.sha256(data.device_code.encode()).digest()
    with _lock:
        now = monotonic()
        while _polls and _polls[0] <= now - 1:
            _polls.popleft()
        if len(_polls) >= MAX_GRANTS:
            _limited()
        _polls.append(now)
        grant = _grants.get(data.id)
        if not grant or grant.deadline <= now or not hmac.compare_digest(digest, grant.device_hash):
            return {'status':'expired'}
        if grant.status == 'pending':
            if grant.next_poll > now:
                _limited()
            grant.next_poll = now + INTERVAL
        if grant.status != 'approved':
            return {'status':grant.status}
        if grant.redeeming:
            return {'status':'pending'}
        grant.redeeming = True  # Reserve the only redemption without holding a lock across DB I/O.
    result = {'status':'denied'}
    try:
        result = _redeem(db, grant)
    except AppError:
        # A client must not learn which approval/session/membership check failed.
        db.rollback()
    finally:
        with _lock:
            grant.status = result['status']
            grant.redeeming = False
            grant.session_hash = ''
            grant.projects = ()
    return result
