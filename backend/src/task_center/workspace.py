"""项目仓库、客户分支与个人工作区；仅保存配置，不执行Git或访问目录。"""
import re
from pathlib import PurePosixPath,PureWindowsPath
from urllib.parse import urlparse
from fastapi import APIRouter,Depends
from sqlalchemy import select
from task_center.core.database import get_db
from task_center.core.security import get_principal
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import TaskLease
from task_center.models import Task,Customer,ProjectCustomer,UserWorkspace,Project,ProjectMember,AuditEvent,uid
from task_center.core.security import reads_organization
from task_center.services import TaskService,serialize

router=APIRouter(prefix='/api/v1',tags=['项目客户与个人工作区'])

def validate_git_url(value):
    if value is None or value=='':return ''
    if not isinstance(value,str) or len(value)>2048 or any(c.isspace() for c in value):raise AppError('VALIDATION_ERROR','Git地址格式无效')
    if re.fullmatch(r'[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+:[^\s]+',value):return value
    parsed=urlparse(value)
    if parsed.scheme not in ('https','http','ssh','git') or not parsed.hostname or not parsed.path or parsed.password:raise AppError('VALIDATION_ERROR','请使用HTTPS/SSH Git仓库地址，不在地址中保存密码')
    if parsed.query or parsed.fragment:raise AppError('VALIDATION_ERROR','Git地址不能含查询参数或片段')
    return value

def validate_branch(value):
    if value is None or value=='':return ''
    if not isinstance(value,str) or len(value)>255 or value.startswith(('-','/','.')) or value.endswith(('/','.','.lock')) or '..' in value or '@{' in value or value=='@' or '//' in value or re.search(r'[\x00-\x20\x7f~^:?*\[\\]',value):raise AppError('VALIDATION_ERROR','Git分支名不符合引用格式')
    if any(p.startswith('.') or p.endswith('.lock') for p in value.split('/')):raise AppError('VALIDATION_ERROR','Git分支名不符合引用格式')
    return value

def validate_directory(value):
    if not isinstance(value,str) or not value.strip() or len(value)>2048 or any(c in value for c in ('\0','\r','\n')):raise AppError('VALIDATION_ERROR','请填写有效的本地工作目录')
    value=value.strip()
    if not (value.startswith('~/') or PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute()):raise AppError('VALIDATION_ERROR','本地目录须为绝对路径或以 ~/ 开头')
    return value

def manages_project(db,actor,project_id):
    if actor.agent_id or actor.role=='viewer':return False
    if actor.role=='admin':return bool(db.get(Project,project_id))
    return bool(db.scalar(select(ProjectMember.id).where(ProjectMember.project_id==project_id,ProjectMember.user_id==actor.id,ProjectMember.role=='manager')))

def require_project_manager(db,actor,project_id):
    if not manages_project(db,actor,project_id):raise AppError('FORBIDDEN','需要该项目管理权限',403)

def require_management_access(db,actor):
    managed=db.scalar(select(ProjectMember.id).where(ProjectMember.user_id==actor.id,ProjectMember.role=="manager"))
    if actor.agent_id or actor.role=="viewer" or (actor.role not in ("admin","manager") and not managed):raise AppError("FORBIDDEN","需要项目管理权限",403)

def visible_customers(db,actor):
    if reads_organization(actor):return list(db.scalars(select(Customer).order_by(Customer.name)))
    ids=[p['id'] for p in TaskService(db,actor).get_visible_projects()]
    linked=select(ProjectCustomer.customer_id).where(ProjectCustomer.project_id.in_(ids))
    return list(db.scalars(select(Customer).where(Customer.id.in_(linked)).order_by(Customer.name)))

def _set_customer_branch(db, link, branch):
    if (link.git_branch or '') == branch:
        return
    link.git_branch = branch
    leases = select(TaskLease).join(Task, Task.id == TaskLease.task_id).where(
        TaskLease.active.is_(True), Task.project_id == link.project_id, Task.customer_id == link.customer_id)
    for lease in db.scalars(leases):
        lease.active = False


def _effective_directory(directories, project_id, customer_id):
    path = directories.get((project_id, customer_id or ''), directories.get((project_id, '')))
    if path is None:
        return None
    # 仅折叠冗余分隔符和 "."。服务端不访问客户端磁盘，也不能推断符号链接和 ".."。
    if path.startswith(('/', '~/')):
        return str(PurePosixPath(path))
    return str(PureWindowsPath(path))


