"""主办降权时冻结已经送验的版本。无当时记录的旧单必须先交接。"""
from sqlalchemy import func, select
from task_center.delivery_origin import archived
from task_center.models import Delivery, Task, TaskEvent


def capture_pending(db, actor, primary):
    latest = (select(Delivery.task_id, func.max(Delivery.version).label('version'))
              .join(Task, Task.id == Delivery.task_id)
              .where(Task.assignee_id == primary, Task.status.in_(('pending_review','paused')))
              .group_by(Delivery.task_id).subquery())
    rows = db.execute(select(Task, Delivery).join(Delivery, Delivery.task_id==Task.id)
                      .join(latest, (Delivery.task_id==latest.c.task_id) & (Delivery.version==latest.c.version)))
    for task, delivery in rows:
        if task.status == 'paused' and (task.fields or {}).get('_paused_from') != 'pending_review':
            continue
        if archived(delivery):
            continue
        db.add(TaskEvent(task_id=task.id, actor_id=actor.id, action='handover_checkpoint',
                         details=dict(assignee_id=primary, delivery_id=delivery.id, version=delivery.version)))


def evidence(db, ids):
    if not ids:
        return {}
    result = {}
    events = select(TaskEvent).where(TaskEvent.task_id.in_(ids), TaskEvent.action.in_(
        ('handover_checkpoint','retain_delivery'))).order_by(TaskEvent.created_at.desc(),TaskEvent.id.desc())
    for event in db.scalars(events):
        result.setdefault(event.task_id, {}).setdefault(event.action, event)
    return result


def state(task, events):
    checkpoint = events.get('handover_checkpoint')
    if not checkpoint or checkpoint.details['assignee_id'] != task.assignee_id:
        return None, False
    confirmation = events.get('retain_delivery')
    valid = bool(confirmation and confirmation.details['checkpoint_id'] == checkpoint.id
                 and confirmation.details['confirmed_version'] == task.version)
    return checkpoint, valid
