"""One permission-filtered query feeds dashboards, snapshots and both export formats."""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from zoneinfo import ZoneInfo
from sqlalchemy import select
from task_center.core.errors import AppError
from task_center.integrations.records import ReportSnapshot, Notification, uid, now

SHANGHAI = ZoneInfo('Asia/Shanghai')
STATUS_NAMES = {'draft':'草稿','todo':'待开始','in_progress':'进行中','pending_review':'待验收','accepted':'已验收','cancelled':'已取消','paused':'暂不开发'}
TYPE_NAMES = {'requirement':'需求','bug':'缺陷','development':'开发任务','document':'文件任务','file':'文件任务','task':'开发任务'}


def in_period(value, start=None, end=None):
    if not value:
        return False
    try:
        if 'T' in str(value) or ' ' in str(value):
            stamp = datetime.fromisoformat(str(value).replace('Z','+00:00'))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            value = stamp.astimezone(SHANGHAI).date().isoformat()
        else:
            value = date.fromisoformat(str(value)).isoformat()
        return (not start or value >= start) and (not end or value < end)
    except ValueError:
        return False


def checked_period(start, end):
    try:
        if start: date.fromisoformat(start)
        if end: date.fromisoformat(end)
    except (ValueError, TypeError):
        raise AppError('VALIDATION_ERROR','统计日期须为 YYYY-MM-DD')
    if start and end and start >= end:
        raise AppError('VALIDATION_ERROR','结束日期必须晚于开始日期（结束日不包含在区间内）')


