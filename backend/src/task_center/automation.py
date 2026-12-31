"""本人订阅诊断与任务投递摘要。仅读取平台事实，执行仍由个人客户端经 MCP 发起。"""
import os
from collections import defaultdict
from functools import lru_cache

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from task_center.agent_subscription import public_base
from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import Principal, get_principal
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
from task_center.entrypoints.mcp.service import _credential_projects, authorized_file, credential_expired, lease_is_current
from task_center.integrations.mail import TASK_MAIL_ACTIONS
from task_center.integrations.records import Notification
from task_center.models import (Customer, Delivery, File, Project, ProjectMember, Task, TaskCollaborator,
                                TaskEvent, TaskFile, User, UserWorkspace, now)
from task_center.services import TaskService, agent_executable, ai_execution_ready

router = APIRouter(prefix='/api/v1', tags=['任务派发与个人订阅'])


@router.get('/tasks/{task_id}/dispatch')
def task_dispatch(task_id: str, db: Session = Depends(get_db),
                  actor: Principal = Depends(get_principal)) -> list[dict]:
    TaskService(db, actor)._load(task_id)
    query = (select(Notification, User.name).outerjoin(User, User.id == Notification.recipient_user_id)
             .where(Notification.task_id == task_id, Notification.dedupe_key.startswith('task:'))
             .order_by(Notification.created_at.desc()))
    rows = []
    for note, name in db.execute(query):
        action = note.dedupe_key.split(':')[2]
        rows.append(dict(action=TASK_MAIL_ACTIONS.get(action, ('任务通知',))[0],
                         recipient=name or '原成员', mine=note.recipient_user_id == actor.id,
                         status=note.status, attempts=note.attempts, error=note.error,
                         created_at=note.created_at, sent_at=note.sent_at, next_attempt_at=note.next_attempt_at))
    return rows


REQUIRED_SCOPES = {'tasks:read': '读取任务', 'tasks:claim': '领取任务', 'tasks:write': '回报进度',
                   'results:submit': '送验'}


def _input_check(db, actor, tasks, keys):
    """客户端领取前读取所有可见的输入文件。私有文件沿用 MCP 的逐凭证可见性。"""
    inputs = defaultdict(list)
    readers = {}
    for key, projects in keys:
        if 'files:read' not in key.scopes:
            readers[key.id] = Principal(id=actor.id, role=actor.role, name=actor.name, agent_id=key.id,
                                        scopes=key.scopes, project_ids=list(projects))
    if readers:
        ready = (File.ready.is_(True), File.kind != 'output')
        direct = select(File.task_id, File.id).where(File.task_id.in_(tasks), *ready)
        linked = (select(TaskFile.task_id, File.id).join(File, File.id == TaskFile.file_id)
                  .where(TaskFile.task_id.in_(tasks), *ready))
        for task_id, file_id in db.execute(direct.union(linked)):
            inputs[task_id].append(file_id)

    @lru_cache(maxsize=None)
    def visible(key, file_id):
        try:
            return bool(authorized_file(db, key, readers[key.id], file_id))
        except AppError:
            return False

    return lambda task, key: key.id in readers and any(visible(key, f) for f in inputs[task.id])


def _background_credential(key: AgentCredential) -> bool:
    # 只读配对也有 tasks:read，但不应引导用户把插件密钥用于后台订阅。
    return not key.id.startswith(('pair_', 'oauth_')) and not {'workbench:execute', 'platform:account'}.intersection(key.scopes)


def _credential_issue(task, keys, lease, missing_input_access):
    # 整条执行链必须在同一份授权内，不合并多把 Key 的权限。
    if not keys:
        return '缺少有效的本人凭证'
    eligible = [key for key, projects in keys if task.project_id in projects]
    if not eligible:
        return '凭证未授权当前项目'
    eligible = [key for key in eligible if not key.task_types or task.type in key.task_types]
    if not eligible:
        return '凭证未授权此任务类型'
    if lease:
        eligible = [key for key in eligible if key.id == lease.credential_id]
        if not eligible:
            return '领取凭证已失效'
    required = dict(REQUIRED_SCOPES)
    if task.require_file or task.type == 'document':
        required['files:write'] = '上传产出'
    def gaps(key):
        missing = [label for scope, label in required.items() if scope not in key.scopes]
        if missing_input_access(task, key):
            missing.append('读取任务材料')
        return missing

    missing = min(map(gaps, eligible), key=len)
    return '单个凭证还需授权' + '、'.join(missing) if missing else ''