def busy_code_tasks(db, user_id, task_ids, *, serial_credential_id=None):
    """同一人的插件、订阅共用工作区。仅续期排队请求时还检查本设备的串行名额。"""
    from task_center.entrypoints.mcp.service import lease_is_current

    if not task_ids:
        return set()
    code = Task.type.in_(('development', 'bug'))
    leases = select(TaskLease, Task).join(Task, Task.id == TaskLease.task_id).where(
        TaskLease.assignee_id == user_id, TaskLease.active, code, Task.status.in_(('todo', 'in_progress')))
    running = {task:lease.credential_id for lease, task in db.execute(leases) if lease_is_current(db, lease, task)}
    if not running:
        return set()
    candidates = list(db.scalars(select(Task).where(Task.id.in_(task_ids), code)))
    if serial_credential_id and serial_credential_id in running.values():
        # 执行器一次只运行一个开发任务，其他项目也在等该设备释放名额。
        return {task.id for task in candidates if task not in running}
    projects = {task.project_id for task in running} | {task.project_id for task in candidates}
    directories = {(row.project_id, row.customer_key):row.local_directory
                   for row in db.scalars(select(UserWorkspace).where(
                       UserWorkspace.user_id == user_id, UserWorkspace.project_id.in_(projects)))}

    def directory(task):
        path = _effective_directory(directories, task.project_id, task.customer_id)
        if path:
            return PurePosixPath(path) if path.startswith(('/', '~/')) else PureWindowsPath(path)

    occupied = {task.id:path for task in running if (path := directory(task))}
    return {task.id for task in candidates if (path := directory(task)) and any(
        task.id != ident and (path.is_relative_to(other) or other.is_relative_to(path))
        for ident, other in occupied.items())}