def summary(db, actor, filters=None):
    from task_center.services import TaskService, serialize
    from task_center.models import User, Project, WorkLog, File, TaskEvent, Delivery, PlanVersion, Task, Customer
    filters = {k:v for k,v in (filters or {}).items() if v is not None and v != ''}
    start, end = filters.get('start'), filters.get('end')
    checked_period(start,end)
    svc = TaskService(db, actor)
    task_filters = {'team_id':filters.get('team_id'),'project_id':filters.get('project_id'),'customer_id':filters.get('customer_id')}
    selected=filters.get('task_ids')
    if selected and filters.get('task_id'): raise AppError('VALIDATION_ERROR','单条与批量任务筛选不能同时使用')
    if isinstance(selected,str): selected=[tid.strip() for tid in selected.split(',') if tid.strip()]
    if selected is not None and (not isinstance(selected,list) or len(selected)>5000 or any(not isinstance(tid,str) for tid in selected)): raise AppError('VALIDATION_ERROR','任务筛选须为最多5000个任务ID')
    selected=list(dict.fromkeys(selected or []))
    if filters.get('task_id'): selected=[filters['task_id']]
    if selected:
        tasks=[svc.get_task(tid) for tid in selected]
        if any(task_filters.get(k) and t.get('owner_team_id' if k=='team_id' else k) != task_filters[k] for t in tasks for k in task_filters):
            raise AppError('NOT_FOUND','筛选范围内未找到工单',404)
    else:
        tasks = svc.list_tasks({k:v for k,v in task_filters.items() if v})
    task_ids = [t['id'] for t in tasks]
    users = {u.id: u.name for u in db.scalars(select(User)).all()}
    projects = {p.id:p.name for p in db.scalars(select(Project)).all()}
    customers = {c.id:c.name for c in db.scalars(select(Customer))}
    worklogs = db.scalars(select(WorkLog).where(WorkLog.task_id.in_(task_ids))).all() if task_ids else []
    # Reassignment does not erase the contributor's own work history. Only retain
    # personal log fields, and only while the underlying project is still authorized.
    if not selected:
        projects_allowed=[p['id'] for p in svc.get_visible_projects()]
        history_query=select(WorkLog).join(Task,Task.id==WorkLog.task_id).where(WorkLog.user_id==actor.id,Task.project_id.in_(projects_allowed))
        if filters.get('project_id'): history_query=history_query.where(Task.project_id==filters['project_id'])
        if filters.get('team_id'): history_query=history_query.where(Task.owner_team_id==filters['team_id'])
        if filters.get('customer_id'): history_query=history_query.where(Task.customer_id==filters['customer_id'])
        known={w.id for w in worklogs}
        worklogs.extend(w for w in db.scalars(history_query) if w.id not in known)
    log_tasks={w.task_id:db.get(Task,w.task_id) for w in worklogs}
    def visible_log(work): return work.user_id==actor.id or (log_tasks.get(work.task_id) is not None and svc.manages(log_tasks[work.task_id]))
    period_logs = [w for w in worklogs if in_period(w.work_date,start,end) and visible_log(w)]
    active = [t for t in tasks if t['status'] not in ('draft','cancelled')]
    accepted = [t for t in active if t['status']=='accepted']
    accepted_period = [t for t in accepted if in_period(t.get('accepted_at'),start,end)]
    today = datetime.now(SHANGHAI).date().isoformat()
    due_accepted = [t for t in accepted_period if t.get('due_date')]
    ontime = [t for t in due_accepted if in_period(t.get('accepted_at'),None,(date.fromisoformat(t['due_date'])+timedelta(days=1)).isoformat())]
    totals = {'total':len(tasks),'effective':len(active),'accepted':len(accepted),'accepted_in_period':len(accepted_period),'progress':round(len(accepted)/len(active)*100,1) if active else 0,'blocked':sum(bool(t.get('blocked_reason')) for t in active),'overdue':sum(bool(t.get('due_date') and t['due_date'] < today and t['status']!='accepted') for t in active),'pending_review':sum(t['status']=='pending_review' for t in active),'planned_minutes':sum(t.get('estimated_minutes') or 0 for t in active),'actual_minutes':sum(w.minutes for w in period_logs),'on_time_rate':round(len(ontime)/len(due_accepted)*100,1) if due_accepted else None,'on_time_denominator':len(due_accepted),'status_counts':dict(Counter(t['status'] for t in tasks)),'type_counts':dict(Counter(t['type'] for t in tasks))}
    members = {}
    for t in active:
        key=t.get('assignee_id')
        if key:
            row=members.setdefault(key, {'user_id':key,'name':users.get(key,'已停用成员'),'tasks':0,'accepted':0,'actual_minutes':0,'planned_minutes':0,'blocked':0})
            row['tasks']+=1; row['planned_minutes']+=t.get('estimated_minutes') or 0; row['blocked']+=bool(t.get('blocked_reason'))
    for t in accepted_period:
        key=t.get('assignee_id')
        if key in members: members[key]['accepted']+=1
    for w in period_logs:
        row=members.setdefault(w.user_id,{'user_id':w.user_id,'name':users.get(w.user_id,'历史成员'),'tasks':0,'accepted':0,'actual_minutes':0,'planned_minutes':0,'blocked':0})
        row['actual_minutes']+=w.minutes
    project_rows=[]
    project_minutes={}
    for work in period_logs:
        pid=log_tasks[work.task_id].project_id
        project_minutes[pid]=project_minutes.get(pid,0)+work.minutes
    for pid in dict.fromkeys([t['project_id'] for t in tasks]+list(project_minutes)):
        own=[t for t in active if t['project_id']==pid]
        done=sum(t['status']=='accepted' for t in own)
        project_rows.append({'project_id':pid,'name':projects.get(pid,''),'tasks':len(own),'accepted':done,'progress':round(done/len(own)*100,1) if own else 0,'planned_minutes':sum(t.get('estimated_minutes') or 0 for t in own),'actual_minutes':project_minutes.get(pid,0)})
    customer_rows=[]
    customer_minutes={}
    for work in period_logs:
        cid=log_tasks[work.task_id].customer_id
        customer_minutes[cid]=customer_minutes.get(cid,0)+work.minutes
    for cid in dict.fromkeys([t.get('customer_id') for t in tasks]+list(customer_minutes)):
        own=[t for t in active if t.get('customer_id')==cid]
        done=sum(t['status']=='accepted' for t in own)
        customer_rows.append({'customer_id':cid,'name':customers.get(cid,'未关联客户'),'tasks':len(own),'accepted':done,'progress':round(done/len(own)*100,1) if own else 0,'planned_minutes':sum(t.get('estimated_minutes') or 0 for t in own),'actual_minutes':customer_minutes.get(cid,0)})
    detailed=[]
    for t in tasks:
        row=dict(t); row.pop('execution_context',None); row['assignee_name']=users.get(t.get('assignee_id'),'未分配'); row['project_name']=projects.get(t['project_id'],''); row['customer_name']=customers.get(t.get('customer_id'),'')
        row['worklogs']=[dict(serialize(w),user_name=users.get(w.user_id,'')) for w in worklogs if w.task_id==t['id'] and visible_log(w)]
        row['attachments']=[{k:getattr(f,k) for k in ('id','filename','kind','sha256','size')} for f in svc.task_files(t['id']) if svc.file_access(f)]
        row['events']=[serialize(e) for e in db.scalars(select(TaskEvent).where(TaskEvent.task_id==t['id']).order_by(TaskEvent.created_at)).all() if e.action!='worklog' or e.actor_id==actor.id or svc.manages(db.get(Task,t['id']))]
        row['deliveries']=[serialize(d) for d in db.scalars(select(Delivery).where(Delivery.task_id==t['id'])).all()]
        row['plans']=[serialize(p) for p in db.scalars(select(PlanVersion).where(PlanVersion.task_id==t['id'])).all()]
        detailed.append(row)
    return {'totals':totals,'by_member':list(members.values()),'by_project':project_rows,'by_customer':customer_rows,'tasks':detailed,'worklogs':[dict(serialize(w),user_name=users.get(w.user_id,'')) for w in period_logs],'filters':filters,'generated_at':now(),'timezone':'Asia/Shanghai','interval':'[start, end)'}


