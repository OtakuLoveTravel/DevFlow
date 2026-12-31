"""交接只传公开证据。旧端停机和接收预检均需显式回执。"""
import re
from collections.abc import Collection
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.orm import Session

from task_center.core.errors import AppError
from task_center.core.security import Principal
from task_center.devices import Device, timestamp
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
from task_center.execution_records import FlowNode, Handoff, StepEvent
from task_center.models import Task, TaskEvent


def require(ok, code='HANDOFF_BLOCKED'):
    if not ok:
        if code == 'PRIVATE_CONTENT':
            raise AppError(code, '请改用简短公开说明，去掉路径、斜杠、长标识和凭据。测试名可写成中文场景及通过数量。', 409)
        raise AppError(code, '执行条件已变化或证据不足，请核对权限、版本、停机及同步状态', 409)


def public_text(value):
    require(isinstance(value, str) and 0 < len(value.strip()) <= 300 and not re.search(
        r'[/\\]|[\x00-\x1f]|tc_agent_|bearer|password|密钥|令牌|token|sk-|-----BEGIN|@|[A-Za-z0-9_+=-]{32,}',
        value, re.I), 'PRIVATE_CONTENT')
    return value.strip()


def attempt(lease):
    return sha256(lease.id.encode()).hexdigest()[:24]


def capture_assignment_stop(db: Session, actor: Principal, *, task_id: str | None = None,
                            user_id: str | None = None) -> None:
    """在同一事务内先记录被动中断的设备实例，再由原入口撤销写租约。"""
    if (task_id is None) == (user_id is None):
        raise ValueError('须指定改派任务或转只读的用户')
    scope = TaskLease.task_id == task_id if task_id is not None else TaskLease.credential_id.in_(
        select(AgentCredential.id).where(AgentCredential.user_id == user_id))
    # 已主动释放的租约不是运行证据。流程节点、冻结和待接收交接沿用各自协议。
    rows = db.execute(select(TaskLease, Device.id).join(Task, Task.id == TaskLease.task_id)
        .outerjoin(Device, Device.credential_id == TaskLease.credential_id).where(
            scope, TaskLease.active.is_(True), Task.status == 'in_progress',
            ~select(FlowNode.task_id).where(FlowNode.task_id == TaskLease.task_id).exists(),
            ~select(Handoff.id).where(Handoff.task_id == TaskLease.task_id,
                                      Handoff.state.in_(('ready', 'frozen'))).exists()))
    for lease, device_id in rows:
        instance = attempt(lease)
        if not device_id and not db.scalar(select(StepEvent.cursor).where(
                StepEvent.task_id == lease.task_id, StepEvent.attempt_id == instance).limit(1)):
            continue
        db.add(TaskEvent(task_id=lease.task_id, actor_id=actor.id, action='execution_stop',
                         details=dict(attempt=instance, source='assignment', reason='分工变更，请核实原设备已停止')))


def assignment_stop_ids(db: Session, ids: Collection[str]) -> set[str]:
    """批量投影仍待核实或待主管恢复的实例，旧轮次和历史派单都不能占用新一轮。"""
    if not ids:
        return set()
    from task_center.orchestration import CONTROL_RESETS
    rows = db.execute(select(TaskLease, TaskEvent.action, TaskEvent.details)
        .join(Task, Task.id == TaskLease.task_id).join(TaskEvent, TaskEvent.task_id == Task.id)
        .where(TaskLease.task_id.in_(ids), TaskLease.active.is_(False), Task.status == 'in_progress',
               TaskEvent.action.in_((*CONTROL_RESETS, 'execution_stop')))
        .order_by(TaskEvent.created_at, TaskEvent.id))
    waiting = set()
    for lease, action, details in rows:
        if action in CONTROL_RESETS:
            waiting.discard(lease.task_id)
        elif details.get('source') == 'assignment' and details.get('attempt') == attempt(lease):
            waiting.add(lease.task_id)
    return waiting


