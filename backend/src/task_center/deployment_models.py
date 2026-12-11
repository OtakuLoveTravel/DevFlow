"""部署档案：项目/客户/环境持久配置，凭据独立密文列。"""
from sqlalchemy import Column,String,Integer,Text,JSON,UniqueConstraint
from task_center.core.database import Base
from task_center.models import pk,fk,now

class Deployment(Base):
    __tablename__='deployments'
    __table_args__=(UniqueConstraint('project_id','customer_key','environment','name'),)
    id=pk();project_id=fk('projects');customer_id=fk('customers',True);customer_key=Column(String,nullable=False,default='')
    name=Column(String,nullable=False);environment=Column(String,nullable=False,default='production');status=Column(String,nullable=False,default='not_deployed')
    project_customer_id=fk('project_customers',True)
    implementation_owner_ids=Column(JSON,default=list)
    deployer_ids=Column(JSON,default=list);server_ip=Column(String,default='');server_username=Column(String,default='');server_secret=Column(Text,default='')
    database_address=Column(Text,default='');database_username=Column(String,default='');database_secret=Column(Text,default='');database_schema=Column(String,default='')
    deploy_directory=Column(Text,default='');backup_instructions=Column(Text,default='');startup_instructions=Column(Text,default='');restart_instructions=Column(Text,default='');update_instructions=Column(Text,default='');build_instructions=Column(Text,default='');notes=Column(Text,default='')
    source_reference=Column(JSON,default=dict);source_secret=Column(Text,default='')
    version=Column(Integer,nullable=False,default=1);created_by=fk('users');updated_by=fk('users');created_at=Column(String,default=now);updated_at=Column(String,default=now);last_deployed_at=Column(String,nullable=True)
