"""本人任务的执行记录摘要。租约仅证明执行权，不能证明会话正在工作。"""
from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import and_, or_, select

from task_center.devices import RunRequest, public_request
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
from task_center.entrypoints.mcp.service import credential_expired, lease_is_current, utc
from task_center.models import Project, Task, TaskCollaborator
from task_center.services import TaskService, recycled


def _state(db, task, lease, request):
    # 新派单可以与上一次失效的租约并存。已领取、已取消的请求不再占位。
    if request is not None:
        return public_request(request, task)['status']
    if lease is None:
        return 'unknown'
    credential = db.get(AgentCredential, lease.credential_id)
    if not credential or not credential.active or credential_expired(credential):
        return 'revoked'
    if not lease.active:
        return 'inactive'
    try:
        expiry = utc(lease.expires_at)
    except (ValueError, TypeError, AttributeError, OverflowError):
        return 'invalid'
    if expiry <= datetime.now(UTC):
        return 'expired'
    return 'leased' if lease_is_current(db, lease, task) else 'invalid'


def public_execution_status(db, task_ids: Iterable[str], actor) -> dict[str, dict]:
    """调用方先按权限筛选任务。仅返回本人负责或共同执行的任务及状态码。"""
    ids = set(task_ids)
    if not ids:
        return {}
    projects = TaskService(db, actor)._visible_projects_query().with_only_columns(Project.id)
    shared = select(TaskCollaborator.task_id).where(TaskCollaborator.user_id == actor.id)
    query = (
        select(Task, TaskLease, RunRequest)
        .outerjoin(TaskLease, and_(TaskLease.task_id == Task.id, TaskLease.assignee_id == actor.id))
        .outerjoin(RunRequest, and_(RunRequest.task_id == Task.id, RunRequest.user_id == actor.id,
                                    RunRequest.status.in_(['pending', 'failed'])))
        .where(Task.id.in_(ids), Task.project_id.in_(projects), Task.status != 'draft',
               or_(Task.assignee_id == actor.id, Task.id.in_(shared)))
    )
    with db.no_autoflush:
        return {
            task.id: {'state': _state(db, task, lease, request)}
            for task, lease, request in db.execute(query)
            if not recycled(task)
        }


def public_session_status(db, task_ids, actor):
    """当前与历史尝试分开，运行信号按源时间和租约共同判定。"""
    from sqlalchemy import func
    from task_center.execution_records import StepEvent
    from task_center.handoff import attempt

    service = TaskService(db, actor)
    result = {}
    latest = select(func.max(StepEvent.cursor)).where(StepEvent.task_id.in_(set(task_ids))).group_by(
        StepEvent.task_id, StepEvent.attempt_id, StepEvent.step_id, StepEvent.session_alias)
    rows = (select(StepEvent, Task, TaskLease).join(Task, Task.id == StepEvent.task_id)
            .outerjoin(TaskLease, TaskLease.task_id == Task.id)
            .where(StepEvent.cursor.in_(latest)).order_by(StepEvent.cursor.desc()))
    with db.no_autoflush:
        for event, task, lease in db.execute(rows):
            if recycled(task) or not service.can_access(task):
                continue
            if actor.agent_id and (event.user_id != actor.id or event.credential_id != actor.agent_id):
                continue
            state = event.kind
            current = bool(lease and attempt(lease) == event.attempt_id)
            if state in ('running', 'waiting', 'starting', 'stopping'):
                age = (datetime.now(UTC) - utc(event.occurred_at)).total_seconds()
                try:
                    valid = current and lease_is_current(db, lease, task)
                except (ValueError, TypeError, OverflowError):
                    valid = False
                if not valid or age >= 90:
                    state = 'unknown'
            result.setdefault(task.id, []).append(dict(
                run_id=task.id, step_id=event.step_id, attempt_id=event.attempt_id,
                session_alias=event.session_alias, state=state, current=current,
                occurred_at=event.occurred_at, received_at=event.received_at,
                summary=event.summary, cursor=event.cursor, source='executor'))
    return result


def session_aliases(ident):
    primary = 'session-' + ident[:12]
    return [primary, *(f'{primary}-read-{i}' for i in range(1, 5))]