class WorkspaceService:
    def __init__(self,db,actor):self.db,self.actor=db,actor

    def _project(self,project_id,customer_id=None):
        svc=TaskService(self.db,self.actor)
        if not svc.project_access(project_id):raise AppError('NOT_FOUND','项目不存在或未授权',404)
        if customer_id and not self.db.scalar(select(ProjectCustomer.id).where(ProjectCustomer.project_id==project_id,ProjectCustomer.customer_id==customer_id)):raise AppError('VALIDATION_ERROR','客户不属于当前项目')
        return self.db.get(Project,project_id)

    def list(self):
        ids=[p['id'] for p in TaskService(self.db,self.actor).get_visible_projects()]
        return [serialize(w) for w in self.db.scalars(select(UserWorkspace).where(UserWorkspace.user_id==self.actor.id,UserWorkspace.project_id.in_(ids)))]

    def status(self):
        projects=TaskService(self.db,self.actor).get_visible_projects()
        rows = self._rows([project['id'] for project in projects])
        customer_counts = {}
        for (pid, key), row in rows.items():
            if key and row.local_directory.strip():
                customer_counts[pid] = customer_counts.get(pid, 0) + 1
        items = []
        for project in projects:
            pid = project['id']
            base = rows.get((pid, ''))
            directory = base.local_directory if base and base.local_directory.strip() else ''
            count = customer_counts.get(pid, 0)
            # Project coverage is broader than the execution context of a customerless task.
            items.append(dict(project_id=pid, project_name=project['name'], git_url=project.get('git_url') or '',
                              customer_id=None, customer_name='', git_branch='', inherited_project_directory=False,
                              local_directory=directory, default_configured=bool(directory),
                              customer_directory_count=count, workspace_configured=bool(directory or count),
                              configuration_required=True))
        return {'projects':items,'missing_count':sum(not p['workspace_configured'] for p in items)}

    def _rows(self, projects):
        query = select(UserWorkspace).where(UserWorkspace.user_id == self.actor.id,
                                            UserWorkspace.project_id.in_(projects))
        return {(row.project_id, row.customer_key): row
                for row in self.db.scalars(query.execution_options(populate_existing=True))}

    def _revoke_changed_directories(self, projects, before, rows):
        after = {key: row.local_directory for key, row in rows.items()}
        if before == after:
            return
        # 共同执行人也能领取。只按领取人匹配，不能用任务的主执行人替代。
        leases = (select(TaskLease, Task.project_id, Task.customer_id)
                  .join(Task, Task.id == TaskLease.task_id)
                  .where(TaskLease.active.is_(True), TaskLease.assignee_id == self.actor.id,
                         Task.project_id.in_(projects)))
        for lease, project, customer in self.db.execute(leases):
            if _effective_directory(before, project, customer) != _effective_directory(after, project, customer):
                lease.active = False

    def _save_items(self, items):
        changes = {}
        for item in items:
            if not isinstance(item, dict):
                raise AppError('VALIDATION_ERROR', '每项配置须为对象')
            project, customer = item.get('project_id'), item.get('customer_id') or ''
            if not isinstance(project, str) or not isinstance(customer, str):
                raise AppError('VALIDATION_ERROR', '项目或客户格式无效')
            if (project, customer) in changes:
                raise AppError('VALIDATION_ERROR', '批量配置不能重复项目及客户')
            changes[project, customer] = validate_directory(item.get('local_directory'))

        TaskService(self.db, self.actor).write_lock()
        for project, customer in changes:
            self._project(project, customer or None)
        projects = {project for project, _ in changes}
        rows = self._rows(projects)
        before = {key: row.local_directory for key, row in rows.items()}
        for (project, customer), directory in changes.items():
            row = rows.get((project, customer))
            if not row:
                row = UserWorkspace(id=uid(), user_id=self.actor.id, project_id=project,
                                    customer_id=customer or None, customer_key=customer)
                self.db.add(row)
                rows[project, customer] = row
            row.local_directory = directory
            self.db.add(AuditEvent(actor_id=self.actor.id, action='workspace.configure',
                                   details={'project_id': project, 'customer_id': customer or None}))
        # 同批可同时修改项目默认值和客户覆盖值，只比较事务前后的最终生效目录。
        self._revoke_changed_directories(projects, before, rows)
        self.db.flush()
        return [serialize(rows[key]) for key in changes]

    def save_batch(self, data):
        items = data.get('items')
        if not isinstance(items, list) or not items or len(items) > 100:
            raise AppError('VALIDATION_ERROR', '批量配置须包含1至100项')
        rows = self._save_items(items)
        self.db.commit()
        return {'items': rows, **self.status()}

    def save(self, data, commit=True):
        row = self._save_items([data])[0]
        if commit:
            self.db.commit()
        return row

    def delete(self, ident):
        TaskService(self.db, self.actor).write_lock()
        row = self.db.get(UserWorkspace, ident, populate_existing=True)
        if not row or row.user_id != self.actor.id:
            raise AppError('NOT_FOUND', '工作区不存在', 404)
        projects = {row.project_id}
        rows = self._rows(projects)
        before = {key: item.local_directory for key, item in rows.items()}
        del rows[row.project_id, row.customer_key]
        self.db.delete(row)
        self._revoke_changed_directories(projects, before, rows)
        self.db.commit()
        return {'ok': True}

    def context(self,project_id,customer_id=None):
        # 任务客户可独立选择；没有分支关联时仍可读任务并继承本人项目目录。
        project=self._project(project_id)
        if customer_id and not self.db.get(Customer,customer_id):raise AppError('VALIDATION_ERROR','客户不存在')
        link=self.db.scalar(select(ProjectCustomer).where(ProjectCustomer.project_id==project_id,ProjectCustomer.customer_id==customer_id)) if customer_id else None
        row=self.db.scalar(select(UserWorkspace).where(UserWorkspace.user_id==self.actor.id,UserWorkspace.project_id==project_id,UserWorkspace.customer_key==(customer_id or '')))
        inherited=False
        if not row and customer_id:
            row=self.db.scalar(select(UserWorkspace).where(UserWorkspace.user_id==self.actor.id,UserWorkspace.project_id==project_id,UserWorkspace.customer_key==''));inherited=bool(row)
        customer=self.db.get(Customer,customer_id) if customer_id else None
        return {'project_id':project_id,'git_url':project.git_url or '','customer_id':customer_id,'customer_name':customer.name if customer else '', 'git_branch':link.git_branch or '' if link else '', 'local_directory':row.local_directory if row else '', 'workspace_configured':bool(row),'inherited_project_directory':inherited}

