"""单任务 Codex 接力。只有浏览器能授权，所有领取仍在原服务的写事务中。"""
from hashlib import sha256
from datetime import datetime, timedelta, timezone
import re

from sqlalchemy import select

from task_center import devices, handoff
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease, new_id, now
from task_center.execution_records import StepEvent
from task_center.models import AuditEvent, Task, TaskEvent
from task_center.services import TaskService, agent_executable, ai_execution_ready
from task_center.workbench_models import CodexRelay

LIVE = ('authorized', 'running', 'frozen', 'ready', 'launching')
TOOLS = {'get_codex_relay', 'claim_codex_relay', 'reserve_codex_successor'}


def require(ok, code='RELAY_UNAVAILABLE'):
    if not ok:
        raise AppError(code, '自动接力条件不符，请核对本人授权、设备、任务版本、工作区和交接状态', 409)


def paired(key):
    return (key.name == 'DevFlow · codex' and not key.id.startswith('oauth_')
            and devices.EXECUTE | {'workbench:read', 'workbench:execute'} <= set(key.scopes))


def check_device(db, key, device_id=None):
    devices.check_interactive_device(db, key)
    device = devices.device_for(db, key)
    require(paired(key) and device and device.client == 'codex' and
            (not device_id or device.id == device_id), 'RELAY_DEVICE_MISMATCH')
    require(device.last_seen_at > devices.timestamp(-devices.ONLINE_SECONDS), 'DEVICE_OFFLINE')
    return device


def fingerprint(workspace):
    return sha256(workspace['session_id'].lower().encode()).hexdigest()


def by_intent(db, intent):
    return db.scalar(select(CodexRelay).where(CodexRelay.intent_digest == intent.digest))


def by_lease(db, lease_id):
    if not lease_id:
        return None
    return db.scalar(select(CodexRelay).where(CodexRelay.lease_id == lease_id))


def active(db, task):
    candidates = db.scalars(select(CodexRelay).where(CodexRelay.task_id == task.id,
        CodexRelay.version == task.version, CodexRelay.state.in_(LIVE), CodexRelay.expires_at > now()))
    return next((row for row in candidates if state(db,row) in LIVE),None)


def guard_other_claims(db, task):
    require(not active(db, task), 'RELAY_RESERVED')


def validate_target(db, key, actor, task):
    from task_center.entrypoints.mcp.service import task_executor, lease_is_current
    from task_center.task_testing import guard_stage
    from task_center.workbench import _blocked_dependencies
    device = check_device(db, key)
    require(task_executor(db, task, actor.id) and agent_executable(task)
            and task.status in ('todo','in_progress') and not task.blocked_reason)
    guard_stage(db,task)
    require(not devices.reservation(db, task.id) and not handoff.pending(db, task.id)
            and not handoff.assignment_stop_ids(db, [task.id])
            and not _blocked_dependencies(db, [task.id]), 'RELAY_BLOCKED')
    guard_other_claims(db, task)
    require(not lease_is_current(db, db.scalar(select(TaskLease).where(TaskLease.task_id == task.id)), task),
            'LEASE_CONFLICT')
    return device


def request(db, intent, key, workspace):
    task = db.get(Task, intent.task_id)
    device = check_device(db, key)
    require(workspace and workspace['workspace_project_id'] == task.project_id
            and re.fullmatch(r'[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*', workspace['branch'])
            and '..' not in workspace['branch'], 'RELAY_WORKSPACE_MISMATCH')
    relay = CodexRelay(id=new_id(), intent_digest=intent.digest, user_id=key.user_id, device_id=device.id,
        credential_id=key.id, project_id=task.project_id, task_id=task.id, version=task.version,
        revision=workspace['commit'], branch=workspace['branch'], sessions=[fingerprint(workspace)],
        state='pending', created_at=now(), expires_at=intent.expires_at)
    db.add(relay)
    return relay


def state(db, row):
    if row.state in (*LIVE, 'pending'):
        from task_center.entrypoints.mcp.service import credential_expired
        key = db.get(AgentCredential, row.credential_id)
        device = db.get(devices.Device,row.device_id)
        if (not key or not key.active or credential_expired(key) or not paired(key)
                or not device or device.paused or device.credential_id != key.id):
            return 'revoked'
        if row.expires_at <= now():
            return 'expired'
        task = db.get(Task, row.task_id)
        if not task or row.version != task.version or row.project_id != task.project_id:
            return 'stale'
        if row.state in ('ready','launching','frozen'):
            pending = handoff.pending(db,row.task_id)
            if not pending or pending.id != row.handoff_id or pending.lease_id != row.lease_id:
                return 'stale'
        if row.state in ('running','frozen'):
            lease = db.get(TaskLease, row.lease_id)
            if not lease or not lease.active or lease.expires_at <= now():
                return 'expired'
    return row.state


