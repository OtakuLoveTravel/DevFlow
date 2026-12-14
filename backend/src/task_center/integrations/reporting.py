"""One permission-filtered query feeds dashboards, snapshots and both export formats."""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
import re
from zoneinfo import ZoneInfo
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from task_center.core.errors import AppError
from task_center.task_types import TASK_TYPES, material_text
from task_center.integrations.records import ReportSnapshot, Notification, uid, now

SHANGHAI = ZoneInfo('Asia/Shanghai')
STATUS_NAMES = {'draft':'草稿','todo':'待开始','in_progress':'进行中','pending_review':'待验收','accepted':'已完成','cancelled':'已终止','paused':'已暂停'}
CLOSURE_METRICS=[('closure_rate','任务闭环率（%）'),('open_count','未闭环任务'),('pending_acceptance_count','待验收（报告身份）'),('overdue_open_count','逾期未闭环'),('week_closed_count','本周闭环'),('on_time_closure_rate','按期闭环率（%）')]
TYPE_NAMES = {**TASK_TYPES,'file':'文件任务','task':'开发任务'}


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


def display_time(value):
    """人读输出统一北京时间到秒；纯日期保持原日期，API仍使用ISO。"""
    if not value:return ''
    if isinstance(value,str) and len(value)==10:return value
    try:
        stamp=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(SHANGHAI).strftime('%Y-%m-%d %H:%M:%S')
    except (ValueError,TypeError):return str(value)


def effective_completion_time(task):
    """实际验收优先；来源历史完成日期单独保留，不伪造验收事实。"""
    return task.get('accepted_at') or task.get('completed_at')


def same_report_facts(captured: dict, current: dict) -> bool:
    """订阅到点后仅在授权范围、主体或报告事实改变时留存新版本。"""
    return all(captured.get(key) == current.get(key) for key in (
        'team_name', 'subject_user_name', '_project_ids', '_team_project_ids', 'member_roster',
        'tasks', 'worklogs', 'planned_entries', 'stage',
    ))