def _task_gaps(task, user_id, project, configured, dependency_blocked, keys, lease, missing_input_access):
    gaps = []
    if task.status == 'paused':
        gaps.append(('resume', '任务已暂停'))
    if project.status == 'paused':
        gaps.append(('activate', '项目已暂停'))
    if task.execution_mode == 'remote':
        gaps.append(('set_execution_mode', '远程任务需人工处理'))
    elif not agent_executable(task):
        gaps.append(('detail', '任务禁止智能执行'))
    elif not ai_execution_ready(task, user_id):
        gaps.append(('set_ai_execution', '请本人确认 AI 自主执行'))
    if dependency_blocked:
        gaps.append(('detail', '前置任务尚未验收'))
    # 人在场的对话租约无需配置后台执行器的工作目录。其他权限和前置任务仍然核验。
    interactive = lease and any(key.id == lease.credential_id and 'workbench:execute' in key.scopes
                                for key, _ in keys)
    if not configured and not interactive:
        gaps.append(('workspace', '未配置个人工作区'))
    issue = _credential_issue(task, keys, lease, missing_input_access)
    if issue:
        gaps.append(('credential', issue))
    return gaps


def _phase(task, gaps, lease, peer, event):
    if task.status == 'pending_review':
        return 'review'
    if task.blocked_reason:
        return 'blocked'
    if peer:
        return 'peer'
    if gaps:
        return 'missing'
    if not lease:
        return 'ready'
    if (event and event.action == 'progress' and event.details['agent_id'] == lease.credential_id
            and event.created_at >= lease.created_at):
        return 'running'
    return 'claimed'


def _latest_reports(db, ids, actor_id):
    # 人工进展和其他执行人的回填都不能证明本人的客户端已经接手。
    recent = select(TaskEvent.id, func.row_number().over(
        partition_by=TaskEvent.task_id, order_by=TaskEvent.created_at.desc()).label('rank')
    ).where(TaskEvent.task_id.in_(ids), TaskEvent.actor_id == actor_id,
            TaskEvent.action.in_(['progress', 'submit']), TaskEvent.details['agent_id'].as_string().is_not(None)
            ).subquery()
    events = db.scalars(select(TaskEvent).join(recent, recent.c.id == TaskEvent.id).where(recent.c.rank == 1))
    return {e.task_id: e for e in events}


def _latest_deliveries(db, ids):
    latest = select(Delivery.task_id, func.max(Delivery.version).label('version')).where(
        Delivery.task_id.in_(ids)).group_by(Delivery.task_id).subquery()
    rows = db.scalars(select(Delivery).join(latest, (latest.c.task_id == Delivery.task_id)
                                           & (latest.c.version == Delivery.version)))
    return {row.task_id: dict(id=row.id, version=row.version, summary=row.summary, test_evidence=row.test_evidence,
                              delivery_review=row.delivery_review, delivery_review_hints=row.delivery_review_hints,
                              created_at=row.created_at, files=len(row.file_ids or []), links=len(row.links or []))
            for row in rows}


