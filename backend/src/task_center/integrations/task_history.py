"""按当前已授权的任务和变更记录，还原业务截止时点前的可证状态。"""
from datetime import UTC, datetime
from types import SimpleNamespace


def stamp(value):
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def task_at_cutoff(task, history, later, stop):
    """Read prior states without mutating the current ORM task or replaying commands."""
    if stamp(task.created_at) >= stop or any(event.action=='publish' for event in later):
        return None
    accepted_later = task.accepted_at and stamp(task.accepted_at) >= stop
    if not later and not accepted_later:
        return task
    row = SimpleNamespace(**{key:getattr(task,key) for key in (
        'id','number','title','status','version','created_at','updated_at','accepted_at','completed_at',
        'assignee_id','acceptor_id','estimated_minutes','progress','start_date','due_date','blocked_until','blocked_reason')})
    row.updated_at = history[-1].created_at if history else row.created_at
    # 逆向恢复日期、归属及验收结论。较老记录不一定带 office_after。
    for event in reversed(later):
        data = event.details or {}
        for key in ('start_date', 'due_date'):
            if key in (data.get('old_plan') or {}):
                setattr(row, key, data['old_plan'][key])
        if event.action == 'reassign':
            row.assignee_id = data.get('old_assignee_id')
        if event.action == 'claim':
            row.assignee_id = None
        if event.action == 'accept':
            row.accepted_at = row.completed_at = None
        elif event.action == 'return_accepted':
            row.accepted_at = data.get('previous_accepted_at')
            row.completed_at = data.get('previous_completed_at')
    if row.accepted_at and stamp(row.accepted_at) >= stop:
        row.accepted_at = row.completed_at = None
    states = {'publish':'todo','start':'in_progress','pause':'paused','submit':'pending_review',
              'accept':'accepted','reject':'in_progress','return_accepted':'in_progress'}
    phase = None
    blocked = None
    for event in history:
        data = event.details or {}
        after = data.get('office_after') or {}
        phase = after.get('status') or states.get(event.action) or data.get('resumed_to') or phase
        blocked = after.get('blocked',blocked)
        if event.action=='submit' and 'receiver_id' in data:
            row.acceptor_id = data['receiver_id']
        if event.action=='accept':
            row.accepted_at = row.completed_at = row.accepted_at or event.created_at
        elif event.action=='return_accepted':
            row.accepted_at = row.completed_at = None
    if phase:
        row.status = phase
    elif row.accepted_at:
        row.status = 'accepted'
    else:
        prior = {'accept':'pending_review','reject':'pending_review','submit':'in_progress',
                 'start':'todo','resume':'paused','return_accepted':'accepted'}
        transition = next((e.action for e in later if e.action in prior or e.action=='pause'),None)
        if transition or accepted_later:
            row.status = prior.get(transition,'unknown')
    if accepted_later or any(e.action in ('progress','submit','accept','return_accepted','reject') for e in later):
        # 历史只冻结是否受阻，不得把之后填写的原因或预计日期移到当时。
        row.progress = None
        for event in history:
            progress = ((event.details or {}).get('office_after') or {}).get('progress')
            if progress is not None:
                row.progress = progress
            elif event.action in ('accept', 'submit'):
                row.progress = 100
            elif event.action in ('reject', 'return_accepted'):
                row.progress = 90 if phase == 'in_progress' else None
            elif event.action == 'progress':
                row.progress = (event.details or {}).get('progress')
        row.blocked_reason = 'historical_blocked' if blocked else None
        row.blocked_until = None
    return row
