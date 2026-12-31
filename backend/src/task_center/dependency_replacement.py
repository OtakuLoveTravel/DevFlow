"""发布后仅允许主管逐条替换已终止的普通前置，沿用原任务版本和幂等回执。"""
from pydantic import Field
from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.dependency_rules import can_confirm, invalid_sources
from task_center.execution_records import FlowNode
from task_center.models import AuditEvent, Project, Task, TaskDependency, TaskLink
from task_center.orchestration import guard_transition
from task_center.personal_work import PersonalRequest, reserved_tasks
from task_center.services import TaskService, recycled
from task_center.task_testing import _round
from task_center.today_plan import once


class Replacement(PersonalRequest):
    expected_version: int = Field(gt=0)
    old_dependency_id: str = Field(min_length=1, max_length=128)
    new_dependency_id: str = Field(min_length=1, max_length=128)
    replacement_version: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=1000)


def _ordinary(db, task):
    link = db.get(TaskLink, task.id)
    return not (link and link.stage) and not db.get(FlowNode, task.id)


def describe_replacements(service, task, data):
    if (not data.get('dependency_ids') or data.get('has_hidden_dependencies')
            or not can_confirm(service, task)):
        return
    if (task.status in ('todo','in_progress') and data['project_status']=='active'
            and not data.get('execution_reserved') and not data.get('assignment_blocked')
            and any(p['status']=='cancelled' for p in data.get('dependency_tasks', ()))
            and _ordinary(service.db, task)):
        data['can_replace_dependency'] = True
    # 动态对一般成员可见。仅在有权看新旧来源时从审计记录构建主管明细。
    rows = service.db.scalars(select(AuditEvent).where(
        AuditEvent.action == 'task.dependency_replaced',
        AuditEvent.details['task_id'].as_string() == task.id).order_by(AuditEvent.created_at.desc()))
    history = []
    for event in rows:
        info = event.details
        old, new = (service.db.get(Task,info[key]) for key in ('old_dependency_id','new_dependency_id'))
        if all(p and p.project_id==task.project_id and not recycled(p) and service.can_access(p)
               for p in (old,new)):
            history.append(dict(old_number=old.number, new_number=new.number, reason=info['reason'],
                                created_at=event.created_at, actor_id=event.actor_id))
    if history:
        data['dependency_replacements'] = history


def replace(db, actor, ident, data: Replacement):
    service = TaskService(db, actor)
    service.write_lock()
    task = service._load(ident)
    db.refresh(task)
    if not can_confirm(service, task):
        raise AppError('FORBIDDEN','请由项目主管核对全部前置后操作',403)
    edges = list(db.scalars(select(TaskDependency).where(TaskDependency.task_id == ident)))
    current = {e.depends_on_id:e for e in edges}
    parents = {p.id:p for p in db.scalars(select(Task).where(Task.id.in_(current)))}
    if len(parents)!=len(edges) or any(p.project_id!=task.project_id or recycled(p)
            or not service.can_access(p) for p in parents.values()):
        raise AppError('FORBIDDEN','请由项目主管核对全部前置后操作',403)

    def perform():
        if db.scalar(select(Project.status).where(Project.id==task.project_id)) != 'active':
            raise AppError('PROJECT_PAUSED','项目暂停中',409)
        if task.version != data.expected_version:
            raise AppError('VERSION_CONFLICT','任务已被更新，请刷新后重试',409)
        if task.status not in ('todo','in_progress') or not _ordinary(db, task) or task.recorded_by_self:
            raise AppError('INVALID_TRANSITION','仅可替换待开始或进行中的普通任务前置，待验收请先退回',409)
        service._require_assignee(task, task.assignee_id)
        if reserved_tasks(db,[ident]):
            raise AppError('HANDOFF_BLOCKED','请先核实停机并解除执行占用',409)
        guard_transition(db,task,'reassign',actor)
        old = parents.get(data.old_dependency_id)
        if not old or old.status != 'cancelled' or data.new_dependency_id in current:
            raise AppError('VALIDATION_ERROR','请选择一项已终止前置和一项不同的替代任务')
        new = service._load(data.new_dependency_id)
        if new.project_id != task.project_id or recycled(new) or new.status in ('draft','cancelled'):
            raise AppError('VALIDATION_ERROR','替代项须为同项目已发布且未终止的任务')
        if new.version != data.replacement_version:
            raise AppError('VERSION_CONFLICT','替代任务已变更，请重新核对',409)
        service.validate_dependency(task,new)
        if new.id in invalid_sources(db,[new]):
            raise AppError('DEPENDENCY_BLOCKED','前置轮次已失效，请从最新一轮交接',409)

        edge = current[old.id]
        service._mutate(task,data.expected_version,dict(ai_execution_confirmed=False,
                                                      ai_confirmed_by=None,ai_confirmed_at=None))
        edge.depends_on_id = new.id
        if edge.source_round is not None:
            edge.source_round = _round(new) if new.status=='accepted' else ''
        db.flush()
        db.add(AuditEvent(actor_id=actor.id,action='task.dependency_replaced',details=dict(
            task_id=task.id, old_dependency_id=old.id, old_version=old.version, new_dependency_id=new.id,
            replacement_version=new.version, previous_version=data.expected_version, version=task.version,
            reason=data.reason, follows_round=edge.source_round is not None)))
        service._event(task,'replace_dependency',dict(version=task.version,ai_confirmation_revoked=True))
        service._notify(task,'replace_dependency')
        return {'ids':[ident]}

    once(db,actor,'replace_dependency',{'task_id':ident, **data.model_dump()},perform)
    return service.get_task(ident,include_prerequisites=True)
