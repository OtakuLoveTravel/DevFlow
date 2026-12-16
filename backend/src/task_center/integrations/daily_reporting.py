"""按北京时间汇总授权任务。仅存报告需要的字段，不复制附件、执行上下文或原始事件。"""
from collections import defaultdict
from datetime import date, datetime, timedelta
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from task_center.core.errors import AppError
from task_center.core.security import Principal, principal_for_user
from task_center.effort import latest_snapshot
from task_center.integrations.personal_reporting import personal_scope
from task_center.integrations.records import ReportSnapshot, now
from task_center.integrations.reporting import SHANGHAI, display_time, effective_completion_time, in_period
from task_center.models import TaskEvent, Team, User
from task_center.services import TaskService

SECTIONS = {
    'added': '当日新增', 'completed': '当日完成', 'progressed': '当日推进',
    'blocked': '受阻', 'pending_review': '待验收', 'carryover': '昨日遗留', 'next_day': '次日计划',
}
PROGRESS = {'start':'开始', 'progress':'更新进度', 'submit':'提交验收', 'record_test':'登记测试'}
TASK_FIELDS = ('id', 'number', 'title', 'project_id', 'project_name', 'assignee_name', 'status',
               'start_date', 'due_date', 'created_at', 'blocked_reason', 'progress')


def _date(value):
    if value is None:
        return datetime.now(SHANGHAI).date()
    try:
        day = date.fromisoformat(value)
        if day.isoformat() == value and day < date.max:
            return day
    except (TypeError, ValueError):
        pass
    raise AppError('VALIDATION_ERROR', '请选择有效的日报日期（YYYY-MM-DD）')


