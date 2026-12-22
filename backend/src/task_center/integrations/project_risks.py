"""以当前授权范围为边界，按北京时间业务日末的已知状态计算风险。"""
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import inspect, select

from task_center.integrations.activity_store import Activity, RiskSetting
from task_center.integrations.evidence import manager, period, visible
from task_center.integrations.reporting import SHANGHAI, in_period
from task_center.integrations.task_history import stamp, task_at_cutoff
from task_center.models import Project, TaskEvent, User, now

RULES = ('blocked', 'overdue', 'failure', 'backlog', 'delay', 'due')


def ratio(numerator, denominator):
    return dict(n=len(numerator), total=len(denominator), value=round(100*len(numerator)/len(denominator), 1)
                if denominator else None, sources=sorted(denominator), matched=sorted(numerator))


def pending_dates(history, cutoff):
    """只返回当前阻塞和待验收各自的起点，供风险列表定位。"""
    sent = blocked = previous = None
    for event in history:
        if stamp(event.created_at) >= cutoff:
            continue
        if event.action == 'submit':
            sent = event.created_at
        elif event.action in ('reject','accept','return_accepted'):
            sent = None
        state = ((event.details or {}).get('office_after') or {}).get('blocked')
        if isinstance(state, bool):
            if state and previous is False:
                blocked = event.created_at
            elif not state:
                blocked = None
            previous = state
    return blocked, sent



