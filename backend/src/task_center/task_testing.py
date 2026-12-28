"""按实际验收轮次交给下一阶段。只继承工作范围，不继承交付材料或授权。"""
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased

from task_center.core.errors import AppError
from task_center.core.security import Principal
from task_center.models import Project, ProjectMember, Task, TaskLink, User
from task_center.services import TaskService, recycled


def _round(task):
    return task.accepted_at or task.completed_at or 'legacy'


LABELS = {'development':'开发', 'test':'测试', 'operations':'运维'}


@dataclass
class DispatchIndex:
    stages: dict[str,str] = field(default_factory=dict)
    tickets: dict[tuple[str,str],str] = field(default_factory=dict)
    stale: set[str] = field(default_factory=set)


def dispatch_index(db: Session, tasks: Iterable[Task]) -> DispatchIndex:
    """按层批量核对上游，不把无权查看的上游编号、内容传给下游。"""
    index = DispatchIndex()
    ids = {t.id for t in tasks}
    pending, seen, parents = ids, set(), {}
    origin = aliased(Task)
    statement = (select(TaskLink, Task.status, origin.status, origin.accepted_at, origin.completed_at)
        .join(Task, Task.id==TaskLink.task_id).join(origin, origin.id==TaskLink.source_task_id)
        .where(TaskLink.stage.is_not(None)))
    while pending:
        # 第一层同时获取已派往的下游，后续只需沿已有来源向上核对。
        scope = TaskLink.task_id.in_(pending)
        if not seen:
            scope = or_(scope, TaskLink.source_task_id.in_(ids))
        seen.update(pending)
        pending = set()
        for link, status, previous, accepted, completed in db.execute(statement.where(scope)):
            parent, child = link.source_task_id, link.task_id
            parents[child] = parent
            index.stages[child] = link.stage
            if previous!='accepted' or (accepted or completed or 'legacy')!=link.source_round:
                index.stale.add(child)
            elif parent in ids and status!='cancelled':
                index.tickets[parent,link.stage] = child
            if parent not in seen and link.stage!='development':
                pending.add(parent)
    for ident in ids & parents.keys():
        current, visited = ident, set()
        while current in parents:
            if current in index.stale or current in visited:
                index.stale.add(ident)
                break
            visited.add(current)
            current = parents[current]
    return index


def guard_stage(db: Session, task: Task) -> None:
    link = db.get(TaskLink, task.id)
    if link and link.stage and task.id in dispatch_index(db,[task]).stale:
        raise AppError('DEPENDENCY_BLOCKED','上游已退回或重新验收，请从最新一轮交接',409)


def next_stages(task: Task, index: DispatchIndex) -> tuple[str, ...]:
    stage = index.stages.get(task.id)
    if task.id in index.stale or stage=='operations':
        return ()
    if stage=='test':
        return ('operations',)
    if not stage and task.type=='requirement':
        # 保留直接派测的旧入口，选定开发路径后只从已验收的开发任务派测。
        if (task.id,'development') in index.tickets:
            return ('development',)
        if (task.id,'test') in index.tickets:
            return ('test',)
        return ('development','test')
    return ('test',)


def describe(service: TaskService, task: Task, data: dict, actions: list[str], index: DispatchIndex) -> None:
    if task.id in index.stages:
        data['workflow_stage'] = index.stages[task.id]
    if task.id in index.stale:
        data.update(stage_stale=True, dependency_blocked=True, agent_executable=False,
                    agent_execution_reason='dependency_blocked')
        actions[:] = [a for a in actions if a not in (
            'start','claim','claim_start','submit','submit_own','accept','resume','release','record_test')]
        if 'set_ai_execution' in actions and not data.get('ai_execution_confirmed'):
            actions.remove('set_ai_execution')
        return
    if data['project_status']!='active' or not eligible(service,task,data['collaborator_ids']):
        return
    for stage in next_stages(task,index):
        child = index.tickets.get((task.id,stage))
        if not child:
            actions.append('dispatch_'+stage)
        else:
            data[stage+'_dispatched'] = True
            if service._view_cache is None and service.can_access(service.db.get(Task,child)):
                data[stage+'_ticket_id'] = child


def eligible(service: TaskService, task: Task, collaborator_ids: list[str] | None = None) -> bool:
    actor = service.actor
    return (task.status == 'accepted' and not task.recorded_by_self and not actor.agent_id and actor.role != 'viewer'
            and not recycled(task) and service.can_create_tasks(task.project_id)
            and (actor.id in (task.assignee_id, task.acceptor_id, task.created_by)
                 or service.manages(task) or (service.can_access(task, True) if collaborator_ids is None
                                              else actor.id in collaborator_ids)))


