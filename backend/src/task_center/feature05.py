"""执行与交接入口。MCP 的身份、事务和请求重放由公共分发器处理。"""
from hashlib import sha256
import json
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from task_center import devices, handoff, orchestration
from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal
from task_center.entrypoints.mcp.models import TaskLease, now
from task_center.execution_records import Operation
from task_center.handoff import require
from task_center.models import ProjectMember, User, TaskEvent, AuditEvent
from task_center.services import TaskService, recycled

router = APIRouter(prefix='/api/v1/execution', tags=['执行与交接'])


def schema(fields, optional=()):
    return dict(type='object', additionalProperties=False, properties=fields,
                required=[key for key in fields if key not in optional])


ID = dict(type='string', minLength=1, maxLength=128)
TEXT = dict(type='string', minLength=1, maxLength=300)
BOOL = dict(type='boolean')
COMMIT = dict(type='string', pattern='^(?:[a-f0-9]{40}|[a-f0-9]{64})$')
TASK = dict(task_id=ID)
WRITE = dict(**TASK, expected_version=dict(type='integer', minimum=1), request_id=ID)
LEASE = dict(**WRITE, lease_id=ID)
EVIDENCE = schema(dict.fromkeys(('goal', 'done', 'remaining', 'branch', 'files', 'tests',
                                 'risks', 'materials', 'next'), TEXT) | {'commit': COMMIT})
MCP_SCHEMAS = {
    'get_execution_status': schema(TASK),
    'get_handoff': schema(TASK),
    'list_available_agents': schema(dict(project_id=ID, required_capabilities=dict(
        type='array', items=ID, maxItems=20, uniqueItems=True))),
    'confirm_execution_stop': schema(dict(**LEASE, attempt_id=ID, stopped=BOOL, clean=BOOL, pushed=BOOL,
                                           commit=COMMIT)),
    'save_handoff': schema(dict(**LEASE, evidence=EVIDENCE)),
    'confirm_handoff_stop': schema(dict(**LEASE, handoff_id=ID, clean=BOOL, pushed=BOOL,
                                         stopped=BOOL, commit=COMMIT)),
    'receive_handoff': schema(dict(**WRITE, handoff_id=ID, clean=BOOL, commit=COMMIT,
                                    workspace_project_id=ID, device_key=ID, run_request_id=ID),
                              ('device_key', 'run_request_id')),
    'report_step_event': schema(dict(**LEASE, run_id=ID, attempt_id=ID, session_alias=ID,
        step_id=dict(type='string', pattern='^[a-zA-Z0-9_-]{1,32}$'),
        kind=dict(enum=['starting', 'running', 'waiting', 'stopping', 'stopped', 'succeeded', 'failed']),
        occurred_at=ID, summary=TEXT, cost=schema(dict(
            currency=dict(enum=['CNY', 'USD', 'EUR']), amount_micros=dict(type='integer', minimum=0, maximum=10**13),
            source=dict(enum=['provider_usage', 'provider_invoice'])))), ('cost',)),
}
MCP_DESCRIPTIONS = {
    'get_execution_status': '查询本人执行阶段、租约、设备及会话绑定。在线不能证明正在工作。',
    'get_handoff': '核对本人交接证据及阻塞原因，不会领取。',
    'list_available_agents': '按本人项目、授权、负荷和能力筛选设备。',
    'confirm_execution_stop': '仅由有效租约原端核实工作进程已退出、提交已同步后回执，不自动重试。',
    'save_handoff': '保存公开证据并冻结本端写入。除 branch、commit 外使用简短中文描述，测试写场景和通过数。不要包含路径、斜杠、超过31字符的连续标识符、对话或凭证。',
    'confirm_handoff_stop': '仅在本端已停止且提交推送、工作区干净时确认并释放。',
    'receive_handoff': '执行端核对项目、提交和工作区后原子领取。交互端须回 Web 本人确认。',
    'report_step_event': '使用 get_execution_status 的绑定上报公开步骤，运行中每 30 秒续报，不续租。',
}
MCP_WRITES = {'confirm_execution_stop', 'report_step_event', 'save_handoff', 'confirm_handoff_stop', 'receive_handoff'}
MCP_SCOPES = {k: 'tasks:write' if k in MCP_WRITES else 'tasks:read' for k in MCP_SCHEMAS}
MCP_SCOPES['receive_handoff'] = 'tasks:claim'


