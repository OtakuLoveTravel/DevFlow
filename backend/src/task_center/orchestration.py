"""人工确认后展开版本快照，按真实任务与验收记录推进。"""
from graphlib import CycleError, TopologicalSorter

from sqlalchemy import select

from task_center import devices
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease, now
from task_center.execution_records import FlowNode, FlowRun
from task_center.handoff import require
from task_center.models import Delivery, Project, Task, User
from task_center.services import TaskService, recycled


def list_available_agents(db, actor, project_id, required_capabilities, task_type=None, *, conflicts=None):
    from task_center.entrypoints.mcp.service import _credential_projects
    service = TaskService(db, actor)
    if not service.project_access(project_id):
        raise AppError('FORBIDDEN', '无项目权限', 403)
    result = []
    for device, key in db.execute(select(devices.Device, AgentCredential).join(AgentCredential)
                                 .where(AgentCredential.user_id == actor.id, AgentCredential.active)):
        info = devices.public_device(device, key)
        if project_id not in _credential_projects(db, key, db.get(User, actor.id)) or info['revoked']:
            continue
        reason = None
        if db.get(Project, project_id).status == 'paused':
            reason = 'project_paused'
        elif not info['enabled'] or info['paused']:
            reason = 'device_disabled'
        elif not info['online']:
            reason = 'device_offline'
        elif not set(required_capabilities + ['execute']).issubset(device.capabilities):
            reason = 'missing_capability'
        elif key.task_types and task_type not in key.task_types:
            reason = 'task_type_restricted'
        elif busy(db, key.id, device.id):
            reason = 'device_busy'
        if reason:
            if conflicts is not None:
                conflicts.append(dict(device_id=device.id, client=device.client, reason=reason))
            continue
        result.append(dict(device_id=device.id, client=device.client, capabilities=device.capabilities,
                           reason='authorized_online_available'))
    return result


def busy(db, credential_id, device_id, exclude=None):
    # 选设备时展示预约情况。真正领取由写锁和有效租约串行裁定，排队的两项不能互相占位。
    if db.scalar(select(TaskLease.id).where(TaskLease.credential_id == credential_id,
            TaskLease.active, TaskLease.expires_at > now(), TaskLease.task_id != exclude)):
        return True
    return exclude is None and bool(db.scalar(select(devices.RunRequest.id).where(
        devices.RunRequest.device_id == device_id, devices.RunRequest.status == 'pending',
        devices.RunRequest.expires_at > now())))


def ordered(nodes):
    by_id = {n['id']: n for n in nodes}
    require(0 < len(nodes) == len(by_id) <= 100, 'INVALID_NODES')
    require(all(set(n['after']) <= by_id.keys() for n in nodes), 'INVALID_EDGES')
    try:
        return [by_id[i] for i in TopologicalSorter({n['id']: n['after'] for n in nodes}).static_order()]
    except CycleError as exc:
        raise AppError('DEPENDENCY_CYCLE', '流程存在循环依赖', 409) from exc


def check_root(service, root):
    require(service.manages_drafts(root) and service.manages(root) and not service.actor.agent_id and not recycled(root)
            and root.status in ('todo', 'in_progress') and not root.blocked_reason
            and service.db.get(Project, root.project_id).status != 'paused', 'FLOW_FORBIDDEN')


def instantiate(db, actor, root, version):
    from task_center.flow_templates import preview_flow
    service = TaskService(db, actor)
    check_root(service, root)
    require(not db.get(FlowNode, root.id), 'FLOW_EXISTS')
    plan = preview_flow(db, actor, version, root.project_id, root.id)
    require(plan['ready'] and not plan['gaps'] and plan['task_version'] == root.version
            and plan['template_version'] == version, 'PREVIEW_CHANGED')
    children = {}
    nodes = ordered(plan['nodes'])
    for n in nodes:
        condition = n.get('condition')
        require(not condition or (condition['field'] in ('priority', 'type', 'status')
                and getattr(root, condition['field']) == condition['value']), 'CONDITION_UNRESOLVED')
        n['owner_id'] = n['owner_id'] or n['fallback_id']
        if n.get('review') and not plan['next'][n['id']]:
            require(root.acceptor_id == n['owner_id'] and root.assignee_id != root.acceptor_id, 'SELF_REVIEW')
            children[n['id']] = root.id
            continue
        reviewer = root.acceptor_id if root.acceptor_id != n['owner_id'] else actor.id
        require(reviewer and reviewer != n['owner_id'], 'SELF_REVIEW')
        deps = [children[i] for i in n['after']] if n.get('join') != 'any' else []
        child = service.create_task(dict(
            project_id=root.project_id, owner_team_id=root.owner_team_id, related_task_id=root.id,
            title=n['title'], type='development', priority=root.priority, assignee_id=n['owner_id'],
            acceptor_id=reviewer, due_date=root.due_date, description='\n'.join(filter(None, [n.get('role'), n.get('inputs')])),
            deliverable=n['output'], acceptance_criteria=n['output'], dependency_ids=deps))
        children[n['id']] = child['id']
    run = FlowRun(task_id=root.id, snapshot=plan, children=children)
    db.add(run)
    db.flush()
    for n in nodes:
        db.add(FlowNode(task_id=children[n['id']], root_id=root.id, node_id=n['id'],
                        workspace=(n.get('workspace') or '').casefold()))
    db.flush()
    return advance(db, actor, root)


