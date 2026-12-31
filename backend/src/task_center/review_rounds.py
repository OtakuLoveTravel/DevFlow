"""待审提醒按接收人和真实交付保存轮次。仅业务写事务更新，查询不推进轮次。"""
from collections import defaultdict
from hashlib import sha256

from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert

from task_center.core.security import principal_for_user
from task_center.execution_records import FlowNode
from task_center.models import (Delivery, Project, ProjectMember, Task, TaskCollaborator, TaskDependency,
                                TaskEvent, TaskLink, TaskOwner, User, now, uid)
from task_center.records03 import InboxState

PREFIX = 'review-route:'


def named_reviewers(db, ids):
    """收件人只认具名验收人和任务负责人。关闭登录不改变线下分工。"""
    result = defaultdict(set)
    if ids:
        candidates = select(Task.id.label('task_id'), Task.acceptor_id.label('user_id')).where(
            Task.id.in_(ids)).union_all(select(TaskOwner.task_id, TaskOwner.user_id).where(
                TaskOwner.task_id.in_(ids))).subquery()
        rows = (select(Task.id, User.id).join(candidates, candidates.c.task_id == Task.id)
                .join(User, User.id == candidates.c.user_id)
                .outerjoin(ProjectMember, (ProjectMember.project_id == Task.project_id) &
                           (ProjectMember.user_id == User.id))
                .where(User.role != 'viewer', (User.role == 'admin') | ProjectMember.id.is_not(None)))
        for task, user in db.execute(rows):
            result[task].add(user)
    return result


def legacy_stamps(db, ids):
    """仅兼容升级前的已读及稍后键。已跟踪交付不随第二个退回事件重置。"""
    if not ids:
        return {}
    rows = (select(TaskDependency.task_id, func.max(TaskEvent.created_at))
            .join(TaskEvent, TaskEvent.task_id == TaskDependency.depends_on_id)
            .where(TaskDependency.task_id.in_(ids), TaskEvent.action == 'return_accepted')
            .group_by(TaskDependency.task_id))
    return {key: ':' + sha256(stamp.encode()).hexdigest()[:20] for key, stamp in db.execute(rows)}


def for_member(db, user_id):
    owned = select(TaskOwner.task_id).where(TaskOwner.user_id == user_id)
    # 历史单没有主办时，可执行协作人的人数跨过零也会切换可验收状态。
    shared = select(TaskCollaborator.task_id).where(TaskCollaborator.user_id == user_id)
    projects = select(ProjectMember.project_id).where(ProjectMember.user_id == user_id,
                                                       ProjectMember.role == 'manager')
    return watch(db, (Task.assignee_id == user_id) | (Task.acceptor_id == user_id) |
                 (Task.assignee_id.is_(None) & Task.id.in_(shared)) |
                 Task.id.in_(owned) | Task.project_id.in_(projects))


def downstream(db, source):
    # 阶段交接与严格关系会跨层传递。普通依赖仍由业务规则判断是否真的受阻。
    seen, level = {source}, {source}
    while level:
        edges = select(TaskDependency.task_id).where(TaskDependency.depends_on_id.in_(level)).union_all(
            select(TaskLink.task_id).where(TaskLink.stage.is_not(None), TaskLink.source_task_id.in_(level)))
        level = set(db.scalars(edges)) - seen
        seen.update(level)
    root = select(FlowNode.root_id).where(FlowNode.task_id == source)
    seen.update(db.scalars(select(FlowNode.task_id).where(FlowNode.root_id.in_(root))))
    seen.discard(source)
    return seen


def for_action(db, task, action):
    ids = downstream(db, task.id) if action in (
        'accept','reject','return_accepted','submit','discard_task','restore_task','pause','resume','cancel') else set()
    if task.status == 'pending_review':
        ids.add(task.id)
    watched = watch(db, Task.id.in_(ids)) if ids else set()
    if action == 'submit' or (action == 'resume' and (task.fields or {}).get('_paused_from') == 'pending_review'):
        watched.add(task.id)
    return watched


def watch(db, scope):
    """旧单第一次发生相关变更时，在变更前承接原键。已有指针的任务无需重建。"""
    tracked = select(InboxState.key).where(InboxState.key == PREFIX + Task.id).exists()
    rows = dict(db.execute(select(Task.id, tracked).where(Task.status == 'pending_review',scope)).all())
    initial = {key for key, present in rows.items() if not present}
    if initial:
        refresh(db, initial, initial=True)
    return set(rows)


