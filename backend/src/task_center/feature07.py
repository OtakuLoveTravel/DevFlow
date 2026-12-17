"""Project workspace previews for explicitly paired MCP clients.

Do not forward arbitrary routes or use a human WebSession. Select public fields,
intersect project/type grants with current account rules, and never reveal secrets.
"""
from sqlalchemy import or_, select

from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.models import Customer, File, Milestone, Project, ProjectCustomer, ProjectTeam, Task, TaskFile, Team, User, now
from task_center.services import TaskService, recycled
from task_center.workspace import manages_project

SECTIONS = ('projects', 'schedule', 'organization', 'documents', 'deployments', 'customers', 'branches')
MANAGED = frozenset({'organization', 'customers', 'branches'})
IDENT = {'type':'string', 'pattern':r'^[a-zA-Z0-9_-]{1,128}$'}
MCP_SCHEMAS = {'get_workspace_section': dict(type='object', properties={
    'project_id':IDENT, 'section':{'type':'string', 'enum':list(SECTIONS)},
    'offset':{'type':'integer', 'minimum':0, 'maximum':10000},
    'limit':{'type':'integer', 'minimum':1, 'maximum':50},
}, required=['project_id','section'])}
MCP_DESCRIPTIONS = {'get_workspace_section':'以当前账号和配对范围只读查看项目进度、计划、团队、文档元数据、实施状态、客户及分支；先用 list_projects 选择项目，读取 projects 可查看该项目实际开放的模块。'}
MCP_SCOPES = {'get_workspace_section':'workspace:read'}
MCP_WRITES = set()


def _entry(identifier, title, detail=None, **extra):
    return dict(id=identifier, title=title, detail=detail, **extra)


def execute(db, credential, actor, name, args):
    from task_center.entrypoints.mcp.service import authorized_file, ensure_scope

    ensure_scope(credential, 'workspace:read')
    ensure_scope(credential, 'tasks:read')
    if name != 'get_workspace_section':
        raise AppError('NOT_FOUND','工作区工具不存在',404)
    project_id, section = args['project_id'], args['section']
    if project_id not in actor.project_ids:
        raise AppError('FORBIDDEN','此连接无权访问该项目',403)
    project = db.get(Project, project_id)
    member = db.get(User, actor.id)
    if not member or not member.active:
        raise AppError('UNAUTHENTICATED','账号已停用，请联系管理员',401)
    human = principal_for_user(member)
    service = TaskService(db, human)
    if not project or not service.project_access(project_id):
        raise AppError('FORBIDDEN','账号无权访问该项目',403)
    manager = manages_project(db, human, project_id)
    sections = [s for s in SECTIONS if (manager or s not in MANAGED)
                and (s != 'documents' or 'files:read' in actor.scopes)]
    if section not in sections:
        raise AppError('FORBIDDEN','当前账号或配对未授权此模块',403)

    def scoped_tasks():
        q = select(Task).where(Task.project_id==project_id)
        if credential.task_types:
            q = q.where(Task.type.in_(credential.task_types))
        for task in db.scalars(q.order_by(Task.due_date.is_(None), Task.due_date, Task.number)):
            if not recycled(task) and service.can_access(task):
                yield task

    def rows():
        if section == 'projects':
            counts = {}
            for t in scoped_tasks():
                counts[t.status] = counts.get(t.status, 0) + 1
            yield _entry(project.id, project.name, project.status, kind='project', counts=counts)
            for m in db.scalars(select(Milestone).filter_by(project_id=project_id).order_by(Milestone.due_date,Milestone.id)):
                yield _entry(m.id, m.name, kind='milestone', end=m.due_date)
        elif section == 'schedule':
            for t in scoped_tasks():
                yield _entry(t.id,t.title,t.number,status=t.status,start=t.start_date,end=t.due_date,
                             test=t.test_date, review=t.review_date, release=t.release_date,progress=t.progress)
        elif section == 'organization':
            q = select(Team).join(ProjectTeam, ProjectTeam.team_id==Team.id).where(
                ProjectTeam.project_id==project_id).order_by(Team.name, Team.id)
            for team in db.scalars(q):
                yield _entry(team.id,team.name,kind='team')
        elif section in ('customers','branches'):
            q = select(Customer, ProjectCustomer).join(ProjectCustomer,ProjectCustomer.customer_id==Customer.id).where(
                ProjectCustomer.project_id==project_id).order_by(Customer.name, Customer.id)
            for customer, link in db.execute(q):
                if section == 'customers' or link.git_branch:
                    yield _entry(customer.id,customer.name,link.git_branch if section=='branches' else None)
        elif section == 'documents':
            # File authorizer checks sharing and consent, but a shared file may also be
            # visible through another project. Verify a visible context in this project.
            task_ids = {t.id for t in scoped_tasks()}
            if not task_ids:
                return
            q = select(File).where(File.ready.is_(True),or_(
                File.task_id.in_(task_ids),File.id.in_(select(TaskFile.file_id).where(TaskFile.task_id.in_(task_ids)))))
            for doc in db.scalars(q.order_by(File.created_at.desc(), File.id)):
                try:
                    authorized_file(db,credential,actor,doc.id)
                except AppError as error:
                    if error.status not in (403,404):
                        raise
                    continue
                contexts = {doc.task_id} | set(db.scalars(select(TaskFile.task_id).where(TaskFile.file_id==doc.id)))
                if any(service.file_access(doc, context_task_id=tid) for tid in contexts & task_ids):
                    yield _entry(doc.id,doc.filename,doc.kind,size=doc.size)
        elif section == 'deployments':
            from task_center.deployment_models import Deployment
            from task_center.deployments import DeploymentService
            deployment = DeploymentService(db,human)
            for row in db.scalars(select(Deployment).filter_by(project_id=project_id).order_by(Deployment.updated_at.desc(),Deployment.id)):
                if deployment.visible(row):
                    # Never call detail() or expose host/user/path/credential fields.
                    yield _entry(row.id,row.name,row.environment,status=row.status,end=row.last_deployed_at)

    from itertools import islice
    offset,limit=args.get('offset',0),args.get('limit',20)
    items=list(islice(rows(), offset, offset+limit+1))
    return dict(project_id=project_id,project=project.name,section=section,available_sections=sections,
                can_team_report=bool(manager),can_change_workspace=bool(manager),
                can_change_settings=actor.role=='admin' and credential.all_projects and credential.created_by==actor.id,items=items[:limit],next_offset=offset+limit if len(items)>limit else None,as_of=now())
