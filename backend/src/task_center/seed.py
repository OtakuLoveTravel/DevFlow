"""仅显式开启时生成合成演示数据，绝不连接业务系统。"""
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select
from task_center.core.database import SessionLocal
from task_center.core.security import hash_password
from task_center.models import *
from task_center.task_types import MATERIAL_FIELDS

def initialize_admin():
    with SessionLocal() as db:
        if db.scalar(select(User.id)):return
        email=os.getenv('TASK_CENTER_ADMIN_EMAIL','').strip().lower();password=os.getenv('TASK_CENTER_ADMIN_PASSWORD','')
        if '@' not in email or len(password)<12:
            raise RuntimeError('首次启动需配置 TASK_CENTER_ADMIN_EMAIL 与至少12位 TASK_CENTER_ADMIN_PASSWORD；本地演示可显式 TASK_CENTER_SEED_DEMO=1')
        db.add(User(email=email,name=os.getenv('TASK_CENTER_ADMIN_NAME','组织管理员'),password_hash=hash_password(password),role='admin',email_verified=False));db.commit()

def seed_demo():
    with SessionLocal() as db:
        if db.scalar(select(User.id)):return
        english = os.getenv('TASK_CENTER_DEMO_LOCALE') == 'en-US'

        # 只选择合成样例文案，不改变字段键、角色、账号和状态枚举。
        def text(zh: str, en: str) -> str:
            return en if english else zh

        people = [
            ('admin', 'admin@example.local', text('组织管理员', 'Organization admin'), 'admin',
             'Admin123!', [text('架构', 'Architecture'), text('验收', 'Acceptance testing')]),
            ('manager', 'manager@example.local', text('产品团队主管', 'Product lead'), 'manager',
             'Manager123!', [text('产品', 'Product management'), text('设计', 'Design')]),
            ('alice', 'alice@example.local', text('陈晨', 'Alice Chen'), 'member',
             'Member123!', ['Python', 'FastAPI', 'SQL']),
            ('bob', 'bob@example.local', text('林悦', 'Bob Lin'), 'member',
             'Member123!', ['Vue', 'TypeScript', text('测试', 'Testing')]),
        ]
        responsibilities = {
            'alice': text('后端开发与数据接口', 'Backend development and data APIs'),
            'bob': text('前端交互与质量验证', 'Frontend development and quality assurance'),
        }
        for ident, email, name, role, pw, skills in people:
            db.add(User(
                id=ident, email=email, name=name, role=role, password_hash=hash_password(pw),
                skills=skills, weekly_capacity=2400, available=True, email_verified=False,
                locale='en-US' if english else None,
                responsibilities=responsibilities.get(ident, text('产品交付与项目协作', 'Product delivery and coordination')),
            ))
        db.flush()
        db.add_all([
            Team(id='team-dev', name=text('研发团队', 'Engineering'), manager_id='admin'),
            Team(id='team-product', name=text('产品团队', 'Product'), manager_id='manager'),
        ])
        db.add_all([
            Project(id='project-platform', name=text('研发效能平台', 'Developer productivity platform'),
                    description=text('统一任务、交付与协作入口', 'One place for tasks, deliveries and collaboration')),
            Project(id='project-product', name=text('产品体验改进', 'Product experience'),
                    description=text('产品团队独立项目', 'A project for the product team')),
            Project(id='project-shared', name=text('跨团队交付', 'Cross-team delivery'),
                    description=text('研发与产品共同协作', 'A joint project for engineering and product')),
        ])
        db.flush()
        for team,user,role in [('team-dev','admin','manager'),('team-dev','alice','member'),('team-dev','bob','member'),('team-product','manager','manager'),('team-product','bob','member')]:db.add(TeamMember(team_id=team,user_id=user,role=role))
        for pid,tid in [('project-platform','team-dev'),('project-product','team-product'),('project-shared','team-dev'),('project-shared','team-product')]:db.add(ProjectTeam(project_id=pid,team_id=tid))
        for pid,members in [('project-platform',['admin','alice','bob']),('project-product',['manager','bob']),('project-shared',['admin','manager','alice','bob'])]:
            for ident in members:db.add(ProjectMember(project_id=pid,user_id=ident,role='manager' if ident in ('admin','manager') else 'member'))
        template_fields={'ticket':dict.fromkeys(MATERIAL_FIELDS['ticket'],''),'requirement':{'问题':'','受影响的人':'','功能范围':'','验收例子':''},'bug':{'复现步骤':'','预期结果':'','实际结果':'','影响范围':'','验证方式':''},'development':{'工作范围':'','依赖':'','产出':''},'document':{'模板版本':'','交付格式':'DOCX'}}
        template_names = {
            'ticket': text('服务工单模板', 'Support ticket template'),
            'requirement': text('需求模板', 'Requirement template'),
            'bug': text('缺陷模板', 'Bug template'),
            'development': text('开发任务模板', 'Development template'),
            'document': text('文件交付模板', 'Document delivery template'),
        }
        for kind, fields in template_fields.items():
            db.add(FieldTemplate(name=template_names[kind], type=kind, fields=fields))
        today = datetime.now(ZoneInfo('Asia/Shanghai')).date()
        db.add(Milestone(id='milestone-pilot', project_id='project-platform',
                         name=text('首轮试点交付', 'First pilot release'),
                         due_date=(today + timedelta(days=14)).isoformat()))
        db.flush()
        # 偏移量相对首次体验当天，避免固定日期导致新版演示任务全部逾期。
        samples = [
            # 标题、类型、状态、执行人、项目、起止偏移、进度、分钟、工作记录、阻塞
            (text('统一工单字段与验收标准', 'Standardize ticket fields and acceptance criteria'), 'requirement', 'todo', 'alice', 'platform',
             -3, -1, 0, 480, '', ''),
            (text('修复任务列表日期筛选', 'Fix date filters in the task list'), 'bug', 'pending_review', 'alice', 'platform',
             -1, 0, 100, 180, text('单日、跨月日期筛选和清空筛选均已复测。', 'Retested single-day and cross-month filters plus clearing the filter.'), ''),
            (text('完善任务详情交互', 'Improve task details'), 'development', 'pending_review', 'bob', 'platform',
             -2, 1, 100, 360, text('交付材料与验收记录已合并到同一页面，可逐版查看', 'Deliverables and review records now appear together for each version.'), ''),
            (text('编写项目上线检查表', 'Write a launch checklist'), 'document', 'draft', 'bob', 'shared',
             1, 2, 0, 120, '', ''),
            (text('整理产品反馈与改进建议', 'Review product feedback and suggest improvements'), 'requirement', 'todo', 'bob', 'product',
             1, 3, 0, 240, '', ''),
            (text('跨团队接口对齐与测试', 'Coordinate API changes and tests across teams'), 'development', 'in_progress', 'alice', 'shared',
             -2, 4, 40, 300, text('任务状态和成员字段已对齐', 'Agreed on task status and member fields.'), text('等待接口联调窗口', 'Waiting for an API integration test slot')),
            (text('修复导出字段排序', 'Fix column order in exports'), 'bug', 'accepted', 'bob', 'platform',
             -2, 0, 100, 90, text('导出的表头顺序与列表一致，已验证自定义列与空列', 'Export headers now match the list. Verified custom and empty columns.'), ''),
            (text('合并重复的历史计划', 'Merge duplicate historical plans'), 'development', 'cancelled', 'alice', 'platform',
             -3, -2, 0, 60, '', ''),
            (text('排查项目成员收不到周报的问题', 'Investigate missing weekly reports'), 'ticket', 'in_progress', 'bob', 'shared',
             0, 0, 60, 90, text('已核对订阅时间，正在确认收件地址', 'Checked the subscription schedule. Verifying recipient addresses.'), ''),
            (text('整理新成员操作指南', 'Write an onboarding guide'), 'document', 'todo', None, 'shared',
             1, 5, 0, 180, '', ''),
            (text('补充工单处理记录', 'Add ticket history'), 'development', 'accepted', 'alice', 'platform',
             -3, 0, 100, 180, text('现在可以按时间查看处理人、回复和验收结论', 'Ticket history now shows handlers, replies and review outcomes in chronological order.'), ''),
            (text('核对移动端验收入口', 'Check the review flow on mobile'), 'ticket', 'accepted', 'alice', 'shared',
             -1, 1, 100, 60, text('已在两种手机尺寸下完成复测，并向反馈人说明操作步骤', 'Retested on two screen sizes and shared instructions with the reporter.'), ''),
            (text('调整客户自助查询范围', 'Adjust customer self-service access'), 'requirement', 'paused', 'alice', 'platform',
             -6, -2, 30, 300, text('等待确认可见范围', 'Waiting for confirmation of visibility rules'), ''),
            (text('补齐项目上线后的回访流程', 'Define post-launch follow-up steps'), 'requirement', 'todo', 'alice', 'shared',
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
                fields.update(channel=text('产品反馈', 'Product feedback'), symptom=title, impact=text('项目组成员', 'Project members'), expected_reply=text('回复检查结果与操作步骤', 'Share findings and instructions'))
            if status == 'paused':
                fields['_paused_from'] = 'in_progress'
            task = Task(
                id=task_id, number=f'TC-DEMO-{index:03}', title=title, type=kind,
                priority={'bug': 'urgent', 'ticket': 'high', 'document': 'low'}.get(kind, 'normal'),
                project_id=f'project-{project}', owner_team_id=team_id,
                assignee_id=assignee, acceptor_id=acceptor, status=status, version=1,
                description=title+text('。这是仅供本地体验的合成任务。', '. This sample task is for local testing only.'),
                acceptance_criteria=text('完成约定范围，记录检查步骤和结果，由验收人复核。', 'Complete the agreed scope and record the verification steps and results for review.'),
                deliverable=text('工作结果说明及可验证的成果或测试记录', 'A summary of the work with verifiable deliverables or test records'), estimated_minutes=minutes,
                start_date=start, due_date=due, fields=fields, created_by=acceptor,
                progress=progress, blocked_reason=blocked,
                milestone_id='milestone-pilot' if project=='platform' else None,
                accepted_at=now() if status=='accepted' else None,
            )
            if index == 2:
                task.acceptance_criteria = text('单日与跨月筛选都返回正确任务，清空后恢复完整列表。', 'Single-day and cross-month ranges return the expected tasks. Clearing the filter restores the full list.')
            db.add(task)
            db.flush()
            db.add(TaskOwner(task_id=task_id, user_id=acceptor))
            db.add(TaskEvent(task_id=task_id, actor_id=acceptor, action='demo_seed', details={'synthetic': True}))
            db.add(PlanVersion(task_id=task_id, version=1, start_date=start, due_date=due, reason=text('演示初始计划', 'Initial demo plan')))
            if status == 'paused':
                db.add(TaskEvent(task_id=task_id, actor_id=acceptor, action='pause', details={'reason': note}))
            if status not in ('in_progress', 'pending_review', 'accepted'):
                continue
            log = WorkLog(task_id=task_id, user_id=assignee, work_date=today.isoformat(),
                          minutes=min(minutes,120), note=note)
            db.add(log)
            db.flush()
            if status in ('pending_review', 'accepted'):
                version = 1
                if index == 2:
                    first = Delivery(id='demo-delivery-filter-v1', task_id=task_id, version=1,
                                     summary=text('完成单日日期筛选。', 'Implemented single-day date filtering.'),
                                     test_evidence=text('单日筛选通过。', 'Single-day filter passed.'), created_by=assignee)
                    db.add(first)
                    db.flush()
                    db.add(TaskReview(task_id=task_id, delivery_id=first.id, reviewer_id=acceptor, result='reject',
                                      reason=text('跨月筛选未通过，请修复并补充清空筛选的复测。', 'Cross-month filtering failed. Fix it and also verify clearing the filter.')))
                    version = 2
                delivery_id = {'id': 'demo-delivery-filter-v2'} if index == 2 else {}
                delivery = Delivery(**delivery_id, task_id=task_id, version=version, summary=note, file_ids=[], links=[],
                                    test_evidence=note, worklog_ids=[log.id], created_by=assignee)
                db.add(delivery)
                db.flush()
                if status == 'accepted':
                    db.add(TaskReview(task_id=task_id, delivery_id=delivery.id, reviewer_id=acceptor,
                                      result='accept', reason=text('已按验收条件复核', 'Verified against the acceptance criteria')))
        db.commit()


def reviewer_demo_available():
    """Only expose quick entry on a demo instance with the synthetic tour data."""
    if os.getenv('TASK_CENTER_SEED_DEMO') != '1':
        return False
    with SessionLocal() as db:
        admin = db.get(User, 'admin')
        latest = db.get(Delivery, 'demo-delivery-filter-v2')
        return bool(admin and admin.email == 'admin@example.local' and latest
                    and latest.task_id == 'demo-task-2')