def build_excel(report):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    wb=Workbook(); overview=wb.active; overview.title='统计汇总'
    overview.append(['研发任务中心统计','数值']); overview.append(['生成时间',report.get('generated_at','')]); overview.append(['时区','Asia/Shanghai']); overview.append(['筛选条件',str(report.get('filters',{}))]); overview.append(['区间规则','开始日包含，结束日不包含'])
    if report.get('snapshot'): overview.append(['周报固定快照',report.get('snapshot_id','')]); overview.append(['周起始',report.get('week_start','')]); overview.append(['快照截止',report.get('cutoff','')])
    labels={'total':'工单总数','effective':'有效工单','accepted':'当前已验收','accepted_in_period':'区间验收数','planned_minutes':'计划工时（分钟）','actual_minutes':'区间实际工时（分钟）','progress':'项目进度（%）','blocked':'受阻数','overdue':'逾期数','pending_review':'待验收数','on_time_rate':'按期率（%）','on_time_denominator':'按期率分母'}
    for key,label in labels.items(): overview.append([label,report.get('totals',{}).get(key)])
    task_sheet=wb.create_sheet('任务明细'); task_sheet.append(['编号','标题','类型','状态','项目','负责人','计划开始','承诺完成','计划工时（分钟）','进度（%）','验收时间','阻塞原因','验收标准','任务说明','交付要求','预计测试','预计验收','预计上线','客户'])
    for t in report.get('tasks',[]): task_sheet.append([t.get('number'),t.get('title'),TYPE_NAMES.get(t.get('type'),t.get('type')),STATUS_NAMES.get(t.get('status'),t.get('status')),t.get('project_name'),t.get('assignee_name'),t.get('start_date'),t.get('due_date'),t.get('estimated_minutes'),t.get('progress'),t.get('accepted_at'),t.get('blocked_reason'),t.get('acceptance_criteria'),t.get('description'),t.get('deliverable'),t.get('test_date'),t.get('review_date'),t.get('release_date'),t.get('customer_name')])
    ws=wb.create_sheet('工时'); ws.append(['工单ID','填报人','发生日期','分钟','说明'])
    for w in report.get('worklogs',[]): ws.append([w.get('task_id'),w.get('user_name'),w.get('work_date'),w.get('minutes'),w.get('note')])
    ws=wb.create_sheet('附件索引'); ws.append(['工单','文件ID','文件名','用途','字节','SHA256'])
    for t in report.get('tasks',[]):
        for f in t.get('attachments',[]): ws.append([t.get('number'),f.get('id'),f.get('filename'),f.get('kind'),f.get('size'),f.get('sha256')])
    ws=wb.create_sheet('交付历史'); ws.append(['工单','版本','说明','提交时间','链接','测试证据'])
    for t in report.get('tasks',[]):
        for d in t.get('deliveries',[]): ws.append([t.get('number'),d.get('version'),d.get('summary'),d.get('created_at'),str(d.get('links',[])),d.get('test_evidence')])
    ws=wb.create_sheet('计划变更'); ws.append(['工单','版本','开始','完成','预计测试','预计验收','预计上线','原因'])
    for t in report.get('tasks',[]):
        for p in t.get('plans',[]): ws.append([t.get('number'),p.get('version'),p.get('start_date'),p.get('due_date'),p.get('test_date'),p.get('review_date'),p.get('release_date'),p.get('reason')])
    ws=wb.create_sheet('成员汇总'); ws.append(['姓名','当前任务','区间验收','计划分钟','实际分钟','受阻'])
    for m in report.get('by_member',[]): ws.append([m.get('name'),m.get('tasks'),m.get('accepted'),m.get('planned_minutes'),m.get('actual_minutes'),m.get('blocked')])
    ws=wb.create_sheet('项目汇总'); ws.append(['项目','有效任务','已验收','计划分钟','实际分钟'])
    for project in report.get('by_project',[]): ws.append([project.get('name'),project.get('tasks'),project.get('accepted'),project.get('planned_minutes'),project.get('actual_minutes')])
    ws=wb.create_sheet('客户汇总'); ws.append(['客户','有效任务','已验收','计划分钟','实际分钟'])
    for customer in report.get('by_customer',[]): ws.append([customer.get('name'),customer.get('tasks'),customer.get('accepted'),customer.get('planned_minutes'),customer.get('actual_minutes')])
    if report.get('members'):
        ws=wb.create_sheet('周报逐人分类'); ws.append(['成员','分类','工单编号','标题','阻塞原因'])
        for member in report['members']:
            for key,label in [('accepted','本周验收'),('blocked','当前阻塞'),('carryover','结转任务'),('next_week','下周计划')]:
                for task in member.get(key,[]): ws.append([member.get('name'),label,task.get('number'),task.get('title'),task.get('blocked_reason')])
    for sheet in wb:
        sheet.freeze_panes='A2'; sheet.auto_filter.ref=sheet.dimensions
        for cell in sheet[1]: cell.font=Font(color='FFFFFF',bold=True); cell.fill=PatternFill('solid',fgColor='173F52')
        for row in sheet:
            for cell in row:
                if isinstance(cell.value,str): cell.data_type='s'
                cell.alignment=Alignment(vertical='top',wrap_text=True)
        for column in sheet.columns:
            letter=column[0].column_letter; sheet.column_dimensions[letter].width=min(60,max(16,max(len(str(c.value or '')) for c in column)+2))
    output=BytesIO(); wb.save(output); return output.getvalue()


