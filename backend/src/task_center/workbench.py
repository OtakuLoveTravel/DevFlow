"""Personal workbench projections and browser-confirmed, version-bound actions."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
import json
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from task_center import devices
from task_center.agent_subscription import public_base
from task_center.automation import subscription_overview
from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal, principal_for_user, Principal
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
from task_center.entrypoints.mcp.service import (_credential_projects, credential_expired, _execute, lease_is_current,
                                                  validate_arguments,
                                                  validate_request_id)
from task_center.models import (AuditEvent, Customer, Delivery, TaskDependency, ProjectCustomer, ProjectMember, ProjectTeam, Task, TaskReview, Team,
                                User, now)
from task_center.services import TaskService, recycled, serialize
from task_center.task_types import TASK_TYPES
from task_center.workbench_models import TaskIntent

router = APIRouter(prefix='/api/v1/workbench', tags=['个人任务工作台'])
REVIEW = ('accept', 'reject', 'return_accepted')
PHASES = {
    'execute': ('ready','missing','claimed','running','blocked','review','peer'),
    'created': ('draft','todo','in_progress','paused','pending_review','accepted','cancelled'),
    'review': ('review','completed'),
}


def form_options(db, credential, actor, project_id):
    if project_id not in actor.project_ids:
        raise AppError('FORBIDDEN','无权访问该项目',403)

    def options(model, relation, column):
        query = select(model.id, model.name).join(relation, model.id == column).where(
            relation.project_id == project_id).order_by(model.name, model.id)
        if model is User:
            query = query.where(User.role != 'viewer')
        return [dict(id=i,name=n) for i,n in db.execute(query)]

    return dict(project_id=project_id, customers=options(Customer, ProjectCustomer, ProjectCustomer.customer_id),
                teams=options(Team, ProjectTeam, ProjectTeam.team_id),
                members=options(User, ProjectMember, ProjectMember.user_id),
                types=[dict(id=k,name=v) for k,v in TASK_TYPES.items()
                       if not credential.task_types or k in credential.task_types])


def _executor(row, uid):
    return row['assignee_id'] == uid or uid in row['collaborator_ids']


def _reviewer(row, uid):
    return row['acceptor_id'] == uid or uid in row['owner_ids']


def _actions(row, uid):
    """Intents are narrower than the human task detail page, even for an admin key."""
    actions = set(row['allowed_actions'])
    if row['created_by'] == uid and 'publish' in actions:
        yield 'publish'
    if _executor(row, uid) and 'set_ai_execution' in actions and row['status'] != 'draft':
        if row['ai_execution_confirmed']:
            yield 'revoke'
        elif row['status'] != 'paused' and row['agent_execution_reason'] == 'ai_confirmation_required':
            yield 'authorize'
    if _reviewer(row, uid):
        for action in REVIEW:
            if action not in actions:
                continue
            # Mirror TaskService.action for historical imports without a Delivery.
            # The service always makes the final decision when the user confirms.
            historical = (bool(row['source_batch_id']) and (row['source_status'] or '').startswith('开发完成')
                          if action == 'accept' else bool(row['source_status']))
            if row['delivery_count'] or action == 'return_accepted' or historical:
                yield action


def _page_deliveries(db, page, uid, credential):
    """Batch only TaskService-authorized page rows. Scope-less review handles exclude all prose."""
    readable = set()
    handles = set()
    for row, _ in page:
        if not row['delivery_count']:
            continue
        if not credential or ('tasks:read' in credential.scopes and
                              ('tasks:manage' in credential.scopes or
                               (_executor(row,uid) and row['agent_executable']))):
            readable.add(row['id'])
        elif _reviewer(row,uid):
            handles.add(row['id'])
    by_task = defaultdict(list)
    latest = {}
    if handles:
        versions = select(Delivery.task_id,func.max(Delivery.version).label('version')).where(
            Delivery.task_id.in_(handles)).group_by(Delivery.task_id).subquery()
        latest = dict(db.execute(select(Delivery.task_id, Delivery.id).join(
            versions,(Delivery.task_id == versions.c.task_id) & (Delivery.version == versions.c.version))).all())
    if readable:
        reviews = defaultdict(list)
        for review in db.scalars(select(TaskReview).where(TaskReview.task_id.in_(readable)).order_by(
                TaskReview.created_at, TaskReview.result != 'accept', TaskReview.id)):
            data = serialize(review)
            if credential:
                data = {k:data[k] for k in ('result','reason','created_at')}
            reviews[review.task_id,review.delivery_id].append(data)
        newer_files = {}
        for delivery in db.scalars(select(Delivery).where(Delivery.task_id.in_(readable)).order_by(
                Delivery.version.desc())):
            data = serialize(delivery)
            if credential:
                keys = ('id','version','created_at','summary','test_evidence','delivery_review','delivery_review_hints')
                data = {k:data[k] for k in keys}
                # Compare server-side. A dashboard grant does not grant download access.
                files, links = delivery.file_ids or [], delivery.links or []
                data.update(file_count=len(files), link_count=len(links))
                if delivery.task_id in newer_files:
                    later_files, later_links = newer_files[delivery.task_id]
                    by_task[delivery.task_id][-1].update(attachments_changed=files != later_files,
                                                        links_changed=links != later_links)
                newer_files[delivery.task_id] = (files, links)
            data['reviews'] = reviews[delivery.task_id,delivery.id]
            by_task[delivery.task_id].append(data)
            latest.setdefault(delivery.task_id,delivery.id)
    return by_task,latest


def _blocked_dependencies(db, ids):
    return set(db.scalars(select(TaskDependency.task_id).join(Task, Task.id == TaskDependency.depends_on_id)
                          .where(TaskDependency.task_id.in_(ids), Task.status != 'accepted')))


def _interactive_page(db, credential, page, stages):
    """Reuse the human dashboard's live lease projection, checking ownership by key, not just user."""
    if not credential or 'workbench:execute' not in credential.scopes or not page:
        return {}
    try:
        devices.check_interactive_device(db, credential)
    except AppError:
        return {}
    ids = [row['id'] for row,_ in page]
    reserved = set(db.scalars(select(devices.RunRequest.task_id).where(
        devices.RunRequest.task_id.in_(ids), devices.RunRequest.status.in_(['pending','failed']))))
    blocked = _blocked_dependencies(db, ids)
    owned = set(db.scalars(select(TaskLease.task_id).where(TaskLease.task_id.in_(ids), TaskLease.active,
                                                          TaskLease.credential_id == credential.id)))
    result = {}
    for row,phase in page:
        ident = row['id']
        stage = stages[ident]
        if not row['agent_executable'] or row['status'] not in ('todo','in_progress') or phase == 'peer':
            continue
        if stage['lease_expires_at']:
            if ident in owned:
                result[ident] = (['update_progress','submit_result','renew_claim','release_claim'],stage['lease_expires_at'])
        elif not stage['blocked_reason'] and ident not in reserved and ident not in blocked:
            result[ident] = (['start_here'],None)
    return result


