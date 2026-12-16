"""以当前授权范围为边界，按北京时间业务日末的已知状态计算风险。"""
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from statistics import median

from sqlalchemy import inspect, select

from task_center.integrations.activity_store import Activity, RiskSetting
from task_center.integrations.evidence import manager, period, visible
from task_center.integrations.reporting import SHANGHAI, in_period
from task_center.integrations.task_history import stamp, task_at_cutoff
from task_center.models import Project, TaskEvent, User, now

RULES = ('blocked', 'overdue', 'failure', 'backlog', 'overload', 'delay', 'due')


def ratio(numerator, denominator):
    return dict(n=len(numerator), total=len(denominator), value=round(100*len(numerator)/len(denominator), 1)
                if denominator else None, sources=sorted(denominator), matched=sorted(numerator))


def duration(samples):
    return dict(total=len(samples), value=round(median(samples.values()), 1) if samples else None,
                sources=sorted(samples), hours={key:round(value, 2) for key, value in samples.items()})


def review_clock(history, cutoff):
    """分别返回已结束轮次的累计耗时和最新未结束轮次的起点。"""
    sent = elapsed = None
    for event in history:
        if stamp(event.created_at) >= cutoff:
            continue
        if event.action == 'submit':
            sent = event.created_at
        elif event.action in ('reject', 'accept') and sent is not None:
            elapsed = (elapsed or 0) + (stamp(event.created_at)-stamp(sent)).total_seconds()
            sent = None
        elif event.action == 'return_accepted':
            sent = None
    return (None if elapsed is None else elapsed / 3600), sent


def blocked_clock(history, cutoff, still_blocked):
    # 只有可证实的未阻塞→阻塞才记为起点。缺少起点的旧任务不推算时长。
    previous = since = elapsed = None
    for event in history:
        state = ((event.details or {}).get('office_after') or {}).get('blocked')
        if not isinstance(state, bool) or stamp(event.created_at) > cutoff:
            continue
        if state and previous is False:
            since = event.created_at
        if not state and since:
            elapsed = (elapsed or 0) + (stamp(event.created_at) - stamp(since)).total_seconds()
            since = None
        previous = state
    if since and still_blocked:
        elapsed = (elapsed or 0) + (cutoff - stamp(since)).total_seconds()
    return since, None if elapsed is None else elapsed / 3600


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
    rows, load = [], defaultdict(list)
    due, met, reviewed, first, returned, accepted = set(), set(), set(), set(), set(), set()
    cycle, wait, finished_wait, blocked, active = {}, {}, {}, {}, set()
    def flag(task, rule, at, basis, owner=None, source='task_record'):
        if rule in settings:
            return
        user = db.get(User, owner) if owner else None
        rows.append(dict(rule=rule, source=source, task_id=task.id, url='/tasks/'+task.id, version=task.version, number=task.number, title=task.title,
                         at=at, updated_at=task.updated_at, basis=basis, owner=user.name if user else None,
                         dismissed=f'{rule}:{task.id}:{task.version}' in settings))
    measured = {}
    for key, task in tasks.items():
        if paused or task.status == 'paused' or stamp(task.created_at) >= cutoff:
            continue
        active.add(key)
        if task.status == 'unknown':
            # 保留已知的排期，不将缺失的历史状态解释为逾期或占用人员容量。
            unknown.append(key)
            continue
        history = events[key]
        blocked_at, hours = blocked_clock(history, cutoff, bool(task.blocked_reason))
        if hours is not None:
            measured[key] = hours
        elapsed, pending_since = review_clock(history, cutoff)
        if elapsed is not None:
            finished_wait[key] = elapsed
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
        published = next((x for x in history if x.action == 'publish'), None)
        if task.accepted_at and stamp(task.accepted_at) < cutoff:
            accepted.add(key)
            if published and stamp(task.accepted_at) >= stamp(published.created_at):
                cycle[key] = (stamp(task.accepted_at)-stamp(published.created_at)).total_seconds()/3600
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
        if task.status == 'pending_review':
            if pending_since:
                wait[key] = (cutoff-stamp(pending_since)).total_seconds()/3600
                if wait[key] >= 24:
                    flag(task, 'backlog', pending_since, round(wait[key],1), task.acceptor_id, 'submit')
        elif task.assignee_id and task.due_date and str(start) <= task.due_date < str(end):
            load[task.assignee_id].append(task)
    workloads = []
    for user_id, group in load.items():
        user = db.get(User, user_id)
        capacity = user.weekly_capacity if user else None
        minutes = sum(t.estimated_minutes or 0 for t in group)
        missing = sum(not t.estimated_minutes for t in group)
        workloads.append(dict(owner=user.name if user else None, minutes=minutes, missing=missing,
                         capacity=capacity or None, task_ids=[t.id for t in group],
                         utilization=round(100 * minutes / capacity, 1) if complete and capacity and not missing else None))
        if capacity and minutes > capacity:
            task = min(group, key=lambda t:(t.due_date,t.number))
            flag(task, 'overload', str(start), dict(minutes=minutes, capacity=capacity,
                 tasks=[t.number for t in group]), user_id, 'weekly_capacity')
    rows.sort(key=lambda r:(r['dismissed'], RULES.index(r['rule']), r['at'] or '', r['number']))
    from task_center.knowledge import cited_task_ids
    sampled = active.difference(unknown)
    cases = cited_task_ids(db, actor, project, sampled, None, cutoff, credential)
    intervention, opened = set(), {}
    markers = select(Activity).where(Activity.project_id==project, Activity.task_id.in_(sampled),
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
    # 同一任务只使用一种计时来源，避免上报活动与状态变更重复累计。
    blocked.update(measured)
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
                   cycle_hours=duration(cycle), waiting_hours=duration(wait),
                   reviewed_hours=duration(finished_wait), blocked_hours=duration(blocked),
                   ai_completed=batch_ratio(success), intervention=batch_ratio(intervention),
                   case_reuse=ratio(cases,sampled))
    planned = {k for k in active if tasks[k].due_date and str(start)<=tasks[k].due_date<str(end)}
    day_planned = sorted(k for k in active if tasks[k].due_date == str(day))
    day_complete = sorted(k for k in accepted if stamp(tasks[k].accepted_at).astimezone(SHANGHAI).date() == day)
    return dict(historical=stop<=observed,metric_cutoff=cutoff.isoformat(),unknown=unknown,workloads=workloads, week_start=str(start), week_end_exclusive=str(end), day_planned=day_planned, day_complete=day_complete, week_planned=sorted(planned), week_complete=sorted(accepted.intersection(planned)), as_of=str(day), updated_at=now(), paused=paused, complete=complete, rules=RULES,
                disabled=sorted(settings.intersection(RULES)), manage=bool(manage), items=rows,
                tasks={k:tasks[k].number for k in sorted(active)}, metrics=metrics, accepted=len(accepted),
                missing_estimates=sum(not tasks[k].estimated_minutes for k in active),
                start=min((stamp(tasks[k].created_at).astimezone(SHANGHAI).date().isoformat() for k in active), default=None))


def date_after(value):
    return datetime.fromisoformat(value).date() + timedelta(days=1)