def _personal_tasks(db, actor, projects, directories, keys, background_keys, customer_id, team_id, *,
                    stages_only=False, device_keys=None):
    collaborations = select(TaskCollaborator.task_id).where(TaskCollaborator.user_id == actor.id)
    query = (select(Task, Customer.name).outerjoin(Customer, Customer.id == Task.customer_id)
             .where(Task.project_id.in_(projects), Task.status.in_(['todo', 'in_progress', 'paused', 'pending_review']),
                    (Task.assignee_id == actor.id) | Task.id.in_(collaborations)))
    if customer_id:
        query = query.where(Task.customer_id == customer_id)
    if team_id:
        query = query.where(Task.owner_team_id == team_id)
    rows = db.execute(query.order_by(Task.updated_at.desc(), Task.id)).all()
    tasks = {task.id: task for task, _ in rows}
    if not tasks:
        return []
    from task_center.dependency_rules import prerequisites
    from task_center.task_testing import dispatch_index
    requirements = prerequisites(db, tasks)
    dependencies = {key for key, state in requirements.items() if state.blocked}
    index = dispatch_index(db, tasks.values())
    stale = index.stale
    dependencies.update(stale)
    if stages_only:
        from task_center.handoff import assignment_stop_ids
        waiting = assignment_stop_ids(db, list(tasks))
    else:
        from task_center.personal_work import reservation_state
        reserved, waiting = reservation_state(db, list(tasks))
        service = TaskService(db, actor)
        service._view_cache = dict(service._task_access_cache(list(tasks)), projects=projects,
            listed=tasks, reserved=(reserved, waiting), dispatch_index=index,
            viewers=set(db.scalars(select(User.id).where(User.role == 'viewer'))))
    paused_ids = [] if stages_only else [t.id for t in tasks.values() if t.status == 'paused']
    pause_reasons = {}
    if paused_ids:
        for event in db.scalars(select(TaskEvent).where(TaskEvent.task_id.in_(paused_ids),TaskEvent.action=='pause')
                                .order_by(TaskEvent.created_at.desc(),TaskEvent.id.desc())):
            pause_reasons.setdefault(event.task_id, (event.details or {}).get('reason',''))
    reports = _latest_reports(db, tasks, actor.id)
    deliveries = {} if stages_only else _latest_deliveries(db, tasks)
    returns = {} if stages_only else service._delivery_summary([t.id for t in tasks.values() if t.status in ('todo','in_progress')])
    active = db.scalars(select(TaskLease).where(TaskLease.task_id.in_(tasks), TaskLease.active.is_(True)))
    leases = {lease.task_id: lease for lease in active if lease_is_current(db, lease, tasks[lease.task_id])}
    # 已有租约仍按实际领取凭证核对。尚未领取的任务只检查独立执行凭证。
    missing_input_access = _input_check(db, actor, tasks, keys if leases else background_keys)
    device_keys = device_keys or {}
    # A stopped device releases its lease before the next device accepts the transfer.
    # Keep only the latest state, never the handoff evidence, user or lease identifiers.
    from task_center.execution_records import Handoff
    transfers = {}
    for key, state in db.execute(select(Handoff.task_id, Handoff.state).where(
            Handoff.task_id.in_(tasks), Handoff.state.in_(('frozen','ready')))
            .order_by(Handoff.created_at.desc(), Handoff.id.desc())):
        transfers.setdefault(key, state)
    # Workbench merges relay information separately for its own filters and counts.
    relay_phases = {}
    if leases and not stages_only:
        from task_center import codex_relay
        from task_center.workbench_models import CodexRelay
        for row in db.scalars(select(CodexRelay).where(CodexRelay.user_id == actor.id,
                CodexRelay.lease_id.in_([lease.id for lease in leases.values()]))):
            state = codex_relay.state(db, row)
            if state == 'running':
                signal = codex_relay.execution_signal(db, row)['execution_phase']
                relay_phases[row.task_id] = signal if signal in ('claimed','running') else 'unknown'
            elif state == 'frozen':
                relay_phases[row.task_id] = 'relay'
            else:
                relay_phases[row.task_id] = 'stale'
    items = []
    for task, customer_name in rows:
        project = projects[task.project_id]
        lease = leases.get(task.id)
        peer = bool(lease and lease.assignee_id != actor.id)
        event = reports.get(task.id)
        configured = ((project.id, task.customer_id or '') in directories or (project.id, '') in directories)
        own_lease = None if peer else lease
        gaps = [] if task.status == 'pending_review' else _task_gaps(
            task, actor.id, project, configured,
            task.id in dependencies, keys if own_lease else background_keys, own_lease, missing_input_access)
        phase = _phase(task, gaps, lease, peer, event)
        transfer = transfers.get(task.id)
        if transfer and phase not in ('peer','review'):
            phase = 'handoff'
            gaps = []
        elif phase in ('claimed','running'):
            phase = relay_phases.get(task.id,phase)
        if task.id in waiting:
            phase, gaps = 'blocked', []
        elif task.id in dependencies and phase not in ('handoff','peer','review'):
            phase = 'blocked'
        stage = dict(
            id=task.id, phase=phase, handoff_state=transfer, gaps=[label for _, label in gaps],
            blocked_reason=task.blocked_reason, lease_expires_at=own_lease.expires_at if own_lease else None,
            last_report=dict(created_at=event.created_at) if event else None)
        if task.id in waiting:
            stage['blocked_reason'] = '请在执行进度中核实原设备已停止，并由主管恢复办理'
        elif task.id in dependencies:
            stage['blocked_reason'] = task.blocked_reason or (
                '上游已退回或重新验收，请从最新一轮交接' if task.id in stale else '前置任务尚未验收')
        elif (phase=='missing' and task.status in ('todo','in_progress') and project.status=='active'
              and not lease and not ai_execution_ready(task,actor.id)):
            # phase 和 gaps 保留给旧执行器诊断。日常办理无须配置 AI 或个人工作区。
            stage['handling'] = 'personal'
        items.append(stage)
        if stages_only:
            continue
        if event:
            stage['last_report'].update(action=event.action, note=event.details.get('note', ''))
        stage['dispatch_device_ids'] = [
            ident for ident, pair in device_keys.items()
            if not _credential_issue(task, [pair], None, missing_input_access)
        ] if phase == 'ready' else []
        state = requirements.get(task.id)
        confirmed = ai_execution_ready(task, actor.id)
        facts = dict(project_status=project.status, ai_execution_confirmed=confirmed,
                     agent_executable=confirmed and project.status != 'paused',
                     collaborator_ids=service._view_cache['collaborators'].get(task.id, []),
                     returned_for_changes=bool(task.id in returns and returns[task.id].returned),
                     dependency_blocked=task.id in dependencies,
                     dependency_round_blocked=bool(state and state.changed & state.strict))
        service.apply_action_rules(task, facts)
        stage.update(
            version=task.version, number=task.number, title=task.title, type=task.type, project=project.name,
            project_id=project.id, customer_id=task.customer_id, customer=customer_name, due_date=task.due_date,
            status=task.status, progress=task.progress, pause_reason=pause_reasons.get(task.id, ''),
            return_reason=returns[task.id].reason if task.id in returns else '',
            allowed_actions=facts['allowed_actions'],
            can_edit=service.manages(task), confirmed=confirmed,
            remedies=[dict(action=action, label=label) for action, label in gaps],
            delivery=deliveries.get(task.id))
    return items