def capture_return_reasons(db: Session, visible_tasks: list[dict]) -> None:
    """仅从已授权且处于退回状态的任务，抽取最新交付版本的验收意见。"""
    from task_center.models import Delivery, TaskReview

    returned = {task['id']: task for task in visible_tasks if task.get('returned_for_changes')}
    if not returned:
        return
    latest = (select(Delivery.task_id, func.max(Delivery.version).label('version'))
              .where(Delivery.task_id.in_(returned)).group_by(Delivery.task_id).subquery())
    query = (select(Delivery.task_id, TaskReview.reason)
             .join(latest, (latest.c.task_id == Delivery.task_id) & (latest.c.version == Delivery.version))
             .join(TaskReview, (TaskReview.task_id == Delivery.task_id) & (TaskReview.delivery_id == Delivery.id))
             .where(TaskReview.result == 'reject').order_by(TaskReview.created_at))
    for task_id, reason in db.execute(query):
        returned[task_id]['return_reason'] = reason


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
    listing_filters={**task_filters,'mine':filters.get('mine'),'status':filters.get('status'),'mine_history':filters.get('mine_history'),'task_scope':filters.get('task_scope')}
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
        tasks = svc.list_tasks({k:v for k,v in listing_filters.items() if v})
    if selected and (filters.get('mine') or filters.get('task_scope')=='related'):
        execution_ids={t['id'] for t in svc.list_tasks({k:v for k,v in listing_filters.items() if v})}
        tasks=[t for t in tasks if t['id'] in execution_ids]
    personal_id = filters.get('personal_user_id')
    if personal_id and personal_id!=actor.id:
        raise AppError('FORBIDDEN','个人统计主体必须与当前报告身份一致',403)
    if personal_id:
        from task_center.models import TaskCollaborator
        related=set(db.scalars(select(TaskCollaborator.task_id).where(TaskCollaborator.user_id==personal_id)))
        from task_center import models
        owner_model=getattr(models,'TaskOwner',None)
        if owner_model is not None:
            related.update(db.scalars(select(owner_model.task_id).where(owner_model.user_id==personal_id)))
        tasks=[t for t in tasks if t.get('assignee_id')==personal_id or personal_id in t.get('owner_ids',[]) or t['id'] in related]
        if filters.get('personal_project_ids') is not None:
            tasks=[t for t in tasks if t['project_id'] in filters['personal_project_ids']]
    tasks=[t for t in tasks if t.get('status')!='paused' and t.get('project_status')!='paused']
    if personal_id:
        capture_return_reasons(db, tasks)
    task_ids = [t['id'] for t in tasks]
    users = {u.id: u.name for u in db.scalars(select(User)).all()}
    projects = {p.id:p.name for p in db.scalars(select(Project)).all()}
    customers = {c.id:c.name for c in db.scalars(select(Customer))}
    from task_center.effort import effective_worklogs, DESCRIPTION, BASIS, planned_worklogs, planning_issue, PLANNING_BASIS, PLANNING_DESCRIPTION
    worklogs = effective_worklogs(db,task_ids)
    # Reassignment does not erase the contributor's own work history. Only retain
    # personal log fields, and only while the underlying project is still authorized.
    if not selected and not filters.get('mine'):
        projects_allowed=[p['id'] for p in svc.get_visible_projects()]
        history_query=select(WorkLog).join(Task,Task.id==WorkLog.task_id).where(WorkLog.user_id==actor.id,Task.project_id.in_(projects_allowed))
        if filters.get('project_id'): history_query=history_query.where(Task.project_id==filters['project_id'])
        if filters.get('team_id'): history_query=history_query.where(Task.owner_team_id==filters['team_id'])
        if filters.get('customer_id'): history_query=history_query.where(Task.customer_id==filters['customer_id'])
        known={w.id for w in worklogs}
        worklogs.extend(w for w in effective_worklogs(db,list({w.task_id for w in db.scalars(history_query)})) if w.user_id==actor.id and w.id not in known)
    log_tasks={w.task_id:db.get(Task,w.task_id) for w in worklogs}
    worklogs=[w for w in worklogs if log_tasks[w.task_id].status!='paused' and db.get(Project,log_tasks[w.task_id].project_id).status!='paused']
    if personal_id:
        worklogs=[w for w in worklogs if w.user_id==personal_id and (filters.get('personal_project_ids') is None or log_tasks[w.task_id].project_id in filters['personal_project_ids'])]
    def visible_log(work): return work.user_id==personal_id if personal_id else work.user_id==actor.id or (log_tasks.get(work.task_id) is not None and svc.manages(log_tasks[work.task_id]))
    period_logs = [w for w in worklogs if in_period(w.work_date,start,end) and visible_log(w)]
    planning=planned_worklogs(db,task_ids)
    plan_models={task_id:log_tasks.get(task_id) or db.get(Task,task_id) for task_id in task_ids}
    def visible_plan(work):return work.user_id==personal_id if personal_id else work.user_id==actor.id or svc.manages(plan_models[work.task_id])
    planning=[work for work in planning if visible_plan(work)]
    period_plans=[work for work in planning if in_period(work.work_date,start,end)]
    planning_by_task={}
    for work in planning:planning_by_task.setdefault(work.task_id,[]).append(work)
    period_plans_by_task={}
    for work in period_plans:period_plans_by_task.setdefault(work.task_id,[]).append(work)
    active = [t for t in tasks if t['status'] not in ('draft','cancelled')]
    accepted = [t for t in active if t['status']=='accepted']
    accepted_period = [t for t in accepted if in_period(effective_completion_time(t),start,end)]
    today = datetime.now(SHANGHAI).date().isoformat()
    due_accepted = [t for t in accepted_period if t.get('due_date')]
    ontime = [t for t in due_accepted if in_period(effective_completion_time(t),None,(date.fromisoformat(t['due_date'])+timedelta(days=1)).isoformat())]
    totals = {'total':len(tasks),'effective':len(active),'accepted':len(accepted),'accepted_in_period':len(accepted_period),'progress':round(len(accepted)/len(active)*100,1) if active else 0,'blocked':sum(bool(t.get('blocked_reason')) for t in active),'overdue':sum(bool(t.get('due_date') and t['due_date'] < today and t['status']!='accepted') for t in active),'pending_review':sum(t['status']=='pending_review' for t in active),'planned_minutes':sum(work.minutes for work in period_plans),'actual_minutes':sum(w.minutes for w in period_logs),'on_time_rate':round(len(ontime)/len(due_accepted)*100,1) if due_accepted else None,'on_time_denominator':len(due_accepted),'status_counts':dict(Counter(t['status'] for t in tasks)),'type_counts':dict(Counter(t['type'] for t in tasks))}
    from task_center.task_closure import closure_statistics,closure_percentage
    closure=closure_statistics(tasks,actor.id)
    totals.update({key:value for key,value in closure.items() if key not in ('task_ids','definition','as_of','week_start')})
    totals['progress']=closure['closure_rate']
    totals['on_time_rate']=closure_percentage(len(ontime),len(due_accepted)) if due_accepted else None
    totals.update(manual_minutes=sum(w.minutes for w in period_logs if w.source=='manual'),date_derived_minutes=sum(w.minutes for w in period_logs if w.source=='date_derived'),effort_basis=DESCRIPTION,allocation_basis=BASIS,raw_minutes=sum(getattr(w,'raw_minutes',w.minutes) for w in period_logs),deduplicated_minutes=sum(getattr(w,'deduplicated_minutes',0) for w in period_logs))
    totals.update(planning_basis=PLANNING_BASIS,planning_description=PLANNING_DESCRIPTION,planned_raw_minutes=sum(work.raw_minutes for work in period_plans),planned_deduplicated_minutes=sum(work.deduplicated_minutes for work in period_plans),planning_unavailable=sum(bool(planning_issue(task)) for task in active))
    members = {}
    for t in active:
        key=t.get('assignee_id')
        if key:
            row=members.setdefault(key, {'user_id':key,'name':users.get(key,'已停用成员'),'tasks':0,'accepted':0,'actual_minutes':0,'planned_minutes':0,'blocked':0})
            row['tasks']+=1; row['blocked']+=bool(t.get('blocked_reason'))
    for t in accepted_period:
        key=t.get('assignee_id')
        if key in members: members[key]['accepted']+=1
    for w in period_logs:
        row=members.setdefault(w.user_id,{'user_id':w.user_id,'name':users.get(w.user_id,'历史成员'),'tasks':0,'accepted':0,'actual_minutes':0,'planned_minutes':0,'blocked':0})
        row['actual_minutes']+=w.minutes
    for work in period_plans:
        member=members.setdefault(work.user_id,{'user_id':work.user_id,'name':users.get(work.user_id,'历史成员'),'tasks':0,'accepted':0,'actual_minutes':0,'planned_minutes':0,'blocked':0})
        member['planned_minutes']+=work.minutes
    project_rows=[]
    project_minutes={}
    for work in period_logs:
        pid=log_tasks[work.task_id].project_id
        project_minutes[pid]=project_minutes.get(pid,0)+work.minutes
    for pid in dict.fromkeys([t['project_id'] for t in tasks]+list(project_minutes)):
        own=[t for t in active if t['project_id']==pid]
        done=sum(t['status']=='accepted' for t in own)
        project_rows.append({'project_id':pid,'name':projects.get(pid,''),'tasks':len(own),'accepted':done,'progress':closure_percentage(done,len(own)),'planned_minutes':sum(work.minutes for work in period_plans if plan_models[work.task_id].project_id==pid),'actual_minutes':project_minutes.get(pid,0)})
    customer_rows=[]
    customer_minutes={}
    for work in period_logs:
        cid=log_tasks[work.task_id].customer_id
        customer_minutes[cid]=customer_minutes.get(cid,0)+work.minutes
    for cid in dict.fromkeys([t.get('customer_id') for t in tasks]+list(customer_minutes)):
        own=[t for t in active if t.get('customer_id')==cid]
        done=sum(t['status']=='accepted' for t in own)
        customer_rows.append({'customer_id':cid,'name':customers.get(cid,'未关联客户'),'tasks':len(own),'accepted':done,'progress':closure_percentage(done,len(own)),'planned_minutes':sum(work.minutes for work in period_plans if plan_models[work.task_id].customer_id==cid),'actual_minutes':customer_minutes.get(cid,0)})
    detailed=[]
    for t in tasks:
        row=dict(t); row.pop('execution_context',None); row['assignee_name']=users.get(t.get('assignee_id'),'未分配'); row['project_name']=projects.get(t['project_id'],''); row['customer_name']=customers.get(t.get('customer_id'),'')
        row['worklogs']=[dict(serialize(w),user_name=users.get(w.user_id,'')) for w in worklogs if w.task_id==t['id'] and visible_log(w)]
        row.update(planned_entries=[dict(serialize(work),user_name=users.get(work.user_id,'')) for work in planning_by_task.get(t['id'],[])],planned_minutes=sum(work.minutes for work in planning_by_task.get(t['id'],[])),period_planned_minutes=sum(work.minutes for work in period_plans_by_task.get(t['id'],[])),planning_issue=planning_issue(t),planning_basis=PLANNING_BASIS)
        row['attachments']=[{k:getattr(f,k) for k in ('id','filename','kind','sha256','size')} for f in svc.task_files(t['id']) if svc.file_access(f)]
        row['events']=[serialize(e) for e in db.scalars(select(TaskEvent).where(TaskEvent.task_id==t['id']).order_by(TaskEvent.created_at)).all() if (e.actor_id==personal_id if personal_id else e.action!='worklog' or e.actor_id==actor.id or svc.manages(db.get(Task,t['id'])))]
        row['deliveries']=[serialize(d) for d in db.scalars(select(Delivery).where(Delivery.task_id==t['id'])).all()]
        row['plans']=[serialize(p) for p in db.scalars(select(PlanVersion).where(PlanVersion.task_id==t['id'])).all()]
        if personal_id:
            row['fields']={}
            row['deliveries']=[d for d in row['deliveries'] if d.get('created_by')==personal_id]
            row['plans']=[]
            row['plan_versions']=[]
        detailed.append(row)
    roster=[]
    if filters.get('team_id') and not personal_id:
        from task_center.models import Team,TeamMember,ProjectTeam,ProjectMember
        team=db.get(Team,filters['team_id'])
        team_projects=set(db.scalars(select(ProjectTeam.project_id).join(Project,Project.id==ProjectTeam.project_id).where(ProjectTeam.team_id==filters['team_id'],Project.status!='paused')))
        managed={pid for pid in team_projects if svc.project_access(pid) and svc.manages(Task(project_id=pid,owner_team_id=filters['team_id']))}
        ids=set(db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id.in_(managed))))
        team_manager=actor.role=='admin' or (team and team.manager_id==actor.id) or bool(db.scalar(select(TeamMember.id).where(TeamMember.team_id==filters['team_id'],TeamMember.user_id==actor.id,TeamMember.role.in_(['manager','supervisor']))))
        if team_manager:
            ids.update(db.scalars(select(TeamMember.user_id).where(TeamMember.team_id==filters['team_id'])))
            if team:ids.add(team.manager_id)
        roster=[{'user_id':user.id,'name':user.name} for user in db.scalars(select(User).where(User.id.in_(ids),User.active.is_(True)).order_by(User.name,User.id))]
    for person in roster:members.setdefault(person['user_id'],{'user_id':person['user_id'],'name':person['name'],'tasks':0,'accepted':0,'actual_minutes':0,'planned_minutes':0,'blocked':0})
    return {'closure':closure,'totals':totals,'by_member':list(members.values()),'member_roster':roster,'by_project':project_rows,'by_customer':customer_rows,'tasks':detailed,'planned_entries':[dict(serialize(work),user_name=users.get(work.user_id,'')) for work in period_plans],'worklogs':[dict(serialize(w),user_name=users.get(w.user_id,'')) for w in period_logs],'filters':filters,'generated_at':now(),'timezone':'Asia/Shanghai','interval':'[start, end)'}