def execution_signal(db, row):
    """running 指接力持有租约。只用当前主会话的实际进展证明执行。"""
    from task_center.execution_status import session_aliases
    from task_center.entrypoints.mcp.service import utc

    lease = db.get(TaskLease, row.lease_id)
    if (not lease or not lease.active or lease.expires_at <= now() or lease.task_id != row.task_id
            or lease.credential_id != row.credential_id or lease.assignee_id != row.user_id):
        return dict(execution_phase='unknown')
    ident = handoff.attempt(lease)
    step = db.scalar(select(StepEvent).where(
        StepEvent.task_id == row.task_id, StepEvent.attempt_id == ident,
        StepEvent.user_id == row.user_id, StepEvent.credential_id == row.credential_id,
        StepEvent.session_alias == session_aliases(ident)[0]
    ).order_by(StepEvent.cursor.desc()).limit(1))
    progress = db.scalar(select(TaskEvent.created_at).where(
        TaskEvent.task_id == row.task_id, TaskEvent.actor_id == row.user_id,
        TaskEvent.details['agent_id'].as_string() == row.credential_id,
        TaskEvent.action == 'progress', TaskEvent.created_at >= lease.created_at
    ).order_by(TaskEvent.created_at.desc()).limit(1))
    signal = dict(lease_expires_at=lease.expires_at, execution_phase='claimed')
    if step and (not progress or step.received_at >= progress):
        if step.kind in ('stopped','failed','succeeded'):
            return dict(signal, execution_phase=step.kind)
        stamp, phase = step.occurred_at, step.kind
    elif progress:
        stamp, phase = progress, 'running'
    else:
        return signal
    until = utc(stamp) + timedelta(seconds=90)
    if until <= datetime.now(timezone.utc):
        phase = 'unknown'
    return dict(signal, execution_phase=phase, signal_valid_until=until.isoformat())


def receipt(db, row, task):
    """本人接力的只读进展，不返回工作区、凭证、授权票据、会话标识或交付正文。"""
    current = state(db, row)
    signal = execution_signal(db, row) if current == 'running' else {}
    return dict(task_id=row.task_id, task_status=task.status, state=current, **signal,
                session_count=len(row.sessions) if row.lease_id else 0,
                handoffs_completed=max(0, len(row.sessions) - 1),
                remaining_handoffs=max(0, row.max_handoffs + 1 - len(row.sessions)),
                expires_at=row.expires_at)


def public(db, row):
    return dict(**receipt(db,row,db.get(Task,row.task_id)), relay_id=row.id, project_id=row.project_id,
                version=row.version, branch=row.branch, commit=row.revision,
                max_handoffs=row.max_handoffs,
                handoff_id=row.handoff_id, device_id=row.device_id)


def record(db, row, action):
    db.add(AuditEvent(actor_id=row.user_id, action='agent.relay.' + action,
        details=dict(task_id=row.task_id, relay_id=row.id, device_id=row.device_id,
                     max_handoffs=row.max_handoffs, expires_at=row.expires_at)))
    db.add(TaskEvent(task_id=row.task_id, actor_id=row.user_id, action=action, details={}))


def approve(db, intent, actor, decision):
    row = by_intent(db, intent)
    require(row and state(db, row) == 'pending')
    check_device(db, db.get(AgentCredential, row.credential_id), row.device_id)
    if decision.duration_minutes is None or decision.max_handoffs is None or decision.reason is not None:
        raise AppError('VALIDATION_ERROR', '请明确选择有效期和接力次数')
    task = db.get(Task, row.task_id)
    service = TaskService(db, actor)
    row.expires_at = devices.timestamp(60 * decision.duration_minutes)
    row.max_handoffs = decision.max_handoffs
    row.state = 'authorized'
    if not ai_execution_ready(task, actor.id) or (task.ai_confirmations.get(actor.id) or {}).get('relay_id'):
        result = service.action(task.id,'set_ai_execution',dict(expected_version=intent.expected_version,
            ai_execution_confirmed=True, ai_instructions=decision.ai_instructions or ''), relay=row)
        row.version = result['version']
    elif decision.ai_instructions is not None:
        raise AppError('VALIDATION_ERROR','本次授权不能更改已有执行说明')
    record(db,row,'authorize_relay')
    db.flush()
    return public(db, row)


def cancel(db, row):
    # 设备暂停或断开后，计算得到的状态已经是 revoked。必须持久化撤销，
    # 否则再次启用设备时，尚未领取的授权和待接力记录会重新生效。
    if row.state not in (*LIVE, 'pending'):
        return
    row.state = 'revoked'
    lease = db.get(TaskLease, row.lease_id) if row.lease_id else None
    if lease and lease.credential_id == row.credential_id and lease.task_id == row.task_id:
        lease.active = False
    record(db,row,'revoke_relay')


def cancel_device(db, device):
    for row in db.scalars(select(CodexRelay).where(CodexRelay.device_id == device.id,
            CodexRelay.state.in_((*LIVE, 'pending')), CodexRelay.expires_at > now())):
        cancel(db, row)