def routes(db, tasks):
    # 复用详情的动作守卫，按接收人批量处理，避免读取附件、交付正文和计划。
    from task_center import assignment_review, dependency_rules
    from task_center.services import TaskService
    from task_center.task_testing import dispatch_index
    ids = set(tasks)
    named = named_reviewers(db, ids)
    managers = defaultdict(set)
    fallback = {task.project_id for task in tasks.values() if not named.get(task.id)}
    if fallback:
        for project, user in db.execute(select(ProjectMember.project_id, ProjectMember.user_id).where(
                ProjectMember.project_id.in_(fallback), ProjectMember.role == 'manager')):
            managers[project].add(user)
    targets = defaultdict(list)
    for task in tasks.values():
        for person in named.get(task.id) or managers[task.project_id]:
            targets[person].append(task)
    blocked = dependency_rules.blocked_dependencies(db, ids)
    shared = dict(listed=tasks, projects={t.project_id for t in tasks.values()}, routed_reviews=set(named),
                  dispatch_index=dispatch_index(db, tasks.values()),
                  viewers=set(db.scalars(select(User.id).where(User.role == 'viewer'))),
                  assignment_reviews=assignment_review.evidence(db, ids),
                  review_nodes=set(db.scalars(select(FlowNode.task_id).where(FlowNode.task_id.in_(ids)))))
    for user in db.scalars(select(User).where(User.id.in_(targets), User.role != 'viewer')):
        service = TaskService(db, principal_for_user(user))
        cache = service._task_access_cache([task.id for task in targets[user.id]])
        service._view_cache = {**cache, **shared}
        for task in targets[user.id]:
            facts = dict(project_status='active', agent_executable=False, returned_for_changes=False,
                         collaborator_ids=cache['collaborators'].get(task.id, []),
                         dependency_blocked=task.id in blocked)
            service.apply_action_rules(task, facts)
            if 'reject' in facts['allowed_actions']:
                if task.id not in named or facts.get('needs_coordination'):
                    yield task.id, user.id, 'coordination'
                elif 'accept' in facts['allowed_actions']:
                    yield task.id, user.id, 'review'


def refresh(db, ids, *, initial=False):
    if not ids:
        return
    db.flush()
    # 本人的独立任务会话只维护 opc_submissions，不在团队收件箱建立待审指针。
    from task_center.opc.scope import _LedgerSession
    if isinstance(db, _LedgerSession):
        return
    # 暂停只静默，恢复时按当时全部条件重算。旧交付不自动转给其他接收人。
    tasks = {task.id: task for task in db.scalars(select(Task).join(Project, Project.id == Task.project_id)
             .where(Task.id.in_(ids), Task.status == 'pending_review', Project.status == 'active'))}
    if not tasks:
        return
    latest = (select(Delivery.task_id, func.max(Delivery.version).label('version'))
              .where(Delivery.task_id.in_(tasks)).group_by(Delivery.task_id).subquery())
    deliveries = dict(db.execute(select(Delivery.task_id, Delivery.id).join(
        latest, (Delivery.task_id == latest.c.task_id) & (Delivery.version == latest.c.version))).all())
    previous = {(key[len(PREFIX):], user): value for key, user, value in db.execute(
        select(InboxState.key, InboxState.user_id, InboxState.value)
        .where(InboxState.key.in_([PREFIX + key for key in tasks])))}
    stamps = legacy_stamps(db,tasks) if initial else {}
    updates = []
    ready = set()
    for key, user, kind in routes(db, tasks):
        if kind == 'review' and user == tasks[key].acceptor_id:
            ready.add(key)
        old = previous.pop((key,user), {})
        if old.get('kind') == kind and old.get('delivery') == deliveries.get(key):
            continue
        suffix = stamps.get(key,'') if initial else ':' + uid()
        value = dict(kind=kind, delivery=deliveries.get(key),
                     id=f'{key}:{kind}:{tasks[key].version}{suffix}', at=tasks[key].updated_at if initial else now())
        updates.append(dict(key=PREFIX + key, user_id=user, value=value))
    # 失去接收资格时失效，重新取得后必须使用新键，其他接收人的已读保持不变。
    for (key, user), old in previous.items():
        if old:
            updates.append(dict(key=PREFIX + key, user_id=user, value={}))
    if updates:
        stmt = insert(InboxState)
        db.execute(stmt.on_conflict_do_update(index_elements=['user_id','key'],
                                             set_={'value':stmt.excluded.value}), updates)
    if ready and not initial:
        from task_center.integrations.mail import resume_ready_reviews
        resume_ready_reviews(db, tasks, ready)