def dispatch(db: Session, actor: Principal, ident: str, data: dict,
             stage: Literal['development','test','operations']='test') -> dict:
    if actor.agent_id or (actor.delegated_by and stage!='test') or actor.role == 'viewer' or db.info.get('draft_write_source'):
        raise AppError('FORBIDDEN', '请由有权限的项目成员交接任务', 403)
    allowed = {'expected_version', 'assignee_id', 'due_date'}
    if stage=='operations':
        allowed.add('test_passed')
        if data.get('test_passed') is not True:
            raise AppError('VALIDATION_ERROR', '请确认本轮测试通过后再转运维', 422)
    if set(data)-allowed or type(data.get('expected_version')) is not int:
        raise AppError('VALIDATION_ERROR', '请提供原任务版本和有效的交接安排', 422)
    service = TaskService(db, actor)
    service.write_lock()
    source = service._load(ident)
    db.refresh(source)
    if source.version != data['expected_version']:
        raise AppError('VERSION_CONFLICT', '原任务已变更，请刷新后再派发', 409)
    index = dispatch_index(db, [source])
    if source.status!='accepted' or source.recorded_by_self or stage not in next_stages(source,index):
        raise AppError('INVALID_TRANSITION', '请从本轮已验收的上游任务选择下一步', 409)
    if db.get(Project, source.project_id).status!='active':
        raise AppError('PROJECT_PAUSED','项目已暂停，暂不能交接',409)
    if not eligible(service, source):
        raise AppError('FORBIDDEN', '无权交接此任务', 403)
    # 同轮只派一次，已取消可重新派发。重复请求也要按当前权限过滤返回值。
    if (source.id,stage) in index.tickets:
        ticket = db.get(Task, index.tickets[source.id,stage])
        if not service.can_access(ticket):
            raise AppError('CONFLICT', '本次验收已交接给下一阶段', 409)
        return {'ticket': service.task_dict(ticket), 'reused': True}
    assignee = data.get('assignee_id')
    if assignee is not None and (not isinstance(assignee, str) or not db.scalar(
            select(ProjectMember.id).join(User, ProjectMember.user_id == User.id).where(
                ProjectMember.project_id == source.project_id, User.id == assignee, User.role != 'viewer', User.active))):
        raise AppError('VALIDATION_ERROR', '请选择有执行权限的项目成员', 422)
    due = data.get('due_date')
    if due is not None and (not isinstance(due, str) or len(due) != 10):
        raise AppError('VALIDATION_ERROR', '请填写有效的截止日期', 422)
    label = LABELS[stage]
    title = source.title
    if source.id in index.stages:
        title = title.removeprefix(LABELS[index.stages[source.id]]+'：')
    description, result, criteria = {
        'development':('按已确认的需求开发并完成自测。','提交变更说明、自测结果和待确认事项','按需求逐项验证实现结果。'),
        'test':('按验收标准验证交付结果，并记录发现的问题。','列出测试范围、结果及未通过项的复现步骤','验证主要功能和异常场景，提交可复核的测试结果。'),
        'operations':('核对版本、环境、审批和回退方案。此工单不授予上线权限。','提交运维处理记录、验证结果和异常处置情况','核对发布条件并按实际情况登记处理结果。')
    }[stage]
    fields = {'output':result} if stage=='development' else {'channel':label,'expected_reply':result}
    draft = dict(
        title=(label+'：'+title)[:300], type='development' if stage=='development' else 'ticket', related_task_id=source.id,
        project_id=source.project_id, owner_team_id=source.owner_team_id, customer_id=source.customer_id,
        milestone_id=source.milestone_id, priority=source.priority, execution_mode=source.execution_mode,
        assignee_id=assignee, acceptor_id=actor.id, due_date=due, description=description,
        acceptance_criteria=criteria if stage=='operations' else source.acceptance_criteria or criteria,
        deliverable=result, fields=fields)
    previous = db.info.get('defer_commit', False)
    try:
        db.info['defer_commit'] = True
        created = service.create_task(draft)
        link = db.get(TaskLink, created['id'])
        link.stage, link.source_round = stage, _round(source)
        ticket = service.action(created['id'], 'publish', {'expected_version': created['version']})
        service._event(source, 'dispatch_'+stage, {'test_passed':True} if stage=='operations' else {})
        if previous:
            db.flush()
        else:
            db.commit()
        return {'ticket': ticket, 'reused': False}
    except Exception:
        db.rollback()
        raise
    finally:
        db.info['defer_commit'] = previous