def risks(db, actor, project, day, credential=None):
    tasks = visible(db, actor, project, credential)
    paused = db.get(Project, project).status == 'paused'
    manage = manager(db, actor, project) and (not credential or 'tasks:manage' in credential.scopes)
    complete = bool(manage and not (credential and credential.task_types))
    settings = {r.key for r in db.scalars(select(RiskSetting).filter_by(project_id=project, disabled=True))}
    start, end = period(day, 'week')
    stop = datetime.combine(day + timedelta(days=1), datetime.min.time(), SHANGHAI)
    observed = datetime.now(UTC)
    cutoff = min(stop, observed)
    # 截止日按北京时间整天计算，当日尚未结束不提前计作逾期。
    due_before = cutoff.astimezone(SHANGHAI).date().isoformat()
    events, later = defaultdict(list), defaultdict(list)
    for event in db.scalars(select(TaskEvent).where(TaskEvent.task_id.in_(tasks.keys())).order_by(TaskEvent.created_at, TaskEvent.id)):
        (events if stamp(event.created_at) < cutoff else later)[event.task_id].append(event)
    tasks = {key:row for key, task in tasks.items()
             if (row:=task_at_cutoff(task,events[key],later[key],cutoff)) is not None}
    unknown = []
    attempts = {}
    if inspect(db.connection()).has_table('execution_step_events'):
        from task_center.execution_records import StepEvent
        from task_center.execution_status import session_aliases
        # 只读协作会话不决定执行结果，保留旧版单会话上报。
        for step in db.scalars(select(StepEvent).where(StepEvent.task_id.in_(tasks.keys())).order_by(StepEvent.occurred_at, StepEvent.cursor)):
            if stamp(step.occurred_at) < cutoff and step.session_alias not in session_aliases(step.attempt_id)[1:]:
                attempts[step.task_id, step.attempt_id] = step
    batches = defaultdict(list)
    for step in sorted(attempts.values(), key=lambda row:(row.occurred_at,row.cursor)):
        batches[step.task_id].append(step)
    ci = defaultdict(list)
    for event in db.scalars(select(Activity).where(Activity.project_id==project, Activity.task_id.in_(tasks.keys()),
            Activity.kind=='ci', Activity.outcome.in_(['failed','succeeded']),
            Activity.occurred_at < cutoff.astimezone(UTC).isoformat()).order_by(Activity.occurred_at, Activity.id)):
        ci[event.task_id].append(event)
    rows = []
    due, met, reviewed, first, returned, accepted = set(), set(), set(), set(), set(), set()
    active = set()
    def flag(task, rule, at, basis, owner=None, source='task_record'):
        if rule in settings:
            return
        user = db.get(User, owner) if owner else None
        rows.append(dict(rule=rule, source=source, task_id=task.id, url='/tasks/'+task.id, version=task.version, number=task.number, title=task.title,
                         at=at, updated_at=task.updated_at, basis=basis, owner=user.name if user else None,
                         dismissed=f'{rule}:{task.id}:{task.version}' in settings))
    for key, task in tasks.items():
        if paused or task.status == 'paused' or stamp(task.created_at) >= cutoff:
            continue
        active.add(key)
        if task.status == 'unknown':
            # 保留已知的排期，不将缺失的历史状态解释为逾期。
            unknown.append(key)
            continue
        history = events[key]
        blocked_at, pending_since = pending_dates(history, cutoff)
        reviews = [x for x in history if x.action in ('accept','reject','return_accepted')]
        if reviews:
            reviewed.add(key)
            if reviews[0].action == 'accept':
                first.add(key)
            if any(x.action != 'accept' for x in reviews):
                returned.add(key)
        completed = task.accepted_at or task.completed_at
        if task.due_date and task.due_date < due_before:
            due.add(key)
            if completed and in_period(completed, end=str(date_after(task.due_date))):
                met.add(key)
        if task.accepted_at and stamp(task.accepted_at) < cutoff:
            accepted.add(key)
        if task.status == 'accepted':
            continue
        if task.blocked_reason:
            flag(task, 'blocked', blocked_at, task.blocked_reason, task.assignee_id)
            if task.due_date and str(day) <= task.due_date < (task.blocked_until or ''):
                flag(task, 'delay', task.blocked_until, dict(blocked_until=task.blocked_until,
                     due_date=task.due_date), task.assignee_id, 'blocked_until')
        if task.due_date and task.due_date <= str(day + timedelta(days=3)):
            flag(task, 'overdue' if task.due_date < str(day) else 'due', task.due_date, task.due_date, task.assignee_id)
        failures = [s for s in batches[key] if s.kind in ('failed','succeeded')]
        if len(ci[key]) >= 2 and all(x.outcome=='failed' for x in ci[key][-2:]):
            flag(task, 'failure', ci[key][-1].occurred_at, 'CI × 2', task.assignee_id, 'ci')
        elif len(failures) >= 2 and all(s.kind == 'failed' for s in failures[-2:]):
            flag(task, 'failure', failures[-1].occurred_at, 2, task.assignee_id, 'execution_attempt')
        elif len(reviews) >= 2 and all(x.action != 'accept' for x in reviews[-2:]):
            flag(task, 'failure', reviews[-1].created_at, 2, task.assignee_id, 'task_review')
        if task.status == 'pending_review' and pending_since and cutoff-stamp(pending_since) >= timedelta(days=1):
            flag(task, 'backlog', pending_since, pending_since, task.acceptor_id, 'submit')
    rows.sort(key=lambda r:(r['dismissed'], RULES.index(r['rule']), r['at'] or '', r['number']))
    from task_center.knowledge import cited_task_ids
    sampled = active.difference(unknown)
    cases = cited_task_ids(db, actor, project, sampled, None, cutoff, credential)
    intervention = set()
    markers = select(Activity).where(Activity.project_id==project, Activity.task_id.in_(sampled),
        Activity.kind.in_(['case','intervention']),
        Activity.occurred_at < cutoff.astimezone(UTC).isoformat()).order_by(Activity.occurred_at, Activity.id)
    for marker in db.scalars(markers):
        key = marker.task_id
        if marker.kind == 'case':
            cases.add(key)
        elif marker.kind == 'intervention':
            intervention.add((key, marker.evidence_ref))
    authorized = {k:v for k,v in attempts.items() if k[0] in sampled}
    success = {k for k,v in authorized.items() if v.kind=='succeeded'}
    intervention.intersection_update(authorized)
    def batch_ratio(keys):
        metric = ratio(keys, authorized)
        counts = {}
        for batch in authorized:
            count = counts.setdefault(batch[0], dict(n=0, total=0))
            count['total'] += 1
            count['n'] += int(batch in keys)
        # 只返回按授权任务聚合的批次数，不展开会话、凭证或上报原文。
        metric.update(sources=sorted(counts), matched=sorted({k[0] for k in keys}), batches=counts)
        return metric
    metrics = dict(on_time=ratio(met,due), first_pass=ratio(first,reviewed), rework=ratio(returned,reviewed),
                   ai_completed=batch_ratio(success), intervention=batch_ratio(intervention),
                   case_reuse=ratio(cases,sampled))
    planned = {k for k in active if tasks[k].due_date and str(start)<=tasks[k].due_date<str(end)}
    day_planned = sorted(k for k in active if tasks[k].due_date == str(day))
    day_complete = sorted(k for k in accepted if stamp(tasks[k].accepted_at).astimezone(SHANGHAI).date() == day)
    return dict(historical=stop<=observed,metric_cutoff=cutoff.isoformat(),unknown=unknown, week_start=str(start), week_end_exclusive=str(end), day_planned=day_planned, day_complete=day_complete, week_planned=sorted(planned), week_complete=sorted(accepted.intersection(planned)), as_of=str(day), updated_at=now(), paused=paused, complete=complete, rules=RULES,
                disabled=sorted(settings.intersection(RULES)), manage=bool(manage), items=rows,
                tasks={k:tasks[k].number for k in sorted(active)}, metrics=metrics, accepted=len(accepted),
                start=min((stamp(tasks[k].created_at).astimezone(SHANGHAI).date().isoformat() for k in active), default=None))


def date_after(value):
    return datetime.fromisoformat(value).date() + timedelta(days=1)
