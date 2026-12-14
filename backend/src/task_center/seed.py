"""仅显式开启时生成合成演示数据，绝不连接业务系统。"""
from datetime import date, timedelta
from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy import select
from task_center.core.database import SessionLocal
from task_center.core.security import hash_password
from task_center.models import *
from task_center.task_types import MATERIAL_FIELDS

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
        template_fields={'ticket':dict.fromkeys(MATERIAL_FIELDS['ticket'],''),'requirement':{'问题':'','受影响的人':'','功能范围':'','验收例子':''},'bug':{'复现步骤':'','预期结果':'','实际结果':'','影响范围':'','验证方式':''},'development':{'工作范围':'','依赖':'','产出':''},'document':{'模板版本':'','交付格式':'DOCX'}}
        for kind,fields in template_fields.items():db.add(FieldTemplate(name={'ticket':'服务工单模板','requirement':'需求模板','bug':'缺陷模板','development':'开发任务模板','document':'文件交付模板'}[kind],type=kind,fields=fields))
        today=datetime.now(ZoneInfo('Asia/Shanghai')).date();db.add(Milestone(id='milestone-pilot',project_id='project-platform',name='首轮试点交付',due_date=(today+timedelta(days=14)).isoformat()));db.flush()
        # 偏移量相对首次体验当天，避免固定日期导致新版演示任务全部逾期。
        samples = [
            # 标题、类型、状态、执行人、项目、起止偏移、进度、分钟、工作记录、阻塞
            ('统一工单字段与验收标准', 'requirement', 'todo', 'alice', 'platform',
             -3, -1, 0, 480, '', ''),
            ('修复任务列表日期筛选', 'bug', 'in_progress', 'alice', 'platform',
             -1, 0, 75, 180, '已修正跨月筛选，正在补充时区测试', ''),
            ('完善任务详情交互', 'development', 'pending_review', 'bob', 'platform',
             -2, 1, 100, 360, '交付材料与验收记录已合并到同一页面，可逐版查看', ''),
            ('编写项目上线检查表', 'document', 'draft', 'bob', 'shared',
             1, 2, 0, 120, '', ''),
            ('整理产品反馈与改进建议', 'requirement', 'todo', 'bob', 'product',
             1, 3, 0, 240, '', ''),
            ('跨团队接口对齐与测试', 'development', 'in_progress', 'alice', 'shared',
             -2, 4, 40, 300, '任务状态和成员字段已对齐', '等待接口联调窗口'),
            ('修复导出字段排序', 'bug', 'accepted', 'bob', 'platform',
             -2, 0, 100, 90, '导出的表头顺序与列表一致，已验证自定义列与空列', ''),
            ('合并重复的历史计划', 'development', 'cancelled', 'alice', 'platform',
             -3, -2, 0, 60, '', ''),
            ('排查项目成员收不到周报的问题', 'ticket', 'in_progress', 'bob', 'shared',
             0, 0, 60, 90, '已核对订阅时间，正在确认收件地址', ''),
            ('整理新成员操作指南', 'document', 'todo', None, 'shared',
             1, 5, 0, 180, '', ''),
            ('补充工单处理记录', 'development', 'accepted', 'alice', 'platform',
             -3, 0, 100, 180, '现在可以按时间查看处理人、回复和验收结论', ''),
            ('核对移动端验收入口', 'ticket', 'accepted', 'alice', 'shared',
             -1, 1, 100, 60, '已在两种手机尺寸下完成复测，并向反馈人说明操作步骤', ''),
            ('调整客户自助查询范围', 'requirement', 'paused', 'alice', 'platform',
             -6, -2, 30, 300, '等待确认可见范围', ''),
            ('补齐项目上线后的回访流程', 'requirement', 'todo', 'alice', 'shared',
             7, 9, 0, 240, '', ''),
        ]
        for index, (title, kind, status, assignee, project, start_day, due_day, progress,
                    minutes, note, blocked) in enumerate(samples, 1):
            task_id = f'demo-task-{index}'
            team_id, acceptor = ('team-product', 'manager') if project == 'product' else ('team-dev', 'admin')
            start = (today + timedelta(days=start_day)).isoformat()
            due = (today + timedelta(days=due_day)).isoformat()
            fields = dict(template_fields[kind])
            if kind == 'ticket':
                fields.update(channel='产品反馈', symptom=title, impact='项目组成员', expected_reply='回复检查结果与操作步骤')
            if status == 'paused':
                fields['_paused_from'] = 'in_progress'
            task = Task(
                id=task_id, number=f'TC-DEMO-{index:03}', title=title, type=kind,
                priority={'bug': 'urgent', 'ticket': 'high', 'document': 'low'}.get(kind, 'normal'),
                project_id=f'project-{project}', owner_team_id=team_id,
                assignee_id=assignee, acceptor_id=acceptor, status=status, version=1,
                description=title+'。这是仅供本地体验的合成任务。',
                acceptance_criteria='完成约定范围，记录检查步骤和结果，由验收人复核。',
                deliverable='工作结果说明及可验证的成果或测试记录', estimated_minutes=minutes,
                start_date=start, due_date=due, fields=fields, created_by=acceptor,
                progress=progress, blocked_reason=blocked,
                milestone_id='milestone-pilot' if project=='platform' else None,
                accepted_at=now() if status=='accepted' else None,
            )
            db.add(task)
            db.flush()
            db.add(TaskOwner(task_id=task_id, user_id=acceptor))
            db.add(TaskEvent(task_id=task_id, actor_id=acceptor, action='demo_seed', details={'synthetic': True}))
            db.add(PlanVersion(task_id=task_id, version=1, start_date=start, due_date=due, reason='演示初始计划'))
            if status == 'paused':
                db.add(TaskEvent(task_id=task_id, actor_id=acceptor, action='pause', details={'reason': note}))
            if status not in ('in_progress', 'pending_review', 'accepted'):
                continue
            log = WorkLog(task_id=task_id, user_id=assignee, work_date=today.isoformat(),
                          minutes=min(minutes,120), note=note)
            db.add(log)
            db.flush()
            if status in ('pending_review', 'accepted'):
                delivery = Delivery(task_id=task_id, version=1, summary=note, file_ids=[], links=[],
                                    test_evidence=note, worklog_ids=[log.id], created_by=assignee)
                db.add(delivery)
                db.flush()
                if status == 'accepted':
                    db.add(TaskReview(task_id=task_id, delivery_id=delivery.id, reviewer_id=acceptor,
                                      result='accept', reason='已按验收条件复核'))
        db.commit()