def build_word(report):
    from docx import Document
    from docx.shared import Pt
    doc=Document(); doc.add_heading('研发任务中心工作报告',0)
    doc.add_paragraph('生成时间：'+report.get('generated_at','')); doc.add_paragraph('统计时区：Asia/Shanghai；结束日期不包含在统计区间内。')
    doc.add_paragraph('筛选条件：'+str(report.get('filters',{})))
    if report.get('snapshot'): doc.add_paragraph('固定周报快照：'+str(report.get('snapshot_id',''))+'；周起始：'+str(report.get('week_start',''))+'；截止：'+str(report.get('cutoff','')))
    doc.add_heading('团队汇总',1)
    table=doc.add_table(rows=1,cols=2); table.style='Light Shading Accent 1'; table.rows[0].cells[0].text='指标'; table.rows[0].cells[1].text='结果'
    for key,label in [('effective','有效工单'),('accepted_in_period','区间验收数'),('actual_minutes','实际工时（分钟）'),('planned_minutes','计划工时（分钟）'),('blocked','受阻'),('overdue','逾期'),('on_time_rate','按期率（%）')]:
        c=table.add_row().cells; c[0].text=label; c[1].text=str(report.get('totals',{}).get(key,'—'))
    doc.add_heading('成员工作量',1)
    for m in report.get('by_member',[]): doc.add_paragraph(f"{m.get('name')}：区间验收 {m.get('accepted',0)}，实际工时 {m.get('actual_minutes',0)} 分钟，当前任务 {m.get('tasks',0)}。")
    doc.add_heading('客户工作量',1)
    for customer in report.get('by_customer',[]): doc.add_paragraph(f"{customer.get('name')}：有效任务 {customer.get('tasks',0)}，已验收 {customer.get('accepted',0)}，实际工时 {customer.get('actual_minutes',0)} 分钟。")
    if report.get('members'):
        doc.add_heading('周报逐人分类',1)
        for member in report['members']:
            doc.add_heading(member.get('name',''),2)
            for key,label in [('accepted','本周验收'),('blocked','当前阻塞'),('carryover','结转任务'),('next_week','下周计划')]:
                doc.add_paragraph(label+'：'+('；'.join(str(t.get('number',''))+' '+str(t.get('title','')) for t in member.get(key,[])) or '暂无'))
    for t in report.get('tasks',[]):
        doc.add_heading(f"{t.get('number','')} {t.get('title','')}",1)
        doc.add_paragraph(f"项目：{t.get('project_name','')}；客户：{t.get('customer_name') or '未关联客户'}；负责人：{t.get('assignee_name','')}；状态：{STATUS_NAMES.get(t.get('status'),t.get('status',''))}")
        doc.add_paragraph(f"计划：{t.get('start_date') or '未定'} 至 {t.get('due_date') or '未定'}；计划工时：{t.get('estimated_minutes',0)} 分钟")
        doc.add_paragraph('交付要求：'+str(t.get('deliverable') or '')); doc.add_paragraph('说明：'+str(t.get('description') or '')); doc.add_paragraph('验收标准：'+str(t.get('acceptance_criteria') or ''))
        if t.get('blocked_reason'): doc.add_paragraph('受阻：'+t['blocked_reason'])
        for d in t.get('deliveries',[]): doc.add_paragraph(f"交付版本 {d.get('version')}（{d.get('created_at')}）：{d.get('summary')}；测试证据：{d.get('test_evidence','')}；链接：{d.get('links',[])}")
        for p in t.get('plans',[]): doc.add_paragraph(f"计划版本 {p.get('version')}：{p.get('start_date')} 至 {p.get('due_date')}；测试：{p.get('test_date') or '未记录'}；验收：{p.get('review_date') or '未记录'}；上线：{p.get('release_date') or '未记录'}；原因：{p.get('reason')}")
        for f in t.get('attachments',[]): doc.add_paragraph(f"附件索引：{f.get('filename')}，文件ID {f.get('id')}，SHA256 {f.get('sha256')}")
    for style in ('Normal','Heading 1','Title'):
        doc.styles[style].font.name='Arial'; doc.styles[style].font.size=Pt(11 if style=='Normal' else 15)
    out=BytesIO(); doc.save(out); return out.getvalue()