def workbench(db, actor, args, credential=None):
    view = args.get('view','execute')
    phase = args.get('phase') or ('review' if view == 'review' else 'all')
    if phase != 'all' and phase not in PHASES[view]:
        raise AppError('VALIDATION_ERROR','当前视图不支持该筛选条件')
    human = principal_for_user(db.get(User,actor.id)) if credential else actor
    service = TaskService(db, human)
    projects = set(actor.project_ids if credential else (p['id'] for p in service.get_visible_projects()))
    pid = args.get('project_id')
    if pid and pid not in projects:
        raise AppError('FORBIDDEN','无权访问该项目',403)
    if not projects:
        return dict(view=view, as_of=now(), counts=dict.fromkeys(('all',*PHASES[view]),0), items=[], next_cursor=None)
    filters = dict(task_scope='related', project_id=pid or list(projects), customer_id=args.get('customer_id'),
                   team_id=args.get('team_id'), q=args.get('q'), type=credential.task_types if credential else None)
    stages = {}
    if view == 'execute':
        filters.update(assignee_id=human.id, status=['todo','in_progress','paused','pending_review'])
        stages = {t['id']:t for t in subscription_overview(
            db, human, pid, filters['customer_id'], filters['team_id'], project_ids=projects, stages_only=True)['tasks']}
    if view == 'review':
        filters.update(status=['pending_review','accepted'])
    rows = []
    for row in service.list_tasks(filters):
        if view == 'created' and row['created_by'] != human.id:
            continue
        if view == 'review':
            if not _reviewer(row,human.id) or not set(row['allowed_actions']).intersection(REVIEW):
                continue
            group = 'completed' if row['status']=='accepted' else 'review'
        elif view == 'execute':
            if row['id'] not in stages:
                continue
            group = stages[row['id']]['phase']
        else:
            group = row['status']
        rows.append((row,group))
    rows.sort(key=lambda item:(item[0]['updated_at'] or '', item[0]['id']),reverse=True)
    counts = Counter(group for _,group in rows)
    filtered = [(row,g) for row,g in rows if phase == 'all' or phase == g]
    cursor = args.get('cursor')
    start = 0
    if cursor:
        start = next((i+1 for i,(row,_) in enumerate(filtered) if row['id']==cursor),None)
        if start is None:
            raise AppError('VALIDATION_ERROR','分页游标已失效，请刷新列表')
    limit = args.get('limit',20)
    items = []
    page = filtered[start:start+limit]
    interactive = _interactive_page(db,credential,page,stages) if view == 'execute' else {}
    dispatch_options = (devices.workbench_dispatch_options(db,credential,actor,page,stages)
                        if view == 'execute' else {})
    histories, latest = _page_deliveries(db,page,human.id,credential)
    for row,group in page:
        stage = stages.get(row['id'],{})
        history = histories[row['id']]
        delivery = history[0] if history else None
        delivery_id = latest.get(row['id'])
        actions = list(_actions(row,human.id)) if credential else row['allowed_actions']
        if credential and view == 'review':
            actions = [a for a in actions if a in REVIEW]
        item = {k:row[k] for k in ('id','number','title','type','project_id','customer_id','due_date',
                                   'status','progress','version','updated_at')}
        item.update(task_id=row['id'], project=row['project_name'], customer=row['customer_name'],
                    phase=group, confirmed=row['ai_execution_confirmed'], gaps=stage.get('gaps',[]),
                    last_report_at=(stage.get('last_report') or {}).get('created_at'),
                    delivery_version=delivery['version'] if delivery else None,
                    delivery_id=delivery_id, delivery=delivery, deliveries=history, allowed_actions=actions)
        if row['id'] in dispatch_options:
            extra, item['dispatch_device_ids'] = dispatch_options[row['id']]
            actions.extend(extra)
        if row['id'] in interactive:
            extra, item['lease_expires_at'] = interactive[row['id']]
            actions.extend(extra)
        if row['return_reason'] and (not credential or (
                'tasks:read' in credential.scopes and _executor(row,human.id) and row['agent_executable'])):
            item['return_reason'] = row['return_reason']
        items.append(item)
    return dict(view=view, as_of=now(), counts={'all':len(rows), **{k:counts[k] for k in PHASES[view]}},
                items=items, next_cursor=items[-1]['id'] if start+limit<len(filtered) else None)