WEEKLY_METRICS = [('total','总计任务'),('completed','本周已完成任务'),('completion_rate','完成率（%）'),('planned_minutes','预计工时（分钟）'),('actual_minutes','本周实际工时（分钟）'),('manual_minutes','本周手工填报（分钟）'),('date_derived_minutes','本周日期推算（分钟）'),('completion_efficiency','完成效率（%）'),('efficiency_numerator_minutes','效率同批任务累计计划分钟'),('efficiency_denominator_minutes','效率同批任务累计实际分钟'),('efficiency_covered_tasks','效率纳入完成任务数'),('efficiency_excluded_tasks','效率资料不全排除数'),('completed_planned_minutes','已完成任务预计工时（分钟）'),('completed_actual_minutes','本周完成任务累计有效投入（分钟）'),('completed_period_actual_minutes','本周完成任务周内有效投入（分钟）'),('blocked','受阻任务'),('overdue','逾期任务'),('unassigned','未分配任务'),('missing_plan','缺计划任务'),('missing_worklogs','本周无工时记录任务')]


def _task_brief(title):
    """正文摘要使用短标题；任务明细及快照原文始终保持完整。"""
    text=str(title or '').strip()
    bracket=re.search(r'【[^】｜|]*[｜|]([^】]+)】',text)
    if bracket:text=bracket.group(1).strip()
    else:
        text=re.sub(r'^\s*(?:(?:第?[0-9一二三四五六七八九十]+[、.．)）:：-]|[（(][0-9一二三四五六七八九十]+[）)])\s*)+','',text)
        text=re.sub(r'^\s*(?:【[^】]+】|\[[^\]]+\])\s*','',text)
        text=re.sub(r'^\s*(?:(?:任务说明|任务标题|工作内容|需求说明|任务|标题|说明|需求)\s*[:：]\s*)+','',text)
        text=re.split(r'[。！？!?；;\r\n]',text,maxsplit=1)[0].strip()
    text=re.sub(r'\s+',' ',text).strip(' ：:、，,。')
    return (text[:28]+'…') if len(text)>28 else (text or '待补充标题的任务')


