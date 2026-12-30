"""实施信息维护。负责人维护完整档案，项目成员只读关联客户的业务摘要。"""
import json
import ipaddress
import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from cryptography.fernet import Fernet,InvalidToken
from fastapi import APIRouter,Depends
from sqlalchemy import select,update
from task_center.core.database import get_db
from task_center.core.security import get_principal
from task_center.core.errors import AppError
from task_center.models import User,Project,ProjectMember,ProjectCustomer,Customer,AuditEvent,now,uid
from task_center.deployment_models import Deployment
from task_center.services import TaskService,serialize

router=APIRouter(prefix='/api/v1')
DeploymentAccess = Literal['manager', 'owner', 'summary']
STATUSES={'not_deployed','deploying','deployed','update_pending','failed','disabled'}
ENVIRONMENTS={'development','test','staging','production','custom'}
TEXT_FIELDS={'name','environment','status','server_ip','server_username','database_address','database_username','database_schema','deploy_directory','backup_instructions','startup_instructions','restart_instructions','update_instructions','build_instructions','notes'}


def key():
    value=os.getenv('TASK_CENTER_DEPLOYMENT_MASTER_KEY','') or os.getenv('TASK_CENTER_MAIL_MASTER_KEY','')
    file=os.getenv('TASK_CENTER_DEPLOYMENT_MASTER_KEY_FILE','') or os.getenv('TASK_CENTER_MAIL_MASTER_KEY_FILE','')
    if file:
        try:value=Path(file).read_text().strip()
        except OSError:raise AppError('DEPLOYMENT_KEY_MISSING','部署加密密钥不可读取',503)
    if not value:raise AppError('DEPLOYMENT_KEY_MISSING','请先配置卷外加密主密钥',503)
    try:return Fernet(value.encode())
    except (ValueError,TypeError):raise AppError('DEPLOYMENT_KEY_INVALID','部署加密主密钥格式不正确',503)


def encrypt(value):return key().encrypt(value.encode()).decode()
def decrypt(value):
    try:return key().decrypt(value.encode()).decode() if value else ''
    except (InvalidToken,UnicodeError):raise AppError('DEPLOYMENT_KEY_INVALID','无法解密部署凭据',503)


