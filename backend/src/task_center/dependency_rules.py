"""单次批量读取直接前置。展示、提交与设备领取共用同一轮次判断。"""
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import load_only

from task_center.core.errors import AppError
from task_center.submission_gate import submitted_edges
from task_center.models import Task, TaskDependency


@dataclass
class Requirements:
    parents: list[Task] = field(default_factory=list)
    submitted: set[str] = field(default_factory=set)
    strict: set[str] = field(default_factory=set)
    changed: set[str] = field(default_factory=set)

    @property
    def blocked(self):
        return bool(self.strict & self.changed) or any(
            p.status != 'accepted' and p.id not in self.submitted for p in self.parents)


def invalid_sources(db, parents):
    from task_center.task_testing import dispatch_index
    return dispatch_index(db, parents).invalid


def prerequisites(db, ids):
    from task_center.task_testing import _round
    grouped = defaultdict(Requirements)
    if not ids:
        return grouped
    query = (select(TaskDependency.task_id, TaskDependency.source_round, Task)
             .join(Task, Task.id == TaskDependency.depends_on_id)
             .where(TaskDependency.task_id.in_(ids)).options(load_only(
                 Task.id, Task.project_id, Task.owner_team_id, Task.created_by, Task.assignee_id,
                 Task.acceptor_id, Task.status, Task.fields, Task.number, Task.title, Task.type,
                 Task.accepted_at, Task.completed_at))
             .order_by(Task.created_at.desc(), Task.id))
    rows = db.execute(query).all()
    if not rows:
        return grouped
    released = submitted_edges(db, {child for child, _, _ in rows})
    stale = invalid_sources(db, (parent for _, _, parent in rows))
    for child, bound, parent in rows:
        state = grouped[child]
        state.parents.append(parent)
        if bound is None and (child, parent.id) in released:
            state.submitted.add(parent.id)
        if bound is not None:
            state.strict.add(parent.id)
        if parent.id in stale or (bound and (parent.status != 'accepted' or _round(parent) != bound)):
            state.changed.add(parent.id)
    return grouped


def blocked_dependencies(db, ids):
    return {child for child, state in prerequisites(db, ids).items() if state.blocked}


def guard_execution_round(db, task):
    """只拦截失效轮次，普通等待和未绑定的首次验收仍可预排。"""
    from task_center.task_testing import guard_stage
    guard_stage(db, task)
    state = prerequisites(db, [task.id]).get(task.id)
    if state and state.changed & state.strict:
        raise AppError('DEPENDENCY_BLOCKED', '前置轮次已失效，请从最新一轮交接', 409)


def can_confirm(service, task):
    return (service.actor.role != 'viewer' and not service.actor.agent_id and not service.actor.delegated_by
            and not service.db.info.get('draft_write_source') and service.manages_drafts(task))


def bind_on_publish(service, task):
    from task_center.task_testing import _round
    edges = list(service.db.scalars(select(TaskDependency).where(
        TaskDependency.task_id == task.id, TaskDependency.source_round.is_not(None))))
    if not edges:
        return
    if not can_confirm(service, task):
        raise AppError('FORBIDDEN','跟随本轮验收的草稿须由项目主管确认发布',403)
    state = prerequisites(service.db, [task.id])[task.id]
    if state.strict & state.changed:
        raise AppError('DEPENDENCY_BLOCKED','前置轮次已失效，请从最新一轮交接',409)
    parents = {p.id: p for p in state.parents}
    for edge in edges:
        parent = parents[edge.depends_on_id]
        if parent.status == 'cancelled' or not service.can_access(parent):
            raise AppError('DEPENDENCY_BLOCKED','请核对跟随本轮验收的前置任务',409)
        edge.source_round = _round(parent) if parent.status == 'accepted' else ''