def dependency_states(db, run, *, review_pending=False):
    """上游退回后，其下游旧验收不能越过新版成果。"""
    accepted, states = {}, {}
    rows = {task.id:task for task in db.scalars(select(Task).where(Task.id.in_(run.children.values())))}
    tasks = {key:rows[ident] for key,ident in run.children.items()}
    pending = [task.id for task in rows.values() if task.status=='pending_review'] if review_pending else []
    submitted = {}
    if pending:
        from sqlalchemy import func
        submitted = dict(db.execute(select(Delivery.task_id,func.max(Delivery.created_at))
                         .where(Delivery.task_id.in_(pending)).group_by(Delivery.task_id)).all())
    for item in ordered(run.snapshot['nodes']):
        keys = item['after']
        if item.get('join') == 'any' and keys:
            ok = any(accepted[k] for k in keys) and all(
                accepted[k] or tasks[k].status == 'cancelled' for k in keys)
        else:
            ok = all(accepted[k] for k in keys)
        task = tasks[item['id']]
        accepted[item['id']] = (ok and not recycled(task) and task.status == 'accepted'
                                and all(not tasks[k].accepted_at or (task.accepted_at or '') >= tasks[k].accepted_at
                                        for k in keys if accepted[k]))
        stale = task.status == 'accepted' and not accepted[item['id']]
        if review_pending and task.status == 'pending_review':
            stale = (not ok or not submitted.get(task.id) or any(
                (tasks[key].accepted_at or '') > submitted[task.id] for key in keys))
        states[item['id']] = dict(
            ready=ok, valid=accepted[item['id']],
            needs_review=stale,
            received=[k for k in keys if accepted[k]],
            missing=[k for k in keys if not accepted[k] and not (
                item.get('join') == 'any' and tasks[k].status == 'cancelled')])
    return states


def ready(db, run, node):
    return dependency_states(db, run)[node['id']]['ready']


def advance(db, actor, root):
    service = TaskService(db, actor)
    check_root(service, root)
    run = db.get(FlowRun, root.id)
    require(run, 'NO_FLOW')
    published = []
    for n in ordered(run.snapshot['nodes']):
        task = service._load(run.children[n['id']])
        require(task.project_id == root.project_id and service.manages(task) and not recycled(task),
                'FLOW_FORBIDDEN')
        if task.status == 'draft' and ready(db, run, n):
            require(task.assignee_id == n['owner_id'] and task.acceptor_id != task.assignee_id
                    and task.version == 1, 'CHILD_CHANGED')
            service.action(task.id, 'publish', {'expected_version': task.version})
            published.append(task.id)
    return dict(run_id=root.id, published=published)


def _occupies_capacity():
    # 租约未释放时，即使已上报阻塞也要保护原任务。
    return ((Task.blocked_reason == '') | Task.blocked_reason.is_(None) |
            Task.id.in_(select(TaskLease.task_id).where(TaskLease.active)))


def _guard_workspace(db, task, node):
    if not node.workspace:
        return
    conflict = select(FlowNode.task_id).join(Task, Task.id == FlowNode.task_id).where(
        FlowNode.workspace == node.workspace, FlowNode.task_id != task.id,
        Task.project_id == task.project_id,
        (Task.status == 'paused') | ((Task.status == 'in_progress') & _occupies_capacity()))
    require(not db.scalar(conflict), 'WORKSPACE_BUSY')


