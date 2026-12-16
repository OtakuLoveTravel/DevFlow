"""Opt-in HTTPS OAuth for pre-registered public MCP clients. No password or refresh grant."""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from html import escape
import hmac
import json
import os
import re
import secrets
from urllib.parse import parse_qsl, urlencode, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select

from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal, principal_for_user, session_cookie
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.models import AuditEvent, User, WebSession, now
from task_center.oauth_models import OAuthGrant
from task_center.services import TaskService

router = APIRouter(tags=['MCP OAuth'])
TOKEN_SECONDS = 900
CODE_SECONDS = 120
SCOPES = {'workbench:read':'个人工作台摘要与人工确认入口',
          'tasks:read':'已授权任务详情及项目', 'tasks:create':'创建草稿，不能发布或执行'}
NO_STORE = {'Cache-Control':'no-store', 'Pragma':'no-cache'}
CLIENT_ID = re.compile(r'[a-zA-Z0-9_.:-]{1,100}')


def _settings():
    issuer = os.getenv('TASK_CENTER_PUBLIC_URL','').rstrip('/')
    try:
        parsed = urlsplit(issuer)
        if (not parsed.hostname or parsed.username is not None or issuer != 'https://'+parsed.netloc
                or not re.fullmatch(r'[a-zA-Z0-9.\-\[\]:]+', parsed.netloc) or parsed.port == 0):
            return None
        clients = json.loads(os.getenv('TASK_CENTER_MCP_OAUTH_CLIENTS','{}'))
        if not clients or not isinstance(clients,dict):
            return None
        for client, callbacks in clients.items():
            if not CLIENT_ID.fullmatch(client) or not callbacks or not isinstance(callbacks,list):
                return None
            for callback in callbacks:
                if not isinstance(callback,str) or not callback.isascii() or re.search(r'[\s\\#*\x00-\x1f]', callback):
                    return None
                uri = urlsplit(callback)
                if (not uri.hostname or uri.scheme!='https' or uri.username is not None or uri.port==0
                        or uri.query or '?' in callback):
                    return None
    except (TypeError,ValueError):
        return None
    return issuer, clients


def _same_origin(request, issuer):
    return request.url.scheme == 'https' and request.headers.get('host','').lower()==urlsplit(issuer).netloc.lower()


def _enabled(request: Request):
    settings = _settings()
    if not settings or not _same_origin(request, settings[0]):
        raise HTTPException(404)
    return settings


def challenge():
    settings = _settings()
    if not settings:
        return 'Bearer'
    return f'Bearer resource_metadata="{settings[0]}/.well-known/oauth-protected-resource/mcp", scope="workbench:read"'


def check_transport(request, token):
    if token.startswith('tc_oauth_'):
        settings = _settings()
        if not settings or not _same_origin(request, settings[0]):
            raise AppError('UNAUTHENTICATED','OAuth 令牌需通过指定 HTTPS 入口使用',401)


def validate_grant(db, key):
    settings = _settings()
    grant = db.scalar(select(OAuthGrant).where(OAuthGrant.credential_id==key.id))
    if (not settings or not grant or grant.resource != settings[0]+'/mcp'
            or grant.redirect_uri not in settings[1].get(grant.client_id,[])
            or key.user_id != grant.user_id or key.scopes != grant.scopes or key.project_ids != grant.projects):
        raise AppError('UNAUTHENTICATED','OAuth 客户端或授权范围已失效',401)


@router.get('/.well-known/oauth-protected-resource')
@router.get('/.well-known/oauth-protected-resource/mcp')
def protected(settings=Depends(_enabled)):
    issuer,_ = settings
    return dict(resource=issuer+'/mcp', authorization_servers=[issuer], scopes_supported=list(SCOPES),
                bearer_methods_supported=['header'])


@router.get('/.well-known/oauth-authorization-server')
def metadata(settings=Depends(_enabled)):
    issuer,_ = settings
    return dict(issuer=issuer,authorization_endpoint=issuer+'/oauth/authorize',
                token_endpoint=issuer+'/oauth/token',revocation_endpoint=issuer+'/oauth/revoke',
                grant_types_supported=['authorization_code'],response_types_supported=['code'],
                code_challenge_methods_supported=['S256'],scopes_supported=list(SCOPES),
                token_endpoint_auth_methods_supported=['none'],revocation_endpoint_auth_methods_supported=['none'])


def _error(code='invalid_request'):
    return JSONResponse({'error':code},status_code=400,headers=NO_STORE)


