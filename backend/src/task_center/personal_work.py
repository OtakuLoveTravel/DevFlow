"""本人办理。组合原有任务动作，共用一个事务和一次请求回执。"""
from collections.abc import Collection
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select, union_all
from sqlalchemy.orm import Session

from task_center.core.errors import AppError
from task_center.core.security import Principal
from task_center.models import AuditEvent, File, Project, ProjectCustomer, ProjectTeam, Task, TaskCollaborator, TaskFile, now, uid
from task_center.services import TaskService
from task_center.today_plan import once, today


class PersonalRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    request_id: str = Field(min_length=1, max_length=128)


class PersonalWork(PersonalRequest):
    project_id: str = Field(min_length=1)
    title: str = Field(min_length=1, max_length=300)
    owner_team_id: str | None = Field(default=None, min_length=1)
    customer_id: str | None = Field(default=None, min_length=1)
    type: Literal['requirement','development','ticket','bug','document'] = 'development'
    summary: str = Field(default='', max_length=10000)


class AddTodo(PersonalWork):
    due_date: str | None = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}$')


class RecordCompleted(PersonalWork):
    completed_on: str | None = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}$')


class ClaimStart(PersonalRequest):
    expected_version: int = Field(ge=1)


class SubmitOwn(ClaimStart):
    record_for: dict | None = None
    summary: str = Field(min_length=1, max_length=10000)
    file_ids: list[str] = Field(default_factory=list, max_length=20)
    links: list[str | dict[str, str]] = Field(default_factory=list, max_length=100)
    test_evidence: str = Field(default='', max_length=10000)


def reserved_tasks(db: Session, ids: Collection[str]) -> set[str]:
    """只给前端一个占用标志，不暴露设备、派单或其他人的租约。"""
    return reservation_state(db, ids)[0]


def reservation_state(db: Session, ids: Collection[str]) -> tuple[set[str], set[str]]:
    """返回全部占用与其中待核实的分工变更，列表一次查询一批。"""
    if not ids:
        return set(), set()
    from task_center.codex_relay import LIVE, CodexRelay
    from task_center.devices import RunRequest, effective_reservations
    from task_center.entrypoints.mcp.models import TaskLease
    from task_center.execution_records import Handoff
    from task_center.handoff import assignment_stop_ids
    reservations = union_all(
        select(TaskLease.task_id).where(TaskLease.active.is_(True)),
        effective_reservations(RunRequest.task_id),
        select(Handoff.task_id).where(Handoff.state.in_(('ready','frozen'))),
        select(CodexRelay.task_id).join(Task,Task.id==CodexRelay.task_id).where(
            CodexRelay.version==Task.version, CodexRelay.state.in_(LIVE), CodexRelay.expires_at>now()),
    ).subquery()
    waiting = assignment_stop_ids(db, ids)
    occupied = set(db.scalars(select(reservations.c.task_id).where(reservations.c.task_id.in_(ids))))
    return occupied | waiting, waiting


def _personal(service):
    actor = service.actor
    if actor.agent_id or actor.delegated_by or actor.role == 'viewer' or service.db.info.get('draft_write_source'):
        raise AppError('FORBIDDEN', '请由本人办理自己的工作', 403)


def add_personal_actions(actions: list[str], actor: Principal, task: Task, collaborators: Collection[str],
                         project_status: str, blocked: bool, reserved: bool) -> None:
    # 账号插件可查看本人可办理的动作。写入仍须经本人确认，_personal 拒绝代理直接操作。
    if (actor.agent_id or actor.role=='viewer' or task.status not in ('todo','in_progress')
            or reserved or blocked or task.blocked_reason or project_status!='active'):
        return
    if 'claim' in actions:
        actions.extend(['claim_start','submit_own'])
    elif task.assignee_id==actor.id or actor.id in collaborators:
        actions.append('submit_own')