@router.get('/automation')
def automation(project_id: str | None = None, customer_id: str | None = None, team_id: str | None = None,
               db: Session = Depends(get_db), actor: Principal = Depends(get_principal)) -> dict:
    return subscription_overview(db, actor, project_id, customer_id, team_id)


def subscription_overview(db, actor, project_id, customer_id, team_id, *, project_ids=None, stages_only=False):
    query = select(Project)
    if project_ids is not None:
        query = query.where(Project.id.in_(project_ids))
    if actor.role != 'admin':
        query = query.where(Project.id.in_(select(ProjectMember.project_id).where(ProjectMember.user_id == actor.id)))
    if project_id:
        query = query.where(Project.id == project_id)
    projects = {p.id: p for p in db.scalars(query.order_by(Project.name))}
    if project_id and not projects:
        raise AppError('FORBIDDEN', '无权访问该项目', 403)
    directories = set(db.execute(select(UserWorkspace.project_id, UserWorkspace.customer_key).where(
        UserWorkspace.user_id == actor.id, UserWorkspace.project_id.in_(projects), UserWorkspace.local_directory != '')))
    user = db.get(User, actor.id)
    keys = [(key, _credential_projects(db, key, user)) for key in db.scalars(
        select(AgentCredential).where(AgentCredential.user_id == actor.id, AgentCredential.active.is_(True)))
        if not credential_expired(key)]
    background_keys = [(key, scope) for key, scope in keys if _background_credential(key)]
    device_keys = {}
    if background_keys and not stages_only:
        from task_center.devices import Device
        by_id = {key.id: (key, scope) for key, scope in background_keys}
        for device in db.scalars(select(Device).where(Device.credential_id.in_(by_id))):
            if 'execute' not in device.capabilities:
                continue
            device_keys[device.id] = by_id[device.credential_id]
    tasks = _personal_tasks(db, actor, projects, directories, keys, background_keys, customer_id, team_id,
                            stages_only=stages_only, device_keys=device_keys)
    if stages_only:
        return {'tasks': tasks}
    address = None
    if os.getenv('TASK_CENTER_PUBLIC_URL'):
        try:
            address = public_base() + '/agent-subscription'
        except (AppError, ValueError):
            pass
    managed = set(db.scalars(select(ProjectMember.project_id).where(
        ProjectMember.user_id == actor.id, ProjectMember.role == 'manager')))
    credentials = [dict(name=key.name, scopes=key.scopes, all_projects=key.all_projects,
                        project_count=len(scope),task_types=key.task_types)
                   for key,scope in background_keys if scope]
    return dict(as_of=now(), subscription_url=address, subscription_credentials=credentials, projects=[
        dict(id=p.id, name=p.name,
             can_manage=not actor.agent_id and actor.role!='viewer' and (actor.role=='admin' or p.id in managed),
             paused=p.status == 'paused', repository=bool(p.git_url),
             workspace=(p.id, customer_id or '') in directories or (p.id, '') in directories,
             credentials=[dict(name=key.name, task_types=key.task_types, scopes=key.scopes)
                          for key, scope in background_keys if p.id in scope])
        for p in projects.values()], tasks=tasks)