def guard_flow(db, task, credential):
    node = db.get(FlowNode, task.id)
    if not node:
        return
    run = db.get(FlowRun, node.root_id)
    root = db.get(Task, node.root_id)
    spec = next(n for n in run.snapshot['nodes'] if n['id'] == node.node_id)
    require(root.status in ('todo', 'in_progress') and not root.blocked_reason and not recycled(root)
            and ready(db, run, spec) and not task.blocked_reason, 'DEPENDENCY_BLOCKED')
    require(spec['mode'] != 'human' and not spec.get('review'), 'HUMAN_REQUIRED')
    device = devices.device_for(db, credential)
    if device:
        require(not busy(db, credential.id, device.id, task.id), 'DEVICE_BUSY')
    _guard_workspace(db, task, node)
    capacity(db, task, spec)


def summary(db, actor, root):
    run = db.get(FlowRun, root.id)
    if not run:
        return None
    service = TaskService(db, actor)
    rows = []
    states = dependency_states(db, run, review_pending=True)
    for n in run.snapshot['nodes']:
        task = service._load(run.children[n['id']])
        require(task.project_id == root.project_id and not recycled(task), 'FLOW_FORBIDDEN')
        delivery = db.scalar(select(Delivery).where(Delivery.task_id == task.id).order_by(Delivery.version.desc()))
        state = states[n['id']]
        rows.append(dict(id=task.id, number=task.number, title=task.title, status=task.status,
                         version=task.version, **state, join=n.get('join', 'all'), policy=execution_policy(db, task), blocked=bool(task.blocked_reason),
                         delivery_version=delivery.version if delivery else None, after=n['after'],
                         node_id=n['id'], owner_id=task.acceptor_id if task.id == root.id else task.assignee_id, mode=n['mode']))
    # any 的未选分支可以由人明确终止。最终人审和所需前置都有效即完成。
    exit_node = next(row for row in rows if row['id'] == root.id)
    return dict(template_version=run.snapshot['template_version'], nodes=rows,
                accepted=root.status == 'accepted' and exit_node['ready'])


def guard_transition(db, task, action, actor, *, clearing_block=False):
    """供服务层在正常权限检查之外调用，避免人工、插件与自动领取使用不同汇合条件。"""
    resuming = action == 'resume'
    if resuming:
        action = 'start'
    if task.status == 'in_progress' and action in ('resume', 'pause', 'reassign', 'cancel', 'submit', 'progress'):
        policy = execution_policy(db, task)
        # 不能通过暂停/恢复、转派、送验或修改进度绕开停机核实。
        if action in ('pause', 'reassign', 'cancel') and policy['active_lease'] and db.get(FlowNode, task.id):
            require(False, 'STOP_REQUIRED')
        if policy['route']:
            require(action in ('pause', 'cancel') and policy['acknowledged'], 'CONTROL_PENDING')
    if action not in {'publish', 'start', 'submit', 'accept', 'progress', 'return_accepted'}:
        return
    node = db.get(FlowNode, task.id)
    if not node:
        return
    run = db.get(FlowRun, node.root_id)
    spec = next(n for n in run.snapshot['nodes'] if n['id'] == node.node_id)
    root = db.get(Task, node.root_id)
    if action == 'return_accepted':
        require(root.id == task.id or root.status != 'accepted', 'REOPEN_ROOT_FIRST')
        return
    if (action == 'start' or clearing_block) and task.id != root.id:
        _guard_workspace(db, task, node)
        capacity(db, task, spec)
    if resuming and root.id == task.id:
        return
    require(root.status not in ('cancelled', 'paused', 'accepted') and not recycled(root)
            and ready(db, run, spec), 'DEPENDENCY_BLOCKED')
    if action == 'publish':
        require(task.version == 1 and task.assignee_id == spec['owner_id'] and task.assignee_id != task.acceptor_id,
                'CHILD_CHANGED')
    if action == 'accept':
        require(not actor.agent_id and actor.id != task.assignee_id, 'HUMAN_REQUIRED')
        if task.id == root.id:
            require(actor.id == root.acceptor_id == spec['owner_id'], 'REVIEW_FORBIDDEN')
        delivery = db.scalar(select(Delivery).where(Delivery.task_id == task.id).order_by(Delivery.version.desc()))
        require(delivery and all(not t.accepted_at or t.accepted_at <= delivery.created_at
                for t in (db.get(Task, run.children[key]) for key in spec['after'])), 'RETEST_REQUIRED')


CONTROL_RESETS = ('start', 'resume', 'reject', 'return_accepted', 'flow_retry', 'flow_reset', 'flow_return')


