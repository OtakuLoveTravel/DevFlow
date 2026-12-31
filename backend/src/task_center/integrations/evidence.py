"""以当前可见任务为边界构建证据与日报。"""
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.integrations.activity_store import Activity
from task_center.integrations.reporting import SHANGHAI, in_period
from task_center.integrations.task_history import stamp, task_at_cutoff
from task_center.delivery_origin import archived
from task_center.models import Delivery, Project, ProjectMember, Task, TaskCollaborator, TaskEvent
from task_center.services import TaskService, ai_execution_ready, recycled


def require(condition, message='无权访问', code=403):
    if not condition:
        raise AppError({403:'FORBIDDEN', 404:'NOT_FOUND', 409:'VERSION_CONFLICT'}.get(code, 'VALIDATION_ERROR'), message, code)


def manager(db, actor, project):
    return actor.role != 'viewer' and (actor.role == 'admin' or bool(db.scalar(select(ProjectMember.id).filter_by(
        project_id=project, user_id=actor.id, role='manager'))))


def scope(db, actor, project, credential=None, *, write=False, report_team=False):
    team_read = bool(report_team and not write and credential and 'workspace:read' in credential.scopes)
    if team_read:
        from task_center.core.security import Principal
        require(manager(db, actor, project) and project in credential.project_ids and project in actor.project_ids)
        # Only construct a read view after checking current role and pairing scope.
        # This does not enlist tasks:manage or grant any TaskService writes to the connection.
        service = TaskService(db, Principal(actor.id, actor.role, actor.name))
    else:
        service = TaskService(db, actor, member_operations=bool(credential and 'tasks:manage' in credential.scopes))
    if write:
        service.write_lock()
    require(service.project_access(project), '项目不可用', 404)
    if write:
        require(actor.role != 'viewer' and db.get(Project, project).status != 'paused')
    if credential:
        require(project in credential.project_ids and project in actor.project_ids)
    return service


def visible(db, actor, project, credential=None, *, write=False, report_team=False):
    service = scope(db, actor, project, credential, write=write, report_team=report_team)
    rows = {}
    for task in db.scalars(select(Task).filter_by(project_id=project).order_by(Task.number)):
        if task.status in ('draft', 'cancelled') or recycled(task) or not service.can_access(task, write):
            continue
        if credential:
            from task_center.entrypoints.mcp.service import task_executor
            if credential.task_types and task.type not in credential.task_types:
                continue
            if not (service.member_operations or (report_team and 'workspace:read' in credential.scopes)) and not (task_executor(db, task, actor.id) and ai_execution_ready(task, actor.id)):
                continue
        rows[task.id] = task
    return rows


def period(day, cadence):
    require(1 < day.year < 9999, '日期超出范围', 400)
    if cadence == 'day':
        return day, day + timedelta(days=1)
    if cadence == 'week':
        start = day - timedelta(days=day.weekday())
        return start, start + timedelta(days=7)
    require(cadence == 'month', '统计周期无效', 400)
    start = day.replace(day=1)
    return start, (start + timedelta(days=32)).replace(day=1)


