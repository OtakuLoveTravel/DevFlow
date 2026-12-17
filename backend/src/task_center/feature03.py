"""收件箱、项目排期、增量事件与提醒规则。"""
import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
import logging
import os
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import Principal, get_principal, principal_for_user
from task_center.flow_events import list_flow_events
from task_center.inbox import get_notifications, mark, preferences, save_state
from task_center.models import Task, User
from task_center.records03 import Rule, RuleRun
from task_center.services import TaskService
from task_center import workflow_rules as rules


@asynccontextmanager
async def lifespan(app):
    if os.getenv('TASK_CENTER_DISABLE_SCHEDULER') == '1':
        yield
        return
    stop = asyncio.Event()

    async def poll():
        while not stop.is_set():
            try:
                await asyncio.to_thread(rules.scheduler_tick)
            except Exception:
                logging.getLogger(__name__).exception('Rule scheduler failed')
            try:
                await asyncio.wait_for(stop.wait(), 60)
            except TimeoutError:
                continue

    worker = asyncio.create_task(poll())
    try:
        yield
    finally:
        stop.set()
        await worker


router = APIRouter(prefix='/api/v1/feature-03', lifespan=lifespan)
DB = Annotated[Session, Depends(get_db)]
Actor = Annotated[Principal, Depends(get_principal)]


@router.get('/notifications')
def notifications(db: DB, actor: Actor, cursor: str | None = None, filter: str = 'all',
                  limit: int = Query(50, ge=1, le=200), group_tasks: bool = False):
    return get_notifications(db, actor, cursor, filter, limit, group_tasks=group_tasks)


@router.get('/events')
def events(db: DB, actor: Actor, run_id: str, cursor: str | None = None, limit: int = 50):
    return list_flow_events(db, actor, run_id, cursor, limit)


class Message(BaseModel):
    id: str
    action: Literal['read', 'later', 'restore', 'open']


@router.post('/notifications')
def update_message(db: DB, actor: Actor, message: Message):
    return mark(db, actor, message.id, message.action)


class Preferences(BaseModel):
    push: bool
    quiet_start: int = Field(ge=0, le=23)
    quiet_end: int = Field(ge=0, le=23)
    muted: list[Literal['feishu', 'wecom', 'dingtalk']] = Field(default_factory=list)
    following: list[str] = Field(max_length=100)


@router.get('/preferences')
def settings(db: DB, actor: Actor):
    prefs = preferences(db, actor)
    tasks = [dict(id=t['id'], label=t['number'] + ' ' + t['title'])
             for t in TaskService(db, actor).list_tasks()
             if t['status'] not in ('draft', 'accepted', 'cancelled')]
    visible = {t['id'] for t in tasks}
    return dict(tasks=tasks, channels=rules.channels() if actor.role == 'admin' else [],
                prefs={'muted': [], **prefs, 'following': [i for i in prefs['following'] if i in visible]})


@router.put('/preferences')
def configure(db: DB, actor: Actor, data: Preferences):
    for ident in set(data.following):
        TaskService(db, actor).get_task(ident)
    save_state(db, actor, 'preferences', data.model_dump())
    return {'ok': True}


@router.get('/rules')
def rules_list(db: DB, actor: Actor):
    service = TaskService(db, actor)
    items = []
    for rule in db.scalars(select(Rule).where(Rule.owner == actor.id)):
        if not service.project_access(rule.spec['project_id']):
            continue
        runs = db.scalars(select(RuleRun).where(RuleRun.rule_id == rule.id)
                          .order_by(RuleRun.status.in_(['unknown', 'sending']).desc(),
                                    RuleRun.created_at.desc()).limit(30))
        items.append(dict(id=rule.id, owner=actor.id, spec=rule.spec, version=rule.version,
                          enabled=rule.enabled, runs=[dict(id=r.id, at=r.created_at, status=r.status,
                                                           count=len(r.tasks)) for r in runs]))
    return dict(items=items, channels=rules.channels() if actor.role == 'admin' else [])


@router.post('/preview')
def simulate(db: DB, actor: Actor, spec: rules.RuleInput):
    return rules.preview(db, actor, spec, datetime.now(UTC))


