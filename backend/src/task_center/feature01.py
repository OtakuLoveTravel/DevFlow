"""单实例 v1 拉取接口。浏览器管理订阅，独立凭证消费事件。"""
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Column, ForeignKey, String, UniqueConstraint, select
from sqlalchemy.dialects.sqlite import insert

from task_center import desktop_releases
from task_center.core.database import Base, get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal
from task_center.entrypoints.mcp.models import AgentCredential, new_id, now
from task_center.models import AuditEvent, Project, Task, TaskCollaborator, TaskEvent, User

router = APIRouter(prefix='/api/v1/integrations', tags=['开放接口'])


class Subscription(Base):
    __tablename__ = 'integration_subscriptions'
    __table_args__ = (UniqueConstraint('credential_id', 'project_id'),)
    id = Column(String, primary_key=True, default=new_id)
    credential_id = Column(ForeignKey('agent_credentials.id', ondelete='CASCADE'), nullable=False)
    project_id = Column(ForeignKey('projects.id', ondelete='CASCADE'), nullable=False)
    created_at = Column(String, default=now, nullable=False)


class Receipt(Base):
    __tablename__ = 'integration_receipts'
    subscription_id = Column(ForeignKey('integration_subscriptions.id', ondelete='CASCADE'), primary_key=True)
    event_id = Column(ForeignKey('task_events.id', ondelete='CASCADE'), primary_key=True)


