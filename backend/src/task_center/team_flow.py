"""虚拟办公室只读快照。工位和送验记录仅从已授权的任务集合展开。"""
from collections import defaultdict
from datetime import UTC, datetime
from hashlib import sha256

from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.delivery_origin import archived_sql
from task_center.models import Delivery, ProjectMember, Task, TaskEvent, User, now
from task_center.services import TaskService


_RELAY_DECISIONS = ('authorize_relay', 'revoke_relay')
_RELAY_ACTIONS = (*_RELAY_DECISIONS, 'claim_codex_relay', 'reserve_codex_successor',
                  'save_handoff', 'confirm_handoff_stop', 'receive_handoff')
_CONTROL_ACTIONS = ('execution_remind','execution_materials','execution_stop','execution_takeover',
                    'execution_stopped','execution_retry','flow_retry','flow_reset','flow_return',
                    'recover','abort_handoff')
_PRIORITY = {'urgent': 0, 'high': 1, 'normal': 2, 'low': 3}
_CLIENTS = ('codex','cursor','claude','codebuddy','codebuddy-ide')


def _work_order(task):
    return (task['status'] != 'in_progress', _PRIORITY.get(task['priority'], 4),
            task['due_date'] or '9999-12-31', task['created_at'], task['id'])


def _timestamp(value):
    stamp = datetime.fromisoformat(value)
    return (stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)).astimezone(UTC).isoformat()


def _public_roles(value):
    # 旧版导入可能未保存完整分工，不能把缺失的执行人或验收人当作空队列。
    if not isinstance(value, dict) or not all(isinstance(value.get(k), list) for k in ('executors','reviewers')):
        return None
    return {key:value[key] for key in ('status','priority','blocked','dependency_blocked','needs_claim',
            'due_date','created_at','paused_review','executors','reviewers') if key in value}


def _history(db, tasks, web_activity):
    steps = defaultdict(list)
    agent_steps = []
    recipients = {}
    submission_ids = {}
    delivery_steps = defaultdict(list)
    delivery_routes = {}
    events = []
    for row in db.scalars(select(TaskEvent).where(
        TaskEvent.task_id.in_(tasks),
        TaskEvent.action.in_(('publish','claim','set_owners','reassign','start','progress','pause','resume','submit',
                              'reject','return_accepted','accept','cancel','record_test','release', *_RELAY_ACTIONS, *_CONTROL_ACTIONS))
    ).order_by(TaskEvent.created_at, TaskEvent.id)):
        details = row.details or {}
        relay = row.action in _RELAY_ACTIONS
        previous = steps[row.task_id][-1].get('after') if steps[row.task_id] else None
        steps[row.task_id].append(dict(id=row.id, action=row.action, actor_id=row.actor_id,
                                       after=previous if relay or row.action in _CONTROL_ACTIONS else _public_roles(details.get('office_after')),
                                       source='agent' if (relay and row.action not in _RELAY_DECISIONS)
                                       or details.get('agent_id') or details.get('source') == 'executor' else 'member',
                                       at=_timestamp(row.created_at)))
        if web_activity and row.action == 'reassign':
            # 改派操作人可能是主管。两端只读当次事件，不用当前任务分工反推。
            for field, key in [('old_assignee_id', 'previous_assignee_id'), ('receiver_id', 'receiver_id')]:
                if isinstance(details.get(field), str):
                    steps[row.task_id][-1][key] = details[field]
        if web_activity and isinstance(details.get('agent_id'), str):
            agent_steps.append((steps[row.task_id][-1], row.actor_id, details['agent_id']))
        if row.action in ('submit','accept','reject','return_accepted') and details.get('delivery_id'):
            # 只关联同一授权任务的未归档版本，不复制交付正文或退回意见。
            key = (row.task_id, details['delivery_id'])
            delivery_steps[key].append(steps[row.task_id][-1])
            if row.action in ('reject','return_accepted'):
                delivery_routes[row.id] = key
        receiver = details.get('receiver_id')
        # 仅新事件明确记录未分派时送公共收件位，不能用今天的负责人反推。
        if (row.action in ('publish', 'reassign') and 'receiver_id' in details
                and receiver is None and (details.get('office_after') or {}).get('status') == 'todo'):
            receiver = '@inbox'
        if row.action == 'submit':
            if 'receiver_id' in details:
                recipients[row.task_id,details.get('delivery_id')] = receiver
                submission_ids[row.task_id,details.get('delivery_id')] = row.id
        elif receiver and row.actor_id != receiver and row.action in ('publish','reassign','reject','return_accepted'):
            events.append(dict(id='step-'+row.id, step_id=row.id, kind=row.action, from_id=row.actor_id, to_id=receiver,
                               task_id=row.task_id, number=tasks[row.task_id]['number'], at=_timestamp(row.created_at)))
    versions = defaultdict(list)
    # 交付版本是独立事件。仅指定验收人可作为目标，不从负责人列表猜测。
    deliveries = select(
        Delivery.id, Delivery.task_id, Delivery.created_by, Delivery.created_at, Delivery.version,
    ).where(
        Delivery.task_id.in_(tasks), ~archived_sql(),
    ).order_by(Delivery.created_at, Delivery.version, Delivery.id)
    for event_id, task_id, sender, created_at, version in db.execute(deliveries):
        task = tasks[task_id]
        receiver = recipients.get((task_id,event_id), task['acceptor_id'])
        decisions = []
        for step in delivery_steps[task_id,event_id]:
            step['delivery_version'] = version
            if step['action'] != 'submit':
                decisions.append({field:step[field] for field in ('action','actor_id','at')})
        versions[task_id].append(dict(id=event_id, version=version, from_id=sender,
                                      at=_timestamp(created_at), recorded=(task_id,event_id) in recipients,
                                      decisions=decisions))
        if receiver and receiver != sender:
            events.append(dict(id=event_id, kind='submit', step_id=submission_ids.get((task_id,event_id)),
                               recorded=(task_id,event_id) in recipients, from_id=sender, to_id=receiver, version=version,
                               task_id=task_id, number=task['number'], at=_timestamp(created_at)))
    version_index = {(key,d['id']):d['version'] for key,entries in versions.items() for d in entries}
    for route in events:
        version = version_index.get(delivery_routes.get(route.get('step_id')))
        if version is not None:
            route['version'] = version
    return sorted(events, key=lambda e:e["at"]), steps, versions, agent_steps


