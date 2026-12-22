"""从已验收的任务派发独立工单。仅共享标题和验收标准，不改变原单授权。"""
from sqlalchemy import or_, select

from task_center.core.errors import AppError
from task_center.models import ProjectMember, Task, TaskLink, User
from task_center.services import TaskService, recycled


def _round(task):
    return task.accepted_at or task.completed_at or 'legacy'


def dispatch_index(db, tasks):
    """批量判定来源和验收轮次，不给主列表引入逐行查询。"""
    rounds = {task.id: _round(task) for task in tasks if task.status == 'accepted'}
    tickets, children = {}, set()
    if rounds:
        links = select(TaskLink, Task.status).join(Task, Task.id == TaskLink.task_id).where(
            TaskLink.test_round.is_not(None),
            or_(TaskLink.source_task_id.in_(list(rounds)), TaskLink.task_id.in_(list(rounds))))
        for link, status in db.execute(links):
            children.add(link.task_id)
            if status != 'cancelled' and link.test_round == rounds.get(link.source_task_id):
                tickets[link.source_task_id] = link.task_id
    return tickets, children


def eligible(service, task, collaborator_ids=None):
    actor = service.actor
    return (task.status == 'accepted' and not actor.agent_id and actor.role != 'viewer'
            and not recycled(task) and service.can_create_tasks(task.project_id)
            and (actor.id in (task.assignee_id, task.acceptor_id, task.created_by)
                 or service.manages(task) or (service.can_access(task, True) if collaborator_ids is None
                                              else actor.id in collaborator_ids)))


def dispatch(db, actor, ident, data):
    if actor.agent_id or actor.role == 'viewer' or db.info.get('draft_write_source'):
        raise AppError('FORBIDDEN', '无权派发测试工单', 403)
    if set(data) - {'expected_version', 'assignee_id', 'due_date'} or type(data.get('expected_version')) is not int:
        raise AppError('VALIDATION_ERROR', '请提供原任务版本和有效的测试安排', 422)
    service = TaskService(db, actor)
    service.write_lock()
    source = service._load(ident)
    db.refresh(source)
    if source.version != data['expected_version']:
        raise AppError('VERSION_CONFLICT', '原任务已变更，请刷新后再派发', 409)
    tickets, children = dispatch_index(db, [source])
    if source.status != 'accepted' or source.id in children:
        raise AppError('INVALID_TRANSITION', '只能从已完成的原任务派发测试工单', 409)
    if not eligible(service, source):
        raise AppError('FORBIDDEN', '无权派发测试工单', 403)
    # 同轮只派一次，已取消可重新派发。重复请求也要按当前权限过滤返回值。
    if source.id in tickets:
        ticket = db.get(Task, tickets[source.id])
        if not service.can_access(ticket):
            raise AppError('CONFLICT', '本次验收已派发测试工单', 409)
        return {'ticket': service.task_dict(ticket), 'reused': True}
    tester = data.get('assignee_id')
    if tester is not None and (not isinstance(tester, str) or not db.scalar(
            select(ProjectMember.id).join(User, ProjectMember.user_id == User.id).where(
                ProjectMember.project_id == source.project_id, User.id == tester, User.role != 'viewer'))):
        raise AppError('VALIDATION_ERROR', '请选择有执行权限的项目成员', 422)
    due = data.get('due_date')
    if due is not None and (not isinstance(due, str) or len(due) != 10):
        raise AppError('VALIDATION_ERROR', '请填写有效的测试截止日期', 422)
    result = '列出测试范围、结果及未通过项的复现步骤'
    draft = dict(
        title=('测试：' + source.title)[:300], type='ticket', related_task_id=source.id,
        project_id=source.project_id, owner_team_id=source.owner_team_id, customer_id=source.customer_id,
        milestone_id=source.milestone_id, priority=source.priority, execution_mode=source.execution_mode,
        assignee_id=tester, acceptor_id=actor.id, due_date=due,
        description='按验收标准验证交付结果，并记录发现的问题。',
        acceptance_criteria=source.acceptance_criteria or '验证主要功能和异常场景，提交可复核的测试结果。',
        deliverable=result, fields={'channel': '测试', 'expected_reply': result})
    previous = db.info.get('defer_commit', False)
    try:
        db.info['defer_commit'] = True
        created = service.create_task(draft)
        db.get(TaskLink, created['id']).test_round = _round(source)
        ticket = service.action(created['id'], 'publish', {'expected_version': created['version']})
        service._event(source, 'dispatch_test')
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
