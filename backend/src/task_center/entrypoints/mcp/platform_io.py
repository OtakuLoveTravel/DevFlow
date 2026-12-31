"""通过同一 FastAPI 应用处理固定业务操作，不建立网络连接，不转发调用者的请求头。"""
import base64
import binascii
from calendar import monthrange
from datetime import date, datetime, timedelta
from email.message import Message
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

from task_center.core.errors import AppError
from .platform_fields import PERSONAL_REQUEST_ACTIONS, TASK_VIEWS

CHUNK = 48 * 1024
SECRET_FIELDS = frozenset({
    'token', 'access_token', 'refresh_token', 'csrf_token', 'password', 'new_password', 'current_password',
    'password_hash', 'token_hash', 'encrypted_secret', 'temp_password', 'initial_password', 'api_key',
    'server_password', 'database_password', 'server_secret', 'database_secret', 'secret', 'device_code',
    'authorization', 'cookie', 'private_key', 'credential_secret', 'source_secret', 'smtp_password', 'oauth_client_secret',
})


def scrub(value):
    if isinstance(value, dict):
        return {key:scrub(item) for key,item in value.items() if key.casefold() not in SECRET_FIELDS}
    if isinstance(value, list):
        return [scrub(item) for item in value]
    return value


def _upload(file):
    name = file['name']
    if any(c in name for c in ('/', '\\', '\r', '\n', '\0')) or name in ('.','..'):
        raise AppError('VALIDATION_ERROR','文件名无效',422)
    mime = file.get('content_type','application/octet-stream')
    if not mime.isascii() or not mime.isprintable():
        raise AppError('VALIDATION_ERROR','文件类型无效',422)
    try:
        contents = base64.b64decode(file['base64'], validate=True)
    except (ValueError, binascii.Error):
        raise AppError('VALIDATION_ERROR','请提供完整的 Base64 文件内容',422)
    return {'file':(name,contents,mime)}


def _task_query(params):
    # 与任务中心一样，先从服务层取得当前成员能看到的任务，再筛选和分页。
    query = {key:value for key,value in params.items() if key not in TASK_VIEWS and key not in ('start','end')}
    if view:=params.get('mine_view'):
        query.update(mine=True,mine_history=view!='pending')
        if view=='completed':
            query['status']='accepted'
        if view=='claimable':
            query.update(status='todo',include_unassigned=True)
    return query


def _task_view(rows, params, user_id):
    if params.get('mine_view')=='claimable':
        rows = [row for row in rows if not row['assignee_id'] and 'claim_start' in row['allowed_actions']]
    zone=ZoneInfo('Asia/Shanghai')
    today=datetime.now(zone).date()
    day=today.isoformat()
    start,end=params.get('start'),params.get('end')
    period=params.get('period')
    if period=='today':
        start=end=day
    if period=='week':
        monday=today-timedelta(days=today.weekday())
        start,end=monday.isoformat(),(monday+timedelta(days=6)).isoformat()
    if period=='month':
        start=today.replace(day=1).isoformat()
        end=today.replace(day=monthrange(today.year,today.month)[1]).isoformat()
    try:
        if any(x and date.fromisoformat(x).isoformat()!=x for x in (start,end)) or (start and end and start>end):
            raise ValueError
    except (ValueError,TypeError):
        raise AppError('VALIDATION_ERROR','请填写有效的起止日期',422)
    field=params.get('date_field','completed_at' if params.get('mine_view')=='completed' else 'due_date')

    def stamp(row,key):
        if key=='completed_at':
            return row.get('accepted_at') or row.get(key)
        return row.get(key)

    def overdue(row):
        return row.get('due_date') and row['due_date']<day and row.get('project_status')!='paused'

    def matches(row):
        if start or end:
            raw=stamp(row,field)
            if not raw:
                return False
            try:
                key=raw if len(raw)==10 else datetime.fromisoformat(raw).astimezone(zone).date().isoformat()
            except (ValueError,TypeError):
                return False
            if (start and key<start) or (end and key>end):
                return False
        quick=params.get('quick','all')
        if quick=='execution':
            return row.get('assignee_id')==user_id or user_id in row.get('collaborator_ids',[])
        if quick=='review':
            return row['status']=='pending_review' and 'accept' in row['allowed_actions'] and row['project_status']!='paused' and (
                row.get('acceptor_id')==user_id or user_id in row.get('owner_ids',[]))
        if quick=='unassigned':
            return row['status']=='todo' and not row.get('assignee_id')
        if quick in ('overdue','blocked'):
            return row['status'] in ('todo','in_progress','pending_review') and (
                overdue(row) if quick=='overdue' else row.get('blocked_reason'))
        if quick=='ai_unconfirmed':
            return (not row.get('ai_execution_confirmed') and 'set_ai_execution' in row['allowed_actions']
                    and row.get('execution_mode')!='remote' and row.get('project_status')!='paused'
                    and row.get('agent_execution_reason') not in ('remote_requires_human','execution_disabled','project_paused'))
        return quick=='all' or row['status']==quick

    def risk(row):
        if row['status'] not in ('todo','in_progress','pending_review'):
            return (7,) if row['status']=='draft' else (8,)
        flags=(row.get('returned_for_changes'),overdue(row),row.get('blocked_reason'),row['status']=='pending_review',
               row.get('due_date')==day or row.get('priority')=='urgent',row['status']=='todo' and not row.get('assignee_id'))
        rank=next((i for i,flag in enumerate(flags) if flag),len(flags))
        priority={'urgent':0,'high':1,'normal':2,'low':3}.get(row.get('priority'),2)
        return rank,priority,row.get('due_date') or '9999',row.get('latest_delivery_at') or ''

    items=[row for row in rows if matches(row)]
    order=params.get('sort_by','risk')
    key='due_date' if order=='risk' else order
    values=[row for row in items if stamp(row,key)]
    values.sort(key=lambda row:stamp(row,key),reverse=order=='risk' or params.get('direction','desc')=='desc')
    values.extend(row for row in items if not stamp(row,key))
    if order=='risk':
        values.sort(key=risk)
    return values