def _one_task(service, operation, payload, perform):
    # 回执仅保存编号。重试时重新核验查看权限，不能取回旧权限下的任务内容。
    db = service.db
    _personal(service)
    try:
        result = once(db, service.actor, operation, payload, lambda: {'ids':[perform()]})
    except Exception:
        db.rollback()
        raise
    return service.task_dict(service._load(result['ids'][0]))


def _personal_project(service: TaskService, data: PersonalWork) -> str:
    db = service.db
    if not service.can_create_tasks(data.project_id):
        raise AppError('FORBIDDEN', '无项目任务创建权限', 403)
    if db.get(Project, data.project_id).status != 'active':
        message = '项目已暂停，暂不能补录' if isinstance(data, RecordCompleted) else '项目暂停中'
        raise AppError('PROJECT_PAUSED', message, 409)
    if data.customer_id and not db.scalar(select(ProjectCustomer.id).where(
            ProjectCustomer.project_id == data.project_id, ProjectCustomer.customer_id == data.customer_id)):
        raise AppError('VALIDATION_ERROR', '请选择本项目的客户', 422)
    if data.owner_team_id:
        return data.owner_team_id  # create_task 仍会核对主责团队授权
    teams = list(db.scalars(select(ProjectTeam.team_id).where(ProjectTeam.project_id == data.project_id)))
    if not teams:
        raise AppError('VALIDATION_ERROR', '请先联系项目负责人关联团队', 422)
    if len(teams) != 1:
        raise AppError('VALIDATION_ERROR', '请选择项目的主责团队', 422)
    return teams[0]


def _check_existing(service: TaskService, data: PersonalWork, completed_on: date | None = None):
    from task_center.integrations.reporting import in_period
    # 查重只提示本人可见、可接着处理的工作。已完成的周期任务不妨碍下一次新建。
    mine = select(TaskCollaborator.task_id).where(TaskCollaborator.user_id == service.actor.id)
    matching = select(Task).where(
        Task.project_id == data.project_id, Task.customer_id == data.customer_id, Task.title == data.title,
        Task.status != 'cancelled',
        or_(Task.assignee_id == service.actor.id, Task.assignee_id.is_(None), Task.id.in_(mine)),
    ).order_by(Task.created_at.desc())
    if completed_on is None:
        matching = matching.where(Task.status != 'accepted')
    for other in service.db.scalars(matching):
        if not service.can_access(other):
            continue
        if other.status == 'accepted' and completed_on:
            if not in_period(other.accepted_at or other.completed_at, completed_on.isoformat(),
                             (completed_on + timedelta(days=1)).isoformat()):
                continue
        raise AppError('EXISTING_WORK', '已找到同名工作，请先查看原任务', 409,
                       {'task_id': other.id, 'number': other.number, 'status': other.status})


def add_todo(db: Session, actor: Principal, data: AddTodo) -> dict:
    """用户明确选择本人待办，创建并发布在同一事务内，后续开始、交付和验收仍各自留痕。"""
    service = TaskService(db, actor)

    def create():
        team_id = _personal_project(service, data)
        if data.due_date:
            try:
                date.fromisoformat(data.due_date)
            except ValueError:
                raise AppError('VALIDATION_ERROR', '请填写有效的截止日期', 422) from None
        _check_existing(service, data)
        created = service.create_task(dict(
            title=data.title, type=data.type, description=data.summary, due_date=data.due_date,
            project_id=data.project_id, owner_team_id=team_id, customer_id=data.customer_id,
            assignee_id=actor.id, acceptor_id=actor.id,
        ))
        service.action(created['id'], 'publish', {'expected_version': created['version']})
        return created['id']

    return _one_task(service, 'add_todo', data.model_dump(), create)


