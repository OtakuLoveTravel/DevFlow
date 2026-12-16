"""按授权任务计算当前风险。as_of 是排期比较日，不重建历史状态。"""
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from statistics import median

from sqlalchemy import inspect, select

from task_center.integrations.activity_store import Activity, RiskSetting
from task_center.integrations.evidence import manager, period, visible
from task_center.integrations.reporting import SHANGHAI, in_period
from task_center.models import Project, TaskEvent, User, now

RULES = ('blocked', 'overdue', 'failure', 'backlog', 'overload', 'due')


def stamp(value):
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def ratio(numerator, denominator):
    return dict(n=len(numerator), total=len(denominator), value=round(100*len(numerator)/len(denominator), 1)
                if denominator else None, sources=sorted(denominator), matched=sorted(numerator))


def duration(samples):
    return dict(total=len(samples), value=round(median(samples.values()), 1) if samples else None,
                sources=sorted(samples))


def risks(db, actor, project, day, credential=None):
    tasks = visible(db, actor, project, credential)
    paused = db.get(Project, project).status == 'paused'
    manage = manager(db, actor, project) and (not credential or 'tasks:manage' in credential.scopes)
    complete = bool(manage and not (credential and credential.task_types))
    settings = {r.key for r in db.scalars(select(RiskSetting).filter_by(project_id=project, disabled=True))}
    start, end = period(day, 'week')
    stop = datetime.combine(day + timedelta(days=1), datetime.min.time(), SHANGHAI)
    cutoff = min(stop, datetime.now(UTC))
    events = defaultdict(list)
    for event in db.scalars(select(TaskEvent).where(TaskEvent.task_id.in_(tasks.keys())).order_by(TaskEvent.created_at, TaskEvent.id)):
        if stamp(event.created_at) < stop:
            events[event.task_id].append(event)
    attempts = {}
    if inspect(db.connection()).has_table('execution_step_events'):
        from task_center.execution_records import StepEvent
        for step in db.scalars(select(StepEvent).where(StepEvent.task_id.in_(tasks.keys())).order_by(StepEvent.occurred_at, StepEvent.cursor)):
            if stamp(step.occurred_at) < stop:
                attempts[step.task_id, step.attempt_id] = step
    batches = defaultdict(list)
    for step in sorted(attempts.values(), key=lambda row:(row.occurred_at,row.cursor)):
        batches[step.task_id].append(step)
    ci = defaultdict(list)
    for event in db.scalars(select(Activity).where(Activity.project_id==project, Activity.task_id.in_(tasks.keys()),
            Activity.kind=='ci', Activity.outcome.in_(['failed','succeeded']),
            Activity.occurred_at < stop.astimezone(UTC).isoformat()).order_by(Activity.occurred_at, Activity.id)):
        ci[event.task_id].append(event)
    rows, load = [], defaultdict(list)
    due, met, reviewed, first, returned, accepted = set(), set(), set(), set(), set(), set()
    cycle, wait, blocked, active = {}, {}, {}, set()
    def flag(task, rule, at, basis, owner=None, source='task_record'):
        if rule in settings:
            return
        user = db.get(User, owner) if owner else None
        rows.append(dict(rule=rule, source=source, task_id=task.id, version=task.version, number=task.number, title=task.title,
                         at=at, updated_at=task.updated_at, basis=basis, owner=user.name if user else None,
                         dismissed=f'{rule}:{task.id}:{task.version}' in settings))
    for key, task in tasks.items():
        if paused or task.status == 'paused' or stamp(task.created_at) >= stop:
            continue
        active.add(key)
        history = events[key]
        reviews = [x for x in history if x.action in ('accept','reject','return_accepted')]
        if reviews:
            reviewed.add(key)
            if reviews[0].action == 'accept':
                first.add(key)
            if any(x.action != 'accept' for x in reviews):
                returned.add(key)
        completed = task.accepted_at or task.completed_at
        if task.due_date and task.due_date <= str(day):
            due.add(key)
            if completed and in_period(completed, end=str(date_after(task.due_date))):
                met.add(key)
        published = next((x for x in history if x.action == 'publish'), None)
        if task.accepted_at and stamp(task.accepted_at) < stop:
            accepted.add(key)
            if published and stamp(task.accepted_at) >= stamp(published.created_at):
                cycle[key] = (stamp(task.accepted_at)-stamp(published.created_at)).total_seconds()/3600
        if task.status == 'accepted':
            continue
        if task.blocked_reason:
            flag(task, 'blocked', None, task.blocked_reason, task.assignee_id)
        if task.due_date and task.due_date <= str(day + timedelta(days=3)):
            flag(task, 'overdue' if task.due_date < str(day) else 'due', task.due_date, task.due_date, task.assignee_id)
        failures = [s for s in batches[key] if s.kind in ('failed','succeeded')]
        if len(ci[key]) >= 2 and all(x.outcome=='failed' for x in ci[key][-2:]):
            flag(task, 'failure', ci[key][-1].occurred_at, 'CI × 2', task.assignee_id, 'ci')
        elif len(failures) >= 2 and all(s.kind == 'failed' for s in failures[-2:]):
            flag(task, 'failure', failures[-1].occurred_at, 2, task.assignee_id, 'execution_attempt')
        elif len(reviews) >= 2 and all(x.action != 'accept' for x in reviews[-2:]):
            flag(task, 'failure', reviews[-1].created_at, 2, task.assignee_id, 'task_review')
        if task.status == 'pending_review':
            sent = next((x for x in reversed(history) if x.action=='submit'), None)
            if sent and stamp(sent.created_at) <= cutoff:
                wait[key] = (cutoff-stamp(sent.created_at)).total_seconds()/3600
                if wait[key] >= 24:
                    flag(task, 'backlog', sent.created_at, round(wait[key],1), task.acceptor_id, 'submit')
        elif task.assignee_id and task.due_date and str(start) <= task.due_date < str(end):
            load[task.assignee_id].append(task)
    for user_id, group in load.items():
        capacity = db.get(User, user_id).weekly_capacity
        minutes = sum(t.estimated_minutes or 0 for t in group)
        if capacity and minutes > capacity:
            task = min(group, key=lambda t:(t.due_date,t.number))
            flag(task, 'overload', str(start), dict(minutes=minutes, capacity=capacity,
                 tasks=[t.number for t in group]), user_id, 'weekly_capacity')
    rows.sort(key=lambda r:(r['dismissed'], RULES.index(r['rule']), r['at'] or '', r['number']))
    cases, intervention, opened = set(), set(), {}
    markers = select(Activity).where(Activity.project_id==project, Activity.task_id.in_(active),
        Activity.kind.in_(['case','block','unblock','intervention']),
        Activity.occurred_at < cutoff.astimezone(UTC).isoformat()).order_by(Activity.occurred_at, Activity.id)
    for marker in db.scalars(markers):
        key = marker.task_id
        if marker.kind == 'case':
            cases.add(key)
        elif marker.kind == 'intervention':
            intervention.add((key, marker.evidence_ref))
        elif marker.kind == 'block':
            opened.setdefault(key, stamp(marker.occurred_at))
        elif key in opened:
            blocked[key] = blocked.get(key, 0) + (stamp(marker.occurred_at)-opened.pop(key)).total_seconds()/3600
    for key, since in opened.items():
        if tasks[key].blocked_reason:
            blocked[key] = blocked.get(key, 0) + (cutoff-since).total_seconds()/3600
    authorized = {k:v for k,v in attempts.items() if k[0] in active}
    success = {k for k,v in authorized.items() if v.kind=='succeeded'}
    intervention.intersection_update(authorized)
    def batch_ratio(keys):
        metric = ratio(keys, authorized)
        metric.update(sources=sorted({k[0] for k in authorized}), matched=sorted({k[0] for k in keys}))
        return metric
    metrics = dict(on_time=ratio(met,due), first_pass=ratio(first,reviewed), rework=ratio(returned,reviewed),
                   cycle_hours=duration(cycle), waiting_hours=duration(wait), blocked_hours=duration(blocked),
                   ai_completed=batch_ratio(success), intervention=batch_ratio(intervention),
                   case_reuse=ratio(cases,active))
    planned = {k for k in active if tasks[k].due_date and str(start)<=tasks[k].due_date<str(end)}
    day_planned = sorted(k for k in active if tasks[k].due_date == str(day))
    day_complete = sorted(k for k in accepted if stamp(tasks[k].accepted_at).astimezone(SHANGHAI).date() == day)
    return dict(day_planned=day_planned, day_complete=day_complete, week_planned=sorted(planned), week_complete=sorted(accepted.intersection(planned)), as_of=str(day), updated_at=now(), paused=paused, complete=complete, rules=RULES,
                disabled=sorted(settings.intersection(RULES)), manage=bool(manage), items=rows,
                tasks={k:tasks[k].number for k in sorted(active)}, metrics=metrics, accepted=len(accepted),
                missing_estimates=sum(not tasks[k].estimated_minutes for k in active),
                start=min((tasks[k].created_at[:10] for k in active), default=None))


def date_after(value):
    return datetime.fromisoformat(value).date() + timedelta(days=1)