def execution_policy(db, task):
    """按实例和服务端时间计算控制状态。查询绝不伪造停止或推进重试。"""
    from datetime import UTC, datetime, timedelta
    from task_center.entrypoints.mcp.service import utc
    from task_center.handoff import attempt
    from task_center.models import TaskEvent

    node = db.get(FlowNode, task.id)
    lease = db.scalar(select(TaskLease).where(TaskLease.task_id == task.id))
    run = db.get(FlowRun, node.root_id) if node else None
    spec = next(n for n in run.snapshot['nodes'] if n['id'] == node.node_id) if run else None
    actions = (*CONTROL_RESETS, 'execution_stop', 'execution_takeover', 'execution_stopped', 'execution_failed')
    events = list(db.scalars(select(TaskEvent).where(TaskEvent.task_id == task.id,
                  TaskEvent.action.in_(actions)).order_by(TaskEvent.created_at, TaskEvent.id)))
    retries = sum(e.action == 'flow_retry' for e in events)
    start = task.actual_start_at
    failure = stop = ack = None
    for e in events:
        if e.action in CONTROL_RESETS:
            start = e.created_at
            failure = stop = ack = None
        elif e.action == 'execution_failed':
            failure = e.id
        elif e.action == 'execution_stopped':
            ack = e.id
        elif e.action in ('execution_stop', 'execution_takeover'):
            if e.details.get('source') == 'assignment' and (not lease or e.details.get('attempt') != attempt(lease)):
                continue
            stop = e.id
            ack = None
    if task.status != 'in_progress':
        failure = stop = ack = None
    deadline = None
    if spec and start and task.status == 'in_progress' and task.id != node.root_id:
        deadline = (utc(start) + timedelta(minutes=spec['timeout_minutes'])).isoformat()
    timed_out = bool(deadline and utc(deadline) <= datetime.now(UTC))
    fault = 'failed' if failure else 'timeout' if timed_out else None
    route = None
    if fault and spec:
        route = spec['on_failure']
        if route == 'retry' and retries >= spec['retry_limit']:
            route = 'manual'
        if route == 'return' and not any(db.get(Task, run.children[k]).status == 'accepted' for k in spec['after']):
            route = 'manual'
    elif fault or stop or ack:
        route = 'manual'
    # 已声明支持会话上报或受流程控制的尝试，失去租约不能视作停机回执。
    if not route and lease and lease.active and task.status == 'in_progress':
        from task_center.execution_records import StepEvent
        try:
            expired = utc(lease.expires_at) <= datetime.now(UTC)
        except (TypeError, ValueError, OverflowError):
            expired = True
        if expired and (node or db.scalar(select(StepEvent.cursor).where(
                StepEvent.task_id == task.id, StepEvent.attempt_id == attempt(lease)).limit(1))):
            route, fault = 'manual', 'expired'
    return dict(deadline=deadline, timeout_minutes=spec['timeout_minutes'] if spec else None,
                concurrency=spec['concurrency'] if spec else None, fault=fault, route=route,
                retry_limit=spec['retry_limit'] if spec else 0, retries=retries,
                stop_requested=bool(route and not ack), acknowledged=bool(ack),
                attempt=attempt(lease) if lease else None, control_id=ack or stop or failure,
                active_lease=bool(lease and lease.active))


def capacity(db, task, spec):
    """同项目同责任人共享执行名额。排队不占位，受阻未释放的租约仍占位。"""
    rows = db.execute(select(Task, FlowNode, FlowRun).join(FlowNode, FlowNode.task_id == Task.id)
        .join(FlowRun, FlowRun.task_id == FlowNode.root_id).where(
            Task.project_id == task.project_id, Task.assignee_id == task.assignee_id,
            Task.id != task.id, Task.id != FlowNode.root_id,
            Task.status == 'in_progress',
            _occupies_capacity()))
    limits = [spec['concurrency']]
    for other, node, run in rows:
        limits.append(next(n['concurrency'] for n in run.snapshot['nodes'] if n['id'] == node.node_id))
    require(len(limits) - 1 < min(limits), 'CONCURRENCY_LIMIT')


def return_options(db, actor, task):
    node = db.get(FlowNode, task.id)
    if not node:
        return []
    run = db.get(FlowRun, node.root_id)
    spec = next(n for n in run.snapshot['nodes'] if n['id'] == node.node_id)
    service = TaskService(db, actor)
    choices = []
    for key in spec['after']:
        parent = service._load(run.children[key])
        if parent.status == 'accepted' and service.manages(parent) and actor.id != parent.assignee_id:
            delivery = db.scalar(select(Delivery).where(Delivery.task_id == parent.id).order_by(Delivery.version.desc()))
            if delivery:
                choices.append(dict(id=parent.id, name=parent.title, version=parent.version,
                                    delivery_id=delivery.id, delivery_version=delivery.version))
    return choices


