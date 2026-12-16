"""收件箱由当前授权任务重算，已读和稍后不推动工作流。"""
from collections import Counter
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from urllib.parse import urlencode
from zoneinfo import ZoneInfo
from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert
from task_center.core.errors import AppError
from task_center.integrations.records import Notification
from task_center.models import ARCHIVED_DELIVERY, Delivery, Task, TaskDependency
from task_center.records03 import InboxState, Rule, RuleRun
from task_center.services import TaskService


def preferences(db, actor):
    state = db.get(InboxState, (actor.id, 'preferences'))
    return state.value if state else dict(push=False, quiet_start=22, quiet_end=8, following=[], muted=[])


def save_state(db, actor, key, value):
    db.execute(insert(InboxState).values(user_id=actor.id, key=key, value=value)
               .on_conflict_do_update(index_elements=['user_id', 'key'], set_={'value': value}))
    db.commit()
    db.expire_all()


def _items(db, actor, project_id=None, task_types=None):
    from task_center.execution_status import public_execution_status
    service = TaskService(db, actor)
    if task_types == [] or project_id == []:
        return []
    if isinstance(project_id, str) and not service.project_access(project_id):
        raise AppError('FORBIDDEN', '无权查看该项目', 403)
    tasks = {t['id']: t for t in service.list_tasks({'project_id': project_id, 'type': task_types})
             if t['status'] not in ('draft', 'accepted', 'cancelled')}
    states = dict(db.execute(select(InboxState.key, InboxState.value).where(
        InboxState.user_id == actor.id)).all())
    uncertain = {}
    for task_id, ident, at in db.execute(select(Notification.task_id, Notification.id, Notification.created_at).where(
            Notification.task_id.in_(tasks), Notification.recipient_user_id == actor.id,
            Notification.status.in_(['uncertain', 'unknown']))):
        uncertain.setdefault(task_id, []).append((ident, at))
    channels = {}
    alerts = {}
    for run in db.scalars(select(RuleRun).join(Rule, Rule.id == RuleRun.rule_id).where(
            Rule.owner == actor.id, RuleRun.status.in_(['reminded', 'unknown', 'sending', 'sent', 'deferred', 'failed', 'verified']))
            .order_by(RuleRun.created_at)):
        for key, version in run.tasks.items():
            if key in tasks and tasks[key]['version'] == version:
                if run.status in ('unknown', 'sending'):
                    channels.setdefault(key, []).append((run.id, run.created_at))
                else:
                    alerts[key] = run
    clock = datetime.now(UTC)
    today = clock.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat()
    execution = public_execution_status(db, tasks, actor)
    # 只取受阻的本方任务 ID，前置任务可能对当前成员不可见。
    blocked = set(db.scalars(select(TaskDependency.task_id)
        .join(Task, Task.id == TaskDependency.depends_on_id)
        .where(TaskDependency.task_id.in_(tasks), Task.status != 'accepted')))
    from task_center.execution_records import FlowNode
    from task_center.orchestration import guard_transition
    flow_ids = set(db.scalars(select(FlowNode.task_id).where(FlowNode.task_id.in_(tasks))))
    results = []
    for key, task in tasks.items():
        def add(kind, action, source='task', event=None, *, deliveries=None, sources=None):
            ident = f"{key}:{kind}:{task['version']}"
            if event:
                ident += ':' + event.id
            if deliveries:
                ident += ':' + sha256(repr(sorted(deliveries)).encode()).hexdigest()[:20]
            value = states.get(ident, {})
            results.append(dict(id=ident, task_id=key, number=task['number'], title=task['title'],
                                version=task['version'], kind=kind, source=source, next_action=action,
                                sources=sources or [source],
                                updated_at=max(at for _, at in deliveries) if deliveries else (
                                    event.created_at if event else task['updated_at']),
                                read=value.get('read', False), later=value.get('until', '') > clock.isoformat(),
                                url='/tasks/' + key))
        mail, channel = uncertain.get(key, []), channels.get(key, [])
        if mail or channel:
            sources = [source for source, rows in [('mail', mail), ('channel', channel)] if rows]
            add('unknown', 'verify', sources[0], deliveries=mail + channel, sources=sources)
        if key in alerts:
            add('reminder', 'open', 'rule', alerts[key])
        if key in states.get('preferences', {}).get('following', []):
            add('following', 'open')
        if task['project_status'] == 'paused' or task['status'] == 'paused':
            continue
        mine = actor.id in [task['assignee_id'], *task['collaborator_ids']]
        reviewing = task['status'] == 'pending_review'
        reviewer = actor.id in [task['acceptor_id'], *task['owner_ids']] and 'accept' in task['allowed_actions']
        waiting = task['status'] == 'todo' and key in blocked
        if key in flow_ids and (mine or reviewer):
            # 与人工入口共用 guard_transition → orchestration.ready，含重新送验后的汇合判断。
            transition = 'accept' if reviewing else ('start' if task['status'] == 'todo' else 'submit')
            try:
                guard_transition(db, db.get(Task, key), transition, actor)
            except AppError:
                waiting = True
        if reviewing:
            if reviewer and not waiting:
                add('review', 'review')
            continue
        if (waiting or task['blocked_reason']) and (mine or actor.id in task['owner_ids']):
            add('blocked', 'help')
        if not mine or waiting or task['blocked_reason']:
            continue
        if task['returned_for_changes']:
            add('returned', 'submit')
        elif task['status'] == 'todo' and 'start' in task['allowed_actions']:
            add('assigned', 'start')
        if task['due_date'] and task['due_date'] <= today:
            add('due', 'open')
        if datetime.fromisoformat(task['updated_at']).astimezone(UTC) < clock - timedelta(days=7):
            add('stale', 'progress')
        if execution.get(key, {}).get('state') == 'failed':
            add('failed', 'verify', 'execution')
        if task['agent_execution_reason'] == 'ai_confirmation_required' and 'set_ai_execution' in task['allowed_actions']:
            add('authorization', 'verify')
    # 仅对通过任务授权、验收人和流程判断的消息定位最新版。旧台账归档不算送验。
    reviews = {row['task_id']:row for row in results if row['kind']=='review'}
    if reviews:
        latest = (select(Delivery.task_id, func.max(Delivery.version).label('version'))
                  .where(Delivery.task_id.in_(reviews)).group_by(Delivery.task_id).subquery())
        versions = (select(Delivery.task_id, Delivery.id, Delivery.version)
                    .join(latest, (Delivery.task_id==latest.c.task_id) & (Delivery.version==latest.c.version))
                    .where(Delivery.summary != ARCHIVED_DELIVERY))
        for key, delivery_id, version in db.execute(versions):
            row = reviews[key]
            row.update(delivery_id=delivery_id, delivery_version=version,
                       url=row['url'] + '?' + urlencode({'delivery':delivery_id}))
    return sorted(results, key=lambda row: (row['updated_at'], row['id']), reverse=True)


