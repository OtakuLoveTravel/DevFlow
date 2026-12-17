"""Select, preview and explicitly publish a batch in an owner-authenticated browser."""
import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from html import escape

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import Column, ForeignKey, Integer, JSON, String, UniqueConstraint, select

from task_center.agent_subscription import public_base
from task_center.core.database import Base, get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal, principal_for_user, session_cookie
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.models import Task, User, WebSession, now
from task_center.services import TaskService, recycled

PREVIEW='preview_selected_task_drafts'
CREATE='create_batch_publish_intent'
TOOLS={PREVIEW, CREATE}
SCHEMA=dict(type='object',required=['tasks'],properties={'tasks':dict(type='array',minItems=1,maxItems=100,
    items=dict(type='object',additionalProperties=False,required=['id','expected_version'],properties={
    'id':dict(type='string',minLength=1,maxLength=128),'expected_version':dict(type='integer',minimum=1)}))})
MCP_SCHEMAS=dict.fromkeys(TOOLS,SCHEMA)
MCP_DESCRIPTIONS={
    PREVIEW:'只读核对所选草稿的发布权限、状态与版本，任何一条不符即拒绝整批，不会发布。',
    CREATE:'准备本人网页登录确认的短时批量发布链接；此工具不会发布，必须由本人核对并确认。',
}
MCP_SCOPES=dict.fromkeys(TOOLS,'tasks:manage')
MCP_WRITES={CREATE}
router=APIRouter(prefix='/devflow-batch-publish',tags=['本人确认批量发布'])


class BatchPublishIntent(Base):
    __tablename__='batch_publish_intents'
    __table_args__=(UniqueConstraint('credential_id','request_hash'),)
    digest=Column(String,primary_key=True)
    request_hash=Column(String,nullable=False)
    params_hash=Column(String,nullable=False)
    credential_id=Column(String,ForeignKey('agent_credentials.id'),nullable=False)
    user_id=Column(String,ForeignKey('users.id'),nullable=False)
    tasks=Column(JSON,nullable=False)
    expires_at=Column(String,nullable=False)
    consumed_at=Column(String,nullable=True)
    published_count=Column(Integer,nullable=True)


def grants(key):
    scopes=set(key.scopes)
    return 'tasks:read' in scopes and ('tasks:manage' in scopes or
        ({'workspace:read','workbench:read'} <= scopes and key.created_by==key.user_id and key.name=='DevFlow · codex'))


def _sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _validate_key(db,key,actor):
    from task_center.entrypoints.mcp.service import _credential_projects, credential_expired
    user=db.get(User,actor.id,populate_existing=True)
    if (not user or not user.active or user.must_change_password or user.role=='viewer'
            or not key or key.user_id!=actor.id or not key.active or credential_expired(key)
            or key.id.startswith('oauth_') or not grants(key)):
        raise AppError('FORBIDDEN','项目或凭证授权已失效',403)
    if 'workbench:execute' in key.scopes:
        from task_center.devices import check_interactive_device
        check_interactive_device(db,key)
    return TaskService(db,principal_for_user(user)), _credential_projects(db,key,user)


def _preview(db,key,actor,selected):
    service, projects=_validate_key(db,key,actor)
    if len({entry['id'] for entry in selected})!=len(selected):
        raise AppError('VALIDATION_ERROR','不能重复选择同一任务',422)
    rows=[]
    for entry in selected:
        task=db.get(Task,entry['id'],populate_existing=True)
        if not task or task.project_id not in projects or (key.task_types and task.type not in key.task_types) or not service.can_access(task):
            raise AppError('NOT_FOUND','任务不存在或未授权',404)
        if not service.manages(task):
            raise AppError('FORBIDDEN','本人当前没有该任务的发布权限',403)
        if task.version!=entry['expected_version']:
            raise AppError('VERSION_CONFLICT','所选草稿已更新，请刷新后重新选择',409)
        if task.status!='draft' or recycled(task):
            raise AppError('INVALID_TRANSITION','仅可批量发布尚未发布的任务草稿',409)
        rows.append({k:getattr(task,k) for k in ('id','number','title','version','status')})
    return dict(action='publish',count=len(rows),items=rows,requires_confirmation=True)


def execute(db,key,actor,name,args):
    if name!=PREVIEW:
        raise AppError('FORBIDDEN','批量发布必须由本人网页登录确认',403)
    return _preview(db,key,actor,args['tasks'])