def intervene(db, actor, task, action, target, reason, checked, policy):
    from task_center.handoff import pending
    from task_center.models import TaskEvent
    service = TaskService(db, actor)
    lease = db.scalar(select(TaskLease).where(TaskLease.task_id == task.id))
    require(not pending(db, task.id) and task.status == 'in_progress' and policy['route'], 'NO_CONTROL_PENDING')
    if action == 'verify_stop':
        require(checked and policy['stop_requested'] and (service.manages_drafts(task)
                or (lease and lease.assignee_id == actor.id) or task.assignee_id == actor.id), 'STOP_REQUIRED')
        if lease:
            lease.active = False
        event = 'execution_stopped'
    else:
        require(service.manages_drafts(task) and policy['acknowledged'] and not policy['active_lease'],
                'STOP_REQUIRED')
        event = {'retry':'flow_retry', 'manual':'flow_reset', 'return':'flow_return'}[policy['route']]
        require(action == event, 'FAILURE_POLICY')
        if action == 'flow_return':
            parent = next((x for x in return_options(db, actor, task) if x['id'] == target), None)
            require(parent, 'REVIEW_FORBIDDEN')
            service.action(task.id, 'pause', dict(expected_version=task.version, reason=reason))
            service.action(target, 'return_accepted', dict(expected_version=parent['version'],
                delivery_id=parent['delivery_id'], delivery_version=parent['delivery_version'], reason=reason))
    db.add(TaskEvent(task_id=task.id, actor_id=actor.id, action=event,
                     details=dict(reason=reason, attempt=policy['attempt'], source='human', target=target)))
    return dict(state=event, attempt=policy['attempt'])


def suggest_flow(db, actor, root, request_id, language, *, reasons=None):
    """按项目内可用人员的技能和在办数量给出可编辑方案，验收人固定为根任务验收人。"""
    from sqlalchemy import func
    from task_center.flow_templates import SaveFlow, members

    check_root(TaskService(db, actor), root)
    require(language in ('zh-CN', 'en-US'), 'INVALID_LANGUAGE')
    people = members(db, root.project_id)
    candidates = [u for u in people.values() if u.available and u.id != root.acceptor_id]
    require(candidates and root.acceptor_id in people and people[root.acceptor_id].available
            and root.acceptor_id != root.assignee_id, 'NO_ELIGIBLE_TEAM')
    load = dict(db.execute(select(Task.assignee_id, func.count(Task.id)).where(
        Task.project_id == root.project_id, Task.status.in_(['todo', 'in_progress'])).group_by(Task.assignee_id)).all())
    nodes = []
    steps = [
        ('analysis', '需求分析', 'Requirements', []),
        ('frontend', '前端开发', 'Frontend', ['analysis']),
        ('backend', '后端开发', 'Backend', ['analysis']),
        ('data', '测试数据整理', 'Test data preparation', ['analysis']),
        ('test', '回归测试', 'Regression tests', ['frontend', 'backend', 'data']),
        ('docs', '文档整理', 'Documentation', ['frontend', 'backend']),
        ('review', '人工验收', 'Human review', ['test', 'docs']),
    ]
    for key, zh, en, after in steps:
        title = en if language == 'en-US' else zh
        def rank(user):
            matches = any(s and (s.lower() in en.lower() or s in zh or s.lower() == key)
                          for s in user.skills or [])
            return (not matches, load.get(user.id, 0), user.id != root.assignee_id, user.id)
        review = key == 'review'
        owner = root.acceptor_id if review else min(candidates, key=rank).id
        if reasons is not None:
            reasons[key] = dict(basis='reviewer' if review else 'skill' if not rank(people[owner])[0] else 'load',
                                assigned=load.get(owner, 0))
        load[owner] = load.get(owner, 0) + 1
        nodes.append(dict(id=key, title=title, role=title, output=title, owner_id=owner,
                          mode='human' if review else 'hybrid', after=after, review=review,
                          workspace='' if review else key, inputs=', '.join(after)))
    name = 'Delivery plan' if language == 'en-US' else '研发交付建议'
    return SaveFlow(project_id=root.project_id, request_id=request_id, name=f'{name} · {root.number}', nodes=nodes)