class DeploymentService:
    def __init__(self,db,actor):self.db,self.actor=db,actor

    def _project_role(self, project_id: str) -> str | None:
        if self.actor.role == 'viewer' or self.actor.agent_id:
            return None
        return self.db.scalar(select(ProjectMember.role).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == self.actor.id))

    def manager(self,project_id):
        return self._project_role(project_id) == 'manager'

    def binding(self,data,project_id,row=None):
        explicit=data.get('project_customer_id')
        customer=data.get('customer_id',row.customer_id if row else None)
        if explicit:
            link=self.db.get(ProjectCustomer,explicit)
            if not link or (project_id and link.project_id!=project_id) or ('customer_id' in data and data['customer_id']!=link.customer_id):raise AppError('VALIDATION_ERROR','实施信息的客户项目关联无效')
        else:
            link=self.db.scalar(select(ProjectCustomer).where(ProjectCustomer.project_id==project_id,ProjectCustomer.customer_id==customer)) if customer else None
        if not link:raise AppError('VALIDATION_ERROR','实施信息必须绑定有效客户项目')
        return link

    def _access(self, row: Deployment) -> DeploymentAccess | None:
        if self.actor.agent_id or not TaskService(self.db, self.actor).project_access(row.project_id):
            return None
        if self.actor.role == 'viewer':
            return 'summary'
        role = self._project_role(row.project_id)
        if role == 'manager':
            return 'manager'
        # 组织管理权限不能代替项目成员关系，失效的客户关联也不授予读取权。
        if not role or not row.project_customer_id:
            return None
        link = self.db.get(ProjectCustomer, row.project_customer_id)
        if not link or link.project_id != row.project_id or link.customer_id != row.customer_id:
            return None
        return 'owner' if self.actor.id in (row.implementation_owner_ids or []) else 'summary'

    def visible(self, row: Deployment) -> bool:
        return self._access(row) is not None

    def _load(self, ident: str) -> tuple[Deployment, DeploymentAccess]:
        row = self.db.get(Deployment, ident)
        access = self._access(row) if row else None
        if access is None:
            raise AppError('NOT_FOUND', '实施信息不存在或无权访问', 404)
        return row, access

    def _view(self, row: Deployment, access: DeploymentAccess) -> dict:
        if access == 'summary':
            # 运维说明和导入命令也可能含凭据。只收集业务摘要，不序列化原文或密文。
            columns = ('id', 'project_id', 'customer_id', 'project_customer_id', 'name', 'environment',
                       'status', 'implementation_owner_ids', 'deployer_ids', 'server_ip', 'deploy_directory',
                       'created_at', 'updated_at', 'last_deployed_at')
            data = {key: getattr(row, key) for key in columns}
        else:
            data = serialize(row)
            for name in ('server_secret', 'database_secret', 'source_secret', 'customer_key'):
                data.pop(name, None)
            data.update(has_server_password=bool(row.server_secret), has_database_password=bool(row.database_secret),
                        has_source_document=bool(row.source_secret and row.source_reference))
        data.update(can_edit=access != 'summary', can_manage_deployers=access == 'manager',
                    project_name=self.db.get(Project, row.project_id).name,
                    customer_name=self.db.get(Customer, row.customer_id).name if row.customer_id else '')
        data['deployer_names']=[u.name for u in (self.db.get(User,i) for i in (row.deployer_ids or [])) if u]
        data['implementation_owner_names']=[u.name for u in (self.db.get(User,i) for i in (row.implementation_owner_ids or [])) if u]
        return data

    def detail(self,ident):
        """授权人员打开单条实施档案时直接显示可读凭据，不向列表扩散。"""
        row, access = self._load(ident)
        data = self._view(row, access)
        if access == 'summary' or self.actor.delegated_by:return data
        data['server_password']=decrypt(row.server_secret)
        data['database_password']=decrypt(row.database_secret)
        source=self.source_data(row)
        parsed=source.get('parsed_fields',{})
        # 旧文本导入曾在解析阶段隐藏命令中的密码，从本条加密源行还原。
        if source.get('lines'):
            from task_center.deployment_import import _text_fields
            parsed={**parsed,**_text_fields(source['lines'],conceal_credentials=False)}
        overrides=source.get('display_overrides',{})
        redacted=set((row.source_reference or {}).get('redacted_fields',[]))
        for field in TEXT_FIELDS:
            if field in overrides:data[field]=overrides[field]
            elif field in parsed and (field in redacted or '[凭据见加密源文档]' in str(data.get(field,''))) and any(marker in str(data.get(field,'')) for marker in ('[凭据已隐藏]','[凭据见加密源文档]')):
                data[field]=parsed[field]
        self.audit(row,'detail',['server_password','database_password','deployment_fields']);self.db.commit()
        return data
    def source_data(self,row):
        if not row or not row.source_secret:return {}
        try:data=json.loads(decrypt(row.source_secret))
        except (ValueError,TypeError):raise AppError('DEPLOYMENT_SOURCE_INVALID','来源说明格式不正确',409)
        if not isinstance(data,dict):raise AppError('DEPLOYMENT_SOURCE_INVALID','来源说明格式不正确',409)
        return data
    def protected_text_changes(self,data,row=None):
        """人读原文留在密文；列表的普通字段不重复带出密码。"""
        from task_center.deployment_import import sanitize_public_fields
        values={k:v for k,v in data.items() if k in TEXT_FIELDS}
        secrets=[data.get('server_password'),data.get('database_password')]
        if row:secrets.extend([decrypt(row.server_secret),decrypt(row.database_secret)])
        safe,redacted=sanitize_public_fields(values,secrets)
        source=self.source_data(row)
        overrides=dict(source.get('display_overrides',{}))
        # 显式维护字段优先于导入原值，即使新值恰好含占位符也不恢复旧值。
        if row or redacted:
            overrides.update(values)
            source['display_overrides']=overrides
            safe['source_secret']=encrypt(json.dumps(source,ensure_ascii=False))
        return safe
    def list(self,filters=None):
        q=select(Deployment).order_by(Deployment.updated_at.desc(),Deployment.id)
        for name in ('project_customer_id','project_id','customer_id','status'):
            if (filters or {}).get(name):q=q.where(getattr(Deployment,name)==filters[name])
        if self.actor.role != 'viewer':
            q = q.where(Deployment.project_id.in_(select(ProjectMember.project_id).where(
                ProjectMember.user_id == self.actor.id)))
        return [self._view(row, access) for row in self.db.scalars(q) if (access := self._access(row))]
    def validate(self,data,project_id,row=None):
        permitted=TEXT_FIELDS|{'project_customer_id','project_id','customer_id','deployer_ids','implementation_owner_ids','server_password','database_password','expected_version'}
        if set(data)-permitted:raise AppError('VALIDATION_ERROR','实施信息含不允许字段')
        for name in TEXT_FIELDS & data.keys():
            if not isinstance(data[name],str) or len(data[name])>(20000 if name.endswith('instructions') or name=='notes' else 2048):raise AppError('VALIDATION_ERROR','部署字段格式或长度错误')
        name=data.get('name',row.name if row else '')
        if not name.strip() or len(name)>200:raise AppError('VALIDATION_ERROR','请填写实施信息名称（最多200字）')
        if data.get('environment',row.environment if row else 'production') not in ENVIRONMENTS or data.get('status',row.status if row else 'not_deployed') not in STATUSES:raise AppError('VALIDATION_ERROR','部署环境或状态无效')
        if data.get('server_ip'):
            try:ipaddress.ip_address(data['server_ip'])
            except ValueError:raise AppError('VALIDATION_ERROR','服务器IP地址无效')
        if data.get('database_address') and urlparse(data['database_address']).password:raise AppError('VALIDATION_ERROR','数据库地址不能内嵌密码，请使用密码字段')
        customer=self.binding(data,project_id,row).customer_id
        ids=data.get('deployer_ids',row.deployer_ids if row else [])
        if not isinstance(ids,list) or len(ids)>100 or any(not isinstance(i,str) or not i for i in ids):raise AppError('VALIDATION_ERROR','部署人员清单无效')
        for ident in set(ids):
            u=self.db.get(User,ident)
            if not u or not self.db.scalar(select(ProjectMember.id).where(ProjectMember.project_id==project_id,ProjectMember.user_id==ident)):raise AppError('VALIDATION_ERROR','部署人员必须是有效项目成员')
        owners=data.get('implementation_owner_ids',row.implementation_owner_ids if row else []) or []
        if not isinstance(owners,list) or len(owners)>100 or any(not isinstance(i,str) or not i for i in owners):raise AppError('VALIDATION_ERROR','客户实施负责人清单无效')
        if owners and not customer:raise AppError('VALIDATION_ERROR','客户实施负责人必须关联客户')
        for ident in set(owners):
            user=self.db.get(User,ident)
            if not user or not self.db.scalar(select(ProjectMember.id).where(ProjectMember.project_id==project_id,ProjectMember.user_id==ident)):raise AppError('VALIDATION_ERROR','客户实施负责人必须是有效项目成员')
        for name in ('server_password','database_password'):
            if name in data and data[name] is not None and (not isinstance(data[name],str) or len(data[name])>4096):raise AppError('VALIDATION_ERROR','密码格式或长度错误')
        return customer,list(dict.fromkeys(ids)),list(dict.fromkeys(owners))
    def secret_changes(self,data):
        values={}
        for field,column in [('server_password','server_secret'),('database_password','database_secret')]:
            if field in data:
                if data[field] is None:values[column]=''
                elif data[field]:values[column]=encrypt(data[field])
        return values
    def create(self,data):
        link=self.binding(data,data.get('project_id'))
        project_id=link.project_id
        if not self.manager(project_id):raise AppError('FORBIDDEN','仅该项目负责人可创建实施信息',403)
        customer,ids,owners=self.validate(data,project_id)
        values=self.protected_text_changes(data);values.update(self.secret_changes(data))
        row=Deployment(id=uid(),project_customer_id=link.id,project_id=project_id,customer_id=customer,customer_key=customer or '',deployer_ids=ids,implementation_owner_ids=owners,created_by=self.actor.id,updated_by=self.actor.id,**values)
        if data.get('status')=='deployed':row.last_deployed_at=now()
        self.db.add(row);self.db.flush();self.audit(row,'create',data.keys());self.db.commit();return self._view(row,'manager')
    def patch(self,ident,data):
        TaskService(self.db,self.actor).write_lock()
        row, access = self._load(ident)
        if access == 'summary':raise AppError('FORBIDDEN','只读成员无权修改实施档案',403)
        if access != 'manager' and set(data)&{'project_customer_id','project_id','customer_id','deployer_ids','implementation_owner_ids'}:raise AppError('FORBIDDEN','仅项目负责人可调整客户项目关联与实施人员',403)
        if data.get('project_id',row.project_id)!=row.project_id:raise AppError('VALIDATION_ERROR','实施信息不能跨项目移动')
        link=self.binding(data,row.project_id,row)
        customer,ids,owners=self.validate(data,row.project_id,row)
        version=data.get('expected_version')
        if not isinstance(version,int) or isinstance(version,bool):raise AppError('VALIDATION_ERROR','必须提供expected_version')
        values=self.protected_text_changes(data,row);values.update(self.secret_changes(data));values.update(project_customer_id=link.id,customer_id=customer,customer_key=customer or '',deployer_ids=ids,implementation_owner_ids=owners,updated_by=self.actor.id,updated_at=now(),version=version+1)
        if data.get('status')=='deployed' and row.status!='deployed':values['last_deployed_at']=now()
        changed=self.db.execute(update(Deployment).where(Deployment.id==ident,Deployment.version==version).values(**values).execution_options(synchronize_session=False))
        if changed.rowcount!=1:self.db.rollback();raise AppError('VERSION_CONFLICT','实施信息已更新，请刷新后重试',409)
        self.db.refresh(row);self.audit(row,'update',data.keys());self.db.commit();return self._view(row,access)
    def reveal(self,ident,kind):
        row, access = self._load(ident)
        if access == 'summary':raise AppError('FORBIDDEN','只读成员无权读取凭据',403)
        if kind not in ('server','database','source'):raise AppError('VALIDATION_ERROR','凭据类型无效')
        value=decrypt(getattr(row,kind+'_secret'));self.audit(row,'reveal',[kind]);self.db.commit()
        if kind=='source':
            try:source=json.loads(value) if value else {}
            except (ValueError,TypeError):raise AppError('DEPLOYMENT_SOURCE_INVALID','来源说明格式不正确',409)
            # 原件可能包含其他项目及未识别工作表，只允许本记录行预览。
            if isinstance(source,dict):source.pop('original_document',None)
            return {'source':json.dumps(source,ensure_ascii=False)}
        return {'password':value}
    def audit(self,row,action,fields):self.db.add(AuditEvent(actor_id=self.actor.id,action='deployment.'+action,details={'deployment_id':row.id,'project_id':row.project_id,'fields':sorted(fields)}))