@router.get('')
def browser_workbench(view: Literal['execute','created','review']='execute', project_id: str|None=None,
                      customer_id: str|None=None, team_id: str|None=None, phase: str|None=None,
                      cursor: str|None=None, q: str=Query('',max_length=200), limit: int=Query(20,ge=1,le=100),
                      actor=Depends(get_principal), db=Depends(get_db)):
    return workbench(db,actor,dict(view=view,project_id=project_id,customer_id=customer_id,team_id=team_id,
                                   phase=phase,cursor=cursor,q=q,limit=limit))


def _hash(value):
    return sha256(value.encode()).hexdigest()


def _validate(db, intent, actor):
    if not intent or intent.user_id != actor.id:
        raise AppError('NOT_FOUND','未找到本人操作请求',404)
    if intent.consumed_at or intent.expires_at <= now():
        raise AppError('INTENT_CLOSED','操作已确认或已过期，请刷新任务',410)
    key = db.get(AgentCredential,intent.credential_id)
    task = db.get(Task,intent.task_id)
    user = db.get(User,actor.id,populate_existing=True)
    if (not user or not user.active or user.must_change_password or user.role=='viewer' or
            not key or key.user_id != actor.id or not key.active or credential_expired(key)
            or 'workbench:read' not in key.scopes or not task or recycled(task)
            or task.project_id not in _credential_projects(db,key,user)
            or key.task_types and task.type not in key.task_types):
        raise AppError('FORBIDDEN','项目或凭证授权已失效',403)
    if key.id.startswith('oauth_'):
        from task_center.agent_oauth import validate_grant
        validate_grant(db,key)
    service = TaskService(db,principal_for_user(user))
    row = service.get_task(task.id)
    if row['version'] != intent.expected_version:
        raise AppError('VERSION_CONFLICT','任务已更新，请刷新后重新操作',409)
    if intent.action == 'start_here':
        if 'workbench:execute' not in key.scopes or not devices.EXECUTE.issubset(key.scopes):
            raise AppError('FORBIDDEN', '此连接未授权会话执行', 403)
        devices.check_interactive_device(db, key)
        devices.authorized_task(db, actor, key, task.id)
        if devices.reservation(db, task.id):
            raise AppError('RUN_RESERVED', '已有设备执行请求，请先取消', 409)
        if _blocked_dependencies(db,[task.id]):
            raise AppError('DEPENDENCY_BLOCKED','前置任务尚未验收',409)
        if lease_is_current(db,db.scalar(select(TaskLease).where(TaskLease.task_id==task.id)),task):
            raise AppError('LEASE_CONFLICT', '任务已有有效执行租约', 409)
    elif intent.action not in _actions(row,user.id):
        raise AppError('FORBIDDEN','当前任务不允许此操作',403)
    delivery = None
    if intent.action in REVIEW:
        history = service.list_deliveries(task.id)
        delivery = history[0] if history else None
        if (delivery['id'] if delivery else None) != intent.delivery_id:
            raise AppError('VERSION_CONFLICT','请核对最新交付版本',409)
    elif intent.delivery_id:
        raise AppError('VALIDATION_ERROR','当前操作不需要交付版本')
    return row, delivery


