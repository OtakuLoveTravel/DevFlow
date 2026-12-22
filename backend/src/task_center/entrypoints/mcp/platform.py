"""账号授权的平台动作。只接受固定名称，具体资源的权限和校验由实际业务入口决定。"""
import asyncio
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import json

from sqlalchemy import func, select, update

from task_center import devices
from task_center.core import database
from task_center.core.errors import AppError
from task_center.models import AuditEvent, ProjectMember, TeamMember, User, now
from .models import AgentCredential, IdempotencyRecord
from .platform_catalog import ACTIONS, BY_NAME, PAGES, Action
from .platform_fields import describe, validate
from .platform_io import call_route, scrub
from .service import account_grant, authenticate, validate_request_id


def _authorize(db, token, *, write=False):
    key, actor = authenticate(db, token, mcp=True)
    if not account_grant(key):
        raise AppError('FORBIDDEN', '请由本人单独授权平台操作', 403)
    if write and 'workbench:execute' in key.scopes:
        devices.check_interactive_device(db, key)
    return key, actor


def _action(name, actor):
    action = BY_NAME.get(name)
    if not action:
        raise AppError('VALIDATION_ERROR', '没有此平台操作', 422)
    if not action.visible(actor.role):
        raise AppError('FORBIDDEN', '当前账号无此操作权限', 403)
    return action


def _summary(action):
    return {'action': action.name, 'title': action.title, 'mode': action.mode,
            'tool': 'platform_execute' if action.write else 'platform_query'}


def _pages(db, actor):
    # 与网页导航一致。这里只决定显示哪些入口，对象权限仍由业务服务复核。
    if actor.role == 'viewer':
        visible = {p:v for p,v in PAGES.items() if p not in ('/automation','/feature-06','/assistant')}
        visible['/feature-01'] = ('连接插件', PAGES['/feature-01'][1])
        return visible
    if actor.role in ('admin','manager') or any(db.scalar(
            select(model.id).where(model.user_id==actor.id, model.role=='manager').limit(1))
            for model in (TeamMember, ProjectMember)):
        return PAGES
    return {p:v for p,v in PAGES.items() if p not in ('/organization','/customers','/branches')}


def _catalog(db, actor, args):
    pages = _pages(db, actor)
    result = {'account': {'id': actor.id, 'name': actor.name, 'role': actor.role}}
    if args.get('action'):
        action = _action(args['action'], actor)
        module = action.name.split('.')[0]
        result['pages'] = [path for path, (_, groups) in pages.items() if module in groups]
        return {**result, **_summary(action), **describe(action)}
    actions = [a for a in ACTIONS if a.visible(actor.role)]
    module, keyword = args.get('module'), args.get('keyword', '').casefold()
    page = args.get('page')
    if page:
        from task_center.agent_subscription import public_base
        if page not in PAGES:
            raise AppError('VALIDATION_ERROR', '请使用目录列出的页面路径', 422)
        if page not in pages:
            return {**result, 'items': [], 'total': 0}
        title, groups = pages[page]
        result.update(page=title, url=public_base() + page)
        actions = [a for a in actions if a.name.split('.')[0] in groups]
    elif not module and not keyword:
        modules = Counter(a.name.split('.')[0] for a in actions)
        result['modules'] = dict(modules)
        result['pages'] = {path: title for path, (title, groups) in pages.items()
                           if any(group in modules for group in groups)}
        result['total'] = len(actions)
        result['note'] = '目录按角色筛选，具体对象按当前账号、成员关系和业务状态校验。'
        return result
    rows = [_summary(a) for a in actions if (not module or a.name.startswith(module+'.'))
            and (not keyword or keyword in (a.name + a.title).casefold())]
    offset = args.get('offset', 0)
    return {**result, 'items': rows[offset:offset+args.get('limit', 50)], 'total': len(rows)}


def _hash(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,
                                     separators=(',',':')).encode()).hexdigest()


def authority(db, key, actor):
    # 写回执不能在另一个账号、角色、项目或团队权限下重放。
    scope = [key.token_hash, actor.id, actor.role, sorted(key.scopes), sorted(actor.project_ids)]
    for model, group in ((ProjectMember,ProjectMember.project_id),(TeamMember,TeamMember.team_id)):
        scope.append(sorted([ident,role] for ident,role in db.execute(
            select(group,model.role).where(model.user_id==actor.id))))
    return _hash(scope)


