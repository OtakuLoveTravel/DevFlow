"""仅显式开启时生成合成演示数据，绝不连接业务系统。"""
from datetime import date, timedelta
from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy import select
from task_center.core.database import SessionLocal
from task_center.core.security import hash_password
from task_center.models import *

def initialize_admin():
    import os
    with SessionLocal() as db:
        if db.scalar(select(User.id)):return
        email=os.getenv('TASK_CENTER_ADMIN_EMAIL','').strip().lower();password=os.getenv('TASK_CENTER_ADMIN_PASSWORD','')
        if '@' not in email or len(password)<12:
            raise RuntimeError('首次启动需配置 TASK_CENTER_ADMIN_EMAIL 与至少12位 TASK_CENTER_ADMIN_PASSWORD；本地演示可显式 TASK_CENTER_SEED_DEMO=1')
        db.add(User(email=email,name=os.getenv('TASK_CENTER_ADMIN_NAME','组织管理员'),password_hash=hash_password(password),role='admin',email_verified=False));db.commit()

def seed_demo():
    with SessionLocal() as db:
        if db.scalar(select(User.id)):return
        people=[('admin','admin@example.local','组织管理员','admin','Admin123!',['架构','验收']),('manager','manager@example.local','产品团队主管','manager','Manager123!',['产品','设计']),('alice','alice@example.local','陈晨','member','Member123!',['Python','FastAPI','SQL']),('bob','bob@example.local','林悦','member','Member123!',['Vue','TypeScript','测试'])]
        for ident,email,name,role,pw,skills in people:db.add(User(id=ident,email=email,name=name,role=role,password_hash=hash_password(pw),skills=skills,weekly_capacity=2400,available=True,email_verified=False,responsibilities='产品交付与项目协作' if role!='member' else ('后端开发与数据接口' if ident=='alice' else '前端交互与质量验证')))
        db.flush()
        db.add_all([Team(id='team-dev',name='研发团队',manager_id='admin'),Team(id='team-product',name='产品团队',manager_id='manager')])
        db.add_all([Project(id='project-platform',name='研发效能平台',description='统一任务、交付与协作入口'),Project(id='project-product',name='产品体验改进',description='产品团队独立项目'),Project(id='project-shared',name='跨团队交付',description='研发与产品共同协作')]);db.flush()
        for team,user,role in [('team-dev','admin','manager'),('team-dev','alice','member'),('team-dev','bob','member'),('team-product','manager','manager'),('team-product','bob','member')]:db.add(TeamMember(team_id=team,user_id=user,role=role))
        for pid,tid in [('project-platform','team-dev'),('project-product','team-product'),('project-shared','team-dev'),('project-shared','team-product')]:db.add(ProjectTeam(project_id=pid,team_id=tid))
        for pid,members in [('project-platform',['admin','alice','bob']),('project-product',['manager','bob']),('project-shared',['admin','manager','alice','bob'])]:
            for ident in members:db.add(ProjectMember(project_id=pid,user_id=ident,role='manager' if ident in ('admin','manager') else 'member'))
        template_fields={'requirement':{'问题':'','受影响的人':'','功能范围':'','验收例子':''},'bug':{'复现步骤':'','预期结果':'','实际结果':'','影响范围':'','验证方式':''},'development':{'工作范围':'','依赖':'','产出':''},'document':{'模板版本':'','交付格式':'DOCX'}}
        for kind,fields in template_fields.items():db.add(FieldTemplate(name={'requirement':'需求模板','bug':'缺陷模板','development':'开发任务模板','document':'文件交付模板'}[kind],type=kind,fields=fields))
        today=datetime.now(ZoneInfo('Asia/Shanghai')).date();db.add(Milestone(id='milestone-pilot',project_id='project-platform',name='首轮试点交付',due_date=(today+timedelta(days=14)).isoformat()));db.flush()
        samples=[('统一工单字段与验收标准','requirement','todo','alice','project-platform','team-dev',480),('修复任务列表日期筛选','bug','in_progress','alice','project-platform','team-dev',180),('完善任务详情交互','development','pending_review','bob','project-platform','team-dev',360),('编写项目上线检查表','document','draft','bob','project-shared','team-dev',120),('整理产品反馈与改进建议','requirement','todo','bob','project-product','team-product',240),('跨团队接口对齐与测试','development','in_progress','alice','project-shared','team-dev',300),('修复导出字段排序','bug','accepted','bob','project-platform','team-dev',90),('合并重复的历史计划','development','cancelled','alice','project-platform','team-dev',60)]
        for i,(title,kind,status,owner,pid,tid,estimate) in enumerate(samples):
            ident=f'demo-task-{i+1}';start=(today+timedelta(days=i-3)).isoformat();due=(today+timedelta(days=i-1)).isoformat();acceptor='manager' if tid=='team-product' else 'admin'
            t=Task(id=ident,number=f'TC-DEMO-{i+1:03}',title=title,type=kind,priority='high' if kind=='bug' else 'normal',project_id=pid,owner_team_id=tid,assignee_id=owner,acceptor_id=acceptor,status=status,version=1,description='合成演示任务，用于本地验证工作流；可自行创建真实任务。',acceptance_criteria='完成说明中的工作并提供可复现的验证证据。',deliverable='工作结果说明及可验证的成果或测试记录',estimated_minutes=estimate,start_date=start,due_date=due,fields=template_fields[kind],created_by=acceptor,progress={'draft':0,'todo':0,'in_progress':45,'pending_review':100,'accepted':100,'cancelled':0}[status],blocked_reason='等待接口联调窗口' if i==5 else '',milestone_id='milestone-pilot' if pid=='project-platform' else None,accepted_at=now() if status=='accepted' else None)
            db.add(t);db.flush();db.add(TaskEvent(task_id=ident,actor_id=acceptor,action='demo_seed',details={'synthetic':True}));db.add(PlanVersion(task_id=ident,version=1,start_date=start,due_date=due,reason='演示初始计划'))
            if status in ('in_progress','pending_review','accepted'):db.add(WorkLog(task_id=ident,user_id=owner,work_date=today.isoformat(),minutes=min(estimate,120),note='合成演示工时'))
            if status in ('pending_review','accepted'):db.add(Delivery(task_id=ident,version=1,summary='已完成合成演示产出，等待复核' if status=='pending_review' else '演示验收通过',file_ids=[],links=[],test_evidence='合成示例验证记录',worklog_ids=[],created_by=owner))
        db.commit()