class Selection(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    credential_id: str = Field(min_length=1, max_length=128)
    project_id: str = Field(min_length=1, max_length=128)


@router.get('/manifest')
def manifest():
    from task_center.agent_plugins import CLIENTS, VERSION
    return dict(version=1, protocols=['2025-11-25', '2026-07-28'],
                plugin_version=VERSION, clients=sorted(CLIENTS.values()), deprecated=[],
                subscriptions='/api/v1/integrations', delivery='pull', max_page_size=100)


def independent(key):
    return not key.id.startswith('oauth_') and not key.name.startswith('DevFlow · ')


def eligible(db, actor):
    from task_center.entrypoints.mcp.service import credential_expired, _credential_projects
    user = db.get(User, actor.id)
    if user.role == 'viewer':
        return
    for key in db.scalars(select(AgentCredential).where(
            AgentCredential.user_id == actor.id, AgentCredential.active.is_(True))):
        if not independent(key) or 'tasks:read' not in key.scopes or credential_expired(key):
            continue
        for pid in sorted(_credential_projects(db, key, user)):
            project = db.get(Project, pid)
            if project:
                yield dict(credential_id=key.id, project_id=pid, name=key.name, project=project.name)


def public(sub):
    return dict(id=sub.id, project_id=sub.project_id, credential_id=sub.credential_id, created_at=sub.created_at)


def owned(actor):
    return select(Subscription).join(AgentCredential).where(AgentCredential.user_id == actor.id)


@router.get('')
def overview(response: Response, actor=Depends(get_principal), db=Depends(get_db)):
    response.headers['Cache-Control'] = 'no-store'
    return dict(options=list(eligible(db, actor)), subscriptions=[public(s) for s in db.scalars(owned(actor))],
                desktop_releases=desktop_releases.releases())


@router.get('/desktop/{filename}')
def desktop_download(filename: str, actor=Depends(get_principal)):
    return desktop_releases.download(filename)


@router.post('')
def subscribe(data: Selection, actor=Depends(get_principal), db=Depends(get_db)):
    from task_center.services import TaskService
    TaskService(db, actor).write_lock()
    values = data.model_dump()
    if not any(all(option[k] == v for k, v in values.items()) for option in eligible(db, actor)):
        raise AppError('FORBIDDEN', '请选择本人有效凭证和授权项目', 403)
    created = db.execute(insert(Subscription).values(**values).on_conflict_do_nothing()).rowcount
    sub = db.scalar(select(Subscription).filter_by(**values))
    if created:
        db.add(AuditEvent(actor_id=actor.id, action='integration.subscribe', details=public(sub)))
    result = public(sub)
    db.commit()
    return result


@router.delete('/{subscription_id}')
def unsubscribe(subscription_id: str, actor=Depends(get_principal), db=Depends(get_db)):
    sub = db.scalar(owned(actor).where(Subscription.id == subscription_id))
    if sub:
        db.add(AuditEvent(actor_id=actor.id, action='integration.unsubscribe', details=public(sub)))
        db.delete(sub)
        db.commit()
    return {'ok': True}


def consumer(request: Request, response: Response, subscription_id: str, db=Depends(get_db)):
    from task_center.entrypoints.mcp.service import authenticate, ensure_scope
    response.headers['Cache-Control'] = 'no-store'
    scheme, _, token = request.headers.get('authorization', '').partition(' ')
    if scheme.lower() != 'bearer' or not token:
        raise AppError('UNAUTHENTICATED', '请提供独立 Bearer 凭证', 401)
    db.connection().exec_driver_sql('BEGIN IMMEDIATE' if request.method == 'POST' else 'BEGIN')
    key, actor = authenticate(db, token)
    ensure_scope(key, 'tasks:read')
    sub = db.get(Subscription, subscription_id)
    if not sub or sub.credential_id != key.id:
        raise AppError('NOT_FOUND', '订阅不存在', 404)
    if sub.project_id not in actor.project_ids:
        raise AppError('FORBIDDEN', '项目授权已失效', 403)
    return db, key, actor, sub


def visible(context, event_id=None):
    from task_center.entrypoints.mcp.service import scoped_task
    db, key, actor, sub = context
    query = select(TaskEvent).join(Task).where(
        Task.project_id == sub.project_id, TaskEvent.created_at >= sub.created_at,
        (Task.assignee_id == actor.id)
        | ((Task.created_by == actor.id) & (Task.status == 'draft'))
        | select(TaskCollaborator).where(TaskCollaborator.user_id == actor.id,
                                         TaskCollaborator.task_id == Task.id).exists())
    if event_id is not None:
        query = query.where(TaskEvent.id == event_id)
    else:
        query = query.where(~select(Receipt).where(
            Receipt.subscription_id == sub.id, Receipt.event_id == TaskEvent.id).exists())
    if key.task_types:
        query = query.where(Task.type.in_(key.task_types))
    allowed = {}
    for event in db.scalars(query.order_by(TaskEvent.created_at, TaskEvent.id).execution_options(yield_per=100)):
        if event.task_id not in allowed:
            try:
                scoped_task(db, key, actor, event.task_id)
                allowed[event.task_id] = True
            except AppError as exc:
                if exc.status != 404:
                    raise
                allowed[event.task_id] = False
        if allowed[event.task_id]:
            yield dict(id=event.id, task_id=event.task_id, action=event.action, created_at=event.created_at)


@router.get('/{subscription_id}/events')
def pull(limit: int = Query(50, ge=1, le=100), context=Depends(consumer)):
    from itertools import islice
    return {'version': 1, 'items': list(islice(visible(context), limit))}


@router.post('/{subscription_id}/events/{event_id}/ack')
def acknowledge(event_id: str, context=Depends(consumer)):
    db, _, _, sub = context
    if not next(visible(context, event_id), None):
        raise AppError('NOT_FOUND', '事件不存在或未授权', 404)
    db.execute(insert(Receipt).values(subscription_id=sub.id, event_id=event_id).on_conflict_do_nothing())
    db.commit()
    return {'ok': True}


MCP_SCHEMAS = {'get_integration_capabilities': {
    'type': 'object', 'properties': {}, 'additionalProperties': False}}
MCP_DESCRIPTIONS = {'get_integration_capabilities': '读取当前授权工具、可用插件版本、本人连接状态、限制和帮助反馈入口。'}
MCP_SCOPES = {'get_integration_capabilities': 'tasks:read'}
MCP_WRITES = set()


def execute(db, credential, actor, name, a):
    from task_center.entrypoints.mcp.service import TOOL_SCOPE, tool_visible
    from task_center.plugin_support import capabilities
    return dict(version=1, tools=sorted(n for n in TOOL_SCOPE if tool_visible(n, credential)),
                web='/automation', events=independent(credential), **capabilities(db, credential, actor))


@router.get('/help', include_in_schema=False)
def plugin_help(request: Request):
    from task_center.plugin_support import guide
    return guide(request)