@router.get('/customers')
def customers(actor=Depends(get_principal),db=Depends(get_db)):
    return [serialize(c) for c in visible_customers(db,actor)]

@router.post('/customers')
def create_customer(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    require_management_access(db,actor)
    name=str(data.get('name','')).strip()
    if not name or len(name)>200:raise AppError('VALIDATION_ERROR','客户名称须为1–200字')
    if db.scalar(select(Customer.id).where(Customer.name==name)):raise AppError('CONFLICT','客户名称已存在',409)
    row=Customer(name=name,description=str(data.get('description',''))[:10000]);db.add(row);db.commit();return serialize(row)

@router.patch('/customers/{ident}')
def patch_customer(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    if actor.role!='admin' or actor.agent_id:raise AppError('FORBIDDEN','仅管理员可以修改共享客户资料',403)
    row=db.get(Customer,ident)
    if not row:raise AppError('NOT_FOUND','客户不存在',404)
    if 'name' in data:
        name=str(data['name']).strip()
        if not name or len(name)>200:raise AppError('VALIDATION_ERROR','客户名称无效')
        row.name=name
    if 'description' in data:row.description=str(data['description'])[:10000]
    db.commit();return serialize(row)

@router.get('/projects/{project_id}/customers')
def project_customers(project_id:str,actor=Depends(get_principal),db=Depends(get_db)):
    WorkspaceService(db,actor)._project(project_id)
    return [{**serialize(r),'customer_name':db.get(Customer,r.customer_id).name} for r in db.scalars(select(ProjectCustomer).where(ProjectCustomer.project_id==project_id))]

@router.post('/projects/{project_id}/customers')
def link_customer(project_id:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    TaskService(db,actor).write_lock()
    require_project_manager(db,actor,project_id)
    customer_id=data.get('customer_id')
    if not db.get(Customer,customer_id):raise AppError('VALIDATION_ERROR','请选择有效客户')
    branch=validate_branch(data.get('git_branch',''))
    row=db.scalar(select(ProjectCustomer).where(ProjectCustomer.project_id==project_id,ProjectCustomer.customer_id==customer_id).execution_options(populate_existing=True))
    if not row:
        row=ProjectCustomer(project_id=project_id,customer_id=customer_id,git_branch='')
        db.add(row)
    if 'git_branch' in data:
        _set_customer_branch(db, row, branch)
    db.add(AuditEvent(actor_id=actor.id,action='project.customer.configure',details={'project_id':project_id,'customer_id':customer_id,'git_branch':row.git_branch}));db.commit();return serialize(row)

@router.patch('/projects/{project_id}/customers/{customer_id}')
def patch_branch(project_id:str,customer_id:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    TaskService(db,actor).write_lock()
    require_project_manager(db,actor,project_id)
    row=db.scalar(select(ProjectCustomer).where(ProjectCustomer.project_id==project_id,ProjectCustomer.customer_id==customer_id).execution_options(populate_existing=True))
    if not row:raise AppError('NOT_FOUND','项目客户关系不存在',404)
    if 'git_branch' in data:
        _set_customer_branch(db, row, validate_branch(data['git_branch']))
    db.add(AuditEvent(actor_id=actor.id,action='project.customer.branch',details={'project_id':project_id,'customer_id':customer_id,'git_branch':row.git_branch}));db.commit();return serialize(row)

@router.get('/workspaces')
def workspaces(actor=Depends(get_principal),db=Depends(get_db)):return WorkspaceService(db,actor).list()

@router.put('/workspaces')
def save_workspace(data:dict,actor=Depends(get_principal),db=Depends(get_db)):return WorkspaceService(db,actor).save(data)

@router.delete('/workspaces/{ident}')
def delete_workspace(ident:str,actor=Depends(get_principal),db=Depends(get_db)):return WorkspaceService(db,actor).delete(ident)

@router.get('/workspaces/status')
def workspace_status(actor=Depends(get_principal),db=Depends(get_db)):return WorkspaceService(db,actor).status()

@router.put('/workspaces/batch')
def batch_workspaces(data:dict,actor=Depends(get_principal),db=Depends(get_db)):return WorkspaceService(db,actor).save_batch(data)