def get_notifications(db, actor, cursor=None, filter='all', limit=50, *, project_id=None, task_types=None,
                      notification_id=None, cursor_owner=None, group_tasks=False):
    rows = _items(db, actor, project_id, task_types)
    if notification_id:
        row = next((r for r in rows if r['id'] == notification_id), None)
        if not row:
            raise AppError('STALE_NOTIFICATION', '消息已失效，请刷新', 409)
        return dict(items=[row], total=1, next_cursor=None)
    if filter == 'later':
        rows = [r for r in rows if r['later']]
    else:
        rows = [r for r in rows if not r['later'] and (
            filter == 'all' or filter == r['kind'] or (filter == 'unread' and not r['read']))]
    # Web groups messages before paging, keeping per-message actions and the original MCP limit.
    scope = (actor.id, cursor_owner, project_id, task_types, filter, rows)
    digest = sha256(repr(('task_groups', scope) if group_tasks else scope).encode()).hexdigest()[:20]
    offset = 0
    if cursor is not None:
        key, _, index = cursor.partition('.')
        if key != digest or not index.isascii() or not index.isdigit() or len(index) > 9:
            raise AppError('CURSOR_EXPIRED', '列表已变更，请刷新', 409)
        offset = int(index)
    end = offset + limit
    summary = dict(tasks=len({r['task_id'] for r in rows if r.get('task_id')}), unread=sum(not r['read'] for r in rows),
                   by_kind=dict(Counter(r['kind'] for r in rows)))
    count = len(rows)
    if group_tasks:
        groups = {}
        for row in rows:
            group = ('task', row['task_id']) if row.get('task_id') else ('message', row['id'])
            groups.setdefault(group, []).append(row)
        count = len(groups)
        items = [item for group in list(groups.values())[offset:end] for item in group]
    else:
        items = rows[offset:end]
    return dict(items=items, total=len(rows), summary=summary, next_cursor=f'{digest}.{end}' if end < count else None)


def mark(db, actor, ident, action):
    TaskService(db, actor).write_lock()
    item = next((row for row in _items(db, actor) if row['id'] == ident), None)
    if not item:
        raise AppError('STALE_NOTIFICATION', '消息已失效，请刷新', 409)
    if action == 'open':
        return item
    previous = db.get(InboxState, (actor.id, ident))
    value = dict(previous.value) if previous else {}
    if action == 'read':
        value['read'] = True
    elif action in ('later', 'restore'):
        value['until'] = (datetime.now(UTC) + timedelta(hours=1)).isoformat() if action == 'later' else ''
    else:
        raise AppError('VALIDATION_ERROR', '消息操作无效')
    save_state(db, actor, ident, value)
    return {'ok': True}