def check_access(db, credential, actor, name, a):
    from task_center.entrypoints.mcp.service import ensure_scope, scoped_task
    ensure_scope(credential, MCP_SCOPES[name])
    require(actor.agent_id == credential.id and actor.id == credential.user_id, 'FORBIDDEN')
    if name == 'receive_handoff':
        require('workbench:execute' not in credential.scopes, 'INTERACTIVE_CONFIRMATION_REQUIRED')
        for scope in devices.EXECUTE:
            ensure_scope(credential, scope)
    if 'task_id' in a:
        return scoped_task(db, credential, actor, a['task_id'], write=name in MCP_WRITES)
    require(a['project_id'] in actor.project_ids, 'FORBIDDEN')


def execute(db, credential, actor, name, a):
    from task_center.entrypoints.mcp.service import valid_lease
    from task_center.execution_status import get_execution_status, report_step_event
    task = check_access(db, credential, actor, name, a)
    if name == 'list_available_agents':
        return dict(items=orchestration.list_available_agents(db, actor, a['project_id'], a['required_capabilities']))
    if name == 'get_execution_status':
        return get_execution_status(db, task, actor)
    if name == 'get_handoff':
        return handoff.get_handoff(db, task, actor)
    require(task.version == a['expected_version'], 'VERSION_CONFLICT')
    if name == 'receive_handoff':
        result = handoff.receive(db, task, credential, actor, a)
    elif name == 'confirm_execution_stop':
        from task_center.entrypoints.mcp.service import lease_is_current
        lease = db.get(TaskLease, a['lease_id'])
        policy = orchestration.execution_policy(db, task)
        require(lease and lease.task_id == task.id and lease.credential_id == credential.id
                and lease.assignee_id == actor.id and lease_is_current(db, lease, task)
                and policy['stop_requested'] and policy['attempt'] == a['attempt_id']
                and not handoff.pending(db, task.id) and a['clean'] and a['pushed'] and a['stopped'],
                'STOP_REQUIRED')
        lease.active = False
        db.add(TaskEvent(task_id=task.id, actor_id=actor.id, action='execution_stopped',
                         details=dict(source='executor', attempt=a['attempt_id'], commit=a['commit'])))
        return dict(state='stopped', attempt=a['attempt_id'])
    elif name == 'confirm_handoff_stop':
        result = handoff.confirm_stop(db, task, credential, actor, a)
    else:
        # 保留冻结交接、阻塞和停机回报，不能把前置失效等同于设备已停止。
        advancing = name == 'report_step_event' and a['kind'] in ('starting', 'running', 'succeeded')
        _, lease = valid_lease(db, credential, actor, task.id, a['lease_id'], advancing=advancing)
        if name == 'report_step_event':
            return report_step_event(db, task, lease, a)
        result = handoff.save_handoff(db, task, lease, a['evidence'])
    db.add(TaskEvent(task_id=task.id, actor_id=actor.id, action=name, details={}))
    return result