@router.get('/deployments')
def list_deployments(project_id:str|None=None,customer_id:str|None=None,status:str|None=None,project_customer_id:str|None=None,actor=Depends(get_principal),db=Depends(get_db)):
    return DeploymentService(db,actor).list({'project_customer_id':project_customer_id,'project_id':project_id,'customer_id':customer_id,'status':status})
@router.post('/deployments')
def create_deployment(data:dict,actor=Depends(get_principal),db=Depends(get_db)):return DeploymentService(db,actor).create(data)
@router.get('/deployments/{ident}')
def get_deployment(ident:str,actor=Depends(get_principal),db=Depends(get_db)):
    return DeploymentService(db,actor).detail(ident)
@router.patch('/deployments/{ident}')
def update_deployment(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):return DeploymentService(db,actor).patch(ident,data)
@router.post('/deployments/{ident}/reveal')
def reveal_deployment(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):return DeploymentService(db,actor).reveal(ident,data.get('kind'))


@router.get('/project-customers/{project_customer_id}/implementations')
def list_implementations(project_customer_id:str,actor=Depends(get_principal),db=Depends(get_db)):
    return DeploymentService(db,actor).list({'project_customer_id':project_customer_id})


@router.post('/project-customers/{project_customer_id}/implementations')
def create_implementation(project_customer_id:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    if data.get('project_customer_id',project_customer_id)!=project_customer_id:raise AppError('VALIDATION_ERROR','客户项目关联与路径不一致')
    return DeploymentService(db,actor).create(dict(data,project_customer_id=project_customer_id))
