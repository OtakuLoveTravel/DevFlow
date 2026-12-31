"""One permission-filtered query feeds dashboards, snapshots and both export formats."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
import re
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from task_center.core.errors import AppError
from task_center.opc.visibility import require_team_filters, team_key
from task_center.delivery_origin import archived
from task_center.models import ARCHIVED_DELIVERY
from task_center.task_types import TASK_TYPES, material_text
from task_center.integrations.records import ReportSnapshot, Notification, uid, now

from task_center.report_dates import SHANGHAI, report_day, weekly_start
STATUS_NAMES = {'draft':'草稿','todo':'待开始','in_progress':'进行中','pending_review':'待验收','accepted':'已完成','cancelled':'已终止','paused':'已暂停'}
CLOSURE_METRICS=[('closure_rate','任务闭环率（%）'),('open_count','未闭环任务'),('pending_acceptance_count','待验收（报告身份）'),('overdue_open_count','逾期未闭环'),('week_closed_count','本周闭环'),('on_time_closure_rate','已完成且日期已知任务中的按期占比（%）'),('on_time_closed_count','台账按期完成数'),('on_time_eligible_count','台账已完成且日期已知任务数')]
TYPE_NAMES = {**TASK_TYPES,'file':'文件任务','task':'开发任务'}


def in_period(value, start=None, end=None):
    day = report_day(value)
    return day is not None and (not start or day >= start) and (not end or day < end)


def display_time(value):
    """人读输出统一北京时间到秒；纯日期保持原日期，API仍使用ISO。"""
    if not value:return ''
    if isinstance(value,str) and len(value)==10:return value
    try:
        stamp=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(SHANGHAI).strftime('%Y-%m-%d %H:%M:%S')
    except (ValueError,TypeError,OverflowError):return str(value)


def effective_completion_time(task):
    """实际验收优先；来源历史完成日期单独保留，不伪造验收事实。"""
    return task.get('accepted_at') or task.get('completed_at')


def recorded_in_period(value, report):
    if not in_period(value, report['start'], report['end']):
        return False
    cutoff = report.get('cutoff')
    if not cutoff:
        return True
    if 'T' not in str(value) and ' ' not in str(value):
        limit = report_day(cutoff)
        return limit is not None and report_day(value) <= limit
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        limit = datetime.fromisoformat(cutoff.replace('Z', '+00:00'))
        return stamp.replace(tzinfo=stamp.tzinfo or timezone.utc) <= limit.replace(tzinfo=limit.tzinfo or timezone.utc)
    except (TypeError, ValueError):
        return False


def period_bucket(task: dict, period: dict) -> str | None:
    """正文、明细和成员分析以同一快照判断完成、结转及仅下期排程。"""
    status = task.get('status')
    if status not in ('todo', 'in_progress', 'pending_review', 'accepted') or task.get('project_status') == 'paused':
        return None
    if status == 'accepted':
        return 'completed' if recorded_in_period(effective_completion_time(task), period) else None

    end = period['end']
    started = in_period(task.get('actual_start_at'), None, end) or any(
        e.get('action') in ('start', 'progress', 'submit') and recorded_in_period(e.get('created_at'), period)
        for e in task.get('events', []))
    if started:
        return 'carryover'
    first = report_day(task.get('start_date'))
    if not first and status == 'todo' and not task.get('progress'):
        first = report_day(task.get('due_date'))
    if first and first >= end:
        return 'scheduled' if in_period(first, end, period['next_end']) else None
    if any(in_period(task.get(key), None, end) for key in ('created_at', 'start_date', 'due_date')):
        return 'carryover'
    return None


def same_report_facts(captured: dict, current: dict) -> bool:
    """比较共同的报告内容。团队周报的操作按钮与本人参与标记随查看人变化。"""
    if any(captured.get(key) != current.get(key) for key in (
        'team_name', 'subject_user_name', '_project_ids', '_team_project_ids', 'member_roster',
        'worklogs', 'planned_entries', 'stage', 'execution_scope', 'recorded_tasks',
    )):
        return False
    old, new = captured.get('tasks', []), current.get('tasks', [])
    if len(old) != len(new):
        return False
    viewer_fields = {'has_my_execution_history', 'allowed_actions', 'available_actions'}
    for before, after in zip(old, new):
        if before != after and (
                {k: v for k, v in before.items() if k not in viewer_fields}
                != {k: v for k, v in after.items() if k not in viewer_fields}):
            return False
    return True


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
             .where(TaskReview.result.in_(('reject','return_accepted'))).order_by(TaskReview.created_at))
    for task_id, reason in db.execute(query):
        returned[task_id]['return_reason'] = reason


def checked_period(start, end):
    lower, upper = report_day(start), report_day(end)
    if (start is not None and not lower) or (end is not None and not upper):
        raise AppError('VALIDATION_ERROR','统计日期须为有效日期')
    if lower and upper and lower >= upper:
        raise AppError('VALIDATION_ERROR','结束日期必须晚于开始日期（结束日不包含在区间内）')
    return lower, upper


def task_report_view(report):
    """旧快照通过原权限检查后再去掉已停用的统计字段，原始记录保持不变。"""
    obsolete = {'worklogs','worklog_ids','effort','effort_entries','effort_basis','effort_reason',
                'effort_status','allocation_basis','planning_basis','planning_issue','planning_description',
                'planned_entries','missing_worklogs','completion_efficiency','efficiency_eligible',
                'efficiency_task_ids','efficiency_covered_tasks','efficiency_excluded_tasks'}

    def fields(row):
        return {k:v for k,v in row.items() if k not in obsolete and not k.endswith('_minutes')}

    result = fields(report)
    if 'totals' in report:
        result['totals'] = fields(report['totals'])
    # 月报快照只保存成稿和授权引用，无法从 task id 重新组织正文。
    if report.get('stage'):
        stage = result['stage'] = fields(report['stage'])
        if 'totals' in stage:
            stage['totals'] = fields(stage['totals'])
        for section in ('completed','unfinished','next_plan'):
            if section in stage:
                stage[section] = [fields(row) for row in stage[section]]
    for group in ('by_member','by_project','by_customer','tasks'):
        if group in report:
            result[group] = [fields(row) for row in report[group]]
    for task in result.get('tasks', []):
        if 'events' in task:
            task['events'] = [e for e in task['events'] if e.get('action') not in ('worklog','correct_effort_dates')]
        if 'deliveries' in task:
            task['deliveries'] = [fields(delivery) for delivery in task['deliveries']]
    return result


def weekly_roles(task, start, end):
    """同人同单只归入一栏。纯代录覆盖代办的开工和进度，独立测试或另一份实际交付优先。"""
    users = set(task.get('collaborator_ids') or [])
    recorded, independent, tested = set(), set(), set()
    if task.get('assignee_id'):
        users.add(task['assignee_id'])
    for item in task.get('events', []):
        if in_period(item.get('created_at'), start, end):
            if item.get('action') in ('start','progress','submit'):
                users.add(item.get('actor_id'))
            if item.get('action')=='record_test':
                tested.add(item.get('actor_id'))
    latest=max((d.get('version') or 0 for d in task.get('deliveries', [])),default=0)
    for item in task.get('deliveries', []):
        if archived(item):
            continue
        actor = item.get('created_by')
        info = item.get('attribution') or {}
        if info.get('mode')=='proxy':
            # 跨周验收时，本次代录不会因为协作人仍在名单中而变成执行成果。
            if not in_period(item.get('created_at'), start, end) and (item.get('version') or 0)!=latest:
                continue
            if actor and not info.get('participated'):
                recorded.add(actor)
            independent.add(info.get('worker_id'))
            if info.get('participated'):
                independent.add(actor)
        elif in_period(item.get('created_at'), start, end):
            independent.add(actor)
    independent.update(recorded & tested)
    users.update(independent)
    users.discard(None)
    recorded.difference_update(independent)
    recorded.discard(task.get('assignee_id'))
    return users-recorded, recorded


def weekly_executors(task, start, end):
    return weekly_roles(task,start,end)[0]


def summary(db, actor, filters=None, *, compact=False, list_export=False):
    from task_center.services import TaskService
    filters = {k:v for k,v in (filters or {}).items() if v is not None and v != ''}
    require_team_filters(filters)
    start, end = filters.get('start'), filters.get('end')
    lower, upper = checked_period(start,end)
    if lower: filters['start'] = lower
    if upper: filters['end'] = upper
    svc = TaskService(db, actor)
    task_filters = {'team_id':filters.get('team_id'),'project_id':filters.get('project_id'),'customer_id':filters.get('customer_id')}
    listing_filters={**task_filters,'mine':filters.get('mine'),'status':filters.get('status'),'mine_history':filters.get('mine_history'),'task_scope':filters.get('task_scope')}
    selected=filters.get('task_ids')
    if selected and filters.get('task_id'): raise AppError('VALIDATION_ERROR','单条与批量任务筛选不能同时使用')
    if isinstance(selected,str): selected=[tid.strip() for tid in selected.split(',') if tid.strip()]
    if selected is not None and (not isinstance(selected,list) or len(selected)>5000 or any(not isinstance(tid,str) for tid in selected)): raise AppError('VALIDATION_ERROR','任务筛选须为最多5000个任务ID')
    selected=list(dict.fromkeys(selected or []))
    if list_export:
        if not selected:
            raise AppError('VALIDATION_ERROR', '请重新选择要导出的任务')
        # 清单必须按本次列表条件逐项可见。变更后的选择整体报错，避免生成不完整的交接文件。
        listing_filters.update({key: filters.get(key) for key in ('type', 'q', 'assignee_id')})
        if filters.get('claimable') or filters.get('unassigned_only'):
            listing_filters['unassigned_only'] = True
        listing = {k:v for k,v in listing_filters.items() if v}
        with svc.task_list_scope(listing, selected_ids=selected, require_listed=True) as tasks:
            from task_center.list_export import recheck
            recheck(db,actor,tasks,filters)
            return _summarize(svc, tasks, filters, compact, list_export=True)
    if filters.get('task_id'): selected=[filters['task_id']]
    listing = {k:v for k,v in listing_filters.items() if v}
    scoped_ids = None
    if selected and (filters.get('mine') or filters.get('task_scope')=='related'):
        with svc.task_list_scope(listing, statistics=True) as scoped:
            scoped_ids = {t['id'] for t in scoped}
    with svc.task_list_scope({} if selected else listing, selected_ids=selected or None, statistics=compact) as tasks:
        if selected and any(task_filters.get(k) and t.get('owner_team_id' if k=='team_id' else k) != task_filters[k]
                            for t in tasks for k in task_filters):
            raise AppError('NOT_FOUND','筛选范围内未找到工单',404)
        if scoped_ids is not None:
            tasks=[t for t in tasks if t['id'] in scoped_ids]
        return _summarize(svc, tasks, filters, compact)


def _paused(task):
    return task.get('status') == 'paused' or task.get('project_status') == 'paused'


def _has_paused_details(report):
    return any(_paused(task) for task in report.get('task_details', report.get('tasks', [])))


def _summarize(svc, tasks, filters, compact, *, list_export=False):
    from task_center.services import serialize
    from task_center.models import User, Project, TaskEvent, Delivery, Task

    db, actor, cache = svc.db, svc.actor, svc._view_cache
    start, end = filters.get('start'), filters.get('end')
    personal_id = filters.get('personal_user_id')
    if personal_id and personal_id != actor.id:
        raise AppError('FORBIDDEN','个人统计主体必须与当前报告身份一致',403)
    if personal_id and filters.get('personal_project_ids') is not None:
        allowed = set(filters['personal_project_ids'])
        tasks = [t for t in tasks if t['project_id'] in allowed]
    # 只在显式清单导出中保留暂停项的证据。所有统计、个人报告和快照仍排除暂停项。
    details = tasks if list_export else None
    tasks = [t for t in tasks if not _paused(t)]
    users, projects, customers = cache['users'], cache['projects'], cache['customers']
    task_ids = [t['id'] for t in (details if list_export else tasks)]
    events, deliveries = defaultdict(list), defaultdict(list)
    # 个人归属的计算需要执行证据，精简响应也须先判定归属再省略明细。
    needs_evidence = not compact or bool(personal_id)
    if needs_evidence and task_ids:
        event_query = select(TaskEvent).where(TaskEvent.task_id.in_(task_ids)).order_by(TaskEvent.created_at)
        delivery_query = select(Delivery).where(Delivery.task_id.in_(task_ids))
        if personal_id:
            event_query = event_query.where(TaskEvent.actor_id == personal_id)
        for event in db.scalars(event_query):
            if event.action not in ('worklog', 'correct_effort_dates'):
                events[event.task_id].append(serialize(event))
        for delivery in db.scalars(delivery_query):
            # 个人归属也需要知道其他人提交的最新版本，但不返回他人的交付内容。
            if personal_id and delivery.created_by!=personal_id:
                payload={'version':delivery.version,'created_at':delivery.created_at}
                if archived(delivery):
                    payload['summary']=ARCHIVED_DELIVERY
            else:
                payload=serialize(delivery)
                payload.pop('attribution',None)
            if delivery.attribution:
                # 个人和团队报告只需归属，材料出处和原因留在授权交付详情。
                payload['attribution']={k:v for k,v in delivery.attribution.items() if k not in ('source','reason')}
            deliveries[delivery.task_id].append(payload)

    recorded_tasks = []
    if personal_id:
        selected = []
        for t in tasks:
            active_users, recorders=weekly_roles(dict(t,events=events[t['id']],deliveries=deliveries[t['id']]),start,end)
            deliveries[t['id']]=[d for d in deliveries[t['id']] if d.get('created_by')==personal_id]
            if personal_id in active_users:
                selected.append(t)
            elif personal_id in recorders and t['status']=='accepted' and in_period(effective_completion_time(t),start,end):
                recorded_tasks.append({k:t.get(k) for k in ('id','project_id','number','title','status')})
        tasks = selected
        if not compact:
            capture_return_reasons(db, tasks)
    active = [t for t in tasks if t['status'] not in ('draft','cancelled')]
    accepted = [t for t in active if t['status']=='accepted']
    accepted_period = [t for t in accepted if in_period(effective_completion_time(t),start,end)]
    stamp = datetime.now(SHANGHAI)
    today = stamp.date().isoformat()
    # 期间只筛选已过期的截止日。用归日后的完成日直接比较，避免日期上限加一天。
    days = {t['id']:report_day(t.get('due_date')) for t in active}
    due = [t for t in active if (day := days[t['id']]) and day < today
           and (not start or start <= day) and (not end or day < end)]
    ontime = [t for t in due if t['status']=='accepted' and
              (done := report_day(effective_completion_time(t))) and done <= days[t['id']]]
    totals = {'total':len(tasks),'effective':len(active),'accepted':len(accepted),'accepted_in_period':len(accepted_period),'progress':round(len(accepted)/len(active)*100,1) if active else 0,'blocked':sum(bool(t.get('blocked_reason')) for t in active),'pending_review':sum(t['status']=='pending_review' for t in active),'on_time_numerator':len(ontime),'on_time_denominator':len(due),'status_counts':dict(Counter(t['status'] for t in tasks)),'type_counts':dict(Counter(t['type'] for t in tasks))}
    from task_center.task_closure import closure_statistics,closure_percentage
    closure=closure_statistics(tasks,actor.id,stamp.isoformat())
    totals.update(overdue=closure['overdue_open_count'],
                  missing_due_date_count=sum(not t.get('due_date') for t in active),
                  invalid_due_date_count=sum(bool(t.get('due_date')) and not days[t['id']] for t in active))
    totals.update({key:value for key,value in closure.items() if key not in ('task_ids','definition','as_of','week_start')})
    totals['progress']=closure['closure_rate']
    totals['on_time_rate']=closure_percentage(len(ontime),len(due)) if due else None
    closure['task_ids']['period_due']=[t['id'] for t in due]
    closure['task_ids']['period_on_time']=[t['id'] for t in ontime]
    members = {}
    for t in active:
        key=t.get('assignee_id')
        if key:
            row=members.setdefault(key, {'user_id':key,'name':users.get(key,'已停用成员'),'tasks':0,'accepted':0,'blocked':0})
            row['tasks']+=1; row['blocked']+=bool(t.get('blocked_reason'))
    for t in accepted_period:
        key=t.get('assignee_id')
        if key in members: members[key]['accepted']+=1
    def grouped_totals(key, names, fallback):
        counts, closed = Counter(), Counter()
        for task in active:
            counts[task.get(key)] += 1
            closed[task.get(key)] += task['status'] == 'accepted'
        ids = dict.fromkeys(t.get(key) for t in tasks)
        return [{key:ident, 'name':names.get(ident, fallback), 'tasks':counts[ident], 'accepted':closed[ident],
                 'progress':closure_percentage(closed[ident],counts[ident])} for ident in ids]

    project_rows = grouped_totals('project_id', projects, '')
    customer_rows = grouped_totals('customer_id', customers, '未关联客户')
    detailed = []
    for t in (details if list_export else tasks):
        tid = t['id']
        row = dict(t, assignee_name=users.get(t.get('assignee_id'),'未分配'),
                   project_name=projects.get(t['project_id'],''), customer_name=customers.get(t.get('customer_id'),''))
        if not compact:
            row.update(events=events[tid], deliveries=deliveries[tid], plans=t['plan_versions'],
                       attachments=[{k:getattr(f,k) for k in ('id','filename','kind','sha256','size')}
                                    for f in svc.task_files(tid) if svc.file_access(f)])
            if personal_id:
                row.update(fields={},plans=[],plan_versions=[])
        detailed.append(row)
    roster=[]
    if filters.get('team_id') and not personal_id:
        from task_center.models import Team,TeamMember,ProjectTeam,ProjectMember
        team=db.get(Team,filters['team_id'])
        team_projects=set(db.scalars(select(ProjectTeam.project_id).join(Project,Project.id==ProjectTeam.project_id).where(ProjectTeam.team_id==filters['team_id'],Project.status!='paused')))
        managed={pid for pid in team_projects if svc.project_access(pid) and svc.reads_work(Task(project_id=pid,owner_team_id=filters['team_id']))}
        ids=set(db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id.in_(managed))))
        team_manager=actor.role in ('admin','viewer') or (team and team.manager_id==actor.id) or bool(db.scalar(select(TeamMember.id).where(TeamMember.team_id==filters['team_id'],TeamMember.user_id==actor.id,TeamMember.role.in_(['manager','supervisor']))))
        if team_manager:
            ids.update(db.scalars(select(TeamMember.user_id).where(TeamMember.team_id==filters['team_id'])))
            if team:ids.add(team.manager_id)
        roster=[{'user_id':user.id,'name':user.name} for user in db.scalars(select(User).where(User.id.in_(ids)).order_by(User.name,User.id))]
    for person in roster:members.setdefault(person['user_id'],{'user_id':person['user_id'],'name':person['name'],'tasks':0,'accepted':0,'blocked':0})
    return {**({'recorded_tasks':recorded_tasks} if recorded_tasks else {}),'closure':closure,'totals':totals,'by_member':list(members.values()),'member_roster':roster,'by_project':project_rows,'by_customer':customer_rows,'tasks':detailed,'filters':filters,'generated_at':now(),'timezone':'Asia/Shanghai','interval':'[start, end)'}


WEEKLY_METRICS = [('total','任务总数'), ('completed','本周已完成任务'), ('completion_rate','完成率（%）'),
                  ('blocked','受阻任务'), ('overdue','逾期任务'), ('unassigned','未分配任务'), ('missing_plan','未设截止日期')]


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
    data=task_report_view(report)
    if not data.get('week_start'):return data
    start=weekly_start(data['week_start'],align=False).isoformat()
    end=(date.fromisoformat(start)+timedelta(days=7)).isoformat()
    as_of=(date.fromisoformat(end)-timedelta(days=1)).isoformat()
    cutoff=display_time(data.get('cutoff'))[:10]
    if cutoff and cutoff<as_of:as_of=cutoff
    tasks=[t for t in data.get('tasks',[]) if not _paused(t)]
    period = dict(start=start, end=end, next_end=(date.fromisoformat(end)+timedelta(days=7)).isoformat(),
                  cutoff=data.get('cutoff'))
    details=[]
    data['next_week'] = []
    invalid_plans = 0
    for original in tasks:
        bucket = period_bucket(original, period)
        if original.get('status') in ('todo','in_progress','pending_review') and any(
                original.get(key) and not report_day(original[key]) for key in ('start_date','due_date')):
            invalid_plans += 1
        if bucket is None:
            continue
        task=deepcopy(original)
        for key in ('start_date','due_date'):
            if task.get(key):
                task[key] = report_day(task[key])
        if bucket == 'scheduled':
            data['next_week'].append(task)
            continue
        completion=effective_completion_time(task)
        completed=bucket=='completed'
        reasons=[]
        if completed:reasons.append('本周完成')
        if (any(e.get('action') in ('start','progress','submit') and recorded_in_period(e.get('created_at'),period)
                for e in task.get('events',[])) or
                any(not archived(d) and recorded_in_period(d.get('created_at'),period)
                    for d in task.get('deliveries',[]))):
            reasons.append('本周有进展')
        if recorded_in_period(task.get('created_at'),period):reasons.append('本周新建')
        planned=any(in_period(task.get(key),start,end) for key in ('start_date','due_date','test_date','review_date','release_date'))
        if planned:reasons.append('本周计划节点')
        if not completed:reasons.append('当前未完成结转')
        task.update(inclusion_reasons=reasons,completed_this_week=completed,effective_completion_time=completion)
        details.append(task)

    def metrics(selected):
        completed = sum(t['completed_this_week'] for t in selected)
        unfinished = [t for t in selected if t.get('status') not in ('accepted','cancelled')]
        return dict(total=len(selected), completed=completed,
            completion_rate=round(100*completed/len(selected),1) if selected else 0,
            blocked=sum(bool(t.get('blocked_reason')) for t in unfinished),
            overdue=sum(bool(t.get('due_date') and t['due_date'] < as_of) for t in unfinished),
            unassigned=sum(not t.get('assignee_id') for t in unfinished),
            missing_plan=sum(not t.get('due_date') for t in unfinished))

    explanations=[
        '统计截至报告生成时本周已完成和仍未完成的任务。仅下周排期的任务只列入下周计划。',
        '按验收时间统计完成数。本人补录按实际完成日计算，未经评审。历史任务缺少验收时间时，采用来源完成日期。',
        '按执行人、共同执行人和本周执行记录归属。多人参与的同一项任务，团队只计一次。',
        '受阻和逾期以报告生成时的任务状态为准。'
    ]
    unknown=sum(t.get('status')=='accepted' and not effective_completion_time(t) for t in tasks)
    if unknown:explanations.append(f'{unknown} 项已完成任务缺少完成日期，未计入本周完成数。')
    if invalid_plans:
        explanations.append(f'{invalid_plans} 项在办任务的计划日期异常，已按其他有效记录归期，请核对原始日期。')

    def observations(selected):
        unfinished = [t for t in selected if t.get('status') not in ('accepted','cancelled')]
        rules = [
            ('blocked','受阻任务',lambda t:t.get('blocked_reason'),'确认解除条件和跟进人。'),
            ('overdue','逾期任务',lambda t:t.get('due_date') and t['due_date']<as_of,'核对剩余工作，确认新的截止日期。'),
            ('unassigned','未分配任务',lambda t:not t.get('assignee_id'),'指定执行人或确认由谁认领。'),
            ('missing_plan','未设截止日期',lambda t:not t.get('due_date'),'与执行人确认截止日期。')
        ]
        analysis,improvements=[],[]
        for code,title,match,action in rules:
            ids = [t['id'] for t in unfinished if match(t)]
            if not ids:continue
            analysis.append(dict(code=code,title=title,description=f'{title} {len(ids)} 项。',count=len(ids),task_ids=ids))
            improvements.append(dict(code=code,action=action,reason=title,task_ids=ids))
        return analysis,improvements


    def narrative(selected,counts):
        if not selected:return ['本周暂无任务。']
        titles='和'.join('“'+_task_brief(t.get('title') or t.get('number') or t['id'])+'”' for t in selected[:2])
        lines=[f"这周主要在跟进{titles}{'等工作' if len(selected)>1 else '这项工作'}。",f"共有 {counts['total']} 项任务，{counts['completed']} 项已经完成，完成率 {counts['completion_rate']}%。"]
        problems=[]
        for key,label in [('blocked','项任务有阻塞'),('overdue','项未完成任务超过承诺日期'),('unassigned','项任务还没有执行人')]:
            if counts[key]:problems.append(f'{counts[key]} {label}')
        if problems:lines.append('接下来需要关注'+ '、'.join(problems)+'，下周先把相关安排和跟进人确认清楚。')
        elif counts['missing_plan']:lines.append('还有任务未设截止日期。')
        return lines

    counts=metrics(details)
    analysis,improvements=observations(details)
    members={m['user_id']:m.get('name') or m['user_id'] for m in data.get('member_roster',[])+data.get('by_member',[]) if m.get('user_id')}
    for task in details:
        for ident,name in zip(task.get('owner_ids',[]),task.get('owner_names',[])):members.setdefault(ident,name or ident)
        if task.get('assignee_id'):members.setdefault(task['assignee_id'],task.get('assignee_name') or task['assignee_id'])
        for ident in task.get('collaborator_ids',[]):members.setdefault(ident,ident)
    personal=data.get('report_type')=='personal'
    data.setdefault('report_type','personal' if personal else 'team')
    if personal:members={data['subject_user_id']:data.get('subject_user_name') or data['subject_user_id']}
    by_executor = defaultdict(list)
    recorders = defaultdict(list)
    if personal:
        recorders[data['subject_user_id']]=data.get('recorded_tasks',[])
    if any(not archived(d) and not d.get('attribution')
           for t in details for d in t.get('deliveries',[])):
        data['legacy_attribution'] = True
        explanations.append('旧交付未区分代录和本人参与，沿用原执行记录，不根据文字猜测。')
    explanations.append('主办完成、共同参与和仅代录按本周已完成任务分列，个人之间不可相加。仅代录不计执行成果，本人补录未经评审。')
    for task in details:
        executing, only_recorded = weekly_roles(task,start,end)
        for ident in executing:
            if not personal:
                members.setdefault(ident,ident)
            by_executor[ident].append(task)
        if not personal and task.get('completed_this_week'):
            for ident in only_recorded:
                members.setdefault(ident,ident)
                recorders[ident].append({k:task.get(k) for k in ('id','number','title','status')})
    member_rows=[]
    for ident,name in members.items():
        selected=[dict(task) for task in (details if personal else by_executor[ident])]
        for task in selected:
            task['events']=[e for e in task.get('events',[]) if e.get('actor_id')==ident]
            task['deliveries']=[d for d in task.get('deliveries',[]) if d.get('created_by')==ident]
            task['fields']={};task['plans']=[];task['plan_versions']=[];task.pop('execution_context',None)
        row_counts=metrics(selected)
        finished=[t for t in selected if t.get('completed_this_week') and not t.get('recorded_by_self')]
        primary=sum(t.get('assignee_id')==ident for t in finished)
        contribution=dict(primary=primary,participant=len(finished)-primary,record_only=len(recorders[ident]))
        row_analysis,row_improvements=observations(selected)
        role_fields=dict(contribution_counts=contribution,recorded_tasks=recorders[ident])
        member_rows.append({**role_fields,'user_id':ident,'name':name,'weekly_totals':row_counts,'task_details':selected,'analysis':row_analysis,'explanations':list(explanations),'improvements':row_improvements,'narrative':narrative(selected,row_counts)})
    data.update(weekly_totals=counts,task_details=details,member_analysis=member_rows,analysis=analysis,explanations=explanations,improvements=improvements,narrative=narrative(details,counts))
    return data


def _deadline_labels(report):
    if 'on_time_numerator' in report.get('totals', {}):
        return [('on_time_rate','区间到期任务按期率（%）'),('on_time_numerator','区间到期且按期完成数'),
                ('on_time_denominator','区间已到期任务数（含未完成）')] + [
                    (key,label) for key,label in [('invalid_due_date_count','截止日期异常'),
                                                  ('missing_due_date_count','未设截止日期')]
                    if key in report['totals']]
    return [('on_time_rate','区间已完成且日期已知任务中的按期占比（%）'),
            ('on_time_denominator','区间已完成且日期已知任务数')]


def _completion_status(task: dict) -> str:
    if task.get('recorded_by_self'):
        return '已完成（本人补录，未经评审）'
    return STATUS_NAMES.get(task.get('status'),task.get('status',''))


def _weekly_title(task):
    return str(task.get('title') or '') + ('（本人补录，未经评审）' if task.get('recorded_by_self') else '')


def _report_stat(report,key):
    value = report.get('totals', {}).get(key)
    return '暂无样本' if key=='on_time_rate' and value is None else value


def build_excel(report):
    report=enrich_weekly_report(report)
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    wb=Workbook(); overview=wb.active; overview.title='统计汇总'
    overview.append(['研发任务中心统计','数值']); overview.append(['生成时间',display_time(report.get('generated_at'))]); overview.append(['时区','Asia/Shanghai']); overview.append(['筛选条件',str(report.get('filters',{}))]); overview.append(['区间规则','开始日包含，结束日不包含'])
    if _has_paused_details(report):
        overview.append(['清单范围', '明细含暂停任务或暂停项目下的任务，汇总统计已排除这些任务。'])
    if report.get('snapshot'): overview.append(['周报固定快照',report.get('snapshot_id','')]); overview.append(['周起始',report.get('week_start','')]); overview.append(['快照截止',display_time(report.get('cutoff'))])
    if report.get('revision'):overview.append(['报告版本',report['revision']]); overview.append(['前版快照',report.get('supersedes_id') or '无'])
    labels={'total':'工单总数','effective':'有效工单','accepted':'当前已完成','accepted_in_period':'区间完成数','progress':'项目进度（%）','blocked':'受阻数','overdue':'逾期数','pending_review':'待验收数'}
    labels.update(_deadline_labels(report))
    if 'closure_rate' in report.get('totals',{}):labels.update(CLOSURE_METRICS)
    for key,label in labels.items(): overview.append([label,_report_stat(report,key)])
    task_sheet=wb.create_sheet('任务明细'); task_sheet.append(['编号','标题','类型','状态','项目','负责人','计划开始','承诺完成','进度（%）','完成确认时间','阻塞原因','验收标准','任务说明','交付要求','预计测试','预计验收','预计上线','客户','来源完成时间','类型材料'])
    for t in report.get('task_details',report.get('tasks',[])): task_sheet.append([t.get('number'),t.get('title'),TYPE_NAMES.get(t.get('type'),t.get('type')),_completion_status(t),t.get('project_name'),t.get('assignee_name'),t.get('start_date'),t.get('due_date'),t.get('progress'),display_time(t.get('accepted_at')),t.get('blocked_reason'),t.get('acceptance_criteria'),t.get('description'),t.get('deliverable'),t.get('test_date'),t.get('review_date'),t.get('release_date'),t.get('customer_name'),display_time(t.get('completed_at')),material_text(t)])
    ws=wb.create_sheet('附件索引'); ws.append(['工单','文件ID','文件名','用途','字节','SHA256'])
    for t in report.get('task_details',report.get('tasks',[])):
        for f in t.get('attachments',[]): ws.append([t.get('number'),f.get('id'),f.get('filename'),f.get('kind'),f.get('size'),f.get('sha256')])
    ws=wb.create_sheet('交付历史'); ws.append(['工单','版本','说明','提交时间','链接','测试证据'])
    for t in report.get('task_details',report.get('tasks',[])):
        for d in t.get('deliveries',[]): ws.append([t.get('number'),d.get('version'),d.get('summary'),display_time(d.get('created_at')),str(d.get('links',[])),d.get('test_evidence')])
    ws=wb.create_sheet('计划变更'); ws.append(['工单','版本','开始','完成','预计测试','预计验收','预计上线','原因'])
    for t in report.get('task_details',report.get('tasks',[])):
        for p in t.get('plans',[]): ws.append([t.get('number'),p.get('version'),p.get('start_date'),p.get('due_date'),p.get('test_date'),p.get('review_date'),p.get('release_date'),p.get('reason')])
    ws=wb.create_sheet('成员汇总'); ws.append(['姓名','当前任务' if report.get('report_type')=='personal' else '当前主执行任务','区间完成','受阻'])
    for m in report.get('by_member',[]): ws.append([m.get('name'),m.get('tasks'),m.get('accepted'),m.get('blocked')])
    ws=wb.create_sheet('项目汇总'); ws.append(['项目','有效任务','已完成'])
    for project in report.get('by_project',[]): ws.append([project.get('name'),project.get('tasks'),project.get('accepted')])
    ws=wb.create_sheet('客户汇总'); ws.append(['客户','有效任务','已完成'])
    for customer in report.get('by_customer',[]): ws.append([customer.get('name'),customer.get('tasks'),customer.get('accepted')])
    if report.get('members') and 'weekly_totals' not in report:
        ws=wb.create_sheet('周报逐人分类'); ws.append(['成员','分类','工单编号','标题','阻塞原因'])
        for member in report['members']:
            for key,label in [('accepted','本周完成'),('blocked','当前阻塞'),('carryover','结转任务'),('next_week','下周计划')]:
                for task in member.get(key,[]): ws.append([member.get('name'),label,task.get('number'),_weekly_title(task),task.get('blocked_reason')])
    if 'weekly_totals' in report:
        ws=wb.create_sheet('周报完成情况');ws.append(['指标','结果'])
        for key,label in WEEKLY_METRICS:ws.append([label,report['weekly_totals'].get(key)])
        for paragraph in report.get('narrative',[]):ws.append(['本周说明',paragraph])
        if report.get('next_week'):
            ws = wb.create_sheet('下周新排计划')
            ws.append(['编号', '标题', '项目', '执行人', '计划开始', '计划完成'])
            for task in report['next_week']:
                ws.append([task.get(k) for k in ('number','title','project_name','assignee_name','start_date','due_date')])
        ws=wb.create_sheet('周报任务明细');ws.append(['编号','标题','当前状态','归入本周原因','本周完成','完成时间','执行人','开始计划','完成计划','说明','阻塞说明'])
        for task in report.get('task_details',[]):ws.append([task.get('number'),task.get('title'),_completion_status(task),'、'.join(task.get('inclusion_reasons',[])),'是' if task.get('completed_this_week') else '否',display_time(task.get('effective_completion_time')),task.get('assignee_name'),task.get('start_date'),task.get('due_date'),task.get('description'),task.get('blocked_reason')])
        overview.append(['范围说明','统计汇总为全部授权任务的当前台账；本周任务和指标请查看周报完成情况、周报任务明细。'])
        ws=wb.create_sheet('成员任务分析');ws.append(['成员']+[label for key,label in WEEKLY_METRICS]+['本周说明','问题','提升措施','主办完成','共同参与','仅代录'])
        for member in report.get('member_analysis',[]):ws.append([member['name']]+[member['weekly_totals'].get(key) for key,label in WEEKLY_METRICS]+['\n'.join(member.get('narrative',[])),'\n'.join(row['description'] for row in member['analysis']),'\n'.join(row['action'] for row in member['improvements'])]+[member.get('contribution_counts',{}).get(k,'未区分') for k in ('primary','participant','record_only')])
        ws=wb.create_sheet('成员周报任务');ws.append(['成员','任务编号','标题','当前状态','本周完成','说明'])
        for member in report.get('member_analysis',[]):
            for task in member['task_details']:ws.append([member['name'],task.get('number'),task.get('title'),_completion_status(task),'是' if task.get('completed_this_week') else '否',task.get('description')])
            for task in member.get('recorded_tasks',[]):
                ws.append([member['name'],task.get('number'),task.get('title'),'仅代录','否','不计入执行成果'])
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
    if _has_paused_details(report):
        doc.add_paragraph('明细含暂停任务或暂停项目下的任务，汇总统计已排除这些任务。')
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
        if report.get('next_week'):
            doc.add_heading('下周新排计划', 1)
            for task in report['next_week']:
                doc.add_paragraph(f"{task.get('number','')} {task.get('title','')}　"
                                  f"{task.get('assignee_name') or '未分配'}　"
                                  f"{task.get('start_date') or '未定'} 至 {task.get('due_date') or '未定'}")
        doc.add_heading('成员任务情况分析',1)
        for member in report.get('member_analysis',[]):
            doc.add_heading(member['name'],2)
            roles=member.get('contribution_counts')
            if roles:
                doc.add_paragraph(f"主办完成 {roles['primary']}　共同参与 {roles['participant']}　仅代录 {roles['record_only']}")
            else:
                doc.add_paragraph('旧报告未区分代录和本人参与。')
            for item in member.get('recorded_tasks',[]):
                doc.add_paragraph(f"仅代录　{item.get('number','')} {item.get('title','')}")
            for text in member.get('narrative',[]):doc.add_paragraph(text)
            for row in member['analysis']:doc.add_paragraph(row['description'])
            for row in member['improvements']:doc.add_paragraph('接下来：'+row['action'])
            member_table=doc.add_table(rows=1,cols=2);member_table.style='Light Shading Accent 1'
            member_table.rows[0].cells[0].text='指标';member_table.rows[0].cells[1].text='结果'
            for key,label in WEEKLY_METRICS:
                cells=member_table.add_row().cells;cells[0].text=label;value=member['weekly_totals'].get(key);cells[1].text='暂不可计算' if value is None else str(value)
            if member['task_details']:
                task_table=doc.add_table(rows=1,cols=3);task_table.style='Light Shading Accent 1'
                for cell,label in zip(task_table.rows[0].cells,['任务','当前状态','本周完成']):cell.text=label
                for task in member['task_details']:
                    cells=task_table.add_row().cells
                    values=[str(task.get('number') or '')+' '+str(task.get('title') or ''),_completion_status(task),'是' if task.get('completed_this_week') else '否']
                    for cell,value in zip(cells,values):cell.text=str(value)

        doc.add_heading('分析与说明',1)
        for row in report.get('analysis',[]):doc.add_paragraph(row['description'])
        for text in report.get('explanations',[]):doc.add_paragraph(text)
        doc.add_heading('提升措施',1)
        for row in report.get('improvements',[]):doc.add_paragraph(row['action']+' '+row['reason'])
    doc.add_heading('当前台账汇总（全部授权任务）' if 'weekly_totals' in report else '工作汇总',1)
    table=doc.add_table(rows=1,cols=2); table.style='Light Shading Accent 1'; table.rows[0].cells[0].text='指标'; table.rows[0].cells[1].text='结果'
    for key,label in [('effective','有效工单'),('accepted_in_period','区间完成数'),('blocked','受阻'),('overdue','逾期')] + _deadline_labels(report):
        c=table.add_row().cells; c[0].text=label; c[1].text=str(_report_stat(report,key) if key in report.get('totals',{}) else '—')
    for key,label in CLOSURE_METRICS:
        if key not in report.get('totals',{}):continue
        cells=table.add_row().cells;cells[0].text=label;value=report['totals'][key];cells[1].text='暂无' if value is None else str(value)
    doc.add_heading('成员当前台账工作量' if 'weekly_totals' in report else '成员工作量',1)
    if report.get('revision'):doc.add_paragraph(f"报告版本：{report['revision']}；前版：{report.get('supersedes_id') or '无'}")
    for m in report.get('by_member',[]): doc.add_paragraph(f"{m.get('name')}：区间完成 {m.get('accepted',0)}，当前任务 {m.get('tasks',0)}。")
    doc.add_heading('客户工作量',1)
    for customer in report.get('by_customer',[]): doc.add_paragraph(f"{customer.get('name')}：有效任务 {customer.get('tasks',0)}，已完成 {customer.get('accepted',0)}。")
    if report.get('members') and 'weekly_totals' not in report:
        doc.add_heading('周报逐人分类',1)
        for member in report['members']:
            doc.add_heading(member.get('name',''),2)
            for key,label in [('accepted','本周完成'),('blocked','当前阻塞'),('carryover','结转任务'),('next_week','下周计划')]:
                doc.add_paragraph(label+'：'+('；'.join(str(t.get('number',''))+' '+_weekly_title(t) for t in member.get(key,[])) or '暂无'))
    if 'task_details' in report:doc.add_heading('本周任务明细',1)
    for t in report.get('task_details',report.get('tasks',[])):
        doc.add_heading(f"{t.get('number','')} {t.get('title','')}",1)
        doc.add_paragraph('类型：' + TYPE_NAMES.get(t.get('type'), '未设置'))
        if materials := material_text(t):
            doc.add_paragraph(materials)
        doc.add_paragraph(f"项目：{t.get('project_name','')}；客户：{t.get('customer_name') or '未关联客户'}；负责人：{t.get('assignee_name','')}；状态：{_completion_status(t)}")
        doc.add_paragraph(f"计划：{t.get('start_date') or '未定'} 至 {t.get('due_date') or '未定'}")
        if t.get('recorded_by_self'):
            doc.add_paragraph('实际完成日为 '+display_time(t.get('completed_at')))
        else:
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
    """按当前账号权限核对原始字段，保留导出任务的权限指纹格式。"""
    from task_center.integrations.report_authorization import ReportAccess
    return ReportAccess(db, actor, [report]).authorization(report)


def check_export_authorization(db,actor,report,*,access=None):
    original=report.get('_authorization')
    current=access.authorization(report) if access else export_authorization(db,actor,report)
    if original is None or current!=original or ('_scope' in report and report['_scope']!=team_key(actor.id,current)):
        raise AppError('EXPORT_SCOPE_CHANGED','导出权限或字段范围已变化，请重新生成',403)


def check_weekly_authorization(db,actor,report):
    from task_center.integrations.report_authorization import ReportAccess
    ReportAccess(db, actor, [report]).check_team_fields(report)