def lookup(db, key, actor, args):
    from task_center.entrypoints.mcp.service import scoped_task
    row = db.get(CodexRelay, args['relay_id'])
    if (not row or row.credential_id != key.id or row.user_id != actor.id or
            row.task_id != args['task_id'] or not paired(key)):
        raise AppError('NOT_FOUND', '未找到本设备的接力授权', 404)
    task = scoped_task(db,key,actor,row.task_id,require_confirmation=False)
    require(row.project_id == task.project_id)
    return row, task


def execute(db, key, actor, name, args):
    from task_center.entrypoints.mcp.service import _execute
    from task_center.task_testing import guard_stage
    from task_center.workbench import _blocked_dependencies
    row, task = lookup(db,key,actor,args)
    if name == 'get_codex_relay':
        return public(db, row)
    check_device(db,key,row.device_id)
    devices.authorized_task(db,actor,key,task.id)
    require(row.version == args['expected_version'] == task.version and state(db,row) in LIVE)
    guard_stage(db,task)
    require(not devices.reservation(db,task.id) and not _blocked_dependencies(db,[task.id]), 'RELAY_BLOCKED')
    pending = handoff.pending(db,task.id)
    if name == 'reserve_codex_successor':
        require(row.state == 'ready' and args['lease_id'] == row.lease_id and pending
                and pending.id == args['handoff_id'] == row.handoff_id and pending.state == 'ready'
                and pending.version == task.version and pending.lease_id == row.lease_id
                and len(row.sessions) <= row.max_handoffs, 'RELAY_LAUNCH_BLOCKED')
        row.state = 'launching'
        record(db,row,'reserve_codex_successor')
        return dict(public(db,row), launch=True)
    workspace = args['workspace']
    ref = fingerprint(workspace)
    require(workspace['workspace_project_id'] == row.project_id and workspace['clean']
            and workspace['branch'] == row.branch and workspace['commit'] == row.revision,
            'RELAY_WORKSPACE_MISMATCH')
    initial = row.state == 'authorized'
    if initial:
        require(not pending and not args.get('handoff_id') and row.sessions == [ref], 'SESSION_MISMATCH')
    else:
        require(row.state == 'launching' and ref not in row.sessions and len(row.sessions) <= row.max_handoffs
                and pending and pending.state == 'ready' and pending.id == row.handoff_id == args.get('handoff_id')
                and pending.user_id == actor.id and pending.lease_id == row.lease_id and pending.version == task.version
                and pending.evidence['branch'] == row.branch and pending.evidence['commit'] == row.revision)
        # 交接已消费，当前事务内切换为可领取，失败时连同原交接一起回滚。
        row.state = 'authorized'
        pending.state = 'received'
        row.sessions = [*row.sessions,ref]
        db.flush()
    result = _execute(db,key,actor,'claim_task',dict(task_id=task.id,expected_version=row.version,
                      lease_seconds=900), confirmed_interactive=True, relay=row)
    lease = db.get(TaskLease,result['lease_id'])
    lease.expires_at = min(lease.expires_at, row.expires_at)
    row.lease_id, row.state, row.version = lease.id, 'running', result['version']
    row.handoff_id = None
    record(db,row,'claim_codex_relay' if initial else 'receive_handoff')
    return dict(task_id=row.task_id, version=row.version, lease_id=lease.id, lease_version=lease.version,
                expires_at=lease.expires_at, relay=public(db,row))


def advance(db, name, args, result):
    """在业务操作与幂等回执的同一个写事务推进，任何不一致全部回滚。"""
    row = by_lease(db, args.get('lease_id'))
    if not row:
        return
    if name == 'update_progress':
        row.version = result['version']
    elif name == 'renew_claim':
        lease = db.get(TaskLease, row.lease_id)
        result['expires_at'] = lease.expires_at = min(lease.expires_at, row.expires_at)
    elif name in ('release_claim','confirm_execution_stop','submit_result'):
        row.state = 'submitted' if name == 'submit_result' else 'released'
        if name == 'submit_result':
            row.version = result['version']
    elif name == 'save_handoff':
        require(len(row.sessions) <= row.max_handoffs, 'RELAY_LIMIT')
        require(args['evidence']['branch'] == row.branch, 'RELAY_WORKSPACE_MISMATCH')
        from task_center.execution_status import session_aliases
        attempt = handoff.attempt(db.get(TaskLease,row.lease_id))
        last = db.scalar(select(StepEvent.kind).where(StepEvent.task_id == row.task_id,
            StepEvent.attempt_id == attempt, StepEvent.session_alias == session_aliases(attempt)[0])
            .order_by(StepEvent.cursor.desc()).limit(1))
        require(last == 'stopped', 'STOP_REQUIRED')
        row.state, row.handoff_id = 'frozen', result['handoff_id']
    elif name == 'confirm_handoff_stop':
        require(row.state == 'frozen' and row.handoff_id == args['handoff_id'])
        row.state, row.revision = 'ready', args['commit']