def report(db, actor, project, cadence, day, team=False, credential=None):
    start, end = period(day, cadence)
    if team:
        require(manager(db, actor, project) and (not credential or bool({'tasks:manage','workspace:read'}.intersection(credential.scopes))))
    tasks = visible(db, actor, project, credential, report_team=team)
    def within(value):
        return in_period(value, start.isoformat(), end.isoformat())

    mine = set(db.scalars(select(TaskCollaborator.task_id).where(
        TaskCollaborator.user_id == actor.id, TaskCollaborator.task_id.in_(tasks.keys()))))
    # 先按当前权限取交集，再恢复北京时间报告期末的状态和分工。
    stop = datetime.combine(end, datetime.min.time(), SHANGHAI)
    history, later = defaultdict(list), defaultdict(list)
    events = db.scalars(select(TaskEvent).where(TaskEvent.task_id.in_(tasks.keys())))
    for event in sorted(events, key=lambda event: (stamp(event.created_at), event.id)):
        (history if stamp(event.created_at) < stop else later)[event.task_id].append(event)
    # 新生成的报告按实际完成日列示事后补录。登记时间另列，不回写归档快照或模拟当时的执行。
    recorded = {key for key, task in tasks.items() if task.recorded_by_self}
    def report_task(key, task):
        if key in recorded:
            return task if within(task.completed_at) else None
        return task_at_cutoff(task, history[key], later[key], stop)
    tasks = {key:row for key, task in tasks.items() if (row := report_task(key, task)) is not None}
    for key in tasks:
        if any(event.action == 'reassign' for event in later[key]):
            # 改派也可能替换协作者。未冻结名单的老任务只认当时负责人或本人工作。
            mine.discard(key)
            for event in reversed(history[key]):
                after = (event.details or {}).get('office_after') or {}
                if 'executors' in after:
                    if actor.id in after['executors']:
                        mine.add(key)
                    break
                if event.action == 'reassign':
                    break
    facts = defaultdict(list)
    for model in (Activity, Delivery, TaskEvent):
        rows = ((event for key in tasks for event in history[key]) if model == TaskEvent else
                db.scalars(select(model).where(model.task_id.in_(tasks.keys()))))
        for row in rows:
            if model == Activity:
                if row.project_id != project or not within(row.occurred_at):
                    continue
                if not team and (row.automated or row.actor_id != actor.id) and tasks[row.task_id].assignee_id != actor.id and row.task_id not in mine:
                    continue
                fact = dict(kind=row.kind, at=row.occurred_at, outcome=row.outcome, source=row.source.split(':')[0], ref=row.evidence_ref, version=row.version)
            elif model == Delivery:
                if not within(row.created_at) or archived(row) or not team and row.created_by != actor.id:
                    continue
                fact = dict(kind='submit', at=row.created_at, version=row.version)
            else:
                if row.action not in ('start','progress','reject','accept','return_accepted') or not within(row.created_at):
                    continue
                if not team and row.action in ('start','progress') and row.actor_id != actor.id:
                    continue
                fact = dict(kind=row.action, at=row.created_at)
            facts[row.task_id].append(dict(id=row.id, **fact))

    items = []
    as_of = min(end - timedelta(days=1), datetime.now(SHANGHAI).date()).isoformat()
    for task in tasks.values():
        evidence = sorted(facts[task.id], key=lambda x: (x['at'], x['id']))
        executor = task.assignee_id == actor.id or task.id in mine
        own_work = any(x['kind'] in ('submit','start','progress') or 'source' in x for x in evidence)
        if not team and not (executor or own_work):
            continue
        accepted = within(task.accepted_at)
        planned = in_period(task.start_date or task.created_at, end=end.isoformat()) and (
            not task.accepted_at or in_period(task.accepted_at, start.isoformat()))
        personal = task.id in recorded
        if not (evidence or accepted or planned or personal):
            continue
        risk = 'paused' if task.status == 'paused' else 'blocked' if task.blocked_reason else (
            'overdue' if task.status not in ('unknown','accepted') and task.due_date and task.due_date < as_of else None)
        next_step = {'accepted':'done','pending_review':'review','paused':'resume','unknown':'verify'}.get(
            task.status, 'unblock' if risk == 'blocked' else 'continue')
        items.append(dict(task_id=task.id, url='/tasks/'+task.id, number=task.number, title=task.title, status=task.status,
                          accepted_at=task.accepted_at if accepted else None, progress=task.progress,
                          blocked_reason=task.blocked_reason if risk=='blocked' and task.blocked_reason!='historical_blocked' else None,
                          due_date=task.due_date, risk=risk, next_step=next_step,
                          missing=not evidence and not accepted and not personal, evidence=evidence))
        if personal:
            items[-1].update(recorded_by_self=True, completed_at=task.completed_at, recorded_at=task.created_at)
    result = dict(project_id=project, start=str(start), end_exclusive=str(end), cadence=cadence, team=team,
                items=items, standup={key:[i['number'] for i in items if predicate(i)] for key,predicate in (
                    ('accepted',lambda i:i['accepted_at']), ('submitted',lambda i:any(e['kind']=='submit' for e in i['evidence'])),
                    ('in_progress',lambda i:i['status']=='in_progress'), ('risks',lambda i:i['risk']), ('next',lambda i:i['next_step']!='done'))})
    if records := [i['number'] for i in items if i.get('recorded_by_self')]:
        result['standup']['recorded'] = records
    return result