def enrich_weekly_report(report):
    """仅从给定快照推导展示字段；不查库、不修改快照，不推测历史状态。"""
    from copy import deepcopy
    data=deepcopy(report)
    if not data.get('week_start'):return data
    start=date.fromisoformat(data['week_start']).isoformat()
    end=(date.fromisoformat(start)+timedelta(days=7)).isoformat()
    as_of=(date.fromisoformat(end)-timedelta(days=1)).isoformat()
    cutoff=display_time(data.get('cutoff'))[:10]
    if cutoff and cutoff<as_of:as_of=cutoff
    from task_center.effort import PLANNING_BASIS,PLANNING_DESCRIPTION
    new_planning=data.get('totals',{}).get('planning_basis')==PLANNING_BASIS
    logs=[w for w in data.get('worklogs',[]) if in_period(w.get('work_date'),start,end)]
    tasks=[t for t in data.get('tasks',[]) if t.get('status')!='paused' and t.get('project_status')!='paused']
    included_ids={t['id'] for t in tasks}
    logs=[w for w in logs if w.get('task_id') in included_ids]
    details=[]
    for original in tasks:
        task=deepcopy(original);status=task.get('status');completion=effective_completion_time(task)
        completed=status=='accepted' and in_period(completion,start,end)
        reasons=[]
        own_logs=[w for w in logs if w.get('task_id')==task.get('id')]
        if completed:reasons.append('本周完成')
        if any((w.get('minutes') or 0)>0 for w in own_logs):reasons.append('本周实际工时')
        # 导入入库时间不能把早已完成的历史任务当成本周新增。
        old_completed=status=='accepted' and in_period(completion,None,start)
        if in_period(task.get('created_at'),start,end) and not old_completed:reasons.append('本周新建')
        own_plans=[row for row in task.get('planned_entries',[]) if in_period(row.get('work_date'),start,end)]
        planned=any(in_period(task.get(key),start,end) for key in ('start_date','due_date','test_date','review_date','release_date')) or (new_planning and any(row.get('minutes',0)>0 for row in own_plans))
        if planned:reasons.append('本周计划节点')
        evidence=[task.get(key) for key in ('created_at','start_date','due_date')]
        if status not in ('draft','cancelled','accepted') and any(in_period(value,None,end) for value in evidence):reasons.append('当前未完成结转')
        if not reasons:continue
        task.update(inclusion_reasons=reasons,completed_this_week=completed,effective_completion_time=completion,period_actual_minutes=sum(w.get('minutes') or 0 for w in own_logs))
        if new_planning:task.update(period_planned_minutes=sum(row.get('minutes',0) for row in own_plans),planned_minutes=sum(row.get('minutes',0) for row in task.get('planned_entries',[])))
        details.append(task)

    def metrics(selected,selected_logs):
        done=[t for t in selected if t['completed_this_week']]
        done_ids={t['id'] for t in done}
        actual=sum(w.get('minutes') or 0 for w in selected_logs)
        done_period_actual=sum(w.get('minutes') or 0 for w in selected_logs if w.get('task_id') in done_ids)
        done_actual=sum(sum(w.get('minutes') or 0 for w in t.get('worklogs',selected_logs) if w.get('task_id',t['id'])==t['id']) for t in done)
        plan_rows=list({row['id']:row for task in selected for row in task.get('planned_entries',[]) if row.get('id')}.values())
        period_plan_rows=[row for row in plan_rows if in_period(row.get('work_date'),start,end)]
        done_plan_rows=[row for row in plan_rows if row.get('task_id') in done_ids]
        planned_total=sum(row.get('minutes',0) for row in period_plan_rows) if new_planning else sum(task.get('estimated_minutes') or 0 for task in selected)
        done_planned=sum(row.get('minutes',0) for row in done_plan_rows) if new_planning else sum(t.get('estimated_minutes') or 0 for t in done)
        task_actual=lambda task:sum(work.get('minutes') or 0 for work in task.get('worklogs',selected_logs) if work.get('task_id',task['id'])==task['id'])
        task_planned=lambda task:sum(row.get('minutes',0) for row in task.get('planned_entries',[]))
        eligible=[task for task in done if not task.get('planning_issue') and task_planned(task)>0 and task_actual(task)>0] if new_planning else done
        numerator=sum(task_planned(task) for task in eligible) if new_planning else done_planned
        denominator=sum(task_actual(task) for task in eligible) if new_planning else done_actual
        unfinished=[t for t in selected if t.get('status') not in ('accepted','cancelled')]
        missing=sum(not any(w.get('task_id')==t['id'] and (w.get('minutes') or 0)>0 for w in selected_logs) for t in selected)
        return {'allocation_basis':data.get('totals',{}).get('allocation_basis'),'raw_minutes':sum(w.get('raw_minutes',w.get('minutes',0)) or 0 for w in selected_logs),'deduplicated_minutes':sum(w.get('deduplicated_minutes',0) or 0 for w in selected_logs),'manual_minutes':sum(w.get('minutes') or 0 for w in selected_logs if w.get('source','manual')=='manual'),'date_derived_minutes':sum(w.get('minutes') or 0 for w in selected_logs if w.get('source')=='date_derived'),'effort_basis':data.get('totals',{}).get('effort_basis','手工填报'),'planning_basis':PLANNING_BASIS if new_planning else None,'planning_description':PLANNING_DESCRIPTION if new_planning else '历史快照保留当时预计口径，请查看最新重算版本。','efficiency_numerator_minutes':numerator,'efficiency_denominator_minutes':denominator,'efficiency_task_ids':[task['id'] for task in eligible],'efficiency_covered_tasks':len(eligible),'efficiency_excluded_tasks':len(done)-len(eligible),'total':len(selected),'completed':len(done),'completion_rate':round(len(done)/len(selected)*100,1) if selected else 0,'planned_minutes':planned_total,'actual_minutes':actual,'completed_planned_minutes':done_planned,'completed_period_planned_minutes':sum(row.get('minutes',0) for row in done_plan_rows if in_period(row.get('work_date'),start,end)) if new_planning else done_planned,'completed_actual_minutes':done_actual,'completed_period_actual_minutes':done_period_actual,'completion_efficiency':round(numerator/denominator*100,1) if eligible and denominator>0 else None,'blocked':sum(bool(t.get('blocked_reason')) for t in unfinished),'overdue':sum(bool(t.get('due_date') and t['due_date']<as_of) for t in unfinished),'unassigned':sum(not t.get('assignee_id') for t in unfinished),'missing_plan':sum(bool(t.get('planning_issue')) if new_planning else not t.get('start_date') or not t.get('due_date') for t in selected),'missing_worklogs':missing}

    explanations=[
        '按当前台账和固定快照中已有时间证据回溯；未重建不存在的历史状态，当前状态不代表该周末状态。',
        '周任务包含本周完成、本周工时、本周新建、本周计划节点，以及有该周以前时间证据的当前未完成结转任务；历史已完成任务不因导入入库时间重复计为每周新增。',
        '完成时间采用实际完成确认时间 accepted_at，缺失时采用来源完成时间 completed_at；仅当前已完成状态且完成日期落在本周的任务计入本周完成。',
        '实际工时按同一成员的真实起止区间合并去重，并分摊到重叠任务；只有日期的台账按每天8小时推算并去除并行重复。旧手工日志若无起止时间，保留原分钟并标明无法精确去重。同日推算扣除已登记投入；推算不代表考勤。',
        '完成效率=本周已完成任务预计分钟÷这些任务全生命周期按成员区间去重后分摊的累计有效投入分钟×100；无对应实际工时返回空值，不能解释为零效率，也不能据此推断成员生产力。',
        '成员任务按负责人、执行人、协作者及本人本周工时关联；一项任务可关联多人，成员任务数和预计工时不可直接相加为团队总计。',
        '逾期和阻塞按快照当前未完成任务及报告周末（快照早于周末时采用快照日期）核对；不能证明该周当时是否已阻塞。',
        '个人报告和成员分析只含本人获授权的手工及推算投入；跨项目统一分配后才筛选，其他任务详情不会随分摊信息泄漏。本地目录配置不进入报告。',
    ]
    if new_planning:
        explanations[4]='完成效率仅比较本周完成且同时有有效计划/实际投入的同一批任务：完整计划周期去重分摊分钟÷完整实际周期去重分摊分钟×100；周内投入另按周裁切，缺失资料的完成任务单列，不按零效率处理。'
        explanations[5]='成员任务可按管理负责人、执行人、协作者关联，但预计/实际投入只归执行与实际登记成员；负责人不会自动获得其他执行人的工时。计划投入已按成员全局去重分摊，各成员分摊分钟可以加总，关联任务数不可相加。'
        explanations.append(PLANNING_DESCRIPTION)
    else:explanations.append('历史快照的预计工时按当时保存的估时口径显示，未套用新的计划日期去重算法；请查看最新重算版本。')
    if data.get('totals',{}).get('allocation_basis')!='person_interval_union_allocation_v2':
        explanations[3]=data.get('totals',{}).get('effort_basis') or '历史快照按当时保存的工时口径展示，尚未按成员重叠区间去重；请查看最新重算版本。'
    unknown=sum(t.get('status')=='accepted' and not effective_completion_time(t) for t in tasks)
    if unknown:explanations.append(f'快照有 {unknown} 项已完成任务缺少完成日期，无法归属具体周，未伪造日期。')

    def observations(selected,selected_logs,counts):
        unfinished=[t for t in selected if t.get('status') not in ('accepted','cancelled')]
        rules=[('blocked','受阻任务',[t for t in unfinished if t.get('blocked_reason')],'逐项明确依赖人、解除条件和复查日期。'),('overdue','逾期任务',[t for t in unfinished if t.get('due_date') and t['due_date']<as_of],'核对当前进展和承诺日期，记录延期原因并与相关人确认新计划。'),('unassigned','未分配任务',[t for t in unfinished if not t.get('assignee_id')],'由项目负责人明确执行人，或由有权项目成员认领。'),('missing_plan','计划信息待完善',[t for t in selected if (bool(t.get('planning_issue')) if new_planning else not t.get('start_date') or not t.get('due_date'))],'补充计划开始、截止日期与执行人员，核对逆序日期；未知信息保持为空，不用估时补造。'),('missing_worklogs','本周缺少实际工时记录',[t for t in selected if not any(w.get('task_id')==t['id'] and (w.get('minutes') or 0)>0 for w in selected_logs)],'对照实际工作补录真实发生日期、分钟和说明；未发生工作不补造工时。')]
        analysis=[];improvements=[]
        for code,title,items,action in rules:
            if not items:continue
            ids=[t['id'] for t in items];description={'blocked':f'这周有 {len(items)} 项任务还存在阻塞，具体卡在哪里可以对照下面的任务说明。','overdue':f'有 {len(items)} 项当前未完成的任务已超过报告日期前的承诺时间，需要再确认一下安排。','unassigned':f'还有 {len(items)} 项任务没有安排执行人，可以由负责人分配，也可以让有权限的成员认领。','missing_plan':f'{len(items)} 项任务的计划日期或执行人员还需核对，暂不推算预计投入。','missing_worklogs':f'{len(items)} 项任务这周还没有实际工时记录，暂时看不出这些工作的实际投入。'}[code]
            analysis.append({'code':code,'title':title,'description':description,'count':len(items),'task_ids':ids})
            improvements.append({'code':code,'action':action,'reason':{'blocked':'先把依赖和解除条件说清楚，后续才好跟进。','overdue':'让接下来的承诺和当前进展对得上。','unassigned':'明确谁接着做，避免任务一直停在待安排状态。','missing_plan':'计划补齐后，更容易判断优先顺序和到期风险。','missing_worklogs':'有了真实工时，才能比较预计投入和实际投入。'}[code],'task_ids':ids})
        if counts['completion_efficiency'] is None:
            analysis.append({'code':'efficiency_unavailable','title':'完成效率暂不可计算','description':('本周完成任务暂时没有同时具备有效计划和实际投入的记录，补齐对应日期或工时后再比较效率。' if new_planning else '这周还没登记对应的实际工时，暂时看不出投入和效率。补记后系统会自动算出来。') if counts['completed'] else '这周还没有带完成日期的已完成任务，完成效率先留空；已登记的实际工时仍单独保留。','count':counts['completed'],'task_ids':[t['id'] for t in selected if t['completed_this_week']]})
        if not selected:analysis.append({'code':'no_weekly_tasks','title':'本周暂无可归属任务','description':'快照没有符合本周时间证据的任务；不将历史完成任务重复计入。','count':0,'task_ids':[]})
        if not improvements:improvements.append({'code':'maintain_evidence','action':'持续记录真实进展、完成时间和工时，按约定核验交付。','reason':'当前快照未发现上述待完善事项。','task_ids':[]})
        return analysis,improvements

    def narrative(selected,counts):
        if not selected:return ['这周暂时没有能按日期归属的任务；历史已经完成的工作没有重复算进来。']
        titles='和'.join('“'+_task_brief(t.get('title') or t.get('number') or t['id'])+'”' for t in selected[:2])
        lines=[f"这周主要在跟进{titles}{'等工作' if len(selected)>1 else '这项工作'}。",f"共有 {counts['total']} 项任务，{counts['completed']} 项已经完成，完成率 {counts['completion_rate']}%。"]
        if counts['actual_minutes']:
            lines.append(f"本周相关任务预计投入 {counts['planned_minutes']} 分钟，有效实际工时 {counts['actual_minutes']} 分钟。")
        else:lines.append('这周还没登记实际工时，暂时看不出投入和效率。补记后系统会自动算出来。')
        problems=[]
        for key,label in [('blocked','项任务有阻塞'),('overdue','项未完成任务超过承诺日期'),('unassigned','项任务还没有执行人')]:
            if counts[key]:problems.append(f'{counts[key]} {label}')
        if problems:lines.append('接下来需要关注'+ '、'.join(problems)+'，下周先把相关安排和跟进人确认清楚。')
        elif counts['missing_plan']:lines.append('下周可以先把缺少的计划日期补清楚，再按任务进展调整安排。')
        return lines

    counts=metrics(details,logs)
    if new_planning:
        for task in details:task['efficiency_eligible']=task['id'] in counts['efficiency_task_ids']
    analysis,improvements=observations(details,logs,counts)
    members={m['user_id']:m.get('name') or m['user_id'] for m in data.get('member_roster',[])+data.get('by_member',[]) if m.get('user_id')}
    for task in details:
        for ident,name in zip(task.get('owner_ids',[]),task.get('owner_names',[])):members.setdefault(ident,name or ident)
        if task.get('assignee_id'):members.setdefault(task['assignee_id'],task.get('assignee_name') or task['assignee_id'])
        for ident in task.get('collaborator_ids',[]):members.setdefault(ident,ident)
    for work in logs:
        if work.get('user_id'):members.setdefault(work['user_id'],work.get('user_name') or work['user_id'])
    personal=data.get('report_type')=='personal'
    data.setdefault('report_type','personal' if personal else 'team')
    if personal:members={data['subject_user_id']:data.get('subject_user_name') or data['subject_user_id']}
    member_rows=[]
    for ident,name in members.items():
        member_logs=[w for w in logs if w.get('user_id')==ident]
        log_tasks={w.get('task_id') for w in member_logs}
        related=[t for t in details if personal or t.get('assignee_id')==ident or ident in t.get('owner_ids',[]) or ident in t.get('collaborator_ids',[]) or t['id'] in log_tasks]
        selected=deepcopy(related)
        for task in selected:
            task['worklogs']=[w for w in task.get('worklogs',[]) if w.get('user_id')==ident]
            task['planned_entries']=[row for row in task.get('planned_entries',[]) if row.get('user_id')==ident]
            if new_planning:task.update(planned_minutes=sum(row.get('minutes',0) for row in task['planned_entries']),period_planned_minutes=sum(row.get('minutes',0) for row in task['planned_entries'] if in_period(row.get('work_date'),start,end)))
            task['events']=[e for e in task.get('events',[]) if e.get('actor_id')==ident]
            task['deliveries']=[d for d in task.get('deliveries',[]) if d.get('created_by')==ident]
            task['fields']={};task['plans']=[];task['plan_versions']=[];task.pop('execution_context',None)
            task['period_actual_minutes']=sum(w.get('minutes') or 0 for w in member_logs if w.get('task_id')==task['id'])
        row_counts=metrics(selected,member_logs);row_analysis,row_improvements=observations(selected,member_logs,row_counts)
        if new_planning:
            for task in selected:task['efficiency_eligible']=task['id'] in row_counts['efficiency_task_ids']
        member_rows.append({'user_id':ident,'name':name,'weekly_totals':row_counts,'task_details':selected,'analysis':row_analysis,'explanations':list(explanations),'improvements':row_improvements,'narrative':narrative(selected,row_counts)})
    data.update(weekly_totals=counts,task_details=details,member_analysis=member_rows,analysis=analysis,explanations=explanations,improvements=improvements,narrative=narrative(details,counts))
    return data