def pending(db, task_id):
    return db.scalar(select(Handoff).where(Handoff.task_id == task_id, Handoff.state.in_(['ready', 'frozen']))
                     .order_by(Handoff.created_at.desc()).limit(1))


def guard_claim(db, task, credential, a):
    require(not pending(db, task.id))
    from task_center.orchestration import execution_policy, guard_flow
    require(not execution_policy(db, task)['route'], 'CONTROL_PENDING')
    guard_flow(db, task, credential)


def guard_write(db, lease):
    require(not pending(db, lease.task_id))
    from task_center.orchestration import guard_transition
    task = db.get(Task, lease.task_id)
    guard_transition(db, task, 'progress', None)


def get_handoff(db, task, actor, *, with_history=False):
    records = select(Handoff).where(Handoff.task_id == task.id, Handoff.user_id == actor.id).order_by(
        Handoff.created_at.desc(), Handoff.id.desc())
    rows = list(db.scalars(records if with_history else records.limit(1)))
    if not rows:
        return dict(snapshot=None, blockers=[])
    def snapshot(item):
        return dict(handoff_id=item.id, version=item.version, state=item.state,
                    evidence=item.evidence, created_at=item.created_at)
    row = rows[0]
    blockers = []
    if row.version != task.version:
        blockers.append('version_changed')
    if row.state == 'frozen':
        blockers.append('stop_and_sync_required')
    if row.state == 'aborted':
        blockers.append('aborted')
    if row.state == 'received':
        blockers.append('already_received')
    result = dict(snapshot=snapshot(row), blockers=blockers)
    if with_history:
        result['history'] = [snapshot(item) for item in rows[1:]]
    return result


def save_handoff(db, task, lease, evidence):
    guard_write(db, lease)
    clean = {key: public_text(value) for key, value in evidence.items() if key not in ('commit', 'branch')}
    branch = evidence['branch']
    require(re.fullmatch(r'[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*', branch) and '..' not in branch)
    clean['branch'] = branch
    public_text(branch.replace('/', '-'))
    require(re.fullmatch('[a-f0-9]{40}|[a-f0-9]{64}', evidence['commit']))
    row = Handoff(task_id=task.id, user_id=lease.assignee_id, lease_id=lease.id, version=task.version,
                  evidence={**clean, 'commit': evidence['commit']}, state='frozen')
    db.add(row)
    db.flush()
    return dict(handoff_id=row.id, state=row.state)


def confirm_stop(db, task, credential, actor, a):
    from task_center.entrypoints.mcp.service import lease_is_current
    row = pending(db, task.id)
    lease = db.get(TaskLease, a['lease_id'])
    require(row and row.id == a['handoff_id'] and row.state == 'frozen' and row.version == task.version
            and row.user_id == actor.id and lease and lease.id == row.lease_id
            and lease.credential_id == credential.id and lease_is_current(db, lease, task))
    device = db.scalar(select(Device).where(Device.credential_id == credential.id))
    require(not device or device.last_seen_at > timestamp(-180), 'DEVICE_OFFLINE')
    require(a['stopped'] and a['clean'] and a['pushed'] and a['commit'] == row.evidence['commit'])
    lease.active = False
    row.state = 'ready'
    db.flush()
    return dict(handoff_id=row.id, state=row.state)


def receive(db, task, credential, actor, a):
    from task_center.entrypoints.mcp.service import _execute
    row = pending(db, task.id)
    require(row and row.user_id == actor.id and row.id == a['handoff_id'] and row.state == 'ready'
            and row.version == task.version and a['clean'] and a['commit'] == row.evidence['commit']
            and a['workspace_project_id'] == task.project_id)
    require('workbench:execute' not in credential.scopes, 'INTERACTIVE_CONFIRMATION_REQUIRED')
    # 同一 BEGIN IMMEDIATE 内领取，任何错误都会回滚接收标记。
    row.state = 'received'
    db.flush()
    args = {key: a[key] for key in ('task_id', 'expected_version', 'device_key', 'run_request_id') if key in a}
    return _execute(db, credential, actor, 'claim_task', args)