class DailyScope:
    """同一请求只读取一次任务范围，复核历史时不逐条重建任务详情。"""

    def __init__(self, db: Session, actor: Principal, team_id: str, report_type: str, user_id: str | None) -> None:
        from task_center.extended import report_team, require_complete_team_scope

        if not isinstance(team_id, str) or not team_id or report_type not in ('personal', 'team'):
            raise AppError('VALIDATION_ERROR', '请选择团队和报告类型')
        self.subject = None
        if report_type == 'team':
            if user_id is not None:
                raise AppError('VALIDATION_ERROR', '团队日报无需指定个人')
            self.team = report_team(db, actor, team_id)
            self.projects = require_complete_team_scope(db, actor, team_id)
        else:
            if user_id is not None and (not isinstance(user_id, str) or not user_id):
                raise AppError('VALIDATION_ERROR', '请选择报告成员')
            self.subject, self.projects = personal_scope(db, actor, team_id, user_id or actor.id)
            self.team = db.get(Team, team_id)
        self.user_id = self.subject.id if self.subject else None
        self.db, self.actor = db, actor
        self._tasks = None

    @property
    def tasks(self) -> dict:
        if self._tasks is None:
            service = TaskService(self.db, principal_for_user(self.subject) if self.subject else self.actor)
            self._tasks, self._worklogs = {}, []
            if self.projects:
                filters = {'team_id': self.team.id, 'project_id': self.projects}
                with service.task_list_scope(filters, statistics=True) as rows:
                    self._tasks = {task['id']: task for task in rows if task['project_status'] != 'paused' and (
                        not self.subject or task['assignee_id'] == self.user_id or self.user_id in task['owner_ids']
                        or self.user_id in task['collaborator_ids']
                        or service.has_execution_history(service._view_cache['listed'][task['id']])
                    )}
                    self._worklogs = service.listed_worklogs(self._tasks)
        return self._tasks

    def allows(self, snapshot: ReportSnapshot) -> bool:
        if snapshot.cadence != 'daily' or snapshot.team_id != self.team.id or snapshot.subject_user_id != self.user_id:
            return False
        if not set(snapshot.data['_project_ids']).issubset(self.projects):
            return False
        return all(t['id'] in self.tasks and self.tasks[t['id']]['project_id'] == t['project_id']
                   for t in snapshot.data['tasks'])

    def history(self) -> list[dict]:
        from task_center.integrations.report_authorization import history_rows

        snapshots = history_rows(self.db, self.team.id, self.user_id, 'daily')
        return [dict(snapshot_id=s.id, date=s.week_start, cutoff=s.cutoff, revision=s.revision,
                     supersedes_id=s.supersedes_id)
                for s in snapshots if self.allows(s)]

    def report(self, value: str | None, snapshot_id: str | None = None, generate: bool = False,
               refresh: bool = False) -> dict:
        if self.actor.role == 'viewer' and generate:
            raise AppError('FORBIDDEN', '只读成员不能保存报告', 403)
        if refresh and (not generate or snapshot_id):
            raise AppError('VALIDATION_ERROR', '更新日报须保存新内容，不能指定历史版本')
        day = _date(value)
        scope = sha256(','.join(self.projects).encode()).hexdigest()[:16] if self.subject else 'all'
        key = f'daily:{self.team.id}:{self.user_id or "team"}:{day}:{scope}'
        row = self.db.get(ReportSnapshot, snapshot_id) if snapshot_id else latest_snapshot(self.db, key)
        if snapshot_id and (not row or row.cadence != 'daily' or row.team_id != self.team.id
                            or row.subject_user_id != self.user_id or row.week_start != day.isoformat()):
            raise AppError('NOT_FOUND', '日报快照不存在', 404)
        if not row or refresh:
            if refresh:
                self._tasks = None
            data = self._facts(day)
            if not generate:
                return {k:v for k,v in data.items() if not k.startswith('_')}
            # 只忽略本次查询的截止时刻。任务、工时、事件、归类和授权范围都属于日报事实。
            if not row or any(row.data.get(k) != v for k, v in data.items() if k != 'cutoff'):
                revision = row.revision + 1 if row else 1
                version_key = f'{key}:revision:{revision}' if row else key
                row = ReportSnapshot(cadence='daily', snapshot_key=version_key, team_id=self.team.id,
                                     subject_user_id=self.user_id, week_start=day.isoformat(), cutoff=data['cutoff'],
                                     revision=revision, supersedes_id=row.id if row else None,
                                     data=data, created_by=self.actor.id)
                try:
                    with self.db.begin_nested():
                        self.db.add(row)
                except IntegrityError:
                    row = self.db.scalar(select(ReportSnapshot).filter_by(snapshot_key=version_key))
                    if not row:
                        raise
        if not self.allows(row):
            raise AppError('SNAPSHOT_SCOPE_CHANGED', '日报授权范围已变化，请重新核对', 403)
        public = {k:v for k,v in row.data.items() if not k.startswith('_')}
        return dict(public, snapshot=True, snapshot_id=row.id, revision=row.revision, supersedes_id=row.supersedes_id)

    def _facts(self, day):
        start, end = day.isoformat(), (day + timedelta(days=1)).isoformat()
        tasks = {i:t for i,t in self.tasks.items() if t['status'] not in ('paused', 'cancelled', 'draft')}
        events, effort = defaultdict(list), defaultdict(list)
        names = dict(self.db.execute(select(User.id, User.name)).all())
        query = select(TaskEvent).where(TaskEvent.task_id.in_(tasks), TaskEvent.action.in_(PROGRESS))
        if self.subject:
            query = query.where(TaskEvent.actor_id == self.user_id)
        for event in self.db.scalars(query.order_by(TaskEvent.created_at)):
            if in_period(event.created_at, start, end):
                details = event.details or {}
                events[event.task_id].append(dict(action=PROGRESS[event.action], at=event.created_at,
                                                  actor_name=names.get(event.actor_id, '历史成员'),
                                                  delivery_version=details.get('delivery_version'),
                                                  note=details.get('note', '')))
        for work in self._worklogs:
            if work.task_id in tasks and work.work_date == start and (not self.subject or work.user_id == self.user_id):
                effort[work.task_id].append(dict(user_id=work.user_id, user_name=names.get(work.user_id, '历史成员'),
                                                 minutes=work.minutes,
                                                 note=work.note, source=work.source))
        sections = {name:[] for name in SECTIONS}
        rows = []
        for tid, task in tasks.items():
            created = task.get('created_at')
            finished = effective_completion_time(task) if task['status'] == 'accepted' else None
            open_task = task['status'] != 'accepted' and in_period(created, None, end)
            planned = (task['start_date'] == end or task['due_date'] == end
                       or (task['start_date'] or '9999-12-31') < end < (task['due_date'] or ''))
            matches = {
                'added': in_period(created, start, end),
                'completed': in_period(finished, start, end),
                'progressed': bool(events[tid] or effort[tid]),
                'blocked': open_task and bool(task['blocked_reason']),
                'pending_review': open_task and task['status'] == 'pending_review',
                'carryover': open_task and in_period(created, None, start) and (task['start_date'] or start) <= start,
                'next_day': open_task and planned and task['status'] != 'pending_review',
            }
            if not any(matches.values()):
                continue
            for name, match in matches.items():
                if match:
                    sections[name].append(tid)
            row = {key:task.get(key) for key in TASK_FIELDS}
            rows.append(dict(row, events=events[tid], effort=effort[tid], completed_at=finished,
                             actual_minutes=sum(w['minutes'] for w in effort[tid])))
        totals = {key:len(ids) for key,ids in sections.items()}
        totals.update(total=len(rows), actual_minutes=sum(t['actual_minutes'] for t in rows),
                      manual_minutes=sum(w['minutes'] for t in rows for w in t['effort'] if w['source']=='manual'))
        return dict(date=start, next_date=end, timezone='Asia/Shanghai', cutoff=now(), snapshot=False,
                    team_id=self.team.id, team_name=self.team.name, subject_user_id=self.user_id,
                    subject_user_name=self.subject.name if self.subject else None, _project_ids=self.projects,
                    report_type='personal' if self.subject else 'team', sections=sections, tasks=rows, totals=totals)


