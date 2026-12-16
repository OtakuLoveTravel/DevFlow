"""按数据库提交顺序读取，客户端只将事件作为重新读取当前状态的提示。"""
from hashlib import sha256
from sqlalchemy import String, cast, func, select, union_all
from task_center.integrations.activity_store import Activity
from task_center.core.errors import AppError
from task_center.models import TaskEvent, now
from task_center.records03 import FlowRef
from task_center.services import TaskService


def list_flow_events(db, actor, run_id, cursor=None, limit=50, *, cursor_owner=None, task_types=None):
    if not 1 <= limit <= 200:
        raise AppError('VALIDATION_ERROR', '分页数量须在 1 到 200 之间')
    connection = db.connection()
    if not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql('BEGIN')
    service = TaskService(db, actor)
    if not service.project_access(run_id):
        raise AppError('FORBIDDEN', '无权查看该项目', 403)
    high = db.scalar(select(func.max(FlowRef.seq))) or 0
    tasks = {t['id']: t for t in service.list_tasks({'project_id': run_id, 'type': task_types})
             if t['status'] != 'draft'}
    if task_types == []:
        tasks.clear()
    scope = sha256(repr((actor.id, cursor_owner or actor.agent_id, run_id, task_types)).encode()).hexdigest()[:24]

    def token(seq):
        return f'{scope}.{seq}'

    def snapshot(task):
        return {key: task[key] for key in ('id', 'number', 'title', 'status', 'version', 'updated_at')}

    result = dict(as_of=now(), next_cursor=token(high), has_more=False, items=[],
                  visible_ids=list(tasks))
    if cursor is None:
        return dict(result, snapshot=[snapshot(t) for t in tasks.values()])
    try:
        seq = int(cursor.split('.')[-1])
        if token(seq) != cursor or not 0 <= seq <= high or high - seq > 100000:
            raise ValueError
    except (ValueError, AttributeError):
        raise AppError('CURSOR_EXPIRED', '请重新读取项目快照', 409) from None
    task_query = (select(FlowRef.seq, FlowRef.event_id, TaskEvent.task_id, TaskEvent.action, TaskEvent.created_at)
                  .join(TaskEvent, TaskEvent.id == FlowRef.event_id)
                  .where(TaskEvent.task_id.in_(tasks)))
    # 仅返回当前版本、仍与可见任务关联的活动。不向事件流暴露原文和链接。
    evidence_ids = [key for key, task in tasks.items() if task['status'] != 'cancelled']
    evidence_query = (select(FlowRef.seq, FlowRef.event_id, Activity.task_id,
                             'activity.' + Activity.kind, Activity.occurred_at)
                      .join(Activity, FlowRef.event_id == 'activity:' + Activity.id + ':' + cast(Activity.version, String))
                      .where(Activity.project_id == run_id, Activity.task_id.in_(evidence_ids)))
    events = union_all(task_query, evidence_query).subquery()
    rows = db.execute(select(events).where(events.c.seq > seq, events.c.seq <= high)
                      .order_by(events.c.seq).limit(limit + 1)).all()
    if len(rows) > limit:
        result.update(has_more=True, next_cursor=token(rows[limit - 1][0]))
    for position, ident, task_id, action, at in rows[:limit]:
        result['items'].append(dict(id=ident, seq=position, task_id=task_id,
                                    action=action, at=at, current=snapshot(tasks[task_id])))
    return result