def export_authorization(db,actor,report):
    """Fingerprint privileges for the original snapshot fields, independent of newer data."""
    from task_center.core.security import principal_for_user
    from task_center.models import User,Task,File,ProjectMember,TeamMember,TaskCollaborator
    from task_center.services import TaskService
    user=db.get(User,actor.id,populate_existing=True)
    if not user or not user.active: raise AppError('EXPORT_SCOPE_CHANGED','导出身份已失效',403)
    actor=principal_for_user(user); svc=TaskService(db,actor)
    result={'role':actor.role,'tasks':{},'files':{},'worklogs':{}}
    for item in report.get('tasks',[]):
        task=db.get(Task,item['id'])
        if not task or not svc.can_access(task): raise AppError('EXPORT_SCOPE_CHANGED','工单授权已变化，请重新生成导出',403)
        pm=db.scalar(select(ProjectMember).where(ProjectMember.project_id==task.project_id,ProjectMember.user_id==actor.id))
        tm=db.scalar(select(TeamMember).where(TeamMember.team_id==task.owner_team_id,TeamMember.user_id==actor.id))
        collaborator=bool(db.scalar(select(TaskCollaborator.id).where(TaskCollaborator.task_id==task.id,TaskCollaborator.user_id==actor.id)))
        result['tasks'][task.id]={'project_role':pm.role if pm else None,'team_role':tm.role if tm else None,'manages':svc.manages(task),'assignee':task.assignee_id==actor.id,'acceptor':task.acceptor_id==actor.id,'collaborator':collaborator}
        for index in item.get('attachments',[]):
            file=db.get(File,index['id'])
            result['files'][index['id']]=bool(file and svc.file_access(file))
            if not result['files'][index['id']]: raise AppError('EXPORT_SCOPE_CHANGED','附件授权已变化，请重新生成导出',403)
    for work in report.get('worklogs',[]):
        task=db.get(Task,work.get('task_id'))
        allowed=bool(task and svc.project_access(task.project_id) and (work.get('user_id')==actor.id or (svc.can_access(task) and svc.manages(task))))
        if not allowed: raise AppError('EXPORT_SCOPE_CHANGED','工时授权已变化，请重新生成导出',403)
        result['worklogs'][work['id']]={'project_id':task.project_id,'own':work.get('user_id')==actor.id}
    return result


def check_export_authorization(db,actor,report):
    original=report.get('_authorization')
    if original is None or export_authorization(db,actor,report)!=original:
        raise AppError('EXPORT_SCOPE_CHANGED','导出权限或字段范围已变化，请重新生成',403)


def check_weekly_authorization(db,actor,report):
    """Shared team reports compare effective fields, rather than the creator's identity."""
    current=export_authorization(db,actor,report)
    old=report.get('_authorization')
    if old:
        previous={tid:scope.get('manages') for tid,scope in old.get('tasks',{}).items()}
        present={tid:scope.get('manages') for tid,scope in current['tasks'].items()}
        if previous!=present or old.get('files',{})!=current['files']:
            raise AppError('EXPORT_SCOPE_CHANGED','快照字段或附件授权已变化',403)
    elif any(not fields.get('manages') for fields in current['tasks'].values()):
        raise AppError('EXPORT_SCOPE_CHANGED','历史快照需要完整任务管理范围',403)
