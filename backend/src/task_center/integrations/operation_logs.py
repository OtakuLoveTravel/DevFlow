"""Read-only admin projection. Never return raw audit payloads or credentials."""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased

from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.models import AuditEvent, File, Project, Task, Team, User


def task_ids(details):
    values = details.get('task_ids')
    ids = [details.get('task_id'), *(values if isinstance(values, list) else [])]
    return list(dict.fromkeys(v for v in ids if isinstance(v, str) and v))


def search(db, operator, task, action, start, end, order, page, size):
    if order not in ('asc', 'desc') or not 1 <= page <= 10000000 or not 1 <= size <= 100:
        raise AppError('VALIDATION_ERROR', '分页或排序参数无效')
    try:
        first = date.fromisoformat(start) if start else None
        last = date.fromisoformat(end) if end else None
        if first and last and first > last:
            raise ValueError
        until = last + timedelta(days=1) if last else None
    except (ValueError, OverflowError) as exc:
        raise AppError('VALIDATION_ERROR', '日期区间错误') from exc

    def midnight(day):
        return datetime.combine(day, time.min, ZoneInfo('Asia/Shanghai')).isoformat()

    event = AuditEvent
    agent = AgentCredential
    person = aliased(User)
    query = (select(event, User.name, agent.name, Project.name, Team.name, person.name, File.filename)
             .select_from(event)
             .outerjoin(User, User.id == event.actor_id)
             .outerjoin(agent, agent.id == event.actor_id))
    if operator.strip():
        query = query.where(or_(*(column.icontains(operator.strip(), autoescape=True)
                                 for column in (User.name, User.username, agent.name, event.actor_id))))
    if action:
        query = query.where(event.action == action)
    if first:
        query = query.where(func.julianday(event.created_at) >= func.julianday(midnight(first)))
    if until:
        query = query.where(func.julianday(event.created_at) < func.julianday(midnight(until)))
    if task.strip():
        keyword = task.strip()
        matching = select(Task.id).where(or_(
            Task.number.icontains(keyword, autoescape=True), Task.title.icontains(keyword, autoescape=True),
            Task.id == keyword))
        exported = func.json_each(event.details, '$.task_ids').table_valued('value')
        query = query.where(or_(event.details['task_id'].as_string().in_(matching),
                                select(exported.c.value).where(exported.c.value.in_(matching)).exists()))
    total = db.scalar(query.with_only_columns(func.count()))
    timestamp = func.julianday(event.created_at)
    query = (query.outerjoin(Project, Project.id == event.details['project_id'].as_string())
             .outerjoin(Team, Team.id == event.details['team_id'].as_string())
             .outerjoin(person, person.id == event.details['user_id'].as_string())
             .outerjoin(File, File.id == event.details['file_id'].as_string())
             .order_by(getattr(timestamp, order)(), getattr(event.id, order)())
             .offset((page-1)*size).limit(size))
    rows = db.execute(query).all()
    ids = list({key for row in rows for key in task_ids(row[0].details or {})})
    labels, projects = {}, {}
    for index in range(0, len(ids), 500):
        for key, number, title, project in db.execute(select(Task.id, Task.number, Task.title, Project.name)
                                            .outerjoin(Project, Project.id == Task.project_id)
                                            .where(Task.id.in_(ids[index:index+500]))):
            projects[key] = project
            labels[key] = f'{number} · {title}'
    items = []
    for row, name, agent_name, project, team, member, filename in rows:
        linked = task_ids(row.details or {})
        if not project and len(linked) == 1:
            project = projects.get(linked[0])
        items.append(dict(id=row.id, created_at=row.created_at, operator=name or agent_name or row.actor_id,
                          agent=bool(agent_name), action=row.action,
                          tasks=[labels.get(key, key) for key in linked],
                          targets=[v for v in (project, team, member, filename) if v]))
    actions = list(db.scalars(select(event.action).where(event.action.is_not(None)).distinct().order_by(event.action)))
    return dict(items=items, total=total, actions=actions)
