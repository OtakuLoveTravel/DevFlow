"""Typed MCP preparations with owner-only browser confirmation."""
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from html import escape

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import delete, func, select

from task_center.agent_subscription import public_base
from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal, session_cookie
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.integrations.records import Setting
from task_center.models import WebSession
from task_center.workspace_changes import ACTIONS, apply_confirmed, assess

_PREFIX = 'workspace_intent:'
_ROUTE = '/api/v1/workspace-change'
router = APIRouter(prefix='/workspace-change')
_ID = dict(type='string',pattern=r'^[A-Za-z0-9_-]{1,128}$')
_VALUE = dict(oneOf=[dict(type='string', minLength=1,maxLength=200),dict(type='integer',minimum=1,maximum=300)])
_FIELDS = dict(action=dict(type='string',enum=list(ACTIONS)),project_id=_ID,target_id=_ID,expected=_VALUE,value=_VALUE)
MCP_SCHEMAS = {
    'prepare_workspace_change':dict(type='object',properties=_FIELDS,required=list(_FIELDS)),
    'get_workspace_settings':dict(type='object',properties={'project_id':_ID},required=['project_id']),
}
MCP_DESCRIPTIONS = {
    'prepare_workspace_change':'准备项目或团队改名、全局模型超时调整；需要本人工作区配对与管理权限。仅生成短时链接，不会直接修改。',
    'get_workspace_settings':'仅管理员在本人全部项目工作区授权下读取模型请求超时秒数，不读取密钥、主机或邮件配置。',
}
MCP_SCOPES = dict.fromkeys(MCP_SCHEMAS,'workspace:read')
MCP_WRITES = {'prepare_workspace_change'}


def _now():
    return datetime.now(timezone.utc).isoformat()


def execute(db,credential,actor,name,args):
    if name == 'get_workspace_settings':
        from task_center.entrypoints.mcp.service import _credential_projects, credential_expired
        from task_center.integrations.providers import model_config
        from task_center.models import User
        user=db.get(User,actor.id,populate_existing=True)
        if (not user or not user.active or user.role!='admin' or user.must_change_password
                or credential.created_by!=actor.id or credential.user_id!=actor.id or not credential.active
                or credential_expired(credential) or not credential.all_projects or
                not {'workspace:read','tasks:read'} <= set(credential.scopes)
                or args['project_id'] not in _credential_projects(db,credential,user)):
            raise AppError('FORBIDDEN','无权查看全局设置',403)
        return {'timeout_seconds':model_config(db).get('timeout_seconds',60)}
    change,_=assess(db,credential,actor,{key:args[key] for key in _FIELDS})
    pending=Setting.key.startswith(_PREFIX, autoescape=True)
    db.execute(delete(Setting).where(pending,Setting.value['expires_at'].as_string() <= _now()))
    count=db.scalar(select(func.count()).select_from(Setting).where(
        pending,Setting.value['owner'].as_string()==actor.id))
    if count>=10:
        raise AppError('RATE_LIMITED','待确认请求过多，请稍后重试',429)
    ident=secrets.token_hex(32)
    expires_at=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat()
    db.add(Setting(key=_PREFIX+ident,value=dict(owner=actor.id,credential_id=credential.id,
                   change=change,expires_at=expires_at)))
    return dict(url=public_base()+_ROUTE+'/'+ident,change=change,expires_at=expires_at)


def _entry(db,actor,ident):
    row=db.get(Setting,_PREFIX+ident) if re.fullmatch('[a-f0-9]{64}',ident) else None
    if not row or row.value['owner']!=actor.id or row.value['expires_at']<=_now():
        raise AppError('NOT_FOUND','确认请求不存在或已失效',404)
    return row


@router.get('/{ident}')
def review(ident:str,request:Request,actor=Depends(get_principal),db=Depends(get_db)):
    row=_entry(db,actor,ident)
    credential=db.get(AgentCredential,row.value['credential_id'])
    if not credential:
        raise AppError('NOT_FOUND','确认请求不存在或已失效',404)
    change,_=assess(db,credential,actor,row.value['change'])
    digest=hashlib.sha256(request.cookies[session_cookie()].encode()).hexdigest()
    session=db.scalar(select(WebSession).where(WebSession.token_hash==digest))
    if not session or session.user_id!=actor.id or session.expires_at<=_now():
        raise AppError('UNAUTHENTICATED','请重新登录',401)
    label={'rename_project':'项目改名','rename_team':'团队改名','set_model_timeout':'全局模型超时'}[change['action']]
    csrf=escape(session.csrf,quote=True)
    nonce=secrets.token_urlsafe(18)
    html=f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>确认 DevFlow 工作区变更</title><main><h1>确认 DevFlow 工作区变更</h1>
<dl><dt>操作</dt><dd>{label}</dd><dt>原值</dt><dd>{escape(str(change['expected']))}</dd>
<dt>新值</dt><dd>{escape(str(change['value']))}</dd></dl>
<button type="button" id="approve" data-csrf="{csrf}">确认并保存</button><p id="result" role="status"></p>
</main><script nonce="{nonce}">
const approval=document.getElementById('approve'), statusText=document.getElementById('result')
approval.onclick=async()=>{{
 approval.disabled=true
 try {{
   const r=await fetch(location.pathname,{{method:'POST',redirect:'error',headers:{{'x-csrf-token':approval.dataset.csrf}}}})
   statusText.textContent=r.ok?'已保存。可返回 Codex。':'未保存：请求可能失效、权限变化或原值已被修改。'
 }} catch {{statusText.textContent='未能确认保存结果，请回平台核对。'}}
}}
</script></html>"""
    return HTMLResponse(html,headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
        'Content-Security-Policy':f"default-src 'none'; script-src 'nonce-{nonce}'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"})


@router.post('/{ident}')
def confirm(ident:str,request:Request,actor=Depends(get_principal),db=Depends(get_db)):
    # get_principal already enforces session + CSRF. Recheck them after the lock,
    # so logout and membership/offboarding cannot race the write.
    db.rollback()
    db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    current=get_principal(request,db)
    if current.id!=actor.id:
        raise AppError('FORBIDDEN','仅本人可确认',403)
    return apply_change(db,current,ident)


def apply_change(db,current,ident):
    row=_entry(db,current,ident)
    credential=db.get(AgentCredential,row.value['credential_id'])
    if not credential:
        raise AppError('NOT_FOUND','确认请求不存在或已失效',404)
    change=apply_confirmed(db,credential,current,row.value['change'])
    db.delete(row)
    db.commit()
    return dict(ok=True,change=change)