def report_step_event(db, task, lease, a):
    from task_center.execution_records import StepEvent
    from task_center.handoff import attempt, public_text, require

    from task_center.models import TaskEvent
    expected = attempt(lease)
    aliases = session_aliases(expected)
    require(a['run_id'] == task.id and a['attempt_id'] == expected
            and a['session_alias'] in aliases, 'SESSION_MISMATCH')
    primary = a['session_alias'] == aliases[0]
    public_text(a['step_id'])
    require(primary or 'cost' not in a, 'SESSION_MISMATCH')
    try:
        occurred = utc(a['occurred_at'])
    except (ValueError, TypeError, OverflowError):
        require(False, 'INVALID_TIME')
    require(-5 <= (datetime.now(UTC) - occurred).total_seconds() < 90
            and occurred >= utc(lease.created_at), 'STALE_EVENT')
    previous = db.scalar(select(StepEvent).where(
        StepEvent.task_id == task.id, StepEvent.attempt_id == expected,
        StepEvent.session_alias == a['session_alias'], StepEvent.step_id == a['step_id']).order_by(StepEvent.cursor.desc()))
    if previous:
        require(occurred > utc(previous.occurred_at)
                and previous.kind not in ('failed', 'stopped', 'succeeded'), 'STALE_EVENT')
    event = StepEvent(task_id=task.id, user_id=lease.assignee_id, credential_id=lease.credential_id,
                      request_id=a['request_id'], attempt_id=expected, step_id=a['step_id'],
                      session_alias=a['session_alias'], kind=a['kind'],
                      summary=public_text(a['summary']), occurred_at=occurred.isoformat())
    db.add(event)
    if primary and 'cost' in a:
        db.add(TaskEvent(task_id=task.id, actor_id=lease.assignee_id, action='execution_cost',
                         details=dict(attempt=expected, **a['cost'])))
    if primary and event.kind == 'failed':
        db.add(TaskEvent(task_id=task.id, actor_id=lease.assignee_id, action='execution_failed',
                         details=dict(attempt=expected, step=event.step_id)))
    db.flush()
    return dict(cursor=event.cursor, received_at=event.received_at)


def get_execution_status(db, task, actor):
    from task_center.devices import Device
    from task_center.execution_records import Operation
    from task_center.handoff import attempt, pending
    from task_center.models import Delivery, TaskEvent

    from task_center.orchestration import execution_policy
    policy = execution_policy(db, task)
    personal = public_execution_status(db, [task.id], actor).get(task.id)
    result = dict(task_id=task.id, version=task.version, phase=task.status,
                  state=personal['state'] if personal else 'unknown',
                  sessions=public_session_status(db, [task.id], actor).get(task.id, []),
                  device=None, cost=None, binding=None, allowed_actions=[], policy=policy)
    delivery = db.scalar(select(Delivery).where(Delivery.task_id == task.id).order_by(Delivery.version.desc()))
    if delivery:
        result['delivery'] = dict(id=delivery.id, version=delivery.version, at=delivery.created_at)
    if not personal:
        return result
    lease = db.scalar(select(TaskLease).where(TaskLease.task_id == task.id, TaskLease.assignee_id == actor.id))
    request = db.scalar(select(RunRequest).where(RunRequest.task_id == task.id,
                        RunRequest.user_id == actor.id, RunRequest.status.in_(['pending', 'failed'])))
    if request:
        device = db.get(Device, request.device_id)
        failure = None
        if result['state'] == 'expired':
            failure = 'REQUEST_EXPIRED'
        elif result['state'] == 'failed':
            code = request.reason.split(' · ')[-1]
            known = {'WORKSPACE_NOT_CONFIGURED', 'CLI_UNAVAILABLE', 'WORKSPACE_DIRTY', 'WORKSPACE_PROJECT_MISMATCH',
                     'GIT_BRANCH_MISMATCH', 'WORKSPACE_MISSING', 'CUSTOMER_BRANCH_MISSING', 'GIT_URL_MISSING'}
            failure = 'VERSION_CONFLICT' if request.expected_version != task.version else (
                code if code in known else 'PREFLIGHT_FAILED')
        result.update(expires_at=request.expires_at, since=request.created_at,
                      failure=failure,
                      allowed_actions=['cancel_run'])
    elif lease:
        device = db.scalar(select(Device).where(Device.credential_id == lease.credential_id))
        result.update(expires_at=lease.expires_at, since=lease.created_at)
        cost = db.scalar(select(TaskEvent).where(TaskEvent.task_id == task.id,
                         TaskEvent.action == 'execution_cost', TaskEvent.actor_id == actor.id,
                         TaskEvent.created_at >= lease.created_at).order_by(TaskEvent.created_at.desc()))
        if cost and cost.details.get('attempt') == attempt(lease):
            result['cost'] = {k: cost.details[k] for k in ('amount_micros', 'currency', 'source')}
        if result['state'] == 'leased' and (not actor.agent_id or actor.agent_id == lease.credential_id):
            ident = attempt(lease)
            aliases = session_aliases(ident)
            result['binding'] = dict(run_id=task.id, attempt_id=ident, session_alias=aliases[0])
            result['observer_aliases'] = aliases[1:]
            result['allowed_actions'] = ['confirm_handoff_stop'] if pending(db, task.id) else [
                'report_step_event', 'save_handoff']
            if policy['stop_requested'] and not pending(db, task.id):
                result['allowed_actions'] = ['confirm_execution_stop']
    else:
        device = None
    if device:
        result['device'] = dict(client=device.client, last_seen_at=device.last_seen_at,
                                mode='interactive' if device.capabilities == ['workbench'] else device.mode,
                                paused=device.paused)
    result['requests'] = [dict(action=o.action, at=o.created_at, reason=o.result.get('reason'), attempt=o.result.get('attempt'))
                          for o in db.scalars(select(Operation).where(Operation.task_id == task.id,
                              Operation.action.in_(['stop', 'remind', 'materials', 'takeover', 'retry']))
                              .order_by(Operation.created_at.desc()).limit(10))]
    return result