def _file_chunk(response, offset):
    disposition=Message()
    disposition['Content-Disposition']=response.headers.get('content-disposition','')
    name=disposition.get_filename() or 'download'
    content=response.content
    if offset>len(content):
        raise AppError('VALIDATION_ERROR','文件偏移超出范围',422)
    chunk=content[offset:offset+CHUNK]
    end=offset+len(chunk)
    return dict(name=name,content_type=response.headers.get('content-type'),size=len(content),
                byte_offset=offset,next_byte_offset=end if end<len(content) else None,
                base64=base64.b64encode(chunk).decode('ascii'))


def request_path(action, args):
    ids={**args.get('ids',{}),**action.fixed_ids}
    return action.path.format(**{k:quote(v, safe='') for k,v in ids.items()})


async def call_route(action, args, *, invocation=None, session=None, origin=None, review=None):
    from task_center.main import app

    async def target(scope, receive, send):
        if invocation:
            scope['devflow.platform'] = invocation
        if review:
            scope['devflow.review'] = review
        await app(scope, receive, send)

    headers={'accept-language':args.get('language','zh-CN')}
    if session:
        headers.update(session)
    body=dict(args.get('body',{}))
    if action.name=='operations.cleanup':
        body['token']=body.pop('preview_id',None)
    if action.fixed:
        body['action']=action.fixed
    if (action.route=='/execution/{task_id}' and action.method=='POST') or action.name in ('assistant.send','offboarding.confirm'):
        body.setdefault('request_id',args['request_id'])
    if action.name in PERSONAL_REQUEST_ACTIONS:
        body.setdefault('request_id','platform-'+review.ident if review else args['request_id'])
    options={}
    if args.get('file'):
        options={'data':body,'files':_upload(args['file'])}
    elif action.method in {'PUT','POST','PATCH'}:
        options={'json':body}
    transport=httpx.ASGITransport(app=target, raise_app_exceptions=False)
    task_list=action.name in ('tasks.list','tasks.recycle_bin')
    query=args.get('query',{})
    async with httpx.AsyncClient(transport=transport,base_url=origin or 'https://platform.invalid',
                                 trust_env=False,follow_redirects=False) as client:
        response=await client.request(action.method,request_path(action,args),
                                      params=_task_query(query) if task_list else query,headers=headers,**options)
    if not response.is_success:
        try:
            error=response.json()
        except ValueError:
            error={}
        raise AppError(error.get('code','PLATFORM_ERROR'),error.get('message','平台操作未完成'),
                       response.status_code,scrub(error.get('details')))
    if session:
        return response
    if ('content-disposition' in response.headers or action.name in ('files.download','files.preview_content')
            or 'application/json' not in response.headers.get('content-type','')):
        return _file_chunk(response,args.get('byte_offset',0))
    value=response.json()
    if task_list:
        value=_task_view(value,query,invocation.actor_id)
    if action.name=='operations.cleanup_preview':
        # 清理预览码仅绑定本次待删除清单，用于后续核对，不是登录凭据。
        value={**value,'preview_id':value['token']}
    value=scrub(value)
    if isinstance(value,list) and ('limit' in args or 'offset' in args):
        offset=args.get('offset',0)
        items=value[offset:offset+args.get('limit',50)]
        end=offset+len(items)
        return {'items':items,'total':len(value),'next_offset':end if end<len(value) else None}
    return value
