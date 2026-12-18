"""入口无关的业务用例：Web、MCP、对话草稿共享权限和状态规则。"""
from contextlib import contextmanager
from datetime import date, datetime, timezone
from urllib.parse import urlparse
from collections import defaultdict
from typing import NamedTuple
from zoneinfo import ZoneInfo
from sqlalchemy.orm import load_only
from sqlalchemy import select, update, func, or_, literal_column
from task_center.models import (User, Team, TeamMember, Project, ProjectMember, ProjectTeam, Task,
    TaskOwner, TaskCollaborator, TaskLink, TaskDependency, WorkLog, Delivery, TaskReview, TaskEvent, PlanVersion,
    File, TaskFile, Milestone, Availability, AuditEvent, AssigneeRecommendation, Customer, ProjectCustomer, now, uid)
from task_center.core.errors import AppError
from task_center.execution_records import FlowNode, Handoff
from task_center.core.security import reads_organization
from task_center.task_types import TASK_TYPES

TYPES = set(TASK_TYPES)
PRIORITIES = {"low", "normal", "high", "urgent"}

class DeliveryStatus(NamedTuple):
    count: int = 0
    submitted_at: str | None = None
    returned: bool = False
    reason: str = ''

def _delivery_review(data, *, interactive=False):
    """执行端自述与服务端提示分开保存。只检查说明，绝不改写证据。"""
    review = data.get('delivery_review')
    if 'delivery_review' in data and (not isinstance(review, str) or not review.strip() or len(review) > 500):
        raise AppError('VALIDATION_ERROR', '交付审校记录须为 1 至 500 字的非空文本')
    summary = data['summary'].casefold()
    hints = []
    if any(term in summary for term in ('全面赋能', '全面提升', '显著提升', '彻底解决', 'game-changing')):
        hints.append('交付说明含笼统评价，请核对具体变化')
    if any(term in summary for term in ('希望这对您有帮助', '作为一个ai', 'as an ai', 'hope this helps')):
        hints.append('交付说明可能残留对话用语')
    if not str(data.get('test_evidence') or '').strip():
        hints.append('未填写验证证据，请核对验证范围')
    warnings = data.get('quality_warnings', [])
    if (not isinstance(warnings,list) or len(warnings)>10 or
            any(not isinstance(item,str) or not item.strip() or len(item)>150 for item in warnings)):
        raise AppError('VALIDATION_ERROR','本机审校提示最多 10 条，每条 1 至 150 字')
    for warning in dict.fromkeys(item.strip() for item in warnings):
        hints.append(('送验前提示 · ' if interactive else '本机提示 · ') + warning)
    return review, hints


def recycled(task):
    fields = task.fields or {}
    return bool(fields.get('_discarded_draft') or fields.get('_discarded_task'))


def agent_executable(task):
    return task.execution_mode!="remote" and (task.fields or {}).get("agent_execution_allowed") is not False

def ai_execution_ready(task, user_id, credential_id=None):
    entry = (task.ai_confirmations or {}).get(user_id, {})
    if entry.get('relay_id'):
        from sqlalchemy.orm import object_session
        from task_center.codex_relay import LIVE, state
        from task_center.workbench_models import CodexRelay
        db = object_session(task)
        relay = db.get(CodexRelay,entry['relay_id']) if db else None
        if (not relay or relay.task_id != task.id or relay.user_id != user_id or state(db,relay) not in LIVE
                or credential_id is not None and relay.credential_id != credential_id):
            return False
    return bool(agent_executable(task) and entry.get('at') and entry.get('instructions', '').strip())


def clear_ai_confirmations(task):
    # Keep the instructions for each person to review before opting in again.
    return {user: dict(entry, at=None) for user, entry in (task.ai_confirmations or {}).items()}


def serialize(model):
    if isinstance(model,dict):return dict(model)
    if not hasattr(model,"__table__"):return vars(model).copy()
    return {c.name: getattr(model, c.name) for c in model.__table__.columns if c.name != 'ai_confirmations'}

def check_date(value, name):
    if value:
        try: date.fromisoformat(value)
        except (TypeError, ValueError): raise AppError("VALIDATION_ERROR", f"{name} 必须为 YYYY-MM-DD")

def has_value(value):
    return bool(value.strip()) if isinstance(value,str) else bool(value)

def _resume_plan(task, data):
    today = datetime.now(ZoneInfo('Asia/Shanghai')).date()
    if 'start_date' in data or 'due_date' in data:
        try:
            start = date.fromisoformat(data.get('start_date'))
            due = date.fromisoformat(data.get('due_date'))
            if start.isoformat() != data['start_date'] or due.isoformat() != data['due_date']:
                raise ValueError()
        except (TypeError, ValueError):
            raise AppError('VALIDATION_ERROR', '请填写新的开始和截止日期，格式为 YYYY-MM-DD')
        if start < today:
            raise AppError('VALIDATION_ERROR', '开始日期不能早于恢复当天')
        if due < start:
            raise AppError('VALIDATION_ERROR', '截止日期不能早于开始日期')
    else:
        # 旧客户端只传版本。历史导入任务可能缺少日期或暂停前状态。
        def original(value):
            try:
                return date.fromisoformat(value)
            except (ValueError, TypeError):
                return None
        old_start, old_due = original(task.start_date), original(task.due_date)
        start = today
        due = max(today, old_due or today)
        if old_start and old_due and old_due >= old_start:
            try:
                due = today + (old_due - old_start)
            except OverflowError:
                raise AppError('VALIDATION_ERROR', '原计划跨度过长，请手动设置新的开始和截止日期')
    return {'start_date': start.isoformat(), 'due_date': due.isoformat()}

def _task_reason(data, label):
    reason = data.get('reason')
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 10000:
        raise AppError('VALIDATION_ERROR', f'请填写{label}原因，最多 10000 字')
    return reason.strip()

def invalidate_task_leases(db, task_ids):
    from task_center.entrypoints.mcp.models import TaskLease
    db.execute(update(TaskLease).where(
        TaskLease.active.is_(True), TaskLease.task_id.in_(task_ids)
    ).values(active=False).execution_options(synchronize_session='fetch'))

def _imported_pending_review(task: Task) -> bool:
    return (
        task.status == 'pending_review'
        and bool(task.source_batch_id)
        and (task.source_status or '').startswith('开发完成')
    )