def _office_agents(db, viewer_id, tasks, references):
    """仅关联可见任务上的操作。领取时间不能证明仍持有执行权或会话在线。"""
    from task_center.devices import Device
    from task_center.entrypoints.mcp.models import AgentCredential, TaskLease

    claims = {}
    for task_id, owner, key, created in db.execute(select(
        TaskLease.task_id, TaskLease.assignee_id, TaskLease.credential_id, TaskLease.created_at
    ).where(TaskLease.task_id.in_(tasks))):
        claims[task_id] = dict(actor_id=owner, at=_timestamp(created))
        references.append((claims[task_id], owner, key))
    if not references:
        return {}
    # 同一成员可以有多个同类连接。别名对当前查看者稳定，不返回凭证、设备名或租约编号。
    labels = {}
    accounts = (select(AgentCredential.id, AgentCredential.user_id, Device.client)
                .outerjoin(Device, Device.credential_id == AgentCredential.id)
                .where(AgentCredential.id.in_({key for _, _, key in references})))
    for credential, owner, client in db.execute(accounts):
        alias = sha256(f'office:{viewer_id}:{owner}:{credential}'.encode()).hexdigest()[:16]
        labels[owner, credential] = dict(key=alias)
        if client in _CLIENTS:
            labels[owner, credential]['client'] = client
    for target, owner, key in references:
        if (owner, key) in labels:
            target.update(actor_id=owner, agent=labels[owner, key])
    return {key: claim for key, claim in claims.items() if 'agent' in claim}


def _handoff_agents(db, steps, sessions, claims):
    """同一任务同一时间只能有一次在途交接。缺失、乱序或中断时不推测接手方。"""
    from task_center.entrypoints.mcp.models import TaskLease
    from task_center.execution_records import Handoff
    from task_center.handoff import attempt

    ids = [key for key, group in steps.items() if any(s['action'] == 'save_handoff' for s in group)]
    if not ids:
        return
    saved = defaultdict(list)
    records = (select(Handoff.task_id, Handoff.user_id, Handoff.lease_id.label('id'),
                      Handoff.state, Handoff.created_at, TaskLease.task_id.label('source_task'))
               .outerjoin(TaskLease, TaskLease.id == Handoff.lease_id)
               .where(Handoff.task_id.in_(ids)).order_by(Handoff.created_at, Handoff.id))
    for row in db.execute(records):
        saved[row.task_id].append(row)
    for key, records in saved.items():
        attempts = {(s['actor_id'], s['attempt_id']): s['agent']
                    for s in sessions.get(key, []) if 'agent' in s}
        claim = claims.get(key)
        events = steps[key]
        if len(records) != sum(s['action'] == 'save_handoff' for s in events):
            continue
        queue = iter(records)
        current = None
        for step in events:
            action = step['action']
            if action == 'save_handoff':
                current = next(queue)
                if current.user_id != step['actor_id'] or _timestamp(current.created_at) > step['at']:
                    current = None
            if action == 'abort_handoff':
                current = None
            if not current or current.user_id != step['actor_id']:
                continue
            if action not in ('save_handoff', 'confirm_handoff_stop', 'receive_handoff'):
                continue
            previous = attempts.get((current.user_id, attempt(current)))
            # 接手前即使没有会话上报，原租约仍能直接证明停机端的身份。
            if current.source_task == key and claim and claim['actor_id'] == current.user_id:
                previous = claim['agent']
            if action != 'receive_handoff':
                if previous:
                    step['agent'] = previous
                continue
            if current.state == 'received':
                if previous:
                    step['previous_agent'] = previous
                # 接收事务先消费交接并创建租约，再记接收事件。后续重新领取的租约不能代入。
                if (claim and claim['actor_id'] == current.user_id
                        and _timestamp(current.created_at) < claim['at'] <= step['at']):
                    step['agent'] = claim['agent']
            current = None