@dataclass(frozen=True)
class AccountCall:
    token: str = field(repr=False)
    credential_id: str
    actor_id: str
    action: Action
    ids: dict
    grant: str

    def authorize(self, request, db):
        if (self.action.mode != 'direct' or request.method != self.action.method
                or request.scope['route'].path != self.action.path
                or request.path_params != {**self.ids,**self.action.fixed_ids}):
            raise AppError('FORBIDDEN','请求与授权的操作不符',403)
        key,actor=_authorize(db,self.token,write=self.action.write)
        _action(self.action.name,actor)
        if key.id!=self.credential_id or (self.grant and authority(db,key,actor)!=self.grant):
            raise AppError('FORBIDDEN','授权范围已改变，请重新核对',403)
        return db.get(User,actor.id)


def _record(db,key,request_id):
    return db.scalar(select(IdempotencyRecord).filter_by(
        tool='platform_execute',credential_id=key.id,request_id=request_id))


def expire_reviews(db, *, ident=None):
    """仅去掉过期的确认正文，保留防重复写入的凭据。"""
    record=IdempotencyRecord
    query=update(record).where(record.tool=='platform_execute',
        record.result['status'].as_string()=='pending',record.result['expires_at'].as_string()<=now())
    if ident:
        query=query.where(record.id==ident)
    db.execute(query.values(result=func.json_set(func.json_remove(record.result,'$.payload'),
                                                   '$.status','expired')),execution_options={'synchronize_session':False})


def receipt(record, replay=False):
    if not record:
        raise AppError('NOT_FOUND','未找到这个请求',404)
    result = record.result
    data = dict(action=result['action'],status=result['status'],request_id=record.request_id)
    if replay:
        data['replayed'] = True
    if result['status']=='pending':
        if result['expires_at'] <= now():
            data['status']='expired'
        else:
            from task_center.agent_subscription import public_base
            data.update(url=public_base()+'/platform-review/'+record.id,expires_at=result['expires_at'])
    elif result.get('code'):
        data['code']=result['code']
    return data


def finish(ident, status, code=None):
    with database.SessionLocal() as db:
        db.connection().exec_driver_sql('BEGIN IMMEDIATE')
        record=db.get(IdempotencyRecord,ident)
        if not record:
            return
        result=record.result
        record.result={'action':result['action'],'status':status,'code':code,'authority':result['authority']}
        if status=='done':
            key=db.get(AgentCredential,record.credential_id)
            db.add(AuditEvent(actor_id=key.user_id,action='platform.'+result['action'],
                              details={'credential_id':key.id,'receipt_id':record.id}))
        db.commit()


def dispatch_platform(token, name, args):
    write = name == 'platform_execute'
    with database.SessionLocal() as db:
        if write:
            db.connection().exec_driver_sql('BEGIN IMMEDIATE')
        key, actor = _authorize(db, token, write=write)
        if name=='platform_catalog':
            return {'ok':True,'data':_catalog(db,actor,args)}
        if name=='platform_receipt':
            record=_record(db,key,args['request_id'])
            data=receipt(record)
            if data['status']=='expired' and 'payload' in record.result:
                expire_reviews(db,ident=record.id)
                db.commit()
            return {'ok':True,'data':data}
        action = _action(args['action'], actor)
        if action.write != write:
            raise AppError('VALIDATION_ERROR','请使用目录指定的工具',422)
        validate(action,args)
        request_id=args.get('request_id')
        if scrub(args.get('body',{}))!=args.get('body',{}):
            raise AppError('VALIDATION_ERROR','私密字段请在本人页面输入',422)
        grant=authority(db,key,actor) if write else ''
        call=AccountCall(token,key.id,actor.id,action,args.get('ids',{}),grant)
        if write:
            validate_request_id(request_id)
            digest=_hash([grant,args])
            existing=_record(db,key,request_id)
            if existing:
                if existing.parameter_hash!=digest:
                    raise AppError('IDEMPOTENCY_KEY_REUSED','请求编号已用于其他内容或权限范围',409)
                return {'ok':True,'request_id':request_id,'data':receipt(existing,True)}
            result={'action':action.name,'status':'running','authority':grant}
            review=action.mode!='direct' or bool(args.get('private_fields'))
            if review:
                expire_reviews(db)
                result.update(status='pending',payload=args,
                    expires_at=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat())
            record=IdempotencyRecord(tool='platform_execute',credential_id=key.id,request_id=request_id,
                                     parameter_hash=digest,result=result)
            db.add(record)
            # 路由自行管理提交。先占用唯一编号，网络中断或进程退出后也不会自动再写一次。
            db.commit()
            ident=record.id
            if review:
                return {'ok':True,'request_id':request_id,'data':receipt(record)}
    try:
        value=asyncio.run(call_route(action,args,invocation=call))
    except AppError as exc:
        if write:
            finish(ident,'failed' if exc.status<500 else 'unknown',exc.code)
        raise
    except Exception:
        if write:
            finish(ident,'unknown')
        raise
    if write:
        finish(ident,'done')
    return {'ok':True,'request_id':request_id,'data':value}