class Command(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    action: Literal['suggest_flow', 'instantiate', 'advance', 'dispatch', 'cancel_run', 'pause', 'resume',
                    'reassign', 'reject', 'return_accepted', 'stop', 'remind', 'materials',
                    'takeover', 'retry', 'recover', 'abort_handoff', 'cancel', 'verify_stop',
                    'flow_retry', 'flow_return', 'flow_reset']
    request_id: str = Field(min_length=1, max_length=128)
    expected_version: int = Field(ge=1)
    target: str = Field(default='', max_length=128)
    reason: str = Field(default='', max_length=300)
    confirmation: str = Field(default='', max_length=128)
    stopped_clean_pushed: bool = False


def visible(db, actor, ident):
    task = TaskService(db, actor)._load(ident)
    if recycled(task) or task.status == 'draft':
        raise AppError('NOT_FOUND', '任务不存在', 404)
    return task


@router.get('')
def overview(response: Response, db=Depends(get_db), actor=Depends(get_principal)):
    response.headers['Cache-Control'] = 'no-store'
    service = TaskService(db, actor)
    rows = service.list_tasks()
    from task_center.models import Task
    items = []
    for row in rows:
        if row['status'] in ('draft', 'cancelled'):
            continue
        item = {k: row[k] for k in ('id', 'title', 'number', 'project_id', 'status', 'version',
                                     'assignee_id', 'acceptor_id', 'blocked_reason')}
        item['assignee_name'] = row.get('assignee_name')
        reason = None
        if row['returned_for_changes']:
            reason = 'changes_requested'
        elif row['status'] == 'in_progress':
            if handoff.pending(db, row['id']):
                reason = 'pending_handoff'
            else:
                policy = orchestration.execution_policy(db, db.get(Task, row['id']))
                if policy['route']:
                    reason = policy['fault'] or 'check_stop'
        item['exception'] = bool(reason)
        item['attention_reason'] = reason
        items.append(item)
    return dict(items=items, as_of=now())


def context(db, actor, task):
    from task_center.entrypoints.mcp.service import task_executor
    from task_center.execution_status import get_execution_status
    from task_center.content06 import heads
    from task_center.execution_records import FlowNode
    service = TaskService(db, actor)
    manager = service.manages(task)
    own = task_executor(db, task, actor.id)
    status = get_execution_status(db, task, actor)
    lease = db.scalar(select(TaskLease).where(TaskLease.task_id == task.id))
    waiting = devices.reservation(db, task.id)
    snapshot = handoff.pending(db, task.id)
    flow = orchestration.summary(db, actor, task) if manager else None
    policy = status['policy']
    choices = orchestration.return_options(db, actor, task) if manager and policy['route'] == 'return' else []
    conflicts = []
    return dict(status=status, child=bool(db.get(FlowNode, task.id) and not flow), returns=choices, manager=manager, own=own, approver=actor.id,
                can_plan=service.manages_drafts(task), members=[dict(id=u.id, name=u.name) for u in
                    db.scalars(select(User).join(ProjectMember, User.id == ProjectMember.user_id).where(
                        ProjectMember.project_id == task.project_id, User.role != 'viewer'))] if manager else [],
                attempt=handoff.attempt(lease) if lease else None,
                reservation=waiting.id if waiting and waiting.user_id == actor.id else None,
                frozen=bool(snapshot), pending_handoff=dict(id=snapshot.id, state=snapshot.state,
                    version=snapshot.version) if snapshot and (manager or snapshot.user_id == actor.id) else None,
                handoff=handoff.get_handoff(db, task, actor, with_history=True) if own else None,
                agents=orchestration.list_available_agents(db, actor, task.project_id, ['execute'], task.type, conflicts=conflicts)
                if own else [], conflicts=conflicts, flow=flow, templates=[
                    dict(id=r.id, name=r.body['name'], version=r.version)
                    for r in heads(db, task.project_id, 'flow') if r.body['enabled']
                ] if manager and not flow else [])


def _progress(db, actor, task, status):
    """Only the authorized Web task view gets participant names and delivery text."""
    from sqlalchemy import func
    from task_center.execution_records import StepEvent

    delivery = None
    people = {task.assignee_id, task.acceptor_id, actor.id}
    if status.get('delivery'):
        latest = next((row for row in TaskService(db, actor).list_deliveries(task.id)
                       if row['id'] == status['delivery']['id']), None)
        if latest:
            review = latest['reviews'][-1] if latest['reviews'] else None
            people.add(latest['created_by'])
            if review:
                people.add(review['reviewer_id'])
            delivery = dict(summary=latest['summary'], author=latest['created_by'], at=latest['created_at'],
                            review=dict(by=review['reviewer_id'], at=review['created_at'],
                                        result=review['result'], reason=review['reason']) if review else None)
    # Order sessions by their first public report, even when the last step was updated later.
    if status['sessions']:
        first = select(func.min(StepEvent.cursor)).where(StepEvent.task_id == task.id).group_by(
            StepEvent.attempt_id, StepEvent.session_alias)
        reports = db.execute(select(StepEvent.attempt_id, StepEvent.session_alias, StepEvent.user_id).where(
            StepEvent.task_id == task.id, StepEvent.cursor.in_(first)).order_by(StepEvent.cursor))
        index = {(attempt, alias): (i, user) for i, (attempt, alias, user) in enumerate(reports, 1)}
        for row in status['sessions']:
            number, user = index[(row['attempt_id'], row['session_alias'])]
            people.add(user)
            row.update(sequence=number, by=user)
    transfers = []
    for event in db.scalars(select(TaskEvent).where(
            TaskEvent.task_id == task.id, TaskEvent.action.in_(('save_handoff','receive_handoff','abort_handoff'))
            ).order_by(TaskEvent.created_at, TaskEvent.id)):
        people.add(event.actor_id)
        transfers.append(dict(by=event.actor_id, action=event.action, at=event.created_at))
    names = dict(db.execute(select(User.id, User.name).where(User.id.in_(people - {None}))).all())
    return dict(assignee=task.assignee_id, reviewer=task.acceptor_id, names=names, delivery=delivery,
                transfers=transfers)


@router.get('/{task_id}')
def details(task_id: str, response: Response, db=Depends(get_db), actor=Depends(get_principal)):
    response.headers['Cache-Control'] = 'no-store'
    task = visible(db, actor, task_id)
    result = context(db, actor, task)
    result['progress'] = _progress(db, actor, task, result['status'])
    if result['flow']:
        # summary() already checked access to each node. Pending reviews belong to the reviewer.
        from task_center.models import Task
        nodes = result['flow']['nodes']
        reviewers = dict(db.execute(select(Task.id, Task.acceptor_id).where(
            Task.id.in_([node['id'] for node in nodes]))).all())
        for node in nodes:
            node['reviewer_id'] = reviewers.get(node['id'])
    return result


def change(db, actor, task, command, view):
    action = command.action
    service = TaskService(db, actor)
    lease = db.scalar(select(TaskLease).where(TaskLease.task_id == task.id))
    reservation = devices.reservation(db, task.id)
    if action in ('verify_stop', 'flow_retry', 'flow_return', 'flow_reset'):
        return orchestration.intervene(db, actor, task, action, command.target, handoff.public_text(command.reason),
                                       command.stopped_clean_pushed, view['status']['policy'])
    if action in ('recover', 'abort_handoff'):
        row = handoff.pending(db, task.id)
        require(row and command.stopped_clean_pushed and (not lease or lease.id == row.lease_id))
        reason = handoff.public_text(command.reason)
        previous = dict(version=row.version, state=row.state, handoff_id=row.id)
        if action == 'recover':
            require(view['own'] and row.user_id == actor.id and row.evidence['commit'] == command.target
                    and lease and task.status == 'in_progress'
                    and (row.state == 'frozen' or row.version != task.version))
            row.state = 'ready'
            row.version = task.version
        else:
            require((view['own'] and row.user_id == actor.id) or service.manages_drafts(task), 'FORBIDDEN')
            require(command.target == row.id)
            row.state = 'aborted'
        if lease:
            lease.active = False
        db.add(TaskEvent(task_id=task.id, actor_id=actor.id, action=action,
                         details=dict(previous=previous, reason=reason, version=task.version)))
        return dict(state=row.state, reason=reason, previous=previous)
    if action in ('remind', 'materials', 'stop', 'takeover', 'retry'):
        if action in ('stop', 'takeover'):
            require(not view['frozen'] and task.status == 'in_progress' and not view['status']['policy']['route'],
                    'NO_RUNNING_ATTEMPT')
        require(view['manager'] or view['own'], 'FORBIDDEN')
        reason = handoff.public_text(command.reason)
        db.add(TaskEvent(task_id=task.id, actor_id=actor.id, action='execution_' + action,
                         details=dict(reason=reason, receiver_id=task.assignee_id)))
        return dict(state='requested', reason=reason, attempt=view['attempt'])
    if action == 'cancel_run':
        require(view['own'] and view['reservation'] == command.target, 'FORBIDDEN')
        devices.cancel_request(db, actor, command.target, task.id)
        return dict(state='cancelled')
    if action == 'dispatch':
        require(not view['status']['policy']['route'], 'CONTROL_PENDING')
        require(view['own'] and any(x['device_id'] == command.target for x in view['agents']), 'DEVICE_BUSY')
        require(not view['frozen'])
        device, key = devices.own_device(db, actor, command.target)
        orchestration.guard_flow(db, task, key)
        result = devices.create_request(db, actor, dict(task_id=task.id, device_id=device.id,
            request_id=command.request_id, expected_version=task.version))
        return dict(state=result['status'], reservation=result['id'])
    require(view['manager'], 'FORBIDDEN')
    if action == 'suggest_flow':
        from task_center.flow_templates import save_flow
        plan = orchestration.suggest_flow(db, actor, task, command.request_id, command.target)
        return save_flow(db, actor, plan)
    if action == 'advance':
        require(not view['frozen'] and not view['status']['policy']['route'], 'CONTROL_PENDING')
        return orchestration.advance(db, actor, task)
    require(not view['frozen'] and not reservation, 'EXECUTION_RESERVED')
    if lease and task.status in ('todo', 'in_progress', 'paused'):
        require(not lease.active and command.stopped_clean_pushed, 'STOP_REQUIRED')
    if action == 'instantiate':
        return orchestration.instantiate(db, actor, task, command.target)
    payload = dict(expected_version=task.version, reason=handoff.public_text(command.reason))
    if action == 'reassign':
        require(command.target and command.target != task.acceptor_id, 'SELF_REVIEW')
        payload['assignee_id'] = command.target
    if action in ('reject', 'return_accepted'):
        delivery = view['status'].get('delivery')
        require(delivery and task.assignee_id != actor.id, 'REVIEW_FORBIDDEN')
        payload.update(delivery_id=delivery['id'], delivery_version=delivery['version'])
    result = service.action(task.id, action, payload)
    return dict(state=result['status'], version=result['version'])


@router.post('/{task_id}')
def operate(task_id: str, command: Command, db=Depends(get_db), actor=Depends(get_principal)):
    actor = devices.begin(db, actor)
    db.info['defer_commit'] = True
    task = visible(db, actor, task_id)
    view = context(db, actor, task)
    require(view['manager'] or view['own'], 'FORBIDDEN')
    digest = sha256(json.dumps([task.id, command.model_dump(exclude={'confirmation'})],
                               sort_keys=True).encode()).hexdigest()
    old = db.scalar(select(Operation).where(Operation.user_id == actor.id,
                                           Operation.request_id == command.request_id))
    if old:
        require(old.digest == digest, 'IDEMPOTENCY_KEY_REUSED')
        if old.action != 'prepare':
            if old.action in ('instantiate', 'advance', 'suggest_flow', 'flow_retry', 'flow_return', 'flow_reset'):
                require(view['can_plan'], 'FORBIDDEN')
            if old.action in ('dispatch', 'cancel_run', 'recover'):
                require(view['own'], 'FORBIDDEN')
            return old.result
    require(task.version == command.expected_version, 'VERSION_CONFLICT')
    if task.status in ('accepted','cancelled') and command.action in ('remind','materials','retry','stop','takeover'):
        raise AppError('INVALID_TRANSITION','已结束任务不能再发起执行请求',409)
    impact = dict(task_id=task.id, version=task.version, action=command.action, target=command.target,
                  approver=actor.id, executor=task.assignee_id, attempt=view['attempt'],
                  policy=view['status']['policy'], returns=view['returns'],
                  reservation=view['reservation'], manager=view['manager'], own=view['own'],
                  delivery=view['status'].get('delivery'), frozen=view['frozen'], handoff=view['pending_handoff'],
                  affected=view['flow']['nodes'] if view['flow'] else [])
    if command.action == 'suggest_flow':
        reasons = {}
        plan = orchestration.suggest_flow(db, actor, task, command.request_id, command.target, reasons=reasons)
        impact['affected'] = [dict(n.model_dump(), recommendation=reasons[n.id]) for n in plan.nodes]
    if command.action == 'instantiate':
        from task_center.flow_templates import preview_flow
        orchestration.check_root(TaskService(db, actor), task)
        plan = preview_flow(db, actor, command.target, task.project_id, task.id)
        require(plan['ready'], 'PREVIEW_CHANGED')
        impact['affected'] = plan['nodes']
        impact['skipped'] = plan['skipped']
    if not command.confirmation:
        if not old:
            old = Operation(task_id=task.id, user_id=actor.id, request_id=command.request_id,
                            action='prepare', digest=digest, result=impact)
            db.add(old)
            db.flush()
        require(old.result == impact and old.created_at > devices.timestamp(-600), 'CONFIRMATION_EXPIRED')
        result = dict(confirmation=old.id, impact=old.result, at=old.created_at)
        db.commit()
        return result
    require(old and command.confirmation == old.id and old.created_at > devices.timestamp(-600)
            and old.result == impact, 'CONFIRMATION_EXPIRED')
    result = change(db, actor, task, command, view)
    old.action = command.action
    old.result = result
    db.add(AuditEvent(actor_id=actor.id, action='execution.' + command.action,
                      details=dict(task_id=task.id, operation_id=old.id, attempt=view['attempt'])))
    db.commit()
    return result
