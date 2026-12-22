"""需要本人输入或接收私密信息时，复用登录会话和原业务入口。"""
from dataclasses import dataclass, replace
from typing import Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from task_center import devices
from task_center.agent_subscription import public_base
from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal, session_cookie
from task_center.models import User, now
from .models import AgentCredential, IdempotencyRecord
from .platform import _action, authority, expire_reviews, finish
from .platform_fields import PRIVATE, validate
from .platform_io import call_route, request_path
from .service import _credential_projects, account_grant, credential_expired
from .tools import PLATFORM_SCOPE

router = APIRouter(prefix='/api/v1/platform-reviews', tags=['本人确认插件操作'])


class Decision(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    decision: Literal['approve', 'deny']
    secrets: dict[str, str | None] = Field(default_factory=dict, repr=False, max_length=8)


def _load(db, actor, ident, expected='pending'):
    row = db.get(IdempotencyRecord, ident)
    key = db.get(AgentCredential, row.credential_id) if row and row.tool == 'platform_execute' else None
    if not key or key.user_id != actor.id or actor.agent_id or actor.delegated_by:
        raise AppError('NOT_FOUND', '确认请求不存在', 404)
    if not key.active or credential_expired(key) or not account_grant(key):
        raise AppError('FORBIDDEN', '插件授权已失效', 403)
    if actor.role == 'viewer' and key.scopes != [PLATFORM_SCOPE]:
        raise AppError('FORBIDDEN', '权限已改变', 403)
    if 'workbench:execute' in key.scopes:
        devices.check_interactive_device(db, key)
    result = row.result
    if result['status']=='expired' or (result['status']=='pending' and result['expires_at'] <= now()):
        if 'payload' in result:
            expire_reviews(db, ident=row.id)
            db.commit()
        raise AppError('EXPIRED', '确认请求已过期', 410)
    if result['status'] != expected:
        raise AppError('ALREADY_PROCESSED', '请求已处理', 409)
    if result['expires_at'] <= now():
        raise AppError('EXPIRED', '确认请求已过期', 410)
    actor = replace(actor, project_ids=sorted(_credential_projects(db, key, db.get(User, actor.id))))
    if authority(db, key, actor) != result['authority']:
        raise AppError('FORBIDDEN', '权限已改变，请重新发起', 403)
    return row, _action(result['action'], actor)


def _native_url(action, args):
    if action.mode != 'native':
        return None
    ids = args.get('ids', {})
    if action.name.startswith('pairing.'):
        return '/automation?' + urlencode({'device': ids['ident']})
    if action.name == 'workbench.confirm':
        return '/automation?' + urlencode({'intent': ids['ident']})
    if action.name == 'workbench.confirm_review':
        return '/automation?' + urlencode({'relay': 1, 'review': ids['relay_id']})
    if action.name == 'account.oauth':
        return '/oauth/authorize?' + urlencode(args.get('query', {}))
    return request_path(action, args)


def _private(action, args):
    if action.name in ('account.password', 'account.email_confirm', 'account.verify_confirm'):
        return PRIVATE[action.name]
    return args.get('private_fields', [])


@router.get('/{ident}')
def review(ident: str, actor=Depends(get_principal), db=Depends(get_db)):
    row, action = _load(db, actor, ident)
    args = row.result['payload']
    validate(action, args)
    return dict(action=action.name, title=action.title, account=actor.name,
                plugin=db.get(AgentCredential, row.credential_id).name,
                expires_at=row.result['expires_at'], ids=args.get('ids', {}),
                query=args.get('query', {}), body=args.get('body', {}),
                private_fields=_private(action, args), native_url=_native_url(action, args))


@dataclass(frozen=True)
class ReviewCall:
    ident: str
    ids: dict

    def check(self, request, db, actor):
        # 在实际匹配到的业务路由再次验证账号、授权和对象，拒绝同路径的其他路由。
        _, action = _load(db, actor, self.ident, 'running')
        if (request.method != action.method or request.scope['route'].path != action.path
                or request.path_params != {**self.ids, **action.fixed_ids}):
            raise AppError('FORBIDDEN', '操作与确认内容不符', 403)


@router.post('/{ident}')
async def decide(ident: str, decision: Decision, request: Request,
                 actor=Depends(get_principal), db=Depends(get_db)):
    db.rollback()
    db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    current = get_principal(request, db)
    if actor.id != current.id:
        raise AppError('FORBIDDEN', '仅本人可确认', 403)
    row, action = _load(db, current, ident)
    args = row.result['payload']
    result = {k:v for k,v in row.result.items() if k != 'payload'}
    if decision.decision == 'deny':
        row.result = {**result, 'status':'declined'}
        db.commit()
        return {'status':'declined'}
    if action.mode == 'native':
        raise AppError('ORIGINAL_PAGE_REQUIRED', '请在原页面核对并确认', 409)
    validate(action, args)
    def valid(field, value):
        if value is None:
            return action.name == 'deployments.update' and field in ('server_password','database_password')
        return 0 < len(value) <= 8192

    if (set(decision.secrets) != set(_private(action, args))
            or not all(valid(field, value) for field, value in decision.secrets.items())):
        raise AppError('VALIDATION_ERROR', '请填写所需的私密字段', 422)
    row.result = {**result, 'status':'running'}
    db.commit()
    # 私密字段只在发给业务入口的这一份请求中出现，不写入确认记录。
    args = {**args, 'body':{**args.get('body', {}), **decision.secrets}}
    headers = {'cookie': session_cookie()+'='+request.cookies[session_cookie()],
               'x-csrf-token':request.headers['x-csrf-token']}
    try:
        response = await call_route(action, args, session=headers, origin=public_base(),
                                    review=ReviewCall(ident, args.get('ids', {})))
        value = response.json()
    except AppError as exc:
        finish(ident, 'failed' if exc.status < 500 else 'unknown', exc.code)
        raise
    except Exception:
        finish(ident, 'unknown')
        raise
    finish(ident, 'done')
    result = JSONResponse({'status':'done', 'result':value}, headers={'Cache-Control':'no-store'})
    if action.name == 'account.logout':
        result.delete_cookie(session_cookie(), path='/')
    return result
