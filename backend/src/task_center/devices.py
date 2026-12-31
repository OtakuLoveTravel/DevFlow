"""Device identity and targeted dispatch. A reservation never grants an execution lease."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256

from fastapi import APIRouter, Depends
from sqlalchemy import Boolean, ForeignKey, Index, JSON, String, UniqueConstraint, delete, or_, select, text, update
from sqlalchemy.orm import Mapped, mapped_column

from task_center.core.database import Base, get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal, Principal
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease, IdempotencyRecord, new_id, now
from task_center.models import AuditEvent, Task, TaskCollaborator, User
from task_center.services import TaskService, ai_execution_ready
from task_center.workspace import busy_code_tasks

router = APIRouter(prefix='/api/v1', tags=['本人执行设备'])
EXECUTE = {'tasks:read','tasks:write','tasks:claim','results:submit'}
ONLINE_SECONDS = 180
REQUEST_SECONDS = 45 * 60


class Device(Base):
    __tablename__ = 'agent_devices'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    credential_id: Mapped[str] = mapped_column(ForeignKey('agent_credentials.id'), unique=True)
    key_hash: Mapped[str]
    name: Mapped[str]
    client: Mapped[str]
    version: Mapped[str]
    capabilities: Mapped[list] = mapped_column(JSON)
    enabled: Mapped[bool]
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    mode: Mapped[str] = mapped_column(String, default='automatic')
    last_seen_at: Mapped[str]


class RunRequest(Base):
    __tablename__ = 'agent_run_requests'
    __table_args__ = (
        UniqueConstraint('user_id', 'request_id'),
        Index('uq_agent_run_reserved', 'task_id', unique=True, sqlite_where=text("status IN ('pending','failed')")),
        Index('ix_agent_run_user', 'user_id', 'created_at'),
    )
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'))
    task_id: Mapped[str] = mapped_column(ForeignKey('tasks.id'))
    device_id: Mapped[str] = mapped_column(ForeignKey('agent_devices.id'))
    request_id: Mapped[str]
    expected_version: Mapped[int]
    status: Mapped[str] = mapped_column(String, default='pending')
    reason: Mapped[str] = mapped_column(String, default='')
    created_at: Mapped[str] = mapped_column(String, default=now)
    expires_at: Mapped[str]


def timestamp(seconds=0):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def public_device(device, credential):
    from task_center.entrypoints.mcp.service import credential_expired
    revoked = not credential.active or credential_expired(credential)
    return dict(id=device.id, name=device.name, client=device.client, version=device.version,
                capabilities=device.capabilities, credential_id=device.credential_id, paused=device.paused,
                mode=device.mode, last_seen_at=device.last_seen_at, revoked=revoked,
                can_claim=not revoked and 'workbench:claim' in credential.scopes,
                can_work=not revoked and 'workbench:execute' in credential.scopes,
                enabled=device.enabled and not revoked and 'workbench:execute' not in credential.scopes
                and EXECUTE.issubset(credential.scopes),
                online=not revoked and device.last_seen_at > timestamp(-ONLINE_SECONDS))


def public_request(row, task=None, *, disconnected=False):
    status, reason = row.status, row.reason
    if status == 'pending' and task and task.version != row.expected_version:
        status, reason = 'failed', '任务版本已变化，请重新核对后派单。'
    if status == 'pending' and row.expires_at <= now():
        status, reason = 'expired', '等待设备超时，请重新派单或取消定向。'
    if status == 'pending' and disconnected:
        status, reason = 'failed', '设备凭证已失效，请重新指定设备或取消指定。'
    return dict(id=row.id, task_id=row.task_id, device_id=row.device_id, status=status, reason=reason,
                expected_version=row.expected_version, expires_at=row.expires_at, created_at=row.created_at)


def own_device(db, actor, ident):
    pair = db.execute(select(Device, AgentCredential).join(AgentCredential).where(
        Device.id == ident, AgentCredential.user_id == actor.id, ~AgentCredential.id.startswith('opc-'))).first()
    if not pair:
        raise AppError('NOT_FOUND', '设备不存在或不属于本人', 404)
    return pair


def effective_reservations(column=RunRequest):
    """有效占用按角色与当前分工判断。关闭网页登录不改变线下分工。"""
    shared = select(TaskCollaborator.id).where(
        TaskCollaborator.task_id == RunRequest.task_id,
        TaskCollaborator.user_id == RunRequest.user_id).exists()
    return (select(column).select_from(RunRequest)
            .join(Task, Task.id == RunRequest.task_id).join(User, User.id == RunRequest.user_id)
            .where(RunRequest.status.in_(('pending', 'failed')), User.role != 'viewer',
                   or_(RunRequest.user_id == Task.assignee_id, shared)))


def reservation(db, task_id):
    return db.scalar(effective_reservations().where(RunRequest.task_id == task_id))


def _stored_reservation(db, task_id):
    # 写入时也需查到旧记录，释放唯一索引占用。
    return db.scalar(select(RunRequest).where(RunRequest.task_id == task_id,
                                             RunRequest.status.in_(['pending', 'failed'])))


def cancel_viewer_requests(db, actor, user_id):
    """在角色变更事务内撤销未领取请求，保留领取历史及冻结交接。"""
    for row in db.scalars(select(RunRequest).where(
            RunRequest.user_id == user_id, RunRequest.status.in_(('pending', 'failed')))):
        row.status = 'cancelled'
        row.reason = '成员已转为只读，取消未领取的派单。' + row.reason
        audit(db, actor, 'cancel_ineligible', row.device_id, row.id)


def cancel_departed_reservation(db, actor, task, previous_executors):
    """改派事务内按最终协作关系处理未领取请求，已领取的记录由租约流程管理。"""
    db.flush()
    row = _stored_reservation(db, task.id)
    # 只有改派前后一直参与执行的人才能保留请求，避免改回原人时旧派单复活。
    if not row or (row.user_id in previous_executors and reservation(db, task.id) is not None):
        return
    result = db.execute(update(RunRequest).where(
        RunRequest.id == row.id, RunRequest.task_id == task.id, RunRequest.user_id == row.user_id,
        RunRequest.status.in_(['pending', 'failed'])
    ).values(status='cancelled', reason='任务已改派，原派单人不再参与执行。' + row.reason))
    if result.rowcount:
        audit(db, actor, 'cancel_reassigned', row.device_id, row.id)


def device_for(db, credential):
    return db.scalar(select(Device).where(Device.credential_id == credential.id))


def disconnected_device(db, ident):
    device = db.get(Device, ident)
    key = db.get(AgentCredential, device.credential_id) if device else None
    return not key or public_device(device, key)['revoked']


def check_device(device, credential):
    info = public_device(device, credential)
    if info['paused'] or not info['enabled'] or 'execute' not in info['capabilities']:
        raise AppError('DEVICE_DISABLED', '设备已暂停、未开启执行或缺少执行权限', 409)
    if not info['online']:
        raise AppError('DEVICE_OFFLINE', '设备离线，请等待心跳恢复', 409)


def check_subscription_task(credential, task):
    if (task.type == 'document' or task.require_file) and 'files:write' not in credential.scopes:
        raise AppError('FORBIDDEN', '此设备的订阅凭证不能上传产出', 403)


def authorized_task(db, actor, credential, task_id):
    from task_center.entrypoints.mcp.service import _credential_projects, scoped_task, task_executor
    user = db.get(User, actor.id)
    projects = _credential_projects(db, credential, user)
    target = Principal(actor.id, user.role, user.name, credential.id, credential.scopes, list(projects))
    task = scoped_task(db, credential, target, task_id, write=True)
    if (task.project_id not in projects or not task_executor(db, task, actor.id)
            or task.status not in ('todo','in_progress') or task.blocked_reason):
        raise AppError('RUN_NOT_ALLOWED', '任务不可领取，或不在本人当前授权范围', 409)
    return task


def create_request(db, actor, args):
    from task_center.entrypoints.mcp.service import lease_is_current, validate_request_id
    from task_center.task_testing import dispatch_index
    rid = validate_request_id(args.get('request_id'))
    version = args.get('expected_version')
    if type(version) is not int or not isinstance(args.get('device_id'), str):
        raise AppError('VALIDATION_ERROR', '需要设备编号和当前任务版本')
    device, credential = own_device(db, actor, args['device_id'])
    task = authorized_task(db, actor, credential, args['task_id'])
    old = db.scalar(select(RunRequest).where(RunRequest.user_id == actor.id, RunRequest.request_id == rid))
    if old:
        if (old.task_id, old.device_id, old.expected_version) != (task.id, device.id, version):
            raise AppError('IDEMPOTENCY_KEY_REUSED', '请求编号已用于其他派单', 409)
        return public_request(old, task)
    check_device(device, credential)
    check_subscription_task(credential, task)
    from task_center.codex_relay import guard_other_claims
    guard_other_claims(db, task)
    if version != task.version:
        raise AppError('VERSION_CONFLICT', '任务已更新，请重新确认', 409)
    # 普通前置可以预排。旧轮已不能继续，禁止为它新增占用，原请求仍可查看和撤销。
    if task.id in dispatch_index(db, [task]).invalid:
        raise AppError('DEPENDENCY_BLOCKED','前置轮次已失效，请从最新一轮交接',409)
    if lease_is_current(db, db.scalar(select(TaskLease).where(TaskLease.task_id == task.id)), task):
        raise AppError('LEASE_CONFLICT', '已有有效租约，不能重复派发', 409)
    from task_center.handoff import assignment_stop_ids, pending
    if pending(db, task.id):
        raise AppError('HANDOFF_PENDING', '任务正在交接，请在执行进度中核对接手状态', 409)
    if assignment_stop_ids(db, [task.id]):
        raise AppError('CONTROL_PENDING', '请在执行进度中核实原设备已停止，并由主管恢复办理', 409)
    previous = _stored_reservation(db, task.id)
    if previous:
        if reservation(db, task.id) is not None and (
                previous.user_id != actor.id or (not previous.reason and public_request(previous, task)['status'] == 'pending'
                                                and not disconnected_device(db, previous.device_id))):
            raise AppError('RUN_RESERVED', '已有执行请求，请先取消或等待设备领取', 409)
        previous.status = 'cancelled'
        db.flush()
    row = RunRequest(task_id=task.id, device_id=device.id, request_id=rid, user_id=actor.id,
                     expected_version=version, expires_at=timestamp(REQUEST_SECONDS))
    db.add(row)
    db.flush()
    audit(db, actor, 'request', device.id, row.id)
    return public_request(row)


def audit(db, actor, action, device_id, request_id=None):
    db.add(AuditEvent(actor_id=actor.id, action='agent.device.' + action, details={
        'device_id':device_id, 'run_request_id':request_id, 'agent_id':actor.agent_id}))


def cancel_request(db, actor, ident, task_id=None):
    row = db.get(RunRequest, ident)
    if not row or row.user_id != actor.id or (task_id and row.task_id != task_id):
        raise AppError('NOT_FOUND', '请求不存在或无权操作', 404)
    if row.status == 'claimed':
        raise AppError('LEASE_CONFLICT', '已领取，请管理执行授权', 409)
    if row.status != 'cancelled':
        row.status = 'cancelled'
        audit(db, actor, 'cancel', row.device_id, row.id)
    return public_request(row)


def key_hash(value):
    return sha256(value.encode()).hexdigest() if value else ''


def _pending_for_device(db, actor, credential, device):
    pending = list(db.scalars(select(RunRequest).join(Task).where(
        RunRequest.device_id == device.id, RunRequest.user_id == actor.id, RunRequest.status == 'pending',
        RunRequest.expires_at > now(), RunRequest.expected_version == Task.version)))
    if not pending or not device.enabled or device.paused:
        return bool(pending)
    # 等待前置验收、同目录或本执行器的在途开发任务时不消耗派单窗口。只在本人设备心跳时续期，
    # 每五分钟至多写一次。离线、已过期、变更版本、预检失败的请求不能借此恢复。
    cutoff = timestamp(REQUEST_SECONDS - 5*60)
    waiting = {r.task_id:r for r in pending if not r.reason and r.expires_at < cutoff}
    if not waiting:
        return True
    from task_center.workbench import _blocked_dependencies
    from task_center.task_testing import dispatch_index_for_ids
    busy = busy_code_tasks(db, actor.id, list(waiting), serial_credential_id=credential.id)
    extend = busy | _blocked_dependencies(db, list(waiting))
    for ident in extend - dispatch_index_for_ids(db, extend).invalid:
        try:
            task = authorized_task(db, actor, credential, ident)
            check_subscription_task(credential, task)
        except AppError:
            continue
        waiting[ident].expires_at = timestamp(REQUEST_SECONDS)
    return True


def heartbeat(db, actor, credential, args):
    if 'workbench:execute' in credential.scopes and (args['capabilities'] != ['workbench'] or args['enabled']):
        raise AppError('DEVICE_DISABLED', '交互插件只能登记为工作台，不能开启自动执行', 403)
    executing = 'execute' in args['capabilities']
    proof = key_hash(args.get('device_key'))
    if executing and (not proof or not EXECUTE.issubset(credential.scopes)):
        raise AppError('DEVICE_DISABLED', '执行器需要独立设备标识和完整执行授权', 403)
    device = device_for(db, credential)
    if device and (device.key_hash != proof or device.client != args['client']
                   or executing != ('execute' in device.capabilities)):
        raise AppError('DEVICE_CONFLICT', '该凭证已绑定其他客户端，请使用独立凭证', 409)
    opc_returned = ('opc_step_v1' in args['capabilities'] and 'opc:execute' in credential.scopes
                    and executing and args['enabled'] and (not device or not device.enabled or
                    device.last_seen_at <= timestamp(-ONLINE_SECONDS) or
                    'opc_step_v1' not in device.capabilities or
                    ('opc_workspace_ready' in args['capabilities'] and 'opc_workspace_ready' not in device.capabilities)))
    if not device:
        device = Device(id=new_id(), credential_id=credential.id, key_hash=proof, client=args['client'])
        db.add(device)
        audit(db, actor, 'register', device.id)
    device.name = args['name']
    device.version = args['version']
    device.capabilities = args['capabilities']
    device.last_seen_at = now()
    device.enabled = executing and args['enabled']
    if args['capabilities'] == ['workbench'] and not args['enabled'] and not proof:
        from task_center.plugin_renewal import renew_from_heartbeat
        renew_from_heartbeat(db, actor, credential, device)
    db.flush()
    if opc_returned:
        from task_center.opc.events import device_returned
        device_returned(db, actor, device)
    # Heartbeats carry no business result. Bound the per-minute replay cache.
    db.execute(delete(IdempotencyRecord).where(IdempotencyRecord.credential_id == credential.id,
        IdempotencyRecord.tool == 'device_heartbeat', IdempotencyRecord.created_at < timestamp(-3600)))
    return {**public_device(device, credential), 'has_pending':_pending_for_device(db, actor, credential, device)}


def check_interactive_device(db, credential):
    device = device_for(db, credential)
    # Older clients have no heartbeat. Once registered, pause is a server-side decision.
    if device and (device.paused or device.enabled or device.capabilities != ['workbench']):
        raise AppError('DEVICE_DISABLED', '交互插件已暂停或设备状态异常', 409)


def guard_claim(db, credential, task, args):
    device = device_for(db, credential)
    row = _stored_reservation(db, task.id)
    if device:
        check_device(device, credential)
        check_subscription_task(credential, task)
        if device.key_hash != key_hash(args.get('device_key')):
            raise AppError('DEVICE_CONFLICT', '设备身份不匹配', 409)
        authorized_task(db, db.get(User, credential.user_id), credential, task.id)
        if not args.get('resume_lease_id'):
            from task_center.opc.schedule import guard_team_capacity
            guard_team_capacity(db, device, credential.user_id)
    if row and reservation(db, task.id) is None:
        row.status = 'cancelled'  # A reassigned task must not be stranded behind the former executor.
        row = None
    if not row:
        if args.get('resume_lease_id') and device and args.get('run_request_id'):
            previous = db.get(RunRequest, args['run_request_id'])
            if (previous and previous.task_id == task.id and previous.status == 'claimed'
                    and previous.device_id == device.id and previous.user_id == credential.user_id):
                return
        if args.get('run_request_id') or (device and device.mode == 'directed'):
            raise AppError('RUN_REQUIRED', '指定请求已失效或设备只接收定向执行', 409)
        return
    if (not device or row.device_id != device.id or row.user_id != credential.user_id
            or row.id != args.get('run_request_id') or public_request(row)['status'] != 'pending'
            or row.expected_version != task.version):
        raise AppError('RUN_RESERVED', '任务已被定向或请求已过期，请重新确认', 409)
    # The caller holds the same BEGIN IMMEDIATE as claim_task. Any later rejection rolls this back.
    row.status = 'claimed'
    row.reason = ''


def dispatch_info(db, credential, task):
    from task_center.handoff import assignment_stop_ids
    if 'workbench:execute' in credential.scopes or assignment_stop_ids(db, [task.id]):
        return {'available':False}
    return _availability(db, device_for(db,credential), task, reservation(db,task.id))


def dispatch_page(db, credential, rows):
    from task_center.handoff import assignment_stop_ids
    if 'workbench:execute' in credential.scopes:
        for row in rows:
            row['dispatch'] = {'available':False}
        return
    device = device_for(db, credential)
    waiting = assignment_stop_ids(db, [r['id'] for r in rows])
    reserved = {r.task_id:r for r in db.scalars(effective_reservations().where(
        RunRequest.task_id.in_([item['id'] for item in rows])))}
    busy = busy_code_tasks(db, credential.user_id, [r['id'] for r in rows
                           if r['type'] in ('development','bug') and r['status'] in ('todo','in_progress')])
    for row in rows:
        if row['id'] in waiting:
            row['dispatch'] = {'available': False}
            continue
        row['dispatch'] = _availability(db,device,db.get(Task,row['id']),reserved.get(row['id']))
        if row['id'] in busy and row['dispatch']['available']:
            row['dispatch'].update(available=False, waiting_for_workspace=True)


def _availability(db, device, task, row):
    if not row:
        return {'available': not device or (device.mode == 'automatic' and device.enabled and not device.paused)}
    if not device or device.id != row.device_id:
        return {'available':False}
    return {'available': device.enabled and not device.paused and public_request(row)['status'] == 'pending' and row.expected_version == task.version,
            'run_request_id':row.id, 'requested_at':row.created_at}


def list_devices(db, actor, credential=None):
    pairs = db.execute(select(Device, AgentCredential).join(AgentCredential)
                       .where(AgentCredential.user_id == actor.id, ~AgentCredential.id.startswith('opc-'))).all()
    connected = [info for device, key in pairs if not (info := public_device(device,key))['revoked']]
    device_ids = {item['id'] for item in connected}
    requests = db.scalars(select(RunRequest).where(RunRequest.user_id == actor.id)
                          .order_by(RunRequest.created_at.desc()))
    visible = []
    service = TaskService(db,actor)
    for row in requests:
        task = db.get(Task, row.task_id)
        if not task or not service.can_access(task) or (credential and (task.project_id not in actor.project_ids
                or (credential.task_types and task.type not in credential.task_types)
                or not ai_execution_ready(task, actor.id))):
            continue
        if row.status in {'pending','failed'} or len(visible) < 50:
            visible.append(public_request(row, task, disconnected=row.device_id not in device_ids))
    return {'devices':connected, 'requests':visible}


def tool(db, actor, credential, name, args):
    from task_center.entrypoints.mcp.service import ensure_scope
    ensure_scope(credential, 'tasks:read')
    if name == 'device_heartbeat':
        return heartbeat(db, actor, credential, args)
    if name == 'list_devices':
        return list_devices(db, actor, credential)
    if name == 'request_run':
        return create_request(db, actor, args)
    if name == 'cancel_run':
        return cancel_request(db, actor, args['run_request_id'], args['task_id'])
    row = reservation(db, args['task_id'])
    device = device_for(db, credential)
    if (not row or not device or row.device_id != device.id or row.id != args['run_request_id']
            or device.key_hash != key_hash(args['device_key']) or public_request(row)['status'] != 'pending'):
        raise AppError('RUN_NOT_FOUND', '执行请求已失效', 409)
    # 可恢复的本机问题只保留原定向和原到期时间，其他设备仍不能接手。
    retry = args.get('retryable') is True
    if not retry:
        row.status = 'failed'
    row.reason = args['reason']
    audit(db, actor, 'preflight_retry' if retry else 'preflight_failed', device.id, row.id)
    return public_request(row)


def begin(db, actor):
    from task_center.entrypoints.mcp.service import human_credential_actor
    if not db.connection().connection.driver_connection.in_transaction:
        db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    return human_credential_actor(db, actor)


@router.get('/devices')
def devices(db=Depends(get_db), actor=Depends(get_principal)):
    from task_center.entrypoints.mcp.service import human_credential_actor
    return list_devices(db, human_credential_actor(db, actor))


@router.post('/devices/{device_id}/{action}')
def device_action(device_id:str, action:str, db=Depends(get_db), actor=Depends(get_principal)):
    actor = begin(db, actor)
    device, credential = own_device(db, actor, device_id)
    if action == 'disconnect':
        credential.active = False
        for lease in db.scalars(select(TaskLease).where(TaskLease.credential_id == credential.id, TaskLease.active)):
            lease.active = False
        for row in db.scalars(select(RunRequest).where(RunRequest.device_id == device.id, RunRequest.status == 'pending')):
            row.status, row.reason = 'failed', '设备已断开'
    elif action in ('resume','pause'):
        device.paused = action == 'pause'
        if device.paused and 'workbench:execute' in credential.scopes:
            for lease in db.scalars(select(TaskLease).where(TaskLease.credential_id == credential.id, TaskLease.active)):
                lease.active = False
    elif action in ('automatic','directed'):
        if 'execute' not in device.capabilities:
            raise AppError('DEVICE_DISABLED', '工作台插件不能开启自动执行', 409)
        device.mode = action
    else:
        raise AppError('VALIDATION_ERROR', '未知设备操作')
    if action in ('disconnect','pause'):
        from task_center.codex_relay import cancel_device
        cancel_device(db, device)
    audit(db, actor, action, device.id)
    db.commit()
    return public_device(device, credential)


@router.post('/tasks/{task_id}/request-run')
def request_run(task_id:str, data:dict, db=Depends(get_db), actor=Depends(get_principal)):
    actor = begin(db, actor)
    result = create_request(db, actor, {**data, 'task_id':task_id})
    db.commit()
    return result


@router.post('/run-requests/{ident}/cancel')
def cancel_run(ident:str, db=Depends(get_db), actor=Depends(get_principal)):
    actor = begin(db, actor)
    result = cancel_request(db, actor, ident)
    db.commit()
    return result


def workbench_dispatch_options(db, credential, actor, page):
    """Each entry is an authorized executor row and whether it is free of holds."""
    from task_center.entrypoints.mcp.service import _credential_projects
    from task_center.handoff import assignment_stop_ids
    if not page or not credential or not {'tasks:dispatch', 'tasks:read'}.issubset(credential.scopes):
        return {}
    ids = [row['id'] for row, _ in page]
    waiting = assignment_stop_ids(db, ids)
    reserved = {r.task_id:r for r in db.scalars(effective_reservations().where(RunRequest.task_id.in_(ids)))}
    available = []
    disconnected = set()
    user = db.get(User,actor.id)
    for device, key in db.execute(select(Device, AgentCredential).join(AgentCredential)
                                  .where(AgentCredential.user_id == actor.id, ~AgentCredential.id.startswith('opc-'))):
        if public_device(device, key)['revoked']:
            disconnected.add(device.id)
            continue
        try:
            check_device(device, key)
        except AppError:
            continue
        projects = _credential_projects(db,key,user)
        available.append((device.id, projects, key.task_types, 'files:write' in key.scopes))
    result = {}
    for row, free in page:
        ident = row['id']
        held = reserved.get(ident)
        actions, devices = [], []
        result[ident] = (actions, devices)
        if held:
            if held.user_id != actor.id:
                continue
            actions.append('cancel_run')
            if (held.device_id not in disconnected and held.status == 'pending' and not held.reason
                    and held.expected_version == row['version'] and held.expires_at > now()):
                continue
        if (not free or ident in waiting or row['status'] not in ('todo','in_progress') or not row['agent_executable']
                or row['blocked_reason']):
            continue
        devices.extend(device for device, projects, kinds, upload in available if row['project_id'] in projects
                       and (not kinds or row['type'] in kinds)
                       and (upload or not (row.get('require_file') or row['type']=='document')))
        if devices:
            actions.append('request_run')
    return result