def _session_steps(db, sessions, steps):
    """只回放已获准会话的公开变化，续报不产生重复动画或改变任务的分工。"""
    from sqlalchemy import func
    from task_center.execution_records import StepEvent as E

    if not sessions:
        return
    allowed = {(key, s['attempt_id'], s['session_alias']): s
               for key, group in sessions.items() for s in group}
    window = dict(partition_by=(E.task_id, E.attempt_id, E.session_alias), order_by=E.cursor)
    changed = select(E.cursor, *[
        func.lag(field).over(**window).label('prev_' + field.key)
        for field in (E.kind, E.summary, E.step_id)
    ]).where(E.task_id.in_(sessions.keys())).subquery()
    query = (select(E).join(changed, changed.c.cursor == E.cursor)
             .where((changed.c.prev_kind.is_(None)) | (changed.c.prev_kind != E.kind)
                    | (changed.c.prev_summary != E.summary) | (changed.c.prev_step_id != E.step_id))
             .order_by(E.cursor))
    touched = set()
    for row in db.scalars(query):
        key = (row.task_id, row.attempt_id, row.session_alias)
        if key not in allowed:
            continue
        touched.add(row.task_id)
        steps[row.task_id].append(dict(
            id='signal-' + str(row.cursor), action='session_signal', source='agent',
            actor_id=row.user_id, at=_timestamp(row.received_at),
            signal=dict(client=allowed[key].get('client'), step_id=row.step_id, session_alias=row.session_alias,
                        attempt_id=row.attempt_id, state=row.kind, summary=row.summary,
                        received_at=row.received_at, occurred_at=row.occurred_at)))
        if allowed[key].get('actor_id') == row.user_id and 'agent' in allowed[key]:
            steps[row.task_id][-1]['agent'] = allowed[key]['agent']
    for key in touched:
        state = None
        steps[key].sort(key=lambda s: (s['at'], s['id']))
        for step in steps[key]:
            if 'signal' in step:
                step['after'] = state
            else:
                state = step.get('after')


def _bindings(db, tasks, sessions, agent_steps):
    from task_center.execution_records import StepEvent, FlowNode, FlowRun
    from task_center.devices import Device
    from task_center.orchestration import dependency_states

    states = {}
    positions = {}
    bindings = (select(FlowNode, FlowRun).join(FlowRun, FlowRun.task_id == FlowNode.root_id)
                .where(FlowNode.task_id.in_(tasks)))
    for binding, run in db.execute(bindings):
        spec = next(item for item in run.snapshot['nodes'] if item['id'] == binding.node_id)
        if run.task_id not in states:
            states[run.task_id] = dependency_states(db,run, review_pending=True)
        state = states[run.task_id][binding.node_id]
        positions[binding.task_id] = dict(
            job=dict(root_id=run.task_id, node_id=binding.node_id,
                     name=(spec.get('display_name') or spec['role']) if spec['mode'] != 'human' else spec['role'],
                     concurrency=spec.get('concurrency', 1), review=bool(spec.get('review'))) if run.task_id in tasks else None,
            position=spec['role'] if run.task_id in tasks else None,
            mode=spec['mode'] if run.task_id in tasks else None,
            upstream=[run.children[k] for k in spec['after'] if run.children[k] in tasks],
            missing=[run.children[k] for k in state['missing'] if run.children[k] in tasks],
            received=[run.children[k] for k in state['received'] if run.children[k] in tasks],
            needs_review=state['needs_review'], ready=state['ready'])
    indexed = {s['cursor']:s for group in sessions.values() for s in group}
    owners = {}
    if indexed:
        devices = (select(StepEvent.cursor, StepEvent.user_id, StepEvent.credential_id, Device.client, Device.last_seen_at)
                   .outerjoin(Device, Device.credential_id == StepEvent.credential_id)
                   .where(StepEvent.cursor.in_(indexed)))
        for cursor, owner, credential, client, heartbeat in db.execute(devices):
            owners[cursor] = owner
            agent_steps.append((indexed[cursor], owner, credential))
            if client in _CLIENTS:
                indexed[cursor].update(client=client, device_last_seen_at=heartbeat)
    return positions, owners