@router.post('/rules')
def save(db: DB, actor: Actor, spec: rules.RuleInput, ident: str | None = None, version: int | None = None):
    TaskService(db, actor).write_lock()
    return {'id': rules.save_rule(db, actor, spec, ident, version).id}


@router.post('/rules/{ident}')
def toggle(db: DB, actor: Actor, ident: str, version: int, enabled: bool):
    TaskService(db, actor).write_lock()
    rule = rules.owned(db, actor, ident, version)
    if enabled:
        rules.validate(db, actor, rules.RuleInput.model_validate(rule.spec))
    else:
        for pending in db.scalars(select(RuleRun).filter_by(rule_id=ident, status='deferred')):
            pending.status = 'reminded'
    rule.enabled = enabled
    rule.version += 1
    db.commit()
    return {'ok': True}


@router.post('/runs/{ident}')
def resolve(db: DB, actor: Actor, ident: str, received: bool):
    service = TaskService(db, actor)
    service.write_lock()
    run = db.get(RuleRun, ident)
    rule = db.get(Rule, run.rule_id) if run else None
    if not rule or rule.owner != actor.id or not service.project_access(rule.spec['project_id']):
        raise AppError('NOT_FOUND', '记录不可见', 404)
    if run.status != 'unknown' and not (run.status == 'sending' and
            datetime.fromisoformat(run.created_at) < datetime.now(UTC) - timedelta(minutes=5)):
        raise AppError('INVALID_TRANSITION', '当前记录不能核对', 409)
    run.status = 'verified' if received else 'failed'
    db.commit()
    return {'ok': True}


def schedule(db, actor, project_id, task_types=None, start=None, end=None):
    try:
        start = date.fromisoformat(start).isoformat() if start else None
        end = date.fromisoformat(end).isoformat() if end else None
        if start and end and start > end:
            raise ValueError
    except ValueError:
        raise AppError('VALIDATION_ERROR', '请核对排期日期范围') from None
    service = TaskService(db, actor)
    if not service.project_access(project_id):
        raise AppError('FORBIDDEN', '无项目权限', 403)
    tasks = []
    for row in service.list_tasks({'project_id': project_id, 'type': task_types}):
        if row['status'] not in ('todo', 'in_progress', 'pending_review'):
            continue
        item = {k: row[k] for k in ('id', 'version', 'number', 'title', 'status', 'start_date',
                                     'due_date', 'assignee_id', 'assignee_name')}
        item['editable'] = 'reschedule' in row['allowed_actions'] and row['project_status'] == 'active'
        if (start or end) and (not row['due_date'] or (start and row['due_date'] < start)
                               or (end and (row['start_date'] or row['due_date']) > end)):
            continue
        tasks.append(item)
    conflicts = []
    details = []
    planned = sorted((t for t in tasks if t['assignee_id'] and t['due_date']),
                     key=lambda t: t['start_date'] or t['due_date'])
    active = {}
    for task in planned:
        owner = task['assignee_id']
        overlaps = [t for t in active.get(owner, []) if t['due_date'] >= (task['start_date'] or task['due_date'])]
        for other in overlaps:
            pair = [other['number'], task['number']]
            conflicts.append(pair)
            details.append(dict(numbers=pair, task_ids=[other['id'], task['id']], assignee_id=owner, assignee_name=task['assignee_name'],
                                start=max(task['start_date'] or task['due_date'], start or ''),
                                end=min(other['due_date'], task['due_date'], end or '9999-12-31')))
        active[owner] = [*overlaps, task]
    window = {k:v for k,v in [('project',project_id),('start',start),('end',end)] if v}
    summary = dict(tasks=len(tasks), affected_tasks=len({tid for pair in details for tid in pair['task_ids']}),
                   owners=len({pair['assignee_id'] for pair in details}), overlaps=len(details))
    return dict(tasks=tasks, conflicts=conflicts, conflict_details=details, summary=summary, url='/feature-03?' + urlencode(window))


@router.get('/schedule')
def board(db: DB, actor: Actor, project_id: str, start: str | None=None, end: str | None=None):
    return schedule(db, actor, project_id, start=start, end=end)


class Shift(BaseModel):
    project_id: str
    versions: dict[str, int] = Field(min_length=1, max_length=100)
    days: int = Field(ge=-365, le=365)
    reason: str = Field(min_length=1, max_length=500)