def create_intent(db, credential, actor, args, token):
    # Dedicated idempotency record avoids persisting the confirmation link in MCP replay JSON.
    request_id = validate_request_id(args['request_id'])
    request_hash = _hash(request_id)
    params = _hash(json.dumps(args,sort_keys=True,separators=(',',':')))
    ident = hmac.digest(token.encode(), ('intent:'+request_id).encode(), 'sha256').hex()
    digest = _hash(ident)
    intent = db.scalar(select(TaskIntent).where(TaskIntent.credential_id==credential.id,
                                               TaskIntent.request_hash==request_hash))
    if intent:
        if intent.parameters_hash != params or intent.digest != digest:
            raise AppError('IDEMPOTENCY_KEY_REUSED','请为新的操作使用新请求编号',409)
    else:
        intent = TaskIntent(digest=digest, request_hash=request_hash, parameters_hash=params,
                            credential_id=credential.id, user_id=actor.id, task_id=args['task_id'],
                            expected_version=args['expected_version'], delivery_id=args.get('delivery_id') or None,
                            action=args['action'], expires_at=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat())
    _validate(db,intent,actor)
    url = public_base()+'/automation?intent='+ident
    db.add(intent)
    db.commit()
    return dict(id=ident,url=url,task_id=intent.task_id,action=intent.action,expires_at=intent.expires_at)


@router.get('/intents/{ident}')
def read_intent(ident: str, actor=Depends(get_principal),db=Depends(get_db)):
    intent = db.get(TaskIntent,_hash(ident))
    task, delivery = _validate(db,intent,actor)
    return dict(id=ident,action=intent.action,task_id=intent.task_id,expected_version=intent.expected_version,
                delivery_id=intent.delivery_id,expires_at=intent.expires_at,task=task,delivery=delivery)


class Decision(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    ai_instructions: str | None = Field(default=None,max_length=30000)
    reason: str | None = Field(default=None,max_length=4000)


@router.post('/intents/{ident}/confirm')
def confirm(ident: str, data: Decision, actor=Depends(get_principal),db=Depends(get_db)):
    service = TaskService(db,actor)
    service.write_lock()
    intent = db.get(TaskIntent,_hash(ident))
    _validate(db,intent,actor)
    payload = dict(expected_version=intent.expected_version)
    action = intent.action
    if action in ('authorize','revoke'):
        payload['ai_execution_confirmed'] = action=='authorize'
        if action=='authorize':
            payload['ai_instructions'] = data.ai_instructions or ''
        action = 'set_ai_execution'
    elif action in REVIEW:
        payload.update(delivery_id=intent.delivery_id,reason=(data.reason or '').strip())
        if action in ('reject','return_accepted') and not payload['reason']:
            raise AppError('VALIDATION_ERROR','请填写退回原因')
    db.info['defer_commit'] = True
    if action == 'start_here':
        if data.model_fields_set:
            raise AppError('VALIDATION_ERROR','会话领取无需其他参数')
        key = db.get(AgentCredential,intent.credential_id)
        user = db.get(User,actor.id)
        agent = Principal(user.id,user.role,user.name,key.id,list(key.scopes),list(_credential_projects(db,key,user)))
        args = dict(task_id=intent.task_id,expected_version=intent.expected_version,
                    request_id='intent-'+intent.digest,lease_seconds=900)
        validate_request_id(args['request_id'])
        validate_arguments('claim_task',args)
        _execute(db,key,agent,'claim_task',args,confirmed_interactive=True)
        db.add(AuditEvent(actor_id=user.id,action='agent.workbench.start_here',
                          details={'agent_id':key.id,'task_id':intent.task_id}))
        result = service.get_task(intent.task_id)
    else:
        result = service.action(intent.task_id,action,payload)
    intent.consumed_at = now()
    db.commit()
    return result