def daily_content(data: dict, english: bool) -> dict:
    """正文与 Word 共用同一份日报快照。分类可能重叠，按任务归入唯一章节。"""
    from task_center.integrations.stage_content import _brief, _recorded, evidence_excerpt
    from task_center.integrations.weekly_mail import text

    personal = data['report_type'] == 'personal'
    name = data.get('subject_user_name') if personal else data.get('team_name')
    label = ('Personal daily report' if personal else 'Team daily report') if english else (
        '个人日报' if personal else '团队日报')
    cutoff = display_time(data['cutoff'])
    minutes = data['totals']['actual_minutes']
    day = data['date']
    period = dict(start=day, end=(date.fromisoformat(day) + timedelta(days=1)).isoformat(), cutoff=data['cutoff'])
    completed = set(data['sections']['completed'])
    tomorrow = set(data['sections']['next_day'])
    groups = {'completed': {}, 'unfinished': {}}
    counts = {'completed': 0, 'unfinished': 0}
    planned = 0
    for task in data['tasks']:
        done = task['id'] in completed
        status = task.get('status')
        if not done and status in ('accepted', 'draft', 'cancelled', 'paused'):
            continue
        key = 'completed' if done else 'unfinished'
        counts[key] += 1
        project = text(task.get('project_name')) or ('Other work' if english else '其他工作')
        title = text(task.get('title')) or text(task.get('number')) or ('Untitled task' if english else '未命名任务')
        details = []
        if not personal and task.get('assignee_name'):
            details.append(text(task['assignee_name']))
        if not done:
            if status == 'pending_review':
                details.append('Awaiting review' if english else '待验收')
            elif status == 'todo':
                details.append('Not started' if english else '待开始')
            elif status == 'in_progress':
                progress = task.get('progress')
                details.append(('In progress' if english else '进行中') +
                               (f' {progress}%' if progress is not None else ''))
            reason = _brief(task.get('blocked_reason'))
            if reason:
                details.append(('Blocked: ' if english else '受阻，') + reason)
            if task.get('due_date'):
                details.append(('Due ' if english else '截止 ') + task['due_date'])
            if task['id'] in tomorrow:
                planned += 1
                details.append('Next day' if english else '次日计划')
        # 日报事件在生成快照时已按本人和时间排序；工时备注只取手工填写的记录。
        notes = [e.get('note') for e in reversed(task.get('events', []))
                 if e.get('action') == PROGRESS['progress'] and _recorded(e.get('at'), period)]
        notes.extend(w.get('note') for w in task.get('effort', [])
                     if w.get('source') == 'manual' and (not personal or w.get('user_id') == data.get('subject_user_id')))
        fact = evidence_excerpt(title, notes)
        if fact:
            details.append(fact)
        point = title + (' — ' + ' · '.join(details) if details else '')
        groups[key].setdefault(task.get('project_id') or project,
                               {'project_name': project, 'points': []})['points'].append(point)
    done, remaining = counts['completed'], counts['unfinished']
    return dict(
        title=f'{name} · {label}' if name else label,
        period=f'{day}    As of {cutoff} (Beijing time)' if english else f'{day}    北京时间截至 {cutoff}',
        summary=(f'Completed: {done} · Remaining: {remaining} · Next day: {planned} · Actual effort: {minutes} min'
                 if english else f'今日完成 {done} 项，待完成 {remaining} 项，其中次日计划 {planned} 项。实际投入 {minutes} 分钟。'),
        headings={'completed': 'Completed today', 'unfinished': 'Remaining work'} if english else
                 {'completed': '今日完成', 'unfinished': '待完成'},
        sections={key: list(group.values()) for key, group in groups.items()},
        note=('Pending reviews count as remaining work. Next-day plans follow the schedule at cutoff.' if english else
              '待验收计入待完成。次日计划按截止时的排期标注。'))


def render_daily_email(data: dict, locale: str = 'zh-CN') -> str:
    english = locale == 'en-US'
    content = daily_content(data, english)
    lines = [content['title'], content['period'], '', content['summary']]
    for key, heading in content['headings'].items():
        lines.extend(['', heading])
        groups = content['sections'][key]
        if not groups:
            lines.append('No records.' if english else '暂无相关记录。')
        for i, group in enumerate(groups, 1):
            lines.append(f"{i}. {group['project_name']}")
            lines.extend('• ' + point for point in group['points'])
    return '\n'.join([*lines, '', content['note']])