@router.post('/schedule')
def shift(db: DB, actor: Actor, data: Shift):
    from task_center.entrypoints.mcp.models import TaskLease
    from task_center.entrypoints.mcp.service import lease_is_current
    service = TaskService(db, actor)
    service.write_lock()
    if not data.days or not data.reason.strip():
        raise AppError('VALIDATION_ERROR', '请输入变更天数及原因')
    db.info['defer_commit'] = True
    try:
        for key, version in data.versions.items():
            task = service.get_task(key)
            if (task['project_id'] != data.project_id or task['status'] not in ('todo', 'in_progress', 'pending_review')
                    or not task['due_date'] or task['project_status'] != 'active' or 'reschedule' not in task['allowed_actions']):
                raise AppError('FORBIDDEN', '任务不可调整', 403)
            lease = db.scalar(select(TaskLease).where(TaskLease.task_id == key))
            if lease_is_current(db, lease, db.get(Task, key)):
                raise AppError('LEASE_ACTIVE', '任务正在执行', 409)
            dates = {k: (datetime.fromisoformat(task[k]).date() + timedelta(days=data.days)).isoformat()
                     for k in ('start_date', 'due_date', 'test_date', 'review_date', 'release_date') if task[k]}
            service.action(key, 'reschedule', dict(expected_version=version, reason=data.reason, **dates))
        db.commit()
    except OverflowError:
        db.rollback()
        raise AppError('VALIDATION_ERROR', '调整后的排期超出有效日期范围') from None
    except Exception:
        db.rollback()
        raise
    finally:
        db.info.pop('defer_commit', None)
    return {'count': len(data.versions)}


_STRING = {'type': 'string', 'minLength': 1, 'maxLength': 200}
_PAGE = {'cursor': _STRING, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 200}}
MCP_SCHEMAS = {
    'get_notifications': dict(type='object', properties={**_PAGE, 'filter': _STRING, 'project_id': _STRING, 'notification_id': _STRING}),
    'list_flow_events': dict(type='object', properties={**_PAGE, 'run_id': _STRING}, required=['run_id']),
    'get_schedule_conflicts': dict(type='object', properties={'project_id': _STRING, 'start': _STRING, 'end': _STRING}, required=['project_id']),
}
MCP_DESCRIPTIONS = {
    'get_notifications': '本人待办，按 all、unread、later 或消息类型拉取。点击前传 notification_id 核对版本。 / Read inbox or revalidate notification_id before opening.',
    'list_flow_events': '按项目获取初始快照或游标增量。过期请重取。 / Read project snapshot or events.',
    'get_schedule_conflicts': '查询项目同一执行人排期重叠，调整请打开 Web。 / Inspect schedule overlaps.',
}
MCP_SCOPES = {'get_notifications': 'workbench:read', 'list_flow_events': 'tasks:manage',
              'get_schedule_conflicts': 'tasks:manage'}
MCP_WRITES = set()


def execute(db, credential, actor, name, a):
    from task_center.entrypoints.mcp.service import credential_expired, _credential_projects, has_tool_scope
    user = db.get(User, actor.id)
    if (not user or not credential.active or credential_expired(credential) or actor.agent_id != credential.id
            or credential.user_id != actor.id or not user.active or not has_tool_scope(credential, name)):
        raise AppError('FORBIDDEN', '凭证无效', 403)
    permitted = set(actor.project_ids) & _credential_projects(db, credential, user)
    project = a.get('run_id') or a.get('project_id')
    if not permitted or (project and project not in permitted):
        raise AppError('FORBIDDEN', '项目未授权', 403)
    types = credential.task_types or None
    if name == 'get_notifications':
        params = {**a, 'project_id': project or sorted(permitted)}
        return get_notifications(db, principal_for_user(user), task_types=types, cursor_owner=credential.id, **params)
    if 'tasks:read' not in credential.scopes:
        raise AppError('FORBIDDEN', '缺少任务读取授权', 403)
    if name == 'list_flow_events':
        return list_flow_events(db, principal_for_user(user), cursor_owner=credential.id, task_types=types, **a)
    return schedule(db, principal_for_user(user), project, types, a.get('start'), a.get('end'))
