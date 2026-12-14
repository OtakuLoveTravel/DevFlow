"""报告权限只在一次请求内批量加载。访问判定仍由 TaskService 执行。"""
from functools import cached_property

from sqlalchemy import JSON, literal_column, select
from sqlalchemy.orm import Session, load_only

from task_center.core.errors import AppError
from task_center.core.security import Principal, principal_for_user
from task_center.integrations.records import ReportSnapshot
from task_center.models import File, Project, Task, TaskFile, User
from task_center.services import TaskService


# 历史列表只读取授权所需的引用，避免把快照里重复的任务正文、附件内容和成员明细载入 Python。
# 老版本没有 _team_project_ids 时，仍要从 tasks 与 by_project 恢复项目范围。
_REFERENCES = literal_column("""
json_object(
    'tasks', (SELECT json_group_array(json_object(
        'id', json_extract(t.value, '$.id'),
        'project_id', json_extract(t.value, '$.project_id'),
        'attachments', (SELECT json_group_array(json_object('id', json_extract(a.value, '$.id')))
                        FROM json_each(t.value, '$.attachments') AS a)))
        FROM json_each(report_snapshots.data, '$.tasks') AS t),
    'worklogs', (SELECT json_group_array(json_object(
        'id', json_extract(w.value, '$.id'),
        'task_id', json_extract(w.value, '$.task_id'),
        'user_id', json_extract(w.value, '$.user_id')))
        FROM json_each(report_snapshots.data, '$.worklogs') AS w),
    'by_project', (SELECT json_group_array(json_object('project_id', json_extract(p.value, '$.project_id')))
                   FROM json_each(report_snapshots.data, '$.by_project') AS p),
    '_team_project_ids', json_extract(report_snapshots.data, '$._team_project_ids'),
    '_project_ids', json_extract(report_snapshots.data, '$._project_ids'),
    '_has_subject_name', json_type(report_snapshots.data, '$.subject_user_name') IS NOT NULL,
    'subject_user_name', json_extract(report_snapshots.data, '$.subject_user_name')
)
""", type_=JSON).label('data')


def history_rows(db: Session, team_id: str, user_id: str | None, cadence: str):
    row = ReportSnapshot
    query = select(row.id, row.team_id, row.subject_user_id, row.snapshot_key, row.week_start, row.cutoff,
                   row.revision, row.supersedes_id, _REFERENCES).where(
        row.cadence == cadence, row.team_id == team_id, row.subject_user_id == user_id)
    if cadence == 'weekly' and user_id:
        return db.execute(query.order_by(row.week_start.desc(), row.created_at.desc(), row.revision.desc())).all()
    return db.execute(query.order_by(row.week_start.desc(), row.revision.desc(), row.created_at.desc())).all()