def record_completed(db: Session, actor: Principal, data: RecordCompleted) -> dict:
    service = TaskService(db, actor)

    def create():
        team_id = _personal_project(service, data)
        try:
            day = date.fromisoformat(data.completed_on) if data.completed_on else today()
        except ValueError:
            raise AppError('VALIDATION_ERROR','请填写有效的完成日期',422) from None
        if day > today():
            raise AppError('VALIDATION_ERROR','完成日期不能晚于今天',422)
        _check_existing(service, data, day)
        created = service.create_task(dict(title=data.title, project_id=data.project_id, owner_team_id=team_id,
            type=data.type, assignee_id=actor.id, customer_id=data.customer_id, description=data.summary))
        task = service._load(created['id'])
        # 只关闭本事务中新建的独立记录。完成日保留日期精度，验收、工时、部署等事实均留空。
        service._mutate(task, created['version'], dict(status='accepted', progress=100,
                         recorded_by_self=True, completed_at=day.isoformat()))
        service._event(task, 'record_completed', {'completed_on':day.isoformat()})
        return task.id

    return _one_task(service, 'record_completed', data.model_dump(), create)


def _bind_personal_outputs(service, task, ids):
    """认领前只上传到本人文件区。认领成功后，在送验事务里关联未使用的产出。"""
    if not ids:
        return
    db = service.db
    outputs = list(db.scalars(select(File).where(
        File.id.in_(ids), File.task_id.is_(None), File.created_by==service.actor.id,
        File.kind=='output', File.ready.is_(True), File.sensitive.is_(False),
        ~select(TaskFile.id).where(TaskFile.file_id==File.id).exists())))
    if not outputs:
        return  # submit 还会逐件检查归属、用途和可读权限
    if len(service.task_files(task.id))+len(outputs)>20:
        raise AppError('QUOTA_EXCEEDED','单任务最多20个附件')
    for output in outputs:
        output.task_id = task.id
        db.add(AuditEvent(id=uid(), actor_id=service.actor.id, action='file.attach',
                          details={'file_id':output.id,'task_id':task.id,'kind':'output'}))
    db.flush()


def handle_own(db: Session, actor: Principal, ident: str, data: ClaimStart | SubmitOwn) -> dict:
    service = TaskService(db, actor)
    submit = isinstance(data, SubmitOwn)

    def perform():
        task = service._load(ident)
        db.refresh(task)
        if task.version != data.expected_version:
            raise AppError('VERSION_CONFLICT','任务已变更，请刷新后再操作',409)
        if task.status not in ('todo','in_progress') or (not submit and task.assignee_id is not None):
            raise AppError('INVALID_TRANSITION','请查看当前任务状态后再办理',409)
        row = service.task_dict(task)
        if task.assignee_id and task.assignee_id!=actor.id and actor.id not in row['collaborator_ids']:
            raise AppError('FORBIDDEN','只能提交本人负责或共同执行的任务',403)
        if row['project_status']!='active':
            raise AppError('PROJECT_PAUSED','项目暂停中',409)
        if row['execution_reserved']:
            raise AppError('EXECUTION_RESERVED','请先核对派单、执行或交接状态，确认已停止后再由本人办理',409)
        if row['dependency_blocked']:
            raise AppError('DEPENDENCY_BLOCKED','前置任务尚未验收',409)
        if task.blocked_reason:
            raise AppError('TASK_BLOCKED','请先解除任务阻塞',409)
        if submit:
            service.require_rework_primary(task, row)
            service.require_review_recipient(task, row)
        needs_claim = not row['assignee_id']
        if needs_claim:
            row = service.action(ident,'claim',{'expected_version':row['version']})
        if row['status']=='todo':
            row = service.action(ident,'start',{'expected_version':row['version']})
        if submit:
            if len(set(data.file_ids))!=len(data.file_ids):
                raise AppError('VALIDATION_ERROR','产出文件列表不能重复',422)
            if needs_claim:
                _bind_personal_outputs(service, task, data.file_ids)
            service.action(ident,'submit',{**data.model_dump(exclude={'request_id'}),'expected_version':row['version']})
        return ident

    # 普通送验沿用旧请求摘要，升级前的 request_id 仍能安全重试。
    payload=data.model_dump()
    if payload.get('record_for') is None:
        payload.pop('record_for',None)
    return _one_task(service, 'submit_own' if submit else 'claim_start', {'id':ident, **payload}, perform)