def build_team_flow(db, actor, project_id=None, *, task_id=None, cursor_owner=None,
                    task_types: list[str] | None = None, include_activity: bool = False):
    connection = db.connection()
    if connection.dialect.name == 'sqlite' and not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql('BEGIN')
    service = TaskService(db, actor)
    if project_id is not None and not service.project_access(project_id):
        raise AppError('FORBIDDEN', '无权访问该项目', 403)
    if task_types == []:
        return dict(as_of=now(), desks=[], handoffs=[], unassigned=[], nodes=[], edges=[], decisions=[], cursor=None)

    tasks = {
        task['id']: task
        for task in service.list_tasks({'project_id': project_id, 'type': task_types})
        if task['status'] != 'draft'
    }
    if task_id is not None:
        if task_id not in tasks:
            raise AppError('NOT_FOUND', '任务不存在或无权查看', 404)
        tasks = {task_id:tasks[task_id]}
    web_activity = include_activity and not actor.agent_id and not actor.delegated_by
    events, steps, versions, agent_steps = _history(db, tasks, web_activity)
    from task_center.execution_status import public_session_status
    sessions = public_session_status(db, tasks, actor)
    bindings, session_owners = _bindings(db, tasks, sessions, agent_steps)
    claims = {}
    if web_activity:
        claims = _office_agents(db, actor.id, tasks, agent_steps)
        _handoff_agents(db, steps, sessions, claims)
    _session_steps(db, sessions, steps)
    cursor = None
    if project_id is not None:
        from task_center.flow_events import list_flow_events
        cursor = list_flow_events(db, actor, project_id, cursor_owner=cursor_owner, task_types=task_types)['next_cursor']
    nodes, edges, decisions = [], [], []
    complete = actor.role == 'admin' and not actor.agent_id and project_id is None and task_types is None and task_id is None
    members = set()
    if task_types is None and task_id is None and not actor.agent_id:
        if complete:
            members.update(db.scalars(select(User.id).where(User.active.is_(True))))
        elif actor.role == 'admin':
            members.update(db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id == project_id)))
        else:
            members.add(actor.id)
    for event in events:
        members.add(event['from_id'])
        if event['to_id'] != '@inbox':
            members.add(event['to_id'])

    # 前置编号只包含可见任务。绘制连线用编号，是否受阻使用服务层对全部前置的判断。
    from task_center.submission_gate import submitted_edges
    released = submitted_edges(db, tasks)
    dependencies = {key for task in tasks.values() for key in task['dependency_ids']}
    accepted = set(db.scalars(select(Task.id).where(Task.id.in_(dependencies), Task.status == 'accepted')))
    # 只展示有权查看的在途交接阶段，不把交接正文或租约带到办公室。
    from task_center.execution_records import Handoff
    transfers = dict(db.execute(select(Handoff.task_id, Handoff.state).where(
        Handoff.task_id.in_(tasks), Handoff.state.in_(('frozen', 'ready')))).all())
    downstream = {}
    unassigned = []
    work = defaultdict(list)
    waiting = defaultdict(list)
    for task in sorted(tasks.values(), key=_work_order):
        status = task['status']
        unmet = bool(task.get('stage_stale')) or (status in ('todo','in_progress','pending_review') and task['dependency_blocked'])
        blocked = bool(task['blocked_reason']) or status == 'paused' or task['project_status'] == 'paused' or unmet
        needs_claim = not task['assignee_id'] and status == 'todo'
        key = task['id']
        binding = bindings.get(key, {})
        blocked = blocked or not binding.get('ready', True)
        deps = dict.fromkeys(task['dependency_ids'] + binding.get('upstream', []))
        edges.extend(dict(from_id=dep, to_id=key) for dep in deps if dep in tasks)
        active = status not in ('accepted', 'cancelled')
        node = dict(id=key, run_id=key, transfer=transfers.get(key), project_id=task["project_id"], job=binding.get('job'), position=binding.get('position'), mode=binding.get('mode'), number=task['number'], title=task['title'], status=status,
                    assignee_id=task['assignee_id'], acceptor_id=task['acceptor_id'],
                    updated_at=_timestamp(task['updated_at']), blocked=blocked and active,
                    needs_claim=needs_claim, steps=steps[key], sessions=sessions.get(key, []),
                    needs_review=binding.get('needs_review', False),
                    received=binding.get('received', [dep for dep in deps if dep in tasks and (dep in accepted or (key, dep) in released)]),
                    missing=binding.get('missing', [dep for dep in deps if dep in tasks and dep not in accepted and (key, dep) not in released]),
                    deliveries=versions[key], next_actions=[], next_steps=[])
        # Preserve graph edges, including history. Only unfinished visible work gets a next step.
        if status != 'cancelled' and (active or node['needs_review']):
            review = status == 'pending_review' or node['needs_review']
            if status == 'paused' or task['project_status'] == 'paused':
                phase = 'paused'
            elif not binding.get('ready',True) or unmet:
                phase = 'waiting'
            elif node['needs_review']:
                phase = 'recheck'
            elif blocked:
                phase = 'blocked'
            elif key in transfers:
                phase = 'transfer' if transfers[key] == 'ready' else 'frozen'
            elif review:
                phase = 'review'
            elif status == 'in_progress':
                phase = 'in_progress'
            else:
                phase = 'unassigned' if needs_claim else 'ready'
            downstream[key] = dict(task_id=key, state=phase,
                                   owner_id=task['acceptor_id'] if review else task['assignee_id'])
        nodes.append(node)
        signal_unknown = status == 'in_progress' and any(
            s['current'] and s['state'] == 'unknown' for s in node['sessions'])
        if not actor.agent_id:
            if key in claims:
                node['last_claim'] = claims[key]
            permitted = set(task.get('allowed_actions', []))
            node['can_coordinate'] = bool(permitted.intersection({'reassign','resume','pause','return_accepted'}))
        if node['needs_review'] or (active and (blocked or needs_claim or signal_unknown or status == 'pending_review' or key in transfers)):
            decisions.append(key)
        if not active and not node['needs_review']:
            continue
        if node['needs_review']:
            node['blocked'] = blocked = True
        roles = dict.fromkeys([task['assignee_id'], *task['collaborator_ids']], 'execute')
        paused_review = status == 'paused' and (task['fields'] or {}).get('_paused_from') == 'pending_review'
        if status == 'pending_review' or paused_review or node['needs_review']:
            # 建单人可能同时属于负责人和执行人。显式验收人优先，其他负责人不能覆盖执行工位。
            for owner in task['owner_ids']:
                roles.setdefault(owner, 'review')
            roles[task['acceptor_id']] = 'review'
        roles.pop(None, None)
        members.update(roles)
        if needs_claim:
            unassigned.append(dict(id=task['id'], number=task['number'], title=task['title'], blocked=blocked))
        target = waiting if key in transfers or needs_claim or blocked or status == 'pending_review' else work
        for user_id, role in roles.items():
            target[user_id].append(dict(
                id=task['id'], number=task['number'], title=task['title'], status=status,
                transfer=node['transfer'], position=node['position'], mode=node['mode'], needs_claim=needs_claim, sessions=[
                    s for s in node["sessions"] if role == "execute" and session_owners.get(s["cursor"]) == user_id
                ], priority=task['priority'], role=role, blocked=blocked, updated_at=_timestamp(task['updated_at']),
            ))

    desks = []
    users = select(User.id, User.name).where(User.id.in_(members)).order_by(User.name, User.id)
    for user_id, name in db.execute(users):
        running = [item for item in work[user_id] if item['status'] == 'in_progress']
        queue = work[user_id][len(running):]
        current = running[0] if running else None
        desks.append(dict(id=user_id, name=name, complete=complete, current=current, parallel=running[1:],
                          queue=queue, waiting=waiting[user_id]))
    by_id = {node['id']:node for node in nodes}
    for edge in edges:
        if edge['to_id'] in downstream:
            source = by_id[edge['from_id']]
            source['next_actions'].append(edge['to_id'])
            source['next_steps'].append(downstream[edge['to_id']])
    return dict(as_of=now(), desks=desks, handoffs=events, unassigned=unassigned,
                nodes=nodes, edges=edges, decisions=decisions, cursor=cursor)


def get_node_activity(db, actor, project_id, run_id, node_id, *, task_types=None):
    snapshot = build_team_flow(db, actor, project_id, task_types=task_types)
    for node in snapshot.get('nodes', []):
        if node['id'] == node_id and node['run_id'] == run_id:
            return dict(node,as_of=snapshot['as_of'])
    raise AppError('NOT_FOUND', '任务不存在或无权查看', 404)