class ReportAccess:
    """一次请求内复用多个版本共同引用的任务、关系、附件，以及全部关联任务的访问上下文。"""

    def __init__(self, db: Session, actor: Principal, reports):
        self.db = db
        self.actor = actor
        self.service = TaskService(db, actor)
        task_ids, file_ids = set(), set()
        for report in reports:
            for item in report.get('tasks', []):
                task_ids.add(item['id'])
                file_ids.update(a['id'] for a in item.get('attachments', []))
            task_ids.update(w.get('task_id') for w in report.get('worklogs', []))

        # 附件可能在快照之外的任务共享。只检查报告内的关系会改变原有 file_access 的结论。
        self.files = {}
        contexts = {}
        if file_ids:
            query = select(File).where(File.id.in_(file_ids)).options(load_only(
                File.id, File.task_id, File.shared, File.created_by, File.kind, File.sensitive))
            self.files = {f.id: f for f in db.scalars(query.execution_options(populate_existing=True))}
            contexts = {f.id: [(f.task_id, f.shared)] if f.task_id else [] for f in self.files.values()}
            links = select(TaskFile.file_id, TaskFile.task_id, TaskFile.shared).where(TaskFile.file_id.in_(self.files))
            for fid, tid, shared in db.execute(links):
                contexts[fid].append((tid, shared))
            task_ids.update(tid for links in contexts.values() for tid, _ in links)

        query = select(Task).where(Task.id.in_(task_ids)).options(load_only(
            Task.id, Task.project_id, Task.owner_team_id, Task.created_by, Task.status,
            Task.fields, Task.assignee_id, Task.acceptor_id))
        self.tasks = {t.id: t for t in db.scalars(query.execution_options(populate_existing=True))} if task_ids else {}
        cache = self.service._task_access_cache(list(self.tasks))
        visible = select(Project.id)
        if actor.role != 'admin' and (actor.role != 'viewer' or actor.agent_id):
            visible = visible.where(Project.id.in_(cache['project_roles']))
        if actor.agent_id:
            visible = visible.where(Project.id.in_(actor.project_ids))
        self.service._view_cache = dict(cache, projects=set(db.scalars(visible)), file_contexts=contexts,
                                        file_tasks=self.tasks)
        self._loaded = set()

    @cached_property
    def visible_file_ids(self):
        return {fid for fid, file in self.files.items() if self.service.file_access(file)}

    def visible_materials(self, report: dict) -> dict:
        """按实际阅读者筛选存档副本。先处理任务源行，后续再生成延期、阻塞和成员分组。"""
        allowed = self.visible_file_ids
        rows = []
        for original in report.get('tasks', []):
            row = dict(original)
            for key in ('template_file_ids', 'source_file_ids'):
                if key in row:
                    row[key] = [fid for fid in row[key] if fid in allowed]
            if 'attachments' in row:
                row['attachments'] = [a for a in row['attachments'] if a['id'] in allowed]
            if 'deliveries' in row:
                row['deliveries'] = [
                    dict(item, file_ids=[fid for fid in item['file_ids'] if fid in allowed])
                    if 'file_ids' in item else item for item in row['deliveries']
                ]
            rows.append(row)
        return dict(report, tasks=rows)

    def manages_projects(self, team_id, projects) -> bool:
        return all(self.service.reads_work(Task(project_id=pid, owner_team_id=team_id)) for pid in projects)

    @cached_property
    def current_user(self):
        return self.db.get(User, self.actor.id, populate_existing=True)

    def authorization(self, report: dict) -> dict:
        user = self.current_user
        if not user:
            raise AppError('EXPORT_SCOPE_CHANGED', '导出身份已失效', 403)
        # 旧导出按当前账号身份复核，不能沿用过期的角色。
        current = principal_for_user(user)
        access = (self if current.role == self.actor.role and not self.actor.agent_id
                  else ReportAccess(self.db, current, [report]))
        return access._fields(report)

    def _fields(self, report: dict) -> dict:
        actor, svc = self.actor, self.service
        cache = svc._view_cache
        result = {'role': actor.role, 'tasks': {}, 'files': {}, 'worklogs': {}}
        for item in report.get('tasks', []):
            task = self.tasks.get(item['id'])
            if not task or not svc.can_access(task):
                raise AppError('EXPORT_SCOPE_CHANGED', '工单授权已变化，请重新生成导出', 403, {'scope_kind': 'task'})
            result['tasks'][task.id] = dict(project_role=cache['project_roles'].get(task.project_id),
                                             team_role=cache['team_roles'].get(task.owner_team_id),
                                             manages=svc.manages(task), assignee=task.assignee_id == actor.id,
                                             acceptor=task.acceptor_id == actor.id,
                                             collaborator=actor.id in cache['collaborators'].get(task.id, ()))
            for index in item.get('attachments', []):
                file = self.files.get(index['id'])
                if not file or not svc.file_access(file):
                    raise AppError('EXPORT_SCOPE_CHANGED', '附件授权已变化，请重新生成导出', 403,
                                   {'scope_kind': 'attachment'})
                result['files'][file.id] = True
        for work in report.get('worklogs', []):
            task = self.tasks.get(work.get('task_id'))
            own = work.get('user_id') == actor.id
            if not task or not svc.project_access(task.project_id) or not (own or (svc.can_access(task) and svc.reads_work(task))):
                raise AppError('EXPORT_SCOPE_CHANGED', '工时授权已变化，请重新生成导出', 403, {'scope_kind': 'worklog'})
            result['worklogs'][work['id']] = {'project_id': task.project_id, 'own': own}
        return result

    def check_team_fields(self, report: dict) -> None:
        # 团队共享版按当前可见字段复核，不要求读取人与创建人拥有相同身份。
        current = self.authorization(report)
        if current['role'] != 'viewer' and any(not fields['manages'] for fields in current['tasks'].values()):
            raise AppError('EXPORT_SCOPE_CHANGED', '查看历史团队报告需要完整任务管理权限', 403,
                           {'scope_kind': 'task_management'})

    def check_weekly_snapshot(self, snapshot) -> dict:
        data, service = snapshot.data, self.service
        if self.actor.role == 'viewer':
            data = self.visible_materials(data)
        for item in data.get('tasks', []):
            tid = item['id']
            if tid not in self._loaded:
                # 已批量载入当前任务，_load 只访问会话中的实体并保留服务层原有拒绝行为。
                if tid not in self.tasks:
                    raise AppError('NOT_FOUND', '任务不存在或无权访问', 404)
                service._load(tid)
                self._loaded.add(tid)
        for work in data.get('worklogs', []):
            task = self.tasks.get(work.get('task_id'))
            if not task or not service.project_access(task.project_id):
                raise AppError('FORBIDDEN', '周报授权范围已变化，请联系主管重新核对', 403)
        try:
            captured = data.get('_team_project_ids')
            if captured is None:
                captured = {t['project_id'] for t in data.get('tasks', []) if t.get('project_id')}
                captured.update(p['project_id'] for p in data.get('by_project', []) if p.get('project_id'))
            if self.actor.role != 'admin' and not self.manages_projects(snapshot.team_id, captured):
                raise AppError('SNAPSHOT_SCOPE_INCOMPLETE', '读取历史全队周报需要其捕获项目的管理权限', 403,
                               {'scope_kind': 'team_projects'})
            self.check_team_fields(data)
        except AppError as exc:
            details = dict(reason_code=exc.code, scope_kind=(exc.details or {}).get('scope_kind', 'team_projects'),
                           captured_task_count=len(data.get('tasks', [])), snapshot_revision=snapshot.revision)
            raise AppError('SNAPSHOT_SCOPE_CHANGED', '周报附件或字段授权已变化，请联系主管核对', 403, details) from exc
        return data

    def check_personal(self, snapshot, projects) -> None:
        if not set(snapshot.data.get('_project_ids') or ()).issubset(projects):
            raise AppError('SNAPSHOT_SCOPE_CHANGED', '个人报告的项目授权已变化', 403)
        for item in snapshot.data.get('tasks', []):
            task = self.tasks.get(item['id'])
            if (not task or task.project_id not in projects or task.owner_team_id != snapshot.team_id
                    or not self.service.can_access(task)):
                raise AppError('SNAPSHOT_SCOPE_CHANGED', '个人报告的任务授权已变化', 403)
            for attachment in item.get('attachments', []):
                file = self.files.get(attachment['id'])
                if not file or not self.service.file_access(file):
                    raise AppError('SNAPSHOT_SCOPE_CHANGED', '个人报告的附件授权已变化', 403)
        for work in snapshot.data.get('worklogs', []):
            task = self.tasks.get(work['task_id'])
            if not task or task.project_id not in projects or task.owner_team_id != snapshot.team_id:
                raise AppError('SNAPSHOT_SCOPE_CHANGED', '个人报告的工时授权已变化', 403)