def _authorization(request, settings):
    issuer,clients = settings
    params = request.query_params
    if (len(params.multi_items()) != len(params) or len(request.url.query)>4096
            or params.get('response_type')!='code' or params.get('redirect_uri') not in clients.get(params.get('client_id'),[])
            or params.get('resource')!=issuer+'/mcp' or params.get('code_challenge_method')!='S256'
            or not re.fullmatch('[a-zA-Z0-9_-]{43}', params.get('code_challenge',''))
            or not re.fullmatch(r'[!-~]{1,1024}',params.get('state',''))
            or set(params)-{'response_type','redirect_uri','client_id','resource','code_challenge',
                            'code_challenge_method','state','scope'}):
        return None
    scopes = list(dict.fromkeys(params.get('scope','workbench:read').split()))
    if not scopes or not set(scopes)<=SCOPES.keys():
        return None
    return scopes


def _session_hash(request):
    return sha256(request.cookies.get(session_cookie(),'').encode()).hexdigest()


def _html(content, nonce):
    policy = (f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
              "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
    return HTMLResponse(f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer">
<title>DevFlow · 授权远程插件</title>
<style nonce="{nonce}">body{{font:16px/1.65 system-ui;color:#183733;background:#eef5f2;margin:0}}
main{{max-width:520px;padding:28px;background:white;border-radius:18px;margin:7vh auto;overflow-wrap:anywhere}}
label{{display:block;padding:4px}}button,a{{color:#08644c;padding:9px 16px;border-radius:7px;font-size:16px}}
button{{border:1px solid #bbcdc9;background:white;cursor:pointer}}#yes{{background:#08644c;color:white}}
small{{color:#526961}}</style><main><strong>DevFlow</strong><h1>授权远程插件</h1>{content}</main></html>''',
                        headers={**NO_STORE,'Content-Security-Policy':policy,'Referrer-Policy':'no-referrer',
                                 'X-Frame-Options':'DENY'})


@router.get('/oauth/authorize')
def authorize(request: Request, settings=Depends(_enabled),db=Depends(get_db)):
    scopes = _authorization(request,settings)
    if not scopes:
        return _error()
    nonce = secrets.token_urlsafe(20)
    try:
        actor = get_principal(request,db)
    except AppError as exc:
        if exc.status not in (401,428):
            raise
        return _html('<p>请在新标签页登录 DevFlow，完成后回来刷新此页。</p>'
                     '<a href="/" target="_blank" rel="noopener noreferrer">打开登录页</a>',nonce)
    if actor.role=='viewer':
        raise AppError('FORBIDDEN','只读成员不能授权插件',403)
    session = db.scalar(select(WebSession).where(WebSession.token_hash==_session_hash(request)))
    projects = TaskService(db,actor).get_visible_projects()
    rows = ''.join(f'<label><input type="checkbox" value="{escape(p["id"])}"> {escape(p["name"])}</label>'
                   for p in projects) or '<p>暂无可授权项目。</p>'
    labels = ''.join(f'<li>{SCOPES[s]} <small>{s}</small></li>' for s in scopes)
    params = request.query_params
    return _html(f'''<p>当前账号　{escape(actor.name)}<br>客户端　<b>{escape(params["client_id"])}</b>
<br>回调地址　{escape(params["redirect_uri"])}</p>
<p>插件可在 15 分钟内以你的身份访问以下内容。请确认你信任此客户端及其数据处理方式。</p>
<ul>{labels}</ul><h2>授权项目</h2>{rows}
<p id="message" role="status"></p>
<button id="no">拒绝</button> <button id="yes">同意授权</button>
<script nonce="{nonce}">
const decide=async approve=>{{
 const project_ids=Array.from(document.querySelectorAll("input:checked"),el=>el.value);
 const msg=document.getElementById("message");
 if(approve&&!project_ids.length){{msg.textContent="请选择项目";return}}
 document.querySelectorAll("button").forEach(b=>b.disabled=true);
 try{{
  const res=await fetch(location.href,{{method:"POST",headers:{{"content-type":"application/json",
  "x-csrf-token":"{escape(session.csrf)}"}},body:JSON.stringify({{approve,project_ids}})}});
  if(!res.ok)throw Error();
  location.replace((await res.json()).redirect_to);
 }}catch{{msg.textContent="授权未完成，请刷新后核对登录状态和项目权限。"}}
}};
document.getElementById("yes").onclick=()=>decide(true);
document.getElementById("no").onclick=()=>decide(false);
</script>''',nonce)


class Consent(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    approve: bool
    project_ids: list[str] = Field(max_length=500)


@router.post('/oauth/authorize')
def consent(request: Request, data: Consent, settings=Depends(_enabled), actor=Depends(get_principal),db=Depends(get_db)):
    scopes = _authorization(request,settings)
    if not scopes or request.headers.get('origin',settings[0]) != settings[0]:
        return _error()
    params = request.query_params
    reply = {'state':params['state']}
    if data.approve:
        projects = list(dict.fromkeys(data.project_ids))
        if not projects or not set(projects)<={p['id'] for p in TaskService(db,actor).get_visible_projects()}:
            return _error('access_denied')
        reply['code'] = secrets.token_urlsafe(32)
        db.execute(delete(OAuthGrant).where(OAuthGrant.credential_id.is_(None),OAuthGrant.expires_at<=now()))
        db.add(OAuthGrant(code_hash=sha256(reply['code'].encode()).hexdigest(), client_id=params['client_id'],
                          redirect_uri=params['redirect_uri'],resource=params['resource'],scopes=scopes,
                          challenge=params['code_challenge'],user_id=actor.id,session_hash=_session_hash(request),
                          projects=projects,expires_at=(datetime.now(timezone.utc)+timedelta(seconds=CODE_SECONDS)).isoformat()))
        db.commit()
    else:
        reply['error'] = 'access_denied'
    return JSONResponse({'redirect_to':params['redirect_uri']+'?'+urlencode(reply)},headers=NO_STORE)


async def _form(request: Request):
    if (request.headers.get('content-type','').split(';')[0].strip()!='application/x-www-form-urlencoded'
            or request.headers.get('authorization') or request.url.query):
        return {}
    body = bytearray()
    async for part in request.stream():
        if len(body)+len(part)>8192:
            return {}
        body.extend(part)
    try:
        pairs = parse_qsl(body.decode('ascii'),keep_blank_values=True,strict_parsing=True,max_num_fields=12)
    except ValueError:
        return {}
    return dict(pairs) if len(pairs)==len(dict(pairs)) else {}


def _revoke(db, grant):
    key = db.get(AgentCredential,grant.credential_id)
    if key and key.active:
        key.active = False
        db.add(AuditEvent(actor_id=grant.user_id,action='agent.credential.revoke',
                          details={'credential_id':key.id,'client_id':grant.client_id}))
        db.commit()


@router.post('/oauth/token')
def token(settings=Depends(_enabled), form=Depends(_form), db=Depends(get_db)):
    from task_center.entrypoints.mcp.service import issue_credential
    issuer,clients = settings
    client_id = form.get('client_id')
    verifier = form.get('code_verifier','')
    if form.get('grant_type') != 'authorization_code':
        return _error('unsupported_grant_type')
    if (not re.fullmatch(r'[a-zA-Z0-9._~-]{43,128}',verifier) or not form.get('code')
            or form.get('resource')!=issuer+'/mcp' or form.get('redirect_uri') not in clients.get(client_id,[])
            or set(form)-{'grant_type','client_id','redirect_uri','resource','code_verifier','code'}):
        return _error()
    db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    grant = db.get(OAuthGrant,sha256(form['code'].encode()).hexdigest())
    challenge_value = base64.urlsafe_b64encode(sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    if (not grant or grant.client_id!=client_id or grant.redirect_uri!=form['redirect_uri']
            or grant.resource!=form['resource'] or not hmac.compare_digest(challenge_value,grant.challenge)):
        return _error('invalid_grant')
    if grant.credential_id:
        _revoke(db,grant)
        return _error('invalid_grant')
    session = db.scalar(select(WebSession).where(WebSession.token_hash==grant.session_hash))
    user = db.get(User,grant.user_id)
    if (grant.expires_at<=now() or not user or not user.active or not session
            or session.user_id!=grant.user_id or session.expires_at<=now()):
        return _error('invalid_grant')
    try:
        key = issue_credential(db,principal_for_user(user),dict(user_id=user.id, name='OAuth · '+client_id[:80],
                               project_ids=grant.projects, scopes=grant.scopes),
                               oauth_expiry=(datetime.now(timezone.utc)+timedelta(seconds=TOKEN_SECONDS)).isoformat())
    except AppError:
        db.rollback()
        return _error('invalid_grant')
    grant.credential_id=key['id']
    db.commit()
    return JSONResponse(dict(access_token=key['token'],token_type='Bearer',expires_in=TOKEN_SECONDS,
                             scope=' '.join(grant.scopes)),headers=NO_STORE)


@router.post('/oauth/revoke')
def revoke(settings=Depends(_enabled), form=Depends(_form), db=Depends(get_db)):
    from task_center.entrypoints.mcp.service import token_digest
    if not form.get('token') or form.get('client_id') not in settings[1]:
        return _error()
    db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    grant = db.scalar(select(OAuthGrant).join(AgentCredential).where(
        AgentCredential.token_hash==token_digest(form['token']), OAuthGrant.client_id==form['client_id']))
    if grant:
        _revoke(db,grant)
    return Response(status_code=200,headers=NO_STORE)