class TaskService:
    def __init__(self, db, actor, file_authorizer=None, member_operations=False):
        self.db, self.actor = db, actor
        self.file_authorizer=file_authorizer
        self.member_operations=bool(member_operations)
        self.author_only = member_operations == 'author'
        required = 'workbench:author' if self.author_only else 'tasks:manage'
        if self.member_operations and (not actor.agent_id or required not in actor.scopes):
            raise AppError("FORBIDDEN","任务管理需要独立tasks:manage授权",403)
        self._view_cache=None

    def finish(self):
        if self.db.info.get("defer_commit"): self.db.flush()
        else: self.db.commit()

    def write_lock(self):
        if not self.db.info.get('defer_commit'):
            raw=self.db.connection().connection.driver_connection
            if not raw.in_transaction:self.db.connection().exec_driver_sql('BEGIN IMMEDIATE')

    def task_files(self,task_id):
        if self._view_cache is not None:return self._view_cache['files'].get(task_id,[])
        ids=select(TaskFile.file_id).where(TaskFile.task_id==task_id)
        return list(self.db.scalars(select(File).where(or_(File.task_id==task_id,File.id.in_(ids)))))

    def file_visible(self,file):
        if self.file_access(file):return True
        if self.file_authorizer:
            try:return bool(self.file_authorizer(file))
            except AppError:return False
        return False

    def team_ids(self):
        return list(self.db.scalars(select(TeamMember.team_id).where(TeamMember.user_id == self.actor.id)))

    def _visible_projects_query(self):
        q=select(Project)
        if self.actor.agent_id:
            q=q.where(Project.id.in_(self.actor.project_ids))
        elif not reads_organization(self.actor):
            ids=select(ProjectMember.project_id).where(ProjectMember.user_id==self.actor.id)
            q=q.where(Project.id.in_(ids))
        return q

    def get_visible_projects(self, *, with_relations=False):
        query = self._visible_projects_query()
        # 旧项目没有创建时间。按 SQLite 原入库顺序提供稳定的次序，不向客户端暴露行号。
        if self.db.get_bind().dialect.name == 'sqlite':
            query = query.order_by(literal_column('projects.rowid'))
        projects = {p.id: dict(serialize(p), manager_ids=[]) for p in self.db.scalars(query)}
        if not projects:
            return []
        ids = list(projects)
        if with_relations:
            for project in projects.values():
                project.update(members=[], team_ids=[], customer_links=[])
            for member in self.db.scalars(select(ProjectMember).where(ProjectMember.project_id.in_(ids))):
                projects[member.project_id]['members'].append(serialize(member))
                if member.role == 'manager':
                    projects[member.project_id]['manager_ids'].append(member.user_id)
            for pid, team_id in self.db.execute(select(ProjectTeam.project_id, ProjectTeam.team_id).where(
                    ProjectTeam.project_id.in_(ids))):
                projects[pid]['team_ids'].append(team_id)
            for link in self.db.scalars(select(ProjectCustomer).where(ProjectCustomer.project_id.in_(ids))):
                projects[link.project_id]['customer_links'].append(serialize(link))
        else:
            managers = select(ProjectMember.project_id, ProjectMember.user_id).where(
                ProjectMember.project_id.in_(ids), ProjectMember.role == 'manager')
            for pid, uid in self.db.execute(managers):
                projects[pid]['manager_ids'].append(uid)
        return list(projects.values())

    def project_access(self, project_id):
        if self._view_cache is not None:return project_id in self._view_cache['projects']
        if not self.db.get(Project,project_id): return False
        if self.actor.agent_id and project_id not in self.actor.project_ids: return False
        if self.actor.role=="admin" or reads_organization(self.actor): return True
        return bool(self.db.scalar(select(ProjectMember.id).where(ProjectMember.project_id==project_id,ProjectMember.user_id==self.actor.id)))

    def owner_ids(self, task):
        if self._view_cache is not None:return self._view_cache["owners"].get(task.id,[])
        return list(self.db.scalars(select(TaskOwner.user_id).where(TaskOwner.task_id==task.id)))

    def can_create_tasks(self, project_id):
        return not self.actor.agent_id and self.project_access(project_id)

    def viewer_author(self, task):
        return (self.actor.role == 'viewer' and not self.actor.agent_id and task.created_by == self.actor.id
                and self.project_access(task.project_id))

    def viewer_actions(self, task):
        if not self.viewer_author(task):
            return []
        if task.status == 'cancelled' and recycled(task):
            return ['restore_draft' if task.fields.get('_discarded_draft') else 'restore_task']
        if task.status == 'draft':
            return ['edit', 'publish', 'discard_draft', 'set_execution_mode']
        if task.status in ('todo', 'in_progress', 'pending_review', 'paused'):
            return ['edit', 'discard_task']
        return []

    def reads_work(self, task):
        """工时和团队报告可读不代表有修改权限。"""
        if self.actor.role == 'viewer':
            return not self.actor.agent_id and self.project_access(task.project_id)
        return self.manages(task)

    def manages(self, task):
        if self.actor.role == 'viewer':return False
        if self.actor.agent_id and not self.member_operations: return False
        if not self.project_access(task.project_id):return False
        if self.actor.role=="admin": return True
        if task.id and task.status=='draft' and task.created_by==self.actor.id:return True
        if task.id and self.actor.id in self.owner_ids(task):return True
        if self._view_cache is not None:
            pm=self._view_cache['project_roles'].get(task.project_id)
            tm=self._view_cache['team_roles'].get(task.owner_team_id)
            return bool(pm=='manager' or (pm and tm=='manager'))
        pm=self.db.scalar(select(ProjectMember).where(ProjectMember.project_id==task.project_id,ProjectMember.user_id==self.actor.id))
        tm=self.db.scalar(select(TeamMember).where(TeamMember.team_id==task.owner_team_id,TeamMember.user_id==self.actor.id))
        return bool((pm and pm.role=="manager") or (pm and tm and tm.role=="manager"))

    def manages_drafts(self, task):
        if self.actor.role == 'viewer':return self.viewer_author(task)
        if self.actor.agent_id or not self.project_access(task.project_id):return False
        if self.actor.role=='admin':return True
        if self._view_cache is not None:return self._view_cache['project_roles'].get(task.project_id)=='manager'
        return bool(self.db.scalar(select(ProjectMember.id).where(ProjectMember.project_id==task.project_id,ProjectMember.user_id==self.actor.id,ProjectMember.role=='manager')))

    def execution_history_query(self):
        return select(WorkLog.task_id).where(WorkLog.user_id==self.actor.id).union(select(Delivery.task_id).where(Delivery.created_by==self.actor.id),select(TaskEvent.task_id).where(TaskEvent.actor_id==self.actor.id,TaskEvent.action.in_(('start','progress','submit'))))

    def has_execution_history(self, task):
        if self.actor.agent_id and not self.member_operations:return False
        if self._view_cache is not None:return task.id in self._view_cache.get('execution_history',set())
        return bool(self.db.scalar(select(Task.id).where(Task.id==task.id,Task.id.in_(self.execution_history_query())).limit(1)))

    def can_access(self, task, write=False):
        if not task or not self.project_access(task.project_id): return False
        if self.actor.role == 'viewer':
            if write or self.actor.agent_id:return False
            return not recycled(task) or self.viewer_author(task)
        if recycled(task):return self.manages_drafts(task)
        if self.manages(task): return True
        if not write and self.actor.id in self.owner_ids(task):return True
        collaborator=self.actor.id in self._view_cache['collaborators'].get(task.id,[]) if self._view_cache is not None else bool(self.db.scalar(select(TaskCollaborator.id).where(TaskCollaborator.task_id==task.id,TaskCollaborator.user_id==self.actor.id)))
        if task.status=="draft":
            return task.created_by==self.actor.id and (not self.actor.agent_id or "tasks:create" in self.actor.scopes)
        if write: return task.assignee_id==self.actor.id or collaborator
        if (not self.actor.agent_id or self.member_operations) and task.created_by==self.actor.id:return True
        if self.has_execution_history(task):return True
        return task.assignee_id is None or task.assignee_id==self.actor.id or task.acceptor_id==self.actor.id or collaborator

    def _load(self, task_id, write=False):
        task=self.db.get(Task,task_id)
        if not self.can_access(task,write): raise AppError("NOT_FOUND","任务不存在或无权访问",404)
        return task

    def _delivery_summary(self, task_ids: list[str]) -> dict[str, DeliveryStatus]:
        if not task_ids:
            return {}
        latest = (
            select(Delivery.task_id, func.max(Delivery.version).label("version"),
                   func.count(Delivery.id).label("delivery_count"))
            .where(Delivery.task_id.in_(task_ids))
            .group_by(Delivery.task_id).subquery()
        )
        returned = TaskReview.result.in_(('reject','return_accepted'))
        query = (
            select(Delivery.task_id, latest.c.delivery_count, Delivery.created_at,
                   func.max(returned), func.max(TaskReview.reason).filter(returned))
            .join(latest, (Delivery.task_id == latest.c.task_id) & (Delivery.version == latest.c.version))
            .outerjoin(TaskReview, TaskReview.delivery_id == Delivery.id)
            .group_by(Delivery.id, Delivery.task_id, latest.c.delivery_count, Delivery.created_at)
        )
        result = {key: DeliveryStatus(count, stamp, bool(rejected), reason or '')
                  for key, count, stamp, rejected, reason in self.db.execute(query)}
        # Older imports have no Delivery or TaskReview. Never invent a version to carry feedback.
        missing = set(task_ids).difference(result)
        if missing:
            events = select(TaskEvent.task_id,TaskEvent.details).where(
                TaskEvent.task_id.in_(missing), TaskEvent.action.in_(('return_accepted','reject'))
            ).order_by(TaskEvent.created_at.desc(),TaskEvent.id.desc())
            for key, details in self.db.execute(events):
                if details and details.get('historical_without_delivery'):
                    result.setdefault(key, DeliveryStatus(returned=True, reason=details.get('reason') or ''))
        return result

    @staticmethod
    def _display_fields(task, keys=None):
        data={key:getattr(task,key) for key in keys} if keys else serialize(task)
        if _imported_pending_review(task):
            data['progress'] = 100
        return data

    def task_actions(self, task, collaborator_ids, executable):
        actions=[]
        if self.manages_drafts(task):
            if task.status=='draft':actions.append('discard_draft')
            if task.status=='cancelled' and (task.fields or {}).get('_discarded_draft'):actions.append('restore_draft')
        if self.manages(task):
            actions.append('set_owners')
            if task.status!='cancelled':actions.append('set_execution_mode')
            if task.status=='accepted':actions+=['correct_effort_dates']
            if task.status not in ('accepted','cancelled'):actions+=['edit']
            if task.status=='draft': actions+=['publish']
            if task.status in ('todo','in_progress','pending_review'): actions+=['pause']
            if task.status=='paused': actions+=['resume']
            if task.status not in ('accepted','cancelled'): actions+=['reassign','reschedule','cancel']
        if (not self.actor.agent_id and task.status not in ('accepted','cancelled')
                and (self.manages(task) or (task.status != 'draft' and
                     (task.assignee_id == self.actor.id or self.actor.id in collaborator_ids)))):
            actions.append('set_ai_execution')
        if task.status=='todo' and task.assignee_id is None and self.project_access(task.project_id):actions+=['claim']
        if self.can_access(task,True) and task.status!='draft' and task.assignee_id is not None:
            if task.status=='todo':actions+=['start']
            if task.status in ('todo','in_progress'):actions+=['progress','worklog']
            if task.status=='in_progress':actions+=['submit']
            if task.status in ('in_progress','pending_review','accepted'):actions+=['record_test']
        if (not self.actor.agent_id or self.member_operations) and (self.manages(task) or task.acceptor_id==self.actor.id) and task.status=='pending_review':actions+=['accept','reject']
        if not self.actor.agent_id and task.status=='accepted' and (self.manages(task) or task.acceptor_id==self.actor.id):
            actions.append('return_accepted')
        if not self.actor.agent_id and self.manages(task) and task.status=='accepted':actions+=['release']
        if self.actor.agent_id and not self.member_operations and not executable:actions=[]
        if self.actor.role == 'viewer':
            actions = self.viewer_actions(task)
        elif (task.fields or {}).get('_discarded_task'):
            actions = ['restore_task'] if self.manages_drafts(task) else []
        return actions

    def task_dict(self, task):
        data=self._display_fields(task)
        personal = (task.ai_confirmations or {}).get(self.actor.id, {})
        if personal.get('relay_id') and not ai_execution_ready(task, self.actor.id, self.actor.agent_id):
            personal = dict(personal, at=None)
        data.update(ai_execution_confirmed=bool(personal.get('at')),
                    ai_confirmed_at=personal.get('at'),
                    ai_confirmed_by=self.actor.id if personal.get('at') else None,
                    ai_instructions=personal.get('instructions', ''))
        deliveries = self._view_cache["delivery_summary"] if self._view_cache is not None else self._delivery_summary([task.id])
        summary = deliveries.get(task.id, DeliveryStatus())
        returned = task.status in ('todo', 'in_progress') and summary.returned
        data.update(delivery_count=summary.count, latest_delivery_at=summary.submitted_at,
                    returned_for_changes=returned, return_reason=summary.reason if returned else '')
        from task_center.effort import effective_worklogs, effort_fields
        effort_logs=self._view_cache['effort_logs'].get(task.id,[]) if self._view_cache is not None else effective_worklogs(self.db,[task.id])
        if not self.reads_work(task):effort_logs=[w for w in effort_logs if w.user_id==self.actor.id]
        data.update(effort_fields(self.db,task,effort_logs,self._view_cache["efforts"].get(task.id) if self._view_cache is not None else None,cached=self._view_cache is not None))
        data.update(agent_executable=ai_execution_ready(task, self.actor.id, self.actor.agent_id),agent_execution_reason="remote_requires_human" if task.execution_mode=="remote" else ("execution_disabled" if not agent_executable(task) else ("ai_confirmation_required" if not ai_execution_ready(task, self.actor.id, self.actor.agent_id) else "")))
        data['project_status']=(self._view_cache['project_statuses'].get(task.project_id,'active') if self._view_cache is not None else self.db.get(Project,task.project_id).status)
        if data['project_status']=='paused':data.update(agent_executable=False,agent_execution_reason='project_paused')
        data['owner_ids']=self.owner_ids(task)
        names=self._view_cache['users'] if self._view_cache is not None else dict(self.db.execute(select(User.id,User.name).where(User.id.in_(data['owner_ids']))).all())
        data['owner_names']=[names.get(i,'') for i in data['owner_ids']]
        data['has_my_execution_history']=self.has_execution_history(task)
        data['collaborator_ids']=self._view_cache['collaborators'].get(task.id,[]) if self._view_cache is not None else list(self.db.scalars(select(TaskCollaborator.user_id).where(TaskCollaborator.task_id==task.id)))
        data['dependency_ids']=self._view_cache['dependencies'].get(task.id,[]) if self._view_cache is not None else list(self.db.scalars(select(TaskDependency.depends_on_id).where(TaskDependency.task_id==task.id)))
        attached=self.task_files(task.id)
        data['template_file_ids']=[f.id for f in attached if f.kind=='template' and self.file_visible(f)]
        data['source_file_ids']=[f.id for f in attached if f.kind=='source' and self.file_visible(f)]
        data['plan_versions']=self._view_cache['plans'].get(task.id,[]) if self._view_cache is not None else [serialize(p) for p in self.db.scalars(select(PlanVersion).where(PlanVersion.task_id==task.id).order_by(PlanVersion.version))]
        data['customer_name']=self._view_cache['customers'].get(task.customer_id,'') if self._view_cache is not None else (self.db.get(Customer,task.customer_id).name if task.customer_id and self.db.get(Customer,task.customer_id) else '')
        data['missing_fields']=[k for k in ('assignee_id',) if not has_value(getattr(task,k))]
        actions=self.task_actions(task,data['collaborator_ids'],data['agent_executable'])
        data['allowed_actions']=actions
        data['available_actions']=actions
        if self._view_cache is not None:
            data['assignee_name']=self._view_cache['users'].get(task.assignee_id,'')
            data['project_name']=self._view_cache['projects'].get(task.project_id,'')
            data['team_name']=self._view_cache['teams'].get(task.owner_team_id,'')
        else:
            data['assignee_name']=self.db.get(User,task.assignee_id).name if task.assignee_id and self.db.get(User,task.assignee_id) else ''
            data['project_name']=self.db.get(Project,task.project_id).name
            data['team_name']=self.db.get(Team,task.owner_team_id).name
        return data

    def get_task(self, task_id):
        task=self._load(task_id);data=self.task_dict(task)
        from task_center.workspace import WorkspaceService
        data['execution_context']=WorkspaceService(self.db,self.actor).context(task.project_id,task.customer_id)
        return data

    def _task_access_cache(self, task_ids: list[str]) -> dict:
        owners, collaborators = defaultdict(list), defaultdict(list)
        if task_ids:
            for model, entries in ((TaskOwner, owners), (TaskCollaborator, collaborators)):
                for task_id, user_id in self.db.execute(select(model.task_id, model.user_id).where(model.task_id.in_(task_ids))):
                    entries[task_id].append(user_id)
        return {
            'owners': owners, 'collaborators': collaborators,
            'project_roles': dict(self.db.execute(select(ProjectMember.project_id, ProjectMember.role).where(ProjectMember.user_id == self.actor.id)).all()),
            'team_roles': dict(self.db.execute(select(TeamMember.team_id, TeamMember.role).where(TeamMember.user_id == self.actor.id)).all()),
            'execution_history': set(self.db.scalars(self.execution_history_query())) if task_ids and (not self.actor.agent_id or self.member_operations) else set(),
        }

    def related_tasks(self, task_id: str) -> list[dict]:
        """仅供网页详情使用。按发起人的当前权限逐单筛选，关联本身不授予访问权。"""
        source = self._load(task_id)
        if self.actor.agent_id:
            return []
        upstream = select(TaskLink.source_task_id).where(TaskLink.task_id == task_id)
        downstream = select(TaskLink.task_id).where(TaskLink.source_task_id == task_id)
        rows = list(self.db.scalars(
            select(Task).where(Task.project_id == source.project_id, Task.id.in_(upstream.union(downstream)))
            .order_by(Task.created_at.desc(), Task.id)
        ))
        if not rows:
            return []
        previous = self._view_cache
        self._view_cache = {'projects': {source.project_id}, **self._task_access_cache([row.id for row in rows])}
        try:
            return [
                {key: getattr(row, key) for key in ('id', 'number', 'title', 'type', 'status')}
                for row in rows if not recycled(row) and self.can_access(row)
            ]
        finally:
            self._view_cache = previous

    def _list_file_cache(self, rows: list[Task], project_ids: list[str], *, metadata_only=False) -> dict:
        """共享范围按文件的全部任务关系核对，关联任务未命中筛选时也要检查其真实权限。"""
        tasks = {row.id: row for row in rows}
        linked_ids = select(TaskFile.file_id).where(TaskFile.task_id.in_(tasks))
        attached = or_(File.task_id.in_(tasks), File.id.in_(linked_ids))
        query = select(File).where(attached)
        if metadata_only:
            query = query.options(load_only(File.id, File.task_id, File.kind, File.filename, File.size,
                                           File.created_at, File.created_by, File.shared, File.sensitive, File.ready))
        by_id = {f.id: f for f in self.db.scalars(query)}
        files = defaultdict(list)
        contexts = {ident: [] for ident in by_id}
        for f in by_id.values():
            if f.task_id:
                contexts[f.id].append((f.task_id, f.shared))
                if f.task_id in tasks:
                    files[f.task_id].append(f)
        links = select(TaskFile).where(TaskFile.file_id.in_(select(File.id).where(attached)))
        for link in self.db.scalars(links):
            f = by_id.get(link.file_id)
            if not f:
                continue
            contexts[f.id].append((link.task_id, link.shared))
            if link.task_id in tasks and link.task_id != f.task_id:
                files[link.task_id].append(f)
        missing = {tid for refs in contexts.values() for tid, _ in refs if tid not in tasks}
        if missing:
            query = select(Task).where(Task.id.in_(missing), Task.project_id.in_(project_ids))
            tasks.update((task.id, task) for task in self.db.scalars(query))
        return {'files': files, 'file_contexts': contexts, 'file_tasks': tasks,
                **self._task_access_cache(list(tasks))}

    def list_tasks(self, filters=None):
        with self.task_list_scope(filters) as tasks:
            return tasks

    def listed_worklogs(self, task_ids):
        """仅返回本次列表已授权任务的工时。调用者仍按用户或管理权限过滤。"""
        cache=self._view_cache
        if cache is None or 'listed' not in cache:
            raise RuntimeError('读取列表工时需要 task_list_scope')
        requested=cache['listed'].keys() & set(task_ids)
        return [w for w in cache['worklogs'] if w.task_id in requested]

    @contextmanager
    def task_list_scope(self, filters=None, *, selected_ids=None, statistics=False):
        """一次列表或报告内复用权限、附件与全局工时分摊，退出后恢复原上下文。"""
        filters=filters or {};q=select(Task).order_by(Task.created_at.desc(),Task.id.desc())
        discarded_only=filters.get('_discarded_only') is True
        if discarded_only and self.actor.role == 'viewer' and not self.actor.agent_id:
            q = q.where(Task.created_by == self.actor.id, Task.status == 'cancelled')
        elif discarded_only:
            permitted=[p['id'] for p in self.get_visible_projects() if self.manages_drafts(Task(project_id=p['id']))]
            if not permitted:raise AppError('FORBIDDEN','已删除草稿仅项目负责人可查看',403)
            q=q.where(Task.status=='cancelled',Task.project_id.in_(permitted))
        projects=dict(self.db.execute(self._visible_projects_query().with_only_columns(Project.id,Project.name)).all())
        project_ids=list(projects)
        q=q.where(Task.project_id.in_(project_ids))
        if selected_ids is not None:
            q=q.where(Task.id.in_(selected_ids))
        for key,column in (('project_id',Task.project_id),('team_id',Task.owner_team_id),('customer_id',Task.customer_id),('status',Task.status),('type',Task.type)):
            if filters.get(key):
                value=filters[key];q=q.where(column.in_(value) if isinstance(value,list) else column==value)
        if filters.get('assignee_id'):
            executors=filters['assignee_id'] if isinstance(filters['assignee_id'],list) else [filters['assignee_id']]
            q=q.where(or_(Task.assignee_id.in_(executors),Task.id.in_(select(TaskCollaborator.task_id).where(TaskCollaborator.user_id.in_(executors)))))
        execution=or_(Task.assignee_id==self.actor.id,Task.id.in_(select(TaskCollaborator.task_id).where(TaskCollaborator.user_id==self.actor.id)))
        owner=Task.id.in_(select(TaskOwner.task_id).where(TaskOwner.user_id==self.actor.id))
        acceptance=(Task.status=='pending_review') & or_(Task.acceptor_id==self.actor.id,owner) if not self.actor.agent_id or self.member_operations else False
        scope=filters.get('task_scope','all')
        if scope not in ('all','related'):raise AppError('VALIDATION_ERROR','任务范围须为all或related')
        if scope=='related':q=q.where(or_(execution,owner,Task.acceptor_id==self.actor.id,Task.created_by==self.actor.id,Task.id.in_(self.execution_history_query()) if not self.actor.agent_id or self.member_operations else False))
        if filters.get('mine'):
            history=filters.get('mine_history') in (True,'true','1','yes') or bool(filters.get('status'))
            q=q.where(or_((Task.assignee_id.is_(None) & (Task.status=='todo')) if filters.get('include_unassigned') is True else False,execution,acceptance,Task.id.in_(self.execution_history_query()) if history and not self.actor.agent_id else False))
            if not history:q=q.where(Task.status.in_(('todo','in_progress','pending_review')))
        if filters.get('q'):
            needle=str(filters['q'])[:200];q=q.where(or_(Task.title.contains(needle,autoescape=True),Task.number.contains(needle,autoescape=True)))
        if filters.get('updated_since'):q=q.where(Task.updated_at>=filters['updated_since'])
        include_published = filters.get('include_published') in ('true', '1', True)
        rows = [task for task in self.db.scalars(q) if selected_ids is not None or (
            recycled(task) == discarded_only and (not discarded_only or include_published
                                                     or (task.fields or {}).get('_discarded_draft'))
        )]
        task_ids=[t.id for t in rows]
        deps=defaultdict(list);plans=defaultdict(list)
        if statistics:
            file_cache = self._task_access_cache(task_ids)
        else:
            for r in self.db.scalars(select(TaskDependency).where(TaskDependency.task_id.in_(task_ids))):deps[r.task_id].append(r.depends_on_id)
            for r in self.db.scalars(select(PlanVersion).where(PlanVersion.task_id.in_(task_ids)).order_by(PlanVersion.version)):plans[r.task_id].append(serialize(r))
            file_cache = self._list_file_cache(rows, project_ids)
        from task_center.effort import effective_worklogs
        from task_center.models import DateEffort
        previous=self._view_cache
        cache=dict(projects=projects,project_statuses=dict(self.db.execute(select(Project.id,Project.status)).all()),
                   customers=dict(self.db.execute(select(Customer.id,Customer.name)).all()),
                   users=dict(self.db.execute(select(User.id,User.name)).all()), **file_cache)
        self._view_cache=cache
        try:
            listed={t.id:t for t in rows if self.can_access(t)}
            if selected_ids is not None:
                if any(tid not in listed for tid in selected_ids):
                    raise AppError('NOT_FOUND','任务不存在或无权访问',404)
                listed={tid:listed[tid] for tid in selected_ids}
            cache['listed']=listed
            cache['worklogs']=effective_worklogs(self.db,list(listed))
            if statistics:
                yield [self._statistics_row(t) for t in listed.values()]
            else:
                effort_logs=defaultdict(list)
                for w in cache['worklogs']:effort_logs[w.task_id].append(w)
                cache.update(effort_logs=effort_logs,
                             efforts={e.task_id:e for e in self.db.scalars(select(DateEffort).where(DateEffort.task_id.in_(listed)))},
                             teams=dict(self.db.execute(select(Team.id,Team.name)).all()),
                             dependencies=deps,plans=plans,delivery_summary=self._delivery_summary(list(listed)))
                yield [self.task_dict(t) for t in listed.values()]
        finally:
            self._view_cache=previous

    def _statistics_row(self, task):
        """周期统计及下钻所需字段，省去任务编辑、材料、AI 和历史版本。"""
        keys=('id','number','title','type','priority','status','owner_team_id','project_id','customer_id',
              'assignee_id','acceptor_id','created_at','start_date','due_date','completed_at','accepted_at',
              'actual_start_at','blocked_reason','progress','estimated_minutes')
        return dict(self._display_fields(task,keys), owner_ids=self.owner_ids(task),
                    project_name=self._view_cache['projects'].get(task.project_id,''),
                    assignee_name=self._view_cache['users'].get(task.assignee_id,''),
                    collaborator_ids=self._view_cache['collaborators'].get(task.id,[]),
                    project_status=self._view_cache['project_statuses'].get(task.project_id,'active'))

    def _validate(self, data):
        if 'execution_mode' in data and data['execution_mode'] not in ('standard','remote'):raise AppError('VALIDATION_ERROR','任务执行方式无效')
        if 'title' in data and (not isinstance(data['title'],str) or not data['title'].strip() or len(data['title'])>300):raise AppError('VALIDATION_ERROR','标题须为1–300字')
        if 'type' in data and data['type'] not in TYPES:raise AppError('VALIDATION_ERROR','不支持的任务类型')
        if 'priority' in data and data['priority'] not in PRIORITIES:raise AppError('VALIDATION_ERROR','不支持的优先级')
        for key in ('start_date','due_date','test_date','review_date','release_date','blocked_until'):
            check_date(data.get(key),key)
        if data.get('start_date') and data.get('due_date') and data['start_date']>data['due_date']:raise AppError('VALIDATION_ERROR','完成日期不能早于开始日期')
        for key in ('estimated_minutes','progress'):
            if key in data and (isinstance(data[key],bool) or not isinstance(data[key],int) or data[key]<0 or data[key]>(100 if key=='progress' else 1000000)):raise AppError('VALIDATION_ERROR',f'{key} 超出范围')
        if 'fields' in data and not isinstance(data['fields'],dict):raise AppError('VALIDATION_ERROR','类型字段必须为对象')
        from task_center.github_reference import normalize_github_issue_fields
        normalize_github_issue_fields(data)
        for key in ('description','acceptance_criteria','deliverable','blocked_reason'):
            if key in data and (not isinstance(data[key],str) or len(data[key])>100000):raise AppError('VALIDATION_ERROR',f'{key} 必须为不超过100000字的文本')

    def _default_acceptor(self, task):
        # 自建者可跨项目登记，但只读身份不能代为验收。优先项目内的任务负责人。
        owners = self.owner_ids(task)
        candidate = self.db.get(User, owners[0] if owners else task.created_by)
        if candidate and candidate.role == 'admin':
            return candidate.id
        people = self.db.execute(select(User.id, ProjectMember.role).join(
            ProjectMember, ProjectMember.user_id == User.id).where(
            ProjectMember.project_id == task.project_id, User.role != 'viewer').order_by(User.id)).all()
        project_users = dict(people)
        for uid in owners:
            if uid in project_users:
                return uid
        for uid, role in people:
            if role == 'manager':
                return uid
        raise AppError('VALIDATION_ERROR','请指定有验收权限的项目成员')

    def _members(self, task, data, *, editing=False):
        customer_id=data.get('customer_id',getattr(task,'customer_id',None))
        if customer_id and not self.db.get(Customer,customer_id):raise AppError('VALIDATION_ERROR','客户不存在')
        for key in ('assignee_id','acceptor_id'):
            member_id=data.get(key,getattr(task,key,None))
            if member_id:
                # 已发布任务只改正文时，旧身份变更不能阻止保存。新分工及发布时仍复核。
                if editing and task.status != 'draft' and key not in data:
                    continue
                user=self.db.get(User,member_id)
                if key=='acceptor_id' and user and user.role=='viewer':
                    if task.status != 'draft' or member_id != task.acceptor_id:
                        raise AppError('VALIDATION_ERROR','只读成员不能作为验收人')
                    # 旧草稿的验收人已转为只读，发布时会重新分配。
                    continue
                pm=self.db.scalar(select(ProjectMember.id).where(ProjectMember.project_id==task.project_id,ProjectMember.user_id==member_id))
                if not user or (user.role!='admin' and not pm):raise AppError('VALIDATION_ERROR',f'{key} 必须是获准项目的有效成员')
        if not self.db.scalar(select(ProjectTeam.id).where(ProjectTeam.project_id==task.project_id,ProjectTeam.team_id==task.owner_team_id)):raise AppError('VALIDATION_ERROR','主责团队未获项目授权')

    def _event(self,task,action,details=None):
        payload=dict(details or {})
        if action in ('publish', 'reassign', 'submit', 'reject', 'return_accepted'):
            # 接收人随事件冻结，改派不能改变历史路线。
            payload['receiver_id'] = task.acceptor_id if action == 'submit' else task.assignee_id
        if action in ('publish','claim','reassign','start','progress','pause','resume','submit',
                      'reject','return_accepted','record_test','set_owners'):
            # 仅保存历史分工与状态，不复制工时内容、文件或会话原文。
            executors = list(self.db.scalars(select(TaskCollaborator.user_id).where(TaskCollaborator.task_id == task.id)))
            reviewers = list(self.db.scalars(select(TaskOwner.user_id).where(TaskOwner.task_id == task.id)))
            # 任务事件也供受限成员读取。只冻结当时是否被前置阻塞，不存前置编号或标题。
            unresolved = task.status == 'todo' and bool(self.db.scalar(
                select(TaskDependency.id).join(Task, Task.id == TaskDependency.depends_on_id)
                .where(TaskDependency.task_id == task.id, Task.status != 'accepted').limit(1)))
            payload['office_after'] = dict(
                status=task.status, priority=task.priority, progress=task.progress, blocked=bool(task.blocked_reason),
                dependency_blocked=unresolved, due_date=task.due_date, created_at=task.created_at,
                needs_claim=task.status == 'todo' and not task.assignee_id,
                paused_review=task.status == 'paused' and (task.fields or {}).get('_paused_from') == 'pending_review',
                executors=list(filter(None, [task.assignee_id, *executors])),
                reviewers=list(filter(None, [task.acceptor_id, *reviewers])))
        if self.actor.agent_id:payload['agent_id']=self.actor.agent_id
        self.db.add(TaskEvent(task_id=task.id,actor_id=self.actor.id,action=action,details=payload))
        self.db.add(AuditEvent(actor_id=self.actor.agent_id or self.actor.id,action='task.'+action,details={'task_id':task.id,**payload}))

    def _mutate(self, task, version, values):
        from task_center.handoff import pending
        if pending(self.db, task.id):
            raise AppError('HANDOFF_BLOCKED', '任务正在交接，须先完成交接或核对后解除冻结', 409)
        if not isinstance(version,int) or isinstance(version,bool):raise AppError('VALIDATION_ERROR','必须提供 expected_version')
        if values.get('ai_execution_confirmed') is False and 'ai_confirmations' not in values:
            values['ai_confirmations'] = clear_ai_confirmations(task)
        old=self.task_dict(task)
        result=self.db.execute(update(Task).where(Task.id==task.id,Task.version==version).values(**values,version=version+1,updated_at=now()).execution_options(synchronize_session=False))
        if result.rowcount!=1:
            self.db.rollback();raise AppError('VERSION_CONFLICT','任务已被更新，请刷新后重试',409,{'current_version':self.db.get(Task,task.id).version})
        self.db.refresh(task)
        return old

    def create_task(self,data):
        if self.actor.role == 'viewer' and (self.actor.agent_id or self.db.info.get('draft_write_source')):
            raise AppError('FORBIDDEN', '只读成员只能本人创建任务', 403)
        data=dict(data);created=now()
        if 'related_task_id' in data:
            self.write_lock()
            if self.actor.agent_id or self.db.info.get('draft_write_source') == 'model':
                raise AppError('FORBIDDEN', '关联草稿需由成员创建', 403)
            origin_id = data['related_task_id']
            if not isinstance(origin_id, str) or not origin_id:
                raise AppError('VALIDATION_ERROR', '关联任务编号无效')
            origin = self._load(origin_id)
            if origin.project_id != data.get('project_id') or recycled(origin):
                raise AppError('NOT_FOUND', '本项目内未找到可关联的任务', 404)
            if data.get('source_file_ids') or data.get('template_file_ids'):
                raise AppError('VALIDATION_ERROR', '请在原单按权限查看材料，不随关联复制文件')
        if self.actor.agent_id:
            if not data.get('start_date'):data['start_date']=datetime.fromisoformat(created).astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat()
            if not data.get('acceptor_id'):
                owners=data.get('owner_ids');data['acceptor_id']=owners[0] if isinstance(owners,list) and owners else self.actor.id
        self._validate(data)
        if set(data.get('fields',{}))&{'source','_paused_from','_discarded_draft','_discarded_task'}:raise AppError('FIELD_LOCKED','来源档案及暂停状态由系统维护',409)
        for key in ('project_id','owner_team_id','title'):
            if not data.get(key):raise AppError('VALIDATION_ERROR',f'缺少 {key}')
        if not self.project_access(data['project_id']):raise AppError('FORBIDDEN','无项目权限',403)
        prototype=Task(project_id=data['project_id'],owner_team_id=data['owner_team_id'])
        if not self.actor.agent_id and not self.can_create_tasks(data['project_id']):raise AppError('FORBIDDEN','无项目任务创建权限',403)
        if self.actor.agent_id and 'tasks:create' not in self.actor.scopes:raise AppError('FORBIDDEN','无新增草稿权限',403)
        permitted={'execution_mode','title','type','priority','project_id','owner_team_id','customer_id','assignee_id','acceptor_id','description','acceptance_criteria','deliverable','estimated_minutes','start_date','due_date','test_date','review_date','release_date','require_file','fields','milestone_id','recommendation_id'}
        task=Task(id=uid(),number='TC-'+uid()[:10].upper(),created_by=self.actor.id,created_at=created,**{k:v for k,v in data.items() if k in permitted})
        self._members(task,data)
        if task.milestone_id:
            milestone=self.db.get(Milestone,task.milestone_id)
            if not milestone or milestone.project_id!=task.project_id:raise AppError('VALIDATION_ERROR','里程碑不属于该项目')
        self.db.add(task);self.db.flush();self._relations(task,{'owner_ids':[self.actor.id],**data});self._event(task,'create');self._recommendation_event(task,binding_new=True)
        if 'related_task_id' in data:
            self.db.add(TaskLink(task_id=task.id, source_task_id=data['related_task_id']))
        self.finish();return self.task_dict(task)

    def _relations(self, task, data):
        existing_ids={f.id for f in self.task_files(task.id)}
        attachments=[]
        for kind,key in [('template','template_file_ids'),('source','source_file_ids')]:
            if key not in data:continue
            if task.status!='draft':raise AppError('INVALID_TRANSITION','发布后模板及来源关系固定')
            ids=data[key]
            if not isinstance(ids,list) or any(not isinstance(i,str) for i in ids):raise AppError('VALIDATION_ERROR','附件编号须为数组')
            if len(set(ids)|existing_ids)>20:raise AppError('QUOTA_EXCEEDED','单任务最多20个附件')
            for ident in set(ids):
                file=self.db.get(File,ident)
                allowed=file and (self.file_access(file) or (self.file_authorizer and self.file_authorizer(file)))
                if not file or file.kind!=kind or not file.ready or not allowed:raise AppError('VALIDATION_ERROR','文件无效、尚未就绪或无权关联')
                if ident not in existing_ids:attachments.append(file);existing_ids.add(ident)
        if len(existing_ids)>20:raise AppError('QUOTA_EXCEEDED','单任务最多20个附件')
        for file in attachments:self.db.add(TaskFile(task_id=task.id,file_id=file.id,shared=False))
        for key,model,field in [('owner_ids',TaskOwner,'user_id'),('collaborator_ids',TaskCollaborator,'user_id'),('dependency_ids',TaskDependency,'depends_on_id')]:
            if key not in data:continue
            ids=data[key]
            if not isinstance(ids,list) or len(ids)>100 or any(not isinstance(i,str) for i in ids) or (key=='owner_ids' and not ids):raise AppError('VALIDATION_ERROR',f'{key} 格式或数量错误')
            self.db.query(model).filter(model.task_id==task.id).delete()
            for ident in set(ids):
                if key=='owner_ids':
                    user=self.db.get(User,ident)
                    member=self.db.scalar(select(ProjectMember.id).where(ProjectMember.project_id==task.project_id,ProjectMember.user_id==ident))
                    default_creator=ident==task.created_by and ident==self.actor.id and (
                        (task.version==1 and self.actor.role=='admin') or self.viewer_author(task))
                    if not user or (not member and not default_creator):raise AppError('VALIDATION_ERROR','任务负责人必须是有效项目成员')
                elif key=='collaborator_ids':
                    user=self.db.get(User,ident)
                    if not user or not self.db.scalar(select(ProjectMember.id).where(ProjectMember.project_id==task.project_id,ProjectMember.user_id==ident)):raise AppError('VALIDATION_ERROR','共同执行人必须是有效项目成员')
                else:
                    dep=self.db.get(Task,ident)
                    if not dep or dep.project_id!=task.project_id or dep.id==task.id:raise AppError('VALIDATION_ERROR','依赖必须是同项目的其他任务')
                    seen=set();pending=[ident]
                    while pending:
                        cur=pending.pop()
                        if cur==task.id:raise AppError('VALIDATION_ERROR','任务依赖不能形成循环')
                        if cur in seen:continue
                        seen.add(cur);pending.extend(self.db.scalars(select(TaskDependency.depends_on_id).where(TaskDependency.task_id==cur)))
                self.db.add(model(task_id=task.id,**{field:ident}))

    def _validate_ticket_move(self, task: Task, data: dict) -> None:
        project_id = data['project_id']
        if not isinstance(project_id, str) or not project_id.strip():
            raise AppError('VALIDATION_ERROR', '请选择所属项目')
        if not self.can_create_tasks(project_id):
            raise AppError('FORBIDDEN', '无项目任务创建权限', 403)

        # 在目标项目复核既有分工，版本检查通过前不修改原工单。
        target = Task(project_id=project_id, owner_team_id=task.owner_team_id, status=task.status,
                      assignee_id=task.assignee_id, acceptor_id=task.acceptor_id, customer_id=task.customer_id)
        self._members(target, data)
        members = set(self.db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id == project_id)))
        collaborators = self.db.scalars(select(TaskCollaborator.user_id).where(TaskCollaborator.task_id == task.id))
        if not members.issuperset(collaborators):
            raise AppError('VALIDATION_ERROR', '共同执行人必须是有效项目成员')
        if 'owner_ids' not in data:
            missing = set(self.owner_ids(task)) - members
            # 沿用建单时对管理员和只读创建人的默认负责人例外。
            if task.created_by in missing and (self.viewer_author(task) or
                                               self.db.get(User, task.created_by).role == 'admin'):
                missing.remove(task.created_by)
            if missing:
                raise AppError('VALIDATION_ERROR', '任务负责人必须是有效项目成员')

        dependency = select(TaskDependency.id).where(or_(
            TaskDependency.task_id == task.id, TaskDependency.depends_on_id == task.id))
        link = select(TaskLink.task_id).where(or_(
            TaskLink.task_id == task.id, TaskLink.source_task_id == task.id))
        if task.milestone_id or self.db.scalar(dependency) or self.db.scalar(link):
            raise AppError('VALIDATION_ERROR', '工单已有里程碑、任务依赖或关联任务，无法跨项目移动')

    def update_task(self,task_id,data):
        self.write_lock()
        task=self._load(task_id,write=self.actor.role!='viewer')
        author=self.viewer_author(task)
        if self.actor.role=='viewer' and ('edit' not in self.viewer_actions(task) or self.db.info.get('draft_write_source')):
            raise AppError('FORBIDDEN','只读成员只能编辑自己创建的未关闭任务',403)
        self._validate(data)
        if 'owner_ids' in data and (self.actor.agent_id or not (self.manages(task) or (author and task.status=='draft'))):raise AppError('FORBIDDEN','无任务负责人管理权限',403)
        if self.actor.agent_id and not self.member_operations and not ai_execution_ready(task, self.actor.id, self.actor.agent_id):raise AppError('AGENT_EXECUTION_FORBIDDEN','任务尚未由人工确认AI自主执行',403)
        previous_recommendation=task.recommendation_id
        if ((self.actor.agent_id and not self.member_operations) or self.db.info.get('draft_write_source')=='model') and (not agent_executable(task) or self.db.get(Project,task.project_id).status=='paused'):raise AppError('AGENT_EXECUTION_FORBIDDEN','远程处理任务须由人员操作',403)
        if self.actor.agent_id and 'fields' in data and data['fields'].get('agent_execution_allowed') != (task.fields or {}).get('agent_execution_allowed'):raise AppError('FORBIDDEN','Agent不可调整执行授权',403)
        if 'fields' in data:
            incoming=data['fields'];existing=task.fields or {};key='_discarded_draft'
            if (key in incoming)!=(key in existing) or type(incoming.get(key)) is not type(existing.get(key)) or incoming.get(key)!=existing.get(key):raise AppError('FIELD_LOCKED','回收站状态由系统维护',409)
            for key in ('source','_paused_from','_discarded_task'):
                if data['fields'].get(key)!=task.fields.get(key):raise AppError('FIELD_LOCKED','来源档案及暂停状态不可通过编辑修改',409)
        if task.status=='draft':
            permitted={'title','type','priority','customer_id','assignee_id','acceptor_id','description','acceptance_criteria','deliverable','estimated_minutes','start_date','due_date','test_date','review_date','release_date','require_file','fields','milestone_id','recommendation_id'}
        else:
            permitted={'description','fields'}
            if not self.actor.agent_id or self.member_operations:
                if not (self.manages(task) or author):raise AppError('FORBIDDEN','无任务编辑权限',403)
                if task.status in ('accepted','cancelled'):raise AppError('INVALID_TRANSITION','已关闭任务不能通过通用编辑修改',409)
                permitted={'title','type','priority','customer_id','description','acceptance_criteria','deliverable','due_date'}
                if task.type == 'ticket' and not self.actor.agent_id:
                    permitted.add('project_id')
        illegal=set(data)-permitted-{'expected_version','owner_ids','collaborator_ids','dependency_ids','template_file_ids','source_file_ids'}
        if illegal:raise AppError('VALIDATION_ERROR','不允许修改字段',details={'fields':sorted(illegal)})
        if task.status!='draft' and ('collaborator_ids' in data or 'dependency_ids' in data):raise AppError('FORBIDDEN','不能修改已发布任务的协作范围',403)
        meta=None;changed=[]
        if task.status=='draft':
            from task_center.integrations.records import DraftMeta
            meta=self.db.scalar(select(DraftMeta).where(DraftMeta.task_id==task.id))
            current=self.task_dict(task)
            changed=[k for k,v in data.items() if k!='expected_version' and current.get(k)!=v]
            if meta and ((self.actor.agent_id and not self.member_operations) or self.db.info.get('draft_write_source') in ('model','conversation_context')) and set(changed)&set(meta.locked_fields):raise AppError('FIELD_LOCKED','不能覆盖已人工确认的草稿字段',409,{'fields':sorted(set(changed)&set(meta.locked_fields))})
        moving = data.get('project_id', task.project_id) != task.project_id
        if moving:
            self._validate_ticket_move(task, data)
        else:
            self._members(task,data,editing=True)
        values={k:v for k,v in data.items() if k in permitted}
        if moving:
            values['recommendation_id'] = None
        scope_fields={'project_id','assignee_id','collaborator_ids','title','type','customer_id','description','acceptance_criteria','deliverable','dependency_ids','source_file_ids','template_file_ids','fields','require_file'}
        previous=self.task_dict(task)
        scope_changed=any(key in data and data[key]!=previous.get(key) for key in scope_fields)
        if self.actor.agent_id and not self.member_operations and scope_changed:raise AppError('FORBIDDEN','Agent不能改写已确认的执行范围，请由人员编辑后重新确认',403)
        invalidate_ai = bool(task.ai_confirmations or task.ai_execution_confirmed) and (
            scope_changed or values.get('execution_mode') == 'remote')
        if invalidate_ai:values.update(ai_execution_confirmed=False,ai_confirmed_by=None,ai_confirmed_at=None)
        if task.status!='draft' and data.get('due_date') and task.start_date and data['due_date']<task.start_date:raise AppError('VALIDATION_ERROR','截止日期不能早于任务开始日期')
        old_due=task.due_date
        self._mutate(task,data.get('expected_version'),values)
        if invalidate_ai or moving:
            from task_center.entrypoints.mcp.models import TaskLease
            for lease in self.db.scalars(select(TaskLease).where(TaskLease.task_id==task.id)):lease.active=False
        if task.status!='draft' and old_due!=task.due_date:
            seq=(self.db.scalar(select(func.max(PlanVersion.version)).where(PlanVersion.task_id==task.id)) or 0)+1
            self.db.add(PlanVersion(task_id=task.id,version=seq,start_date=task.start_date,due_date=task.due_date,test_date=task.test_date,review_date=task.review_date,release_date=task.release_date,reason='任务编辑调整截止时间'))
        if task.status=='draft' and meta is None:
            from task_center.integrations.records import DraftMeta
            meta=DraftMeta(task_id=task.id,conversation_id=None,source_key='standalone-task:'+task.id,locked_fields=[])
            self.db.add(meta)
        self._relations(task,data);self._event(task,'edit',{'changed_fields':[key for key in data if key!='expected_version' and data[key]!=previous.get(key)],'ai_confirmation_revoked':bool(invalidate_ai)})
        if 'recommendation_id' in data or 'assignee_id' in data:self._recommendation_event(task,binding_new=task.recommendation_id!=previous_recommendation)
        if meta and not self.actor.agent_id and self.db.info.get('draft_write_source') not in ('model','conversation_context'):
            from task_center.integrations.records import DraftRevision
            meta.locked_fields=sorted(set(meta.locked_fields)|set(changed))
            self.db.add(DraftRevision(task_id=task.id,version=task.version,source='human',fields=self.task_dict(task)))
        elif meta and self.db.info.get('draft_write_source')=='conversation_context':
            from task_center.integrations.records import DraftRevision
            self.db.add(DraftRevision(task_id=task.id,version=task.version,source='context',fields=self.task_dict(task)))
        elif meta and self.actor.agent_id:
            from task_center.integrations.records import DraftRevision
            self.db.add(DraftRevision(task_id=task.id,version=task.version,source='agent',fields=self.task_dict(task)))
        self.finish();return self.task_dict(task)

    def _recommendation_event(self,task,binding_new=False):
        if not task.recommendation_id:return
        rec=self.db.get(AssigneeRecommendation,task.recommendation_id)
        if not rec or rec.project_id!=task.project_id or (binding_new and rec.actor_id!=self.actor.id):raise AppError('VALIDATION_ERROR','推荐记录无效或无权绑定该项目推荐')
        maximum=max((r['score'] for r in rec.candidates),default=None)
        tops=[r['user_id'] for r in rec.candidates if r['score']==maximum]
        self._event(task,'recommendation_selection',{'recommendation_id':rec.id,'recommendation_actor_id':rec.actor_id,'selected_by':self.actor.id,'candidate_ids':[r['user_id'] for r in rec.candidates],'selected_user_id':task.assignee_id,'top_candidate_ids':tops,'overridden':bool(task.assignee_id and task.assignee_id not in tops)})

    def _notify(self,task,action,recipients=None):
        from task_center.extended import enqueue_notification
        enqueue_notification(self.db,task,action,recipients)

    def batch_drafts(self,data):
        if self.actor.agent_id:raise AppError('FORBIDDEN','Agent不可删除或恢复草稿',403)
        action=data.get('action');items=data.get('tasks')
        if set(data)-{'action','tasks'} or action not in ('discard','restore') or not isinstance(items,list) or not 1<=len(items)<=100:raise AppError('VALIDATION_ERROR','请选择1至100条草稿及有效操作',422)
        if any(not isinstance(item,dict) or set(item)!={'id','expected_version'} or not isinstance(item.get('id'),str) or not item['id'] or not isinstance(item.get('expected_version'),int) or isinstance(item.get('expected_version'),bool) for item in items):raise AppError('VALIDATION_ERROR','草稿编号与版本格式无效',422)
        if len({item['id'] for item in items})!=len(items):raise AppError('VALIDATION_ERROR','不能重复选择同一草稿',422)
        self.write_lock()
        previous=self.db.info.get('defer_commit',False)
        try:
            for item in items:
                task=self._load(item['id']);self.db.refresh(task)
                if not self.manages_drafts(task):raise AppError('FORBIDDEN','仅项目负责人可管理草稿回收站',403)
                if task.version!=item['expected_version']:raise AppError('VERSION_CONFLICT','草稿已更新，请刷新后重新选择',409)
                valid=task.status=='draft' if action=='discard' else task.status=='cancelled' and bool((task.fields or {}).get('_discarded_draft'))
                if not valid:raise AppError('INVALID_TRANSITION','所选任务已不在对应草稿分区，请刷新',409)
            self.db.info['defer_commit']=True
            result=[self.action(item['id'],'discard_draft' if action=='discard' else 'restore_draft',{'expected_version':item['expected_version']}) for item in items]
            if not previous:self.db.commit()
            return {'updated':len(result),'tasks':result}
        except Exception:
            self.db.rollback();raise
        finally:self.db.info['defer_commit']=previous

    def batch_publish_drafts(self,data):
        if self.actor.agent_id:raise AppError('FORBIDDEN','Agent不可代替本人批量发布任务',403)
        if not isinstance(data,dict) or set(data)!={'tasks'}:raise AppError('VALIDATION_ERROR','请选择1至100条任务草稿',422)
        items=data['tasks']
        if not isinstance(items,list) or not 1<=len(items)<=100:raise AppError('VALIDATION_ERROR','请选择1至100条任务草稿',422)
        if any(not isinstance(item,dict) or set(item)!={'id','expected_version'} or not isinstance(item.get('id'),str) or not item['id'].strip() or not isinstance(item.get('expected_version'),int) or isinstance(item.get('expected_version'),bool) or item['expected_version']<1 for item in items):raise AppError('VALIDATION_ERROR','任务编号与版本格式无效',422)
        if len({item['id'] for item in items})!=len(items):raise AppError('VALIDATION_ERROR','不能重复选择同一任务',422)
        self.write_lock()
        previous=self.db.info.get('defer_commit',False)
        try:
            for item in items:
                task=self._load(item['id']);self.db.refresh(task)
                if not (self.manages(task) or self.viewer_author(task)):raise AppError('FORBIDDEN','无权发布所选任务',403)
                if task.version!=item['expected_version']:raise AppError('VERSION_CONFLICT','所选草稿已更新，请刷新后重新选择',409)
                if task.status!='draft':raise AppError('INVALID_TRANSITION','仅可批量发布尚未发布的任务草稿',409)
            self.db.info['defer_commit']=True
            tasks=[self.action(item['id'],'publish',{'expected_version':item['expected_version']}) for item in items]
            if not previous:self.db.commit()
            return {'published':len(tasks),'tasks':tasks}
        except Exception:
            self.db.rollback();raise
        finally:self.db.info['defer_commit']=previous

    def action(self,task_id,action,data, *, model_submission=False, relay=None):
        if self.author_only and action != 'publish':
            raise AppError('FORBIDDEN','仅授权编辑和发布',403)
        if self.member_operations and action not in {'publish','start','accept'}:
            raise AppError('FORBIDDEN','此任务管理入口不支持该动作',403)
        self.write_lock()
        task=self._load(task_id);self.db.refresh(task);manager=self.manages(task)
        if self.actor.role == 'viewer':
            if action not in self.viewer_actions(task) or action == 'edit' or self.db.info.get('draft_write_source'):
                raise AppError('FORBIDDEN','只读成员无权执行该操作',403)
            # 只针对上方已核验的本次动作，不授予其他入口管理权限。
            manager = True
        if action == 'discard_task' and not self.viewer_author(task):
            raise AppError('FORBIDDEN','只可删除本人创建的任务',403)
        if action == 'restore_task' and not self.manages_drafts(task):
            raise AppError('FORBIDDEN','无权恢复此任务',403)
        if (task.fields or {}).get('_discarded_task') and action != 'restore_task':
            raise AppError('INVALID_TRANSITION','任务已删除，请先恢复',409)
        manage_actions={'discard_task','restore_task','discard_draft','restore_draft','correct_effort_dates','set_execution_mode','set_owners','publish','reassign','reschedule','cancel','release','pause','resume'}
        if action in manage_actions and not manager:raise AppError('FORBIDDEN','无管理操作权限',403)
        if action == 'return_accepted' and (self.actor.agent_id or model_submission or self.db.info.get('draft_write_source')):
            raise AppError('FORBIDDEN','验收后退回须由本人在平台确认',403)
        if action in {'accept','reject','return_accepted'}:
            if (self.actor.agent_id and not self.member_operations) or not (manager or task.acceptor_id==self.actor.id):raise AppError('FORBIDDEN','无验收权限',403)
        elif action!='claim' and action not in manage_actions and not self.can_access(task,True):raise AppError('FORBIDDEN','无任务执行权限',403)
        if action in ('discard_draft','restore_draft') and not self.manages_drafts(task):raise AppError('FORBIDDEN','仅项目负责人可管理草稿回收站',403)
        from task_center.orchestration import guard_transition
        guard_transition(self.db, task, action, self.actor)
        current=task.status;values={};details={};delivery=None
        if self.actor.agent_id and not self.member_operations and (not ai_execution_ready(task, self.actor.id, self.actor.agent_id) or self.db.get(Project,task.project_id).status=='paused'):raise AppError('AGENT_EXECUTION_FORBIDDEN','远程处理任务须由人员操作',403)
        if action=='set_ai_execution':
            if self.actor.agent_id or self.db.info.get('draft_write_source') in ('model','conversation_context'):raise AppError('FORBIDDEN','AI自主执行必须由本人确认',403)
            if set(data)-{'expected_version','ai_execution_confirmed','ai_instructions'}:raise AppError('VALIDATION_ERROR','AI确认包含不支持的字段')
            if task.status in ('accepted','cancelled'):raise AppError('INVALID_TRANSITION','已关闭任务不能调整AI执行确认',409)
            confirmed=data.get('ai_execution_confirmed')
            confirmations = dict(task.ai_confirmations or {})
            previous = confirmations.get(self.actor.id, {})
            instructions = data.get('ai_instructions', previous.get('instructions', ''))
            if not isinstance(confirmed,bool) or not isinstance(instructions,str) or len(instructions)>30000:raise AppError('VALIDATION_ERROR','AI确认须为布尔值，执行说明须为不超过30000字的文本')
            instructions=instructions.strip()
            if confirmed and not instructions:raise AppError('VALIDATION_ERROR','请补充给第三方Agent的详细执行说明')
            if confirmed and (not agent_executable(task) or self.db.get(Project,task.project_id).status=='paused'):raise AppError('AGENT_EXECUTION_FORBIDDEN','远程人工任务、暂停项目或禁止Agent执行的任务不能确认AI自主执行',403)
            stamp = now() if confirmed else None
            confirmations[self.actor.id] = dict(at=stamp, instructions=instructions)
            if relay is not None:
                if relay.user_id != self.actor.id or relay.task_id != task.id or not confirmed:
                    raise AppError('FORBIDDEN','接力授权与任务不匹配',403)
                confirmations[self.actor.id].update(relay_id=relay.id, credential_id=relay.credential_id,
                                                    expires_at=relay.expires_at)
            # The legacy summary never grants access. All execution checks use the caller's entry.
            latest = max((user for user, item in confirmations.items() if item.get('at')),
                         key=lambda user: confirmations[user]['at'], default=None)
            values = dict(ai_confirmations=confirmations, ai_execution_confirmed=bool(latest),
                          ai_confirmed_by=latest, ai_confirmed_at=confirmations[latest]['at'] if latest else None,
                          ai_instructions=confirmations[latest]['instructions'] if latest else instructions)
            details = dict(ai_execution_confirmed=confirmed, previous_confirmed=bool(previous.get('at')))
        elif action=='discard_task':
            if current not in ('todo','in_progress','pending_review','paused'):
                raise AppError('INVALID_TRANSITION','只可删除未关闭任务',409)
            values={'status':'cancelled','fields':{**(task.fields or {}),'_discarded_task':current},
                    'ai_execution_confirmed':False,'ai_confirmed_by':None,'ai_confirmed_at':None}
            details={'previous_status':current}
        elif action=='restore_task':
            previous=(task.fields or {}).get('_discarded_task')
            if current!='cancelled' or previous not in ('todo','in_progress','pending_review','paused'):
                raise AppError('INVALID_TRANSITION','仅已删除的任务可以恢复',409)
            values={'status':previous,'fields':{k:v for k,v in task.fields.items() if k!='_discarded_task'}}
            details={'restored_status':previous}
        elif action=='discard_draft':
            if current!='draft':raise AppError('INVALID_TRANSITION','仅未发布草稿可以移入回收站',409)
            values={'status':'cancelled','fields':{**(task.fields or {}),'_discarded_draft':True}}
        elif action=='restore_draft':
            if current!='cancelled' or not (task.fields or {}).get('_discarded_draft'):raise AppError('INVALID_TRANSITION','仅回收站草稿可以恢复',409)
            values={'status':'draft','fields':{k:v for k,v in (task.fields or {}).items() if k!='_discarded_draft'}}
        elif action=='correct_effort_dates':
            if self.actor.agent_id or current!='accepted':raise AppError('FORBIDDEN','仅人员可校正已完成任务投入日期',403)
            from task_center.effort import business_date
            if not isinstance(data.get('reason'),str) or not data['reason'].strip():raise AppError('VALIDATION_ERROR','校正日期须填写核对原因')
            try:
                start=business_date(data.get('start_date'));end=business_date(data.get('completed_at'))
                if not start or not end or end<start:raise ValueError()
            except (ValueError,TypeError,OverflowError):raise AppError('VALIDATION_ERROR','请提供有效且顺序正确的起止日期')
            values={'actual_start_at':start.isoformat(),'completed_at':end.isoformat()}
            details={'before':{'actual_start_at':task.actual_start_at,'completed_at':task.completed_at},'after':values,'reason':data['reason']}
        elif current=='cancelled' and action=='set_execution_mode':
            raise AppError('INVALID_TRANSITION','已终止任务不能调整执行方式',409)
        elif action=='set_execution_mode':
            if data.get('execution_mode') not in ('standard','remote'):raise AppError('VALIDATION_ERROR','任务执行方式无效')
            values={'execution_mode':data['execution_mode']}
            if data['execution_mode']=='remote':values.update(ai_execution_confirmed=False,ai_confirmed_by=None,ai_confirmed_at=None)
            details=dict(values)
        elif action=='set_owners':
            if 'owner_ids' not in data:raise AppError('VALIDATION_ERROR','缺少 owner_ids')
        elif action=='claim':
            if current!='todo' or task.assignee_id is not None:raise AppError('INVALID_TRANSITION','仅未分配的待开始任务可以认领',409)
            self._members(task,{'assignee_id':self.actor.id})
            values={'assignee_id':self.actor.id};details={'assignee_id':self.actor.id}
        elif action=='publish':
            if current!='draft':raise AppError('INVALID_TRANSITION','只有草稿可以发布')
            self._members(task,{})
            values={'status':'todo'}
            if not task.acceptor_id or self.db.get(User,task.acceptor_id).role=='viewer':
                values['acceptor_id']=self._default_acceptor(task)
        elif action=='pause':
            if current not in ('todo','in_progress','pending_review'):raise AppError('INVALID_TRANSITION','当前任务不可暂停')
            values={'status':'paused','fields':{**(task.fields or {}),'_paused_from':current}}
            details={'reason':_task_reason(data,'暂停') if 'reason' in data else ''}
        elif action=='resume':
            if current!='paused':raise AppError('INVALID_TRANSITION','只有暂停任务可以恢复')
            fields=dict(task.fields or {})
            previous=fields.pop('_paused_from','todo')
            if previous not in ('todo','in_progress','pending_review'):previous='todo'
            values={'status':previous, 'fields':fields, **_resume_plan(task, data)}
            details={'old_plan':{k:getattr(task,k) for k in ('start_date','due_date','test_date','review_date','release_date')},
                     'reason':'继续任务，重新排期', 'resumed_to':previous}
        elif action=='start':
            if task.assignee_id is None:raise AppError('INVALID_TRANSITION','请先认领任务')
            if current!='todo':raise AppError('INVALID_TRANSITION','只有待开始任务可以开始')
            deps=list(self.db.scalars(select(TaskDependency.depends_on_id).where(TaskDependency.task_id==task.id)))
            if any(self.db.get(Task,d).status!='accepted' for d in deps):raise AppError('DEPENDENCY_BLOCKED','前置任务尚未验收',409)
            values={'status':'in_progress','actual_start_at':task.actual_start_at or now()}
        elif action=='progress':
            if current not in ('todo','in_progress'):raise AppError('INVALID_TRANSITION','当前任务不可更新进度')
            self._validate(data);values={k:data[k] for k in ('progress','blocked_reason','blocked_until') if k in data}
            details={'note':str(data.get('note',''))[:10000]}
        elif action=='reassign':
            if current in ('accepted','cancelled'):raise AppError('INVALID_TRANSITION','当前任务不可改派')
            if not data.get('reason') or not data.get('assignee_id'):raise AppError('VALIDATION_ERROR','改派须提供新负责人和原因')
            self._members(task,data);values={'assignee_id':data['assignee_id']};details={'old_assignee_id':task.assignee_id,'reason':data['reason']}
        elif action=='reschedule':
            if current in ('accepted','cancelled'):raise AppError('INVALID_TRANSITION','当前任务不可延期')
            if not data.get('reason'):raise AppError('VALIDATION_ERROR','调整计划须说明原因')
            self._validate(data);values={k:data[k] for k in ('start_date','due_date','test_date','review_date','release_date') if k in data};details={'reason':data['reason'],'old_plan':{k:getattr(task,k) for k in ('start_date','due_date','test_date','review_date','release_date')}}
            start=values.get('start_date',task.start_date);due=values.get('due_date',task.due_date)
            if start and due and start>due:raise AppError('VALIDATION_ERROR','完成日期不能早于开始日期')
        elif action=='cancel':
            if current in ('accepted','cancelled'):raise AppError('INVALID_TRANSITION','当前任务不可终止')
            values={'status':'cancelled'};details={'reason':_task_reason(data,'终止')}
        elif action=='submit':
            if current!='in_progress':raise AppError('INVALID_TRANSITION','只有进行中任务可以送验')
            if not isinstance(data.get('summary'),str) or not data['summary'].strip():raise AppError('VALIDATION_ERROR','请填写交付说明')
            file_ids=data.get('file_ids',[])
            if not isinstance(file_ids,list) or len(file_ids)>20:raise AppError('VALIDATION_ERROR','产出文件列表无效')
            if task.require_file and not file_ids:raise AppError('REQUIRED_FILE_MISSING','必须上传交付文件后送验')
            for file_id in file_ids:
                file=self.db.get(File,file_id)
                if not file or file.task_id!=task.id or file.kind!='output' or not file.ready or not self.file_access(file):raise AppError('VALIDATION_ERROR','产出文件不属于当前任务或尚未就绪')
            work_ids=data.get('worklog_ids',[])
            for ident in work_ids:
                work=self.db.get(WorkLog,ident)
                if not work or work.task_id!=task.id or work.user_id!=self.actor.id:raise AppError('VALIDATION_ERROR','工时记录不属于当前执行人和任务')
            links=data.get('links',[])
            if not isinstance(links,list) or len(links)>100:raise AppError('VALIDATION_ERROR','交付链接格式错误')
            for link in links:
                url=link.get('url','') if isinstance(link,dict) else link
                if not isinstance(url,str) or urlparse(url).scheme not in ('http','https'):raise AppError('VALIDATION_ERROR','交付链接只支持 HTTP/HTTPS')
            version=(self.db.scalar(select(func.max(Delivery.version)).where(Delivery.task_id==task.id)) or 0)+1
            review, hints = _delivery_review(data, interactive='workbench:execute' in self.actor.scopes) if self.actor.agent_id or model_submission else (None, [])
            delivery=Delivery(id=uid(),task_id=task.id,version=version,delivery_review=review,delivery_review_hints=hints,summary=data['summary'],file_ids=file_ids,links=links,test_evidence=data.get('test_evidence',''),worklog_ids=work_ids,created_by=self.actor.id)
            values={'status':'pending_review','progress':100,'blocked_reason':'','blocked_until':None};details={'delivery_id':delivery.id,'delivery_version':version}
        elif action == 'return_accepted':
            if current != 'accepted':
                raise AppError('INVALID_TRANSITION','只能退回已验收的任务',409)
            reason = data.get('reason')
            if not isinstance(reason, str) or not reason.strip():
                raise AppError('VALIDATION_ERROR','退回须说明原因')
            delivery = self.db.scalar(select(Delivery).where(Delivery.task_id == task.id)
                                      .order_by(Delivery.version.desc()).limit(1))
            # Some imported acceptances have no corresponding Delivery. Keep that fact.
            if (data.get('delivery_id') != (delivery.id if delivery else None) or
                    ('delivery_version' in data and (not delivery or type(data['delivery_version']) is not int
                                                   or data['delivery_version'] != delivery.version))):
                raise AppError('VERSION_CONFLICT','验收必须针对最新交付版本',409)
            details = dict(reason=reason.strip(), delivery_id=delivery.id if delivery else None,
                           delivery_version=delivery.version if delivery else None,
                           historical_without_delivery=not delivery, previous_status=current,
                           previous_accepted_at=task.accepted_at, previous_completed_at=task.completed_at,
                           previous_release_at=task.actual_release_at)
            values = dict(status='in_progress' if task.assignee_id else 'todo',
                          progress=90 if task.assignee_id else 0, accepted_at=None, completed_at=None,
                          blocked_reason='', blocked_until=None)
        elif action in ('accept','reject'):
            if current!='pending_review':raise AppError('INVALID_TRANSITION','只有待验收任务可以评审')
            delivery=self.db.scalar(select(Delivery).where(Delivery.task_id==task.id).order_by(Delivery.version.desc()))
            if not delivery:
                historical = _imported_pending_review(task) if action == 'accept' else bool(task.source_status)
                if not historical:
                    raise AppError('INVALID_TRANSITION','请先补交可核查的交付版本')
            if data.get('delivery_id') and (not delivery or data['delivery_id']!=delivery.id):raise AppError('VERSION_CONFLICT','验收必须针对最新交付版本',409)
            if 'delivery_version' in data and (not delivery or type(data['delivery_version']) is not int or data['delivery_version'] != delivery.version):
                raise AppError('VERSION_CONFLICT', '验收必须针对最新交付版本', 409)
            if action=='reject' and (not isinstance(data.get('reason'), str) or not data['reason'].strip()):raise AppError('VALIDATION_ERROR','退回须说明原因')
            completed=now()
            values={'status':'accepted','progress':100,'accepted_at':completed,'completed_at':completed} if action=='accept' else {'status':'in_progress','progress':90}
            details={'delivery_id':delivery.id if delivery else None,'reason':data.get('reason',''),'historical_without_delivery':not bool(delivery)}
        elif action=='record_test':
            if current not in ('in_progress','pending_review','accepted'):raise AppError('INVALID_TRANSITION','当前状态不能登记实际测试')
            actual=data.get('actual_test_at') or now()
            try:
                parsed=datetime.fromisoformat(actual.replace('Z','+00:00'))
                if not parsed.tzinfo:raise ValueError()
            except (ValueError,AttributeError,TypeError):raise AppError('VALIDATION_ERROR','实际测试时间须为带时区的 ISO 时间')
            if not data.get('note'):raise AppError('VALIDATION_ERROR','请填写测试结果或证据说明')
            values={'actual_test_at':actual};details={'note':str(data['note'])[:10000]}
        elif action=='release':
            if current!='accepted':raise AppError('INVALID_TRANSITION','仅对已验收任务登记上线')
            actual=data.get('actual_release_at') or now()
            try:
                parsed=datetime.fromisoformat(actual.replace('Z','+00:00'))
                if not parsed.tzinfo:raise ValueError()
            except (ValueError,AttributeError,TypeError):raise AppError('VALIDATION_ERROR','实际上线时间格式无效')
            values={'actual_release_at':actual};details={'note':data.get('note','')}
        else:raise AppError('VALIDATION_ERROR','未知操作')
        if action in ('reassign','discard_draft') and task.ai_confirmations:
            values.update(ai_execution_confirmed=False,ai_confirmed_by=None,ai_confirmed_at=None)
        old=self._mutate(task,data.get('expected_version'),values)
        if action=='set_ai_execution':
            from task_center.entrypoints.mcp.models import TaskLease
            self.db.execute(update(TaskLease).where(TaskLease.task_id==task.id,
                TaskLease.assignee_id==self.actor.id, TaskLease.active.is_(True)).values(active=False))
        if action=='set_owners':self._relations(task,{'owner_ids':data['owner_ids']})
        if action=='reassign' and 'collaborator_ids' in data:self._relations(task,{'collaborator_ids':data['collaborator_ids']})
        if action in ('discard_task','restore_task','discard_draft','restore_draft','reassign','cancel','pause','claim','set_execution_mode','submit','return_accepted'):
            invalidate_task_leases(self.db, [task.id])
        if action in ('publish','reschedule','resume'):
            seq=(self.db.scalar(select(func.max(PlanVersion.version)).where(PlanVersion.task_id==task.id)) or 0)+1
            self.db.add(PlanVersion(task_id=task.id,version=seq,start_date=task.start_date,due_date=task.due_date,test_date=task.test_date,review_date=task.review_date,release_date=task.release_date,reason=details.get('reason','初始发布计划')))
            if action in ('reschedule','resume'):details['new_plan']={k:getattr(task,k) for k in ('start_date','due_date','test_date','review_date','release_date')}
        if action in ('accept','return_accepted','correct_effort_dates'):
            from task_center.effort import refresh_task
            refresh_task(self.db,task)
        if action=='submit':self.db.add(delivery)
        if action in ('accept','reject','return_accepted') and delivery:
            self.db.add(TaskReview(task_id=task.id, delivery_id=delivery.id, reviewer_id=self.actor.id,
                                   result=action, reason=details.get('reason','')))
        self._event(task,action,details)
        if action in ('publish','reject','return_accepted','reassign','submit') and task.status!='draft':
            recipients=list(dict.fromkeys([old['assignee_id'],task.assignee_id]+old.get('collaborator_ids',[])+list(self.db.scalars(select(TaskCollaborator.user_id).where(TaskCollaborator.task_id==task.id))))) if action=='reassign' else None
            self._notify(task,action,recipients)
        elif action == 'resume' and task.status == 'pending_review':
            from task_center.integrations.mail import resume_review_notification
            resume_review_notification(self.db, task)
        self.finish();return self.task_dict(task)

    def log_work(self,task_id,data):
        self.write_lock()
        task=self._load(task_id,True)
        self.db.refresh(task)
        if task.status not in ('todo','in_progress','pending_review'):raise AppError('INVALID_TRANSITION','当前状态不可登记工时')
        minutes=data.get('minutes')
        started_at=data.get('started_at');ended_at=data.get('ended_at')
        check_date(data.get('work_date'),'work_date')
        if not data.get('work_date'):raise AppError('VALIDATION_ERROR','缺少工时日期')
        if started_at is not None or ended_at is not None:
            from task_center.effort import parse_interval
            interval=parse_interval(started_at,ended_at)
            if not interval:raise AppError('VALIDATION_ERROR','工时起止须成对提供带时区的有效时间，结束须晚于开始')
            first,last=interval;duration=(last-first).total_seconds()
            if duration<60 or duration>86400:raise AppError('VALIDATION_ERROR','单次工时区间须为1分钟至24小时')
            if first.date().isoformat()!=data['work_date']:raise AppError('VALIDATION_ERROR','发生日期须与开始时间的北京时间日期一致')
            minutes=int((duration+30)//60)
            started_at=first.isoformat();ended_at=last.isoformat()
        if not isinstance(minutes,int) or isinstance(minutes,bool) or not 1<=minutes<=1440:raise AppError('VALIDATION_ERROR','每日工时须为1–1440分钟')
        if not started_at:
            # 无区间记录沿用旧规则，不能假设它们一定重叠而删减用户填报。
            current=self.db.scalar(select(func.sum(WorkLog.minutes)).where(WorkLog.user_id==self.actor.id,WorkLog.work_date==data['work_date'],WorkLog.started_at.is_(None))) or 0
            if current+minutes>1440:raise AppError('VALIDATION_ERROR','当天无时间区间的总工时不能超过24小时')
        work=WorkLog(task_id=task.id,user_id=self.actor.id,work_date=data['work_date'],minutes=minutes,note=str(data.get('note',''))[:10000],started_at=started_at,ended_at=ended_at)
        self.db.add(work);self._event(task,'worklog',{'minutes':minutes,'work_date':data['work_date']});self.finish();return serialize(work)

    def list_worklogs(self,task_id):
        from task_center.effort import effective_worklogs
        task=self._load(task_id)
        rows=effective_worklogs(self.db,[task_id])
        if not self.reads_work(task):rows=[w for w in rows if w.user_id==self.actor.id]
        return [serialize(w) for w in sorted(rows,key=lambda w:w.work_date,reverse=True)]

    def list_events(self,task_id):
        task=self._load(task_id);manager=self.reads_work(task)
        return [serialize(x) for x in self.db.scalars(select(TaskEvent).where(TaskEvent.task_id==task_id).order_by(TaskEvent.created_at,TaskEvent.id)) if manager or x.action!='worklog' or x.actor_id==self.actor.id]

    def list_deliveries(self,task_id):
        self._load(task_id)
        reviews = defaultdict(list)
        for review in self.db.scalars(select(TaskReview).where(TaskReview.task_id == task_id).order_by(TaskReview.created_at, TaskReview.result != 'accept', TaskReview.id)):
            reviews[review.delivery_id].append(serialize(review))
        deliveries = self.db.scalars(select(Delivery).where(Delivery.task_id == task_id).order_by(Delivery.version.desc()))
        return [{**serialize(row), 'reviews': reviews[row.id]} for row in deliveries]

    def list_documents(self):
        """按文件去重，逐任务检查共享权限，不返回正文、存储位置或其他任务的关联信息。"""
        projects = dict(self.db.execute(self._visible_projects_query().with_only_columns(
            Project.id, Project.name).order_by(Project.name, Project.id)).all())
        attached = select(File.task_id).where(File.task_id.is_not(None)).union(select(TaskFile.task_id))
        tasks = list(self.db.scalars(select(Task).where(
            Task.project_id.in_(projects), Task.id.in_(attached)).order_by(Task.number, Task.id)))
        items = {}

        def document(f):
            if f.id not in items:
                # 原件不可覆盖，每次上传生成独立文件。
                items[f.id] = dict(id=f.id, filename=f.filename, size=f.size, kind=f.kind,
                                   updated_at=f.created_at, tasks=[])
            return items[f.id]

        previous = self._view_cache
        cache = self._list_file_cache(tasks, list(projects), metadata_only=True)
        self._view_cache = dict(projects=projects, **cache)
        try:
            for task in tasks:
                if recycled(task):
                    continue
                for f in cache['files'][task.id]:
                    if f.ready and self.file_access(f, context_task_id=task.id):
                        document(f)['tasks'].append(dict(id=task.id, project_id=task.project_id,
                                                         number=task.number, title=task.title))
        finally:
            self._view_cache = previous

        unlinked = select(File).where(File.created_by == self.actor.id, File.ready.is_(True),
            File.task_id.is_(None), ~File.id.in_(select(TaskFile.file_id))).options(
                load_only(File.id, File.filename, File.size, File.kind, File.created_at))
        for f in self.db.scalars(unlinked):
            document(f)
        return dict(projects=[dict(id=k, name=v) for k, v in projects.items()],
                    documents=sorted(items.values(), key=lambda d: (d['updated_at'], d['id']), reverse=True))

    def file_access(self,file,write=False,*,context_task_id=None):
        if not file:return False
        cache = self._view_cache
        cached = not write and cache is not None and file.id in cache.get('file_contexts', {})
        if cached:
            contexts = cache['file_contexts'][file.id]
        else:
            links = self.db.scalars(select(TaskFile).where(TaskFile.file_id == file.id))
            contexts = [(file.task_id, file.shared)] if file.task_id else []
            contexts.extend((link.task_id, link.shared) for link in links)
        if not contexts:return file.created_by==self.actor.id
        for task_id,shared in contexts:
            if context_task_id is not None and task_id != context_task_id:
                continue
            task = cache['file_tasks'].get(task_id) if cached else self.db.get(Task, task_id)
            if not self.can_access(task,write):continue
            if self.actor.role == 'viewer':
                if not write and (file.created_by == self.actor.id or
                                  (not file.sensitive and (file.kind!='source' or shared))):
                    return True
                continue
            if self.actor.role == 'admin' and (file.sensitive or file.kind == 'source'):
                explicit = task.project_id in cache['project_roles'] if cached else self.db.scalar(
                    select(ProjectMember.id).where(ProjectMember.project_id == task.project_id, ProjectMember.user_id == self.actor.id))
                if not explicit:
                    continue
            if self.manages(task):return True
            if write:
                if task.status in ('todo','in_progress') and file.kind=='output':return True
                continue
            if file.kind!='source' or shared:return True
        return False

    def recommend(self,data):
        if not isinstance(data.get('skills',[]),list) or any(not isinstance(s,str) for s in data.get('skills',[])):raise AppError('VALIDATION_ERROR','推荐技能须为字符串数组')
        if not isinstance(data.get('estimated_minutes',0),int) or isinstance(data.get('estimated_minutes',0),bool) or data.get('estimated_minutes',0)<0:raise AppError('VALIDATION_ERROR','预计工时须为非负分钟数')
        check_date(data.get('due_date'),'due_date')
        project_id=data.get('project_id')
        if not self.project_access(project_id):raise AppError('FORBIDDEN','无项目权限',403)
        sample=Task(project_id=project_id,owner_team_id=data.get('owner_team_id'))
        if not self.manages(sample) and not self.actor.agent_id:raise AppError('FORBIDDEN','无职责推荐权限',403)
        skills=set(data.get('skills',[]));results=[]
        users=self.db.scalars(select(User).join(ProjectMember,ProjectMember.user_id==User.id).where(ProjectMember.project_id==project_id,User.available.is_(True)))
        for user in users:
            day=data.get('due_date') or datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
            if self.db.scalar(select(Availability.id).where(Availability.user_id==user.id,Availability.start_date<=day,Availability.end_date>=day)):continue
            active=list(self.db.scalars(select(Task).where(Task.assignee_id==user.id,Task.status.in_(['todo','in_progress','pending_review']))))
            load=sum(t.estimated_minutes for t in active);matched=skills & set(user.skills or [])
            conflicts=sum(1 for t in active if data.get('due_date') and t.due_date==data['due_date'])
            capacity=user.weekly_capacity or 1;score=len(matched)*30-(load/capacity)*10-conflicts*5
            results.append({'user_id':user.id,'name':user.name,'score':round(score,2),'skills':user.skills,'matched_skills':sorted(matched),'load_minutes':load,'weekly_capacity':user.weekly_capacity,'over_capacity':load+data.get('estimated_minutes',0)>capacity,'date_conflicts':conflicts,'reason':f'技能匹配{len(matched)}项；当前计划{load}分钟；到期冲突{conflicts}项'})
        results.sort(key=lambda x:(-x['score'],x['user_id']))
        for item in results:item['tied']=sum(1 for x in results if x['score']==item['score'])>1
        rec=AssigneeRecommendation(id=uid(),actor_id=self.actor.id,project_id=project_id,inputs=dict(data),candidates=[dict(r) for r in results])
        self.db.add(rec);self.finish()
        for item in results:item['recommendation_id']=rec.id
        return results