def create_intent(db,key,actor,args,token):
    from task_center.entrypoints.mcp.service import validate_request_id
    request_id=validate_request_id(args['request_id'])
    request_hash=_sha(request_id)
    selected=args['tasks']
    params_hash=_sha(json.dumps(selected,sort_keys=True,separators=(',',':')))
    ident=hmac.digest(token.encode(),('batch-publish:'+request_id).encode(),'sha256').hex()
    digest=_sha(ident)
    row=db.scalar(select(BatchPublishIntent).where(BatchPublishIntent.credential_id==key.id,
        BatchPublishIntent.request_hash==request_hash))
    if row and (row.params_hash!=params_hash or row.digest!=digest):
        raise AppError('IDEMPOTENCY_KEY_REUSED','请为新的操作使用新请求编号',409)
    if row and (row.consumed_at or row.expires_at<=now()):
        raise AppError('INTENT_CLOSED','操作已确认或已过期，请刷新任务',410)
    _preview(db,key,actor,selected)
    if not row:
        row=BatchPublishIntent(digest=digest,request_hash=request_hash,params_hash=params_hash,
            credential_id=key.id,user_id=actor.id,tasks=selected,
            expires_at=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat())
        db.add(row)
    url=public_base()+'/devflow-batch-publish/'+ident
    db.commit()
    return dict(id=ident,action='publish',count=len(selected),expires_at=row.expires_at,url=url)


def _entry(db,actor,ident):
    if actor.agent_id or not re.fullmatch('[0-9a-f]{64}',ident):
        raise AppError('NOT_FOUND','未找到本人操作请求',404)
    row=db.get(BatchPublishIntent,_sha(ident))
    if not row or row.user_id!=actor.id:
        raise AppError('NOT_FOUND','未找到本人操作请求',404)
    if not row.consumed_at and row.expires_at<=now():
        raise AppError('INTENT_CLOSED','操作已过期，请刷新任务',410)
    key=db.get(AgentCredential,row.credential_id,populate_existing=True)
    _validate_key(db,key,actor)
    return row,key


@router.get('/{ident}',response_class=HTMLResponse)
def review(ident:str,request:Request,db=Depends(get_db)):
    try:
        actor=get_principal(request,db)
    except AppError as error:
        if error.code not in ('UNAUTHENTICATED','PASSWORD_CHANGE_REQUIRED'):
            raise
        return HTMLResponse('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>DevFlow · 本人确认</title><main><h1>请先登录 DevFlow</h1><p><a href="/" target="_blank" rel="noopener">在新标签登录</a>，然后回到此页刷新。</p></main></html>',
            status_code=401,headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer',
                'Content-Security-Policy':"default-src 'none'; frame-ancestors 'none'; base-uri 'none'"})
    row,key=_entry(db,actor,ident)
    nonce=secrets.token_urlsafe(18)
    if row.consumed_at:
        page=f'<main><h1>已发布 {row.published_count} 条任务</h1></main>'
    else:
        rows=_preview(db,key,actor,row.tasks)['items']
        token=request.cookies.get(session_cookie(),'')
        session=db.scalar(select(WebSession).where(WebSession.token_hash==_sha(token)))
        csrf=escape(session.csrf,quote=True)
        items=''.join(f"<li>{escape(t['number'])} · {escape(t['title'])} · v{t['version']}</li>" for t in rows)
        page=f"""<main><h1>确认批量发布 {len(rows)} 条草稿</h1><p>本操作会一次发布全部列出的任务。</p>
<ol>{items}</ol><button type="button" data-csrf="{csrf}" id="approve">确认发布全部草稿</button>
<p id="status" role="status" aria-live="polite"></p></main><script nonce="{nonce}">
const button=document.getElementById('approve'), status=document.getElementById('status')
button.onclick=async()=>{{
  button.disabled=true
  try{{
    const r=await fetch(location.pathname,{{method:'POST',redirect:'error',headers:{{'x-csrf-token':button.dataset.csrf}}}})
    const body=await r.json()
    status.textContent=r.ok?'已发布 '+body.published+' 条任务。':(body.message||'未发布，请刷新核对权限与版本。')
  }}catch{{status.textContent='结果未确认，请刷新核对。'}}
}}
</script>"""
    return HTMLResponse(f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>DevFlow · 确认批量发布</title>{page}</html>',
        headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff',
        'Content-Security-Policy':f"default-src 'none'; script-src 'nonce-{nonce}'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"})


@router.post('/{ident}')
def confirm(ident:str,request:Request,actor=Depends(get_principal),db=Depends(get_db)):
    if request.headers.get('sec-fetch-site') not in (None,'same-origin'):
        raise AppError('FORBIDDEN','仅可在 DevFlow 本站确认',403)
    db.rollback()
    db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    current=get_principal(request,db)
    if current.id!=actor.id:
        raise AppError('FORBIDDEN','仅本人可确认',403)
    return apply_batch(db,current,ident)


def apply_batch(db,current,ident):
    row,key=_entry(db,current,ident)
    if row.consumed_at:
        return dict(completed=True,published=row.published_count)
    _preview(db,key,current,row.tasks)
    previous=db.info.get('defer_commit',False)
    db.info['defer_commit']=True
    try:
        result=TaskService(db,current).batch_publish_drafts({'tasks':row.tasks})
        row.consumed_at,row.published_count=now(),result['published']
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.info['defer_commit']=previous
    return dict(completed=True,published=result['published'])