def report_task_planned_minutes(task,report):
    from task_center.effort import PLANNING_BASIS
    return task.get('period_planned_minutes',0) if report.get('totals',{}).get('planning_basis')==PLANNING_BASIS else task.get('estimated_minutes',0)


def build_excel(report):
    report=enrich_weekly_report(report)
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    wb=Workbook(); overview=wb.active; overview.title='统计汇总'
    overview.append(['研发任务中心统计','数值']); overview.append(['生成时间',display_time(report.get('generated_at'))]); overview.append(['时区','Asia/Shanghai']); overview.append(['筛选条件',str(report.get('filters',{}))]); overview.append(['区间规则','开始日包含，结束日不包含'])
    if report.get('snapshot'): overview.append(['周报固定快照',report.get('snapshot_id','')]); overview.append(['周起始',report.get('week_start','')]); overview.append(['快照截止',display_time(report.get('cutoff'))])
    if report.get('revision'):overview.append(['报告版本',report['revision']]); overview.append(['前版快照',report.get('supersedes_id') or '无'])
    if report.get('totals',{}).get('effort_basis'):overview.append(['实际工时口径',report['totals']['effort_basis']])
    if report.get('totals',{}).get('planning_description'):overview.append(['预计工时口径',report['totals']['planning_description']])
    labels={'total':'工单总数','effective':'有效工单','accepted':'当前已完成','accepted_in_period':'区间完成数','manual_minutes':'手工填报（分钟）','date_derived_minutes':'日期推算（分钟）','planned_minutes':'计划工时（分钟）','actual_minutes':'区间实际工时（分钟）','progress':'项目进度（%）','blocked':'受阻数','overdue':'逾期数','pending_review':'待验收数','on_time_rate':'按期率（%）','on_time_denominator':'按期率分母'}
    if 'closure_rate' in report.get('totals',{}):labels.update(CLOSURE_METRICS)
    for key,label in labels.items(): overview.append([label,report.get('totals',{}).get(key)])
    task_sheet=wb.create_sheet('任务明细'); task_sheet.append(['编号','标题','类型','状态','项目','负责人','计划开始','承诺完成','计划工时（分钟）','进度（%）','完成确认时间','阻塞原因','验收标准','任务说明','交付要求','预计测试','预计验收','预计上线','客户','来源完成时间','类型材料'])
    for t in report.get('task_details',report.get('tasks',[])): task_sheet.append([t.get('number'),t.get('title'),TYPE_NAMES.get(t.get('type'),t.get('type')),STATUS_NAMES.get(t.get('status'),t.get('status')),t.get('project_name'),t.get('assignee_name'),t.get('start_date'),t.get('due_date'),report_task_planned_minutes(t,report),t.get('progress'),display_time(t.get('accepted_at')),t.get('blocked_reason'),t.get('acceptance_criteria'),t.get('description'),t.get('deliverable'),t.get('test_date'),t.get('review_date'),t.get('release_date'),t.get('customer_name'),display_time(t.get('completed_at')),material_text(t)])
    ws=wb.create_sheet('工时'); ws.append(['工单ID','执行人','发生日期','分钟','说明','来源','计算依据'])
    for w in report.get('worklogs',[]): ws.append([w.get('task_id'),w.get('user_name'),w.get('work_date'),w.get('minutes'),w.get('note'),'日期推算' if w.get('source')=='date_derived' else '手工填报',w.get('basis','manual')])
    ws=wb.create_sheet('附件索引'); ws.append(['工单','文件ID','文件名','用途','字节','SHA256'])
    for t in report.get('task_details',report.get('tasks',[])):
        for f in t.get('attachments',[]): ws.append([t.get('number'),f.get('id'),f.get('filename'),f.get('kind'),f.get('size'),f.get('sha256')])
    ws=wb.create_sheet('交付历史'); ws.append(['工单','版本','说明','提交时间','链接','测试证据'])
    for t in report.get('task_details',report.get('tasks',[])):
        for d in t.get('deliveries',[]): ws.append([t.get('number'),d.get('version'),d.get('summary'),display_time(d.get('created_at')),str(d.get('links',[])),d.get('test_evidence')])
    ws=wb.create_sheet('计划分摊明细');ws.append(['工单ID','投入成员','计划发生日期','去重后分钟','原始分钟','去除重复分钟','计划开始','计划截止','计算依据'])
    for row in report.get('planned_entries',[]):ws.append([row.get('task_id'),row.get('user_name') or row.get('user_id'),row.get('work_date'),row.get('minutes'),row.get('raw_minutes'),row.get('deduplicated_minutes'),row.get('start_date'),row.get('end_date'),row.get('allocation_basis')])
    ws=wb.create_sheet('计划变更'); ws.append(['工单','版本','开始','完成','预计测试','预计验收','预计上线','原因'])
    for t in report.get('task_details',report.get('tasks',[])):
        for p in t.get('plans',[]): ws.append([t.get('number'),p.get('version'),p.get('start_date'),p.get('due_date'),p.get('test_date'),p.get('review_date'),p.get('release_date'),p.get('reason')])
    ws=wb.create_sheet('成员汇总'); ws.append(['姓名','当前任务','区间验收','计划分钟','实际分钟','受阻'])
    for m in report.get('by_member',[]): ws.append([m.get('name'),m.get('tasks'),m.get('accepted'),m.get('planned_minutes'),m.get('actual_minutes'),m.get('blocked')])
    ws=wb.create_sheet('项目汇总'); ws.append(['项目','有效任务','已完成','计划分钟','实际分钟'])
    for project in report.get('by_project',[]): ws.append([project.get('name'),project.get('tasks'),project.get('accepted'),project.get('planned_minutes'),project.get('actual_minutes')])
    ws=wb.create_sheet('客户汇总'); ws.append(['客户','有效任务','已完成','计划分钟','实际分钟'])
    for customer in report.get('by_customer',[]): ws.append([customer.get('name'),customer.get('tasks'),customer.get('accepted'),customer.get('planned_minutes'),customer.get('actual_minutes')])
    if report.get('members') and 'weekly_totals' not in report:
        ws=wb.create_sheet('周报逐人分类'); ws.append(['成员','分类','工单编号','标题','阻塞原因'])
        for member in report['members']:
            for key,label in [('accepted','本周验收'),('blocked','当前阻塞'),('carryover','结转任务'),('next_week','下周计划')]:
                for task in member.get(key,[]): ws.append([member.get('name'),label,task.get('number'),task.get('title'),task.get('blocked_reason')])
    if 'weekly_totals' in report:
        ws=wb.create_sheet('周报完成情况');ws.append(['指标','结果'])
        for key,label in WEEKLY_METRICS:ws.append([label,report['weekly_totals'].get(key)])
        for paragraph in report.get('narrative',[]):ws.append(['本周说明',paragraph])
        ws=wb.create_sheet('周报任务明细');ws.append(['编号','标题','当前状态','归入本周原因','本周完成','完成时间','预计分钟','本周实际分钟','执行人','开始计划','完成计划','说明','阻塞说明'])
        for task in report.get('task_details',[]):ws.append([task.get('number'),task.get('title'),STATUS_NAMES.get(task.get('status'),task.get('status')),'、'.join(task.get('inclusion_reasons',[])),'是' if task.get('completed_this_week') else '否',display_time(task.get('effective_completion_time')),report_task_planned_minutes(task,report),task.get('period_actual_minutes'),task.get('assignee_name'),task.get('start_date'),task.get('due_date'),task.get('description'),task.get('blocked_reason')])
        overview.append(['范围说明','统计汇总为全部授权任务的当前台账；本周任务和指标请查看周报完成情况、周报任务明细。'])
        ws=wb.create_sheet('成员任务分析');ws.append(['成员']+[label for key,label in WEEKLY_METRICS]+['本周说明','问题','提升措施'])
        for member in report.get('member_analysis',[]):ws.append([member['name']]+[member['weekly_totals'].get(key) for key,label in WEEKLY_METRICS]+['\n'.join(member.get('narrative',[])),'\n'.join(row['description'] for row in member['analysis']),'\n'.join(row['action'] for row in member['improvements'])])
        ws=wb.create_sheet('成员周报任务');ws.append(['成员','任务编号','标题','当前状态','本周完成','预计分钟','本人成员本周实际分钟','说明'])
        for member in report.get('member_analysis',[]):
            for task in member['task_details']:ws.append([member['name'],task.get('number'),task.get('title'),STATUS_NAMES.get(task.get('status'),task.get('status')),'是' if task.get('completed_this_week') else '否',report_task_planned_minutes(task,report),task.get('period_actual_minutes'),task.get('description')])
        ws=wb.create_sheet('分析与说明');ws.append(['类别','说明'])
        for row in report.get('analysis',[]):ws.append([row['title'],row['description']])
        for text in report.get('explanations',[]):ws.append(['口径说明',text])
        ws=wb.create_sheet('提升措施');ws.append(['建议','原因','关联任务'])
        for row in report.get('improvements',[]):ws.append([row['action'],row['reason'],'、'.join(row['task_ids'])])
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
    report=enrich_weekly_report(report)
    from docx import Document
    from docx.shared import Pt
    doc=Document(); doc.add_heading('研发任务中心工作报告',0)
    doc.add_paragraph('生成时间：'+display_time(report.get('generated_at'))); doc.add_paragraph('统计时区：Asia/Shanghai；结束日期不包含在统计区间内。')
    doc.add_paragraph('筛选条件：'+str(report.get('filters',{})))
    if report.get('snapshot'): doc.add_paragraph('固定周报快照：'+str(report.get('snapshot_id',''))+'；周起始：'+str(report.get('week_start',''))+'；截止：'+str(display_time(report.get('cutoff'))))
    if report.get('report_type')=='personal':doc.add_paragraph('报告成员：'+report.get('subject_user_name',''))
    if 'weekly_totals' in report:
        doc.add_heading('本周工作说明',1)
        for text in report.get('narrative',[]):doc.add_paragraph(text)
        doc.add_heading('周报完成情况',1)
        weekly_table=doc.add_table(rows=1,cols=2);weekly_table.style='Light Shading Accent 1'
        weekly_table.rows[0].cells[0].text='指标';weekly_table.rows[0].cells[1].text='结果'
        for key,label in WEEKLY_METRICS:
            cells=weekly_table.add_row().cells;cells[0].text=label;value=report['weekly_totals'].get(key);cells[1].text='暂不可计算' if value is None else str(value)
        doc.add_heading('成员任务情况分析',1)
        for member in report.get('member_analysis',[]):
            doc.add_heading(member['name'],2)
            for text in member.get('narrative',[]):doc.add_paragraph(text)
            for row in member['analysis']:doc.add_paragraph(row['description'])
            for row in member['improvements']:doc.add_paragraph('接下来：'+row['action'])
            member_table=doc.add_table(rows=1,cols=2);member_table.style='Light Shading Accent 1'
            member_table.rows[0].cells[0].text='指标';member_table.rows[0].cells[1].text='结果'
            for key,label in WEEKLY_METRICS:
                cells=member_table.add_row().cells;cells[0].text=label;value=member['weekly_totals'].get(key);cells[1].text='暂不可计算' if value is None else str(value)
            if member['task_details']:
                task_table=doc.add_table(rows=1,cols=5);task_table.style='Light Shading Accent 1'
                for cell,label in zip(task_table.rows[0].cells,['任务','当前状态','本周完成','预计分钟','本人本周实际分钟']):cell.text=label
                for task in member['task_details']:
                    cells=task_table.add_row().cells
                    values=[str(task.get('number') or '')+' '+str(task.get('title') or ''),STATUS_NAMES.get(task.get('status'),task.get('status')),'是' if task.get('completed_this_week') else '否',report_task_planned_minutes(task,report) or 0,task.get('period_actual_minutes') or 0]
                    for cell,value in zip(cells,values):cell.text=str(value)

        doc.add_heading('分析与说明',1)
        for row in report.get('analysis',[]):doc.add_paragraph(row['description'])
        for text in report.get('explanations',[]):doc.add_paragraph(text)
        doc.add_heading('提升措施',1)
        for row in report.get('improvements',[]):doc.add_paragraph(row['action']+' '+row['reason'])
    doc.add_heading('当前台账汇总（全部授权任务）' if 'weekly_totals' in report else '工作汇总',1)
    table=doc.add_table(rows=1,cols=2); table.style='Light Shading Accent 1'; table.rows[0].cells[0].text='指标'; table.rows[0].cells[1].text='结果'
    for key,label in [('effective','有效工单'),('accepted_in_period','区间完成数'),('actual_minutes','实际工时（分钟）'),('manual_minutes','手工填报（分钟）'),('date_derived_minutes','日期推算（分钟）'),('planned_minutes','计划工时（分钟）'),('blocked','受阻'),('overdue','逾期'),('on_time_rate','按期率（%）')]:
        c=table.add_row().cells; c[0].text=label; c[1].text=str(report.get('totals',{}).get(key,'—'))
    for key,label in CLOSURE_METRICS:
        if key not in report.get('totals',{}):continue
        cells=table.add_row().cells;cells[0].text=label;value=report['totals'][key];cells[1].text='暂无' if value is None else str(value)
    doc.add_heading('成员当前台账工作量' if 'weekly_totals' in report else '成员工作量',1)
    from task_center.effort import DESCRIPTION
    doc.add_paragraph(report.get('totals',{}).get('effort_basis',DESCRIPTION))
    if report.get('revision'):doc.add_paragraph(f"报告版本：{report['revision']}；前版：{report.get('supersedes_id') or '无'}")
    if report.get('worklogs'):
        doc.add_heading('投入明细与来源',level=1)
        for w in report['worklogs']:
            source='日期推算' if w.get('source')=='date_derived' else '手工填报'
            doc.add_paragraph(f"{w.get('work_date')} {w.get('user_name','')} {w.get('minutes',0)}分钟 {source} {w.get('note','')}")
    for m in report.get('by_member',[]): doc.add_paragraph(f"{m.get('name')}：区间完成 {m.get('accepted',0)}，实际工时 {m.get('actual_minutes',0)} 分钟，当前任务 {m.get('tasks',0)}。")
    doc.add_heading('客户工作量',1)
    for customer in report.get('by_customer',[]): doc.add_paragraph(f"{customer.get('name')}：有效任务 {customer.get('tasks',0)}，已完成 {customer.get('accepted',0)}，实际工时 {customer.get('actual_minutes',0)} 分钟。")
    if report.get('members') and 'weekly_totals' not in report:
        doc.add_heading('周报逐人分类',1)
        for member in report['members']:
            doc.add_heading(member.get('name',''),2)
            for key,label in [('accepted','本周验收'),('blocked','当前阻塞'),('carryover','结转任务'),('next_week','下周计划')]:
                doc.add_paragraph(label+'：'+('；'.join(str(t.get('number',''))+' '+str(t.get('title','')) for t in member.get(key,[])) or '暂无'))
    if 'task_details' in report:doc.add_heading('本周任务明细',1)
    for t in report.get('task_details',report.get('tasks',[])):
        doc.add_heading(f"{t.get('number','')} {t.get('title','')}",1)
        doc.add_paragraph('类型：' + TYPE_NAMES.get(t.get('type'), '未设置'))
        if materials := material_text(t):
            doc.add_paragraph(materials)
        doc.add_paragraph(f"项目：{t.get('project_name','')}；客户：{t.get('customer_name') or '未关联客户'}；负责人：{t.get('assignee_name','')}；状态：{STATUS_NAMES.get(t.get('status'),t.get('status',''))}")
        doc.add_paragraph(f"计划：{t.get('start_date') or '未定'} 至 {t.get('due_date') or '未定'}；计划工时：{report_task_planned_minutes(t,report)} 分钟")
        doc.add_paragraph('完成确认：'+display_time(t.get('accepted_at'))+'；来源完成：'+display_time(t.get('completed_at')))
        doc.add_paragraph('交付要求：'+str(t.get('deliverable') or '')); doc.add_paragraph('说明：'+str(t.get('description') or '')); doc.add_paragraph('验收标准：'+str(t.get('acceptance_criteria') or ''))
        if t.get('blocked_reason'): doc.add_paragraph('受阻：'+t['blocked_reason'])
        for d in t.get('deliveries',[]): doc.add_paragraph(f"交付版本 {d.get('version')}（{display_time(d.get('created_at'))}）：{d.get('summary')}；测试证据：{d.get('test_evidence','')}；链接：{d.get('links',[])}")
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
        if not task or not svc.can_access(task): raise AppError('EXPORT_SCOPE_CHANGED','工单授权已变化，请重新生成导出',403,{'scope_kind':'task'})
        pm=db.scalar(select(ProjectMember).where(ProjectMember.project_id==task.project_id,ProjectMember.user_id==actor.id))
        tm=db.scalar(select(TeamMember).where(TeamMember.team_id==task.owner_team_id,TeamMember.user_id==actor.id))
        collaborator=bool(db.scalar(select(TaskCollaborator.id).where(TaskCollaborator.task_id==task.id,TaskCollaborator.user_id==actor.id)))
        result['tasks'][task.id]={'project_role':pm.role if pm else None,'team_role':tm.role if tm else None,'manages':svc.manages(task),'assignee':task.assignee_id==actor.id,'acceptor':task.acceptor_id==actor.id,'collaborator':collaborator}
        for index in item.get('attachments',[]):
            file=db.get(File,index['id'])
            result['files'][index['id']]=bool(file and svc.file_access(file))
            if not result['files'][index['id']]: raise AppError('EXPORT_SCOPE_CHANGED','附件授权已变化，请重新生成导出',403,{'scope_kind':'attachment'})
    for work in report.get('worklogs',[]):
        task=db.get(Task,work.get('task_id'))
        allowed=bool(task and svc.project_access(task.project_id) and (work.get('user_id')==actor.id or (svc.can_access(task) and svc.manages(task))))
        if not allowed: raise AppError('EXPORT_SCOPE_CHANGED','工时授权已变化，请重新生成导出',403,{'scope_kind':'worklog'})
        result['worklogs'][work['id']]={'project_id':task.project_id,'own':work.get('user_id')==actor.id}
    return result


def check_export_authorization(db,actor,report):
    original=report.get('_authorization')
    if original is None or export_authorization(db,actor,report)!=original:
        raise AppError('EXPORT_SCOPE_CHANGED','导出权限或字段范围已变化，请重新生成',403)


def check_weekly_authorization(db,actor,report):
    """Shared team reports compare effective fields, rather than the creator's identity."""
    current=export_authorization(db,actor,report)
    # Old snapshots may carry fingerprints for no-longer-rendered fields or a
    # different creator. Current access to every captured field is authoritative;
    # requiring management prevents a narrower reader seeing private report data.
    if any(not fields.get('manages') for fields in current['tasks'].values()):
        raise AppError('EXPORT_SCOPE_CHANGED','查看历史团队报告需要完整任务管理权限',403,{'scope_kind':'task_management'})
