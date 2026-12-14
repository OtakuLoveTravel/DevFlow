"""显式日期投入回填及不可变周报修订；本模块不触发邮件。"""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from types import SimpleNamespace
from collections import Counter, defaultdict
from fractions import Fraction
from sqlalchemy import select
from task_center.models import DateEffort, Task, TaskCollaborator, WorkLog, Project, now
from task_center.core.errors import AppError

BASIS='person_interval_union_allocation_v2'
DESCRIPTION='同一成员的实际时间区间先合并去重，再分摊到并行任务；日期资料按含首尾自然日每天8小时推算、多人均分并消除并行重复。分配后再筛选项目或任务，明细可加总。只有日期分钟的旧手工记录保留原值，缺少起止时间，无法精确去重；同日推算扣除已登记投入。'


def business_date(value):
    if not value:return None
    text=str(value)
    if len(text)==10:return date.fromisoformat(text)
    stamp=datetime.fromisoformat(text.replace('Z','+00:00'))
    if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(ZoneInfo('Asia/Shanghai')).date()


def refresh_task(db, task):
    row=db.get(DateEffort,task.id)
    if row is None:row=DateEffort(task_id=task.id,basis=BASIS,status="unavailable");db.add(row)
    users=sorted(set(([task.assignee_id] if task.assignee_id else [])+list(db.scalars(select(TaskCollaborator.user_id).where(TaskCollaborator.task_id==task.id)))))
    row.basis=BASIS;row.daily_minutes=480;row.participants=users;row.total_minutes=0;row.start_date=None;row.end_date=None;row.calculated_at=now();row.reason='';row.status='unavailable'
    if task.status!='accepted':row.reason='not_accepted';return row
    start=task.actual_start_at or task.start_date;end=task.completed_at or task.accepted_at
    if not start:row.reason='missing_start';return row
    if not end:row.reason='missing_finish';return row
    try:s=business_date(start);e=business_date(end)
    except (ValueError,TypeError,OverflowError):row.reason='invalid_date';return row
    row.start_date=s.isoformat();row.end_date=e.isoformat()
    if e<s:row.reason='finish_before_start';return row
    if not users:row.reason='unassigned';return row
    row.status='calculated';row.total_minutes=((e-s).days+1)*480
    return row


def backfill(db, actor, task_ids=None):
    """由调用者备份后显式执行并提交事务；仅管理员可全量回填。"""
    from task_center.services import TaskService
    svc=TaskService(db,actor)
    query=select(Task).where(Task.status=='accepted')
    if task_ids is not None:query=query.where(Task.id.in_(task_ids))
    elif actor.role!='admin' or actor.agent_id:raise AppError('FORBIDDEN','全量日期投入回填仅限管理员',403)
    counts=Counter();changed=set()
    for task in db.scalars(query):
        if not svc.manages(task):raise AppError('FORBIDDEN','无权重算任务投入',403)
        row=refresh_task(db,task);counts[row.reason or row.status]+=1;changed.add(task.id)
    from task_center.integrations.records import ExportJob
    for job in db.scalars(select(ExportJob).where(ExportJob.status.in_(["complete","pending"]))):
        if changed.intersection(job.task_ids or []):
            job.status="stale";job.error="日期投入已重新计算，请重新生成导出"
    db.flush()
    return dict(counts)


def parse_interval(start, end):
    """要求两端均含时区的真实时刻；日期本身不构造虚假的时分秒。"""
    if not start or not end:return None
    if len(str(start))<=10 or len(str(end))<=10:return None
    try:
        first=datetime.fromisoformat(str(start).replace('Z','+00:00'))
        last=datetime.fromisoformat(str(end).replace('Z','+00:00'))
        if first.tzinfo is None or last.tzinfo is None or last<=first:return None
        return first.astimezone(ZoneInfo('Asia/Shanghai')),last.astimezone(ZoneInfo('Asia/Shanghai'))
    except (ValueError,TypeError,OverflowError):return None


def interval_days(first,last):
    while first<last:
        midnight=datetime.combine(first.date()+timedelta(days=1),datetime.min.time(),tzinfo=first.tzinfo)
        edge=min(last,midnight)
        yield first.date().isoformat(),first,edge
        first=edge


def _rounded_allocation(amounts):
    """最大余数法，整数分钟守恒且不依赖输入/筛选顺序。"""
    if not amounts:return {}
    if all(isinstance(value, int) for value in amounts.values()):
        return amounts
    result={key:int(value) for key,value in amounts.items()}
    total=int(sum(amounts.values())+Fraction(1,2))
    order=sorted(amounts,key=lambda key:(-(amounts[key]-result[key]),key))
    for key in order[:total-sum(result.values())]:result[key]+=1
    return result


def _daily_minutes(entries: list[dict], used: int = 0) -> dict[str, int]:
    """日期记录均为整数分钟，分母相同，直接比较余数等价于分数排序。"""
    total = sum(row['raw'] for row in entries)
    budget = max(0, max(row['raw'] for row in entries) - used)
    if not budget:
        return {row['id']: 0 for row in entries}
    amounts = {}
    remainders = []
    for row in entries:
        key = row['id']
        amounts[key], remainder = divmod(budget * row['raw'], total)
        if remainder:
            remainders.append((-remainder, key))
    for _, key in sorted(remainders)[:budget - sum(amounts.values())]:
        amounts[key] += 1
    return amounts


def _union_allocations(entries):
    """实际区间扫描：手工区间优先，重叠预算按权重分到原始明细。"""
    boundaries=sorted({point for row in entries for point in row['interval']})
    result=defaultdict(Fraction)
    for left,right in zip(boundaries,boundaries[1:]):
        active=[r for r in entries if r['interval'][0]<right and r['interval'][1]>left]
        if not active:continue
        precise_manual=[r for r in active if r['source']=='manual']
        active=precise_manual or active
        weight=sum(r['weight'] for r in active)
        seconds=Fraction(int((right-left).total_seconds()*1000000),60000000)
        budget=seconds*max(r['weight'] for r in active)
        for row in active:result[row['id']]+=budget*row['weight']/weight
    return result


def effective_worklogs(db, task_ids):
    """全局成员区间去重后才筛选任务；不暴露其他任务身份或改变原始日志。"""
    if not task_ids:return []
    wanted=set(task_ids)
    # 项目/任务筛选不能改变分摊值；暂停范围也不占用活动任务的预算。
    manual = db.execute(select(*WorkLog.__table__.columns).select_from(WorkLog)
                        .join(Task, WorkLog.task_id == Task.id).join(Project, Task.project_id == Project.id)
                        .where(Task.status != 'paused', Project.status != 'paused')).all()
    efforts = db.execute(select(DateEffort.task_id, DateEffort.participants, DateEffort.daily_minutes,
                                DateEffort.start_date, DateEffort.end_date, DateEffort.calculated_at,
                                Task.actual_start_at, Task.completed_at, Task.accepted_at)
                         .join(Task, DateEffort.task_id == Task.id).join(Project, Task.project_id == Project.id)
                         .where(DateEffort.status == 'calculated', Task.status == 'accepted',
                                Project.status != 'paused')).all()
    users={w.user_id for w in manual if w.task_id in wanted}
    users.update(u for e in efforts if e.task_id in wanted for u in e.participants)
    if not users:return []
    overrides={(w.task_id,w.user_id) for w in manual}
    groups=defaultdict(list)
    for work in manual:
        if work.user_id not in users:continue
        base=work._mapping
        interval=parse_interval(work.started_at,work.ended_at)
        if interval:
            for day,first,last in interval_days(*interval):
                ident=work.id if day==work.work_date else f'{work.id}:day:{day}'
                raw=Fraction(int((last-first).total_seconds()*1000000),60000000)
                groups[(work.user_id,day)].append(dict(base,id=ident,original_worklog_id=work.id,work_date=day,source='manual',basis='manual_interval',interval_precision='exact',interval=(first,last),weight=Fraction(1),raw=raw))
        else:
            groups[(work.user_id,work.work_date)].append(dict(base,source='manual',basis='manual_duration',interval_precision='duration_only',interval=None,weight=1,raw=work.minutes))
    for effort in efforts:
        participants=effort.participants
        if not participants or users.isdisjoint(participants):continue
        interval=parse_interval(effort.actual_start_at,effort.completed_at or effort.accepted_at)
        if interval:
            days=[(d,f,l) for d,f,l in interval_days(*interval)]
        else:
            day=date.fromisoformat(effort.start_date);end=date.fromisoformat(effort.end_date);days=[]
            while day<=end:days.append((day.isoformat(),None,None));day+=timedelta(days=1)
        share,remainder=divmod(effort.daily_minutes,len(participants))
        weight=Fraction(1,len(participants)) if interval else None
        for index,user in enumerate(participants):
            if user not in users or (effort.task_id,user) in overrides:continue
            for day,first,last in days:
                raw=(Fraction(int((last-first).total_seconds()*1000000),60000000)*weight if first else share+(index<remainder))
                groups[(user,day)].append(dict(id=f'date:{effort.task_id}:{user}:{day}',task_id=effort.task_id,user_id=user,work_date=day,note='',created_at=effort.calculated_at,source='date_derived',basis=BASIS,start_date=effort.start_date,end_date=effort.end_date,daily_minutes=effort.daily_minutes,started_at=first.isoformat() if first else None,ended_at=last.isoformat() if last else None,interval_precision='exact' if first else 'date_only',interval=(first,last) if first else None,weight=weight,raw=raw))
    rows=[]
    for group in groups.values():
        if not any(row['task_id'] in wanted for row in group):continue
        precise=[r for r in group if r['interval']]
        legacy=[r for r in group if r['interval_precision']=='duration_only']
        inferred=[r for r in group if r['interval_precision']=='date_only']
        amounts=_union_allocations(precise)
        legacy_total=sum(r['raw'] for r in legacy)
        # 未知位置的旧手工时长不截断；只扣减推算预算，不谎称其已精确去重。
        derived_precise=[r for r in precise if r['source']=='date_derived']
        derived_total=sum(amounts[r['id']] for r in derived_precise)
        if derived_total and legacy_total:
            factor=max(Fraction(0),(derived_total-legacy_total)/derived_total)
            for r in derived_precise:amounts[r['id']]*=factor
        precise_total=sum(amounts.values())
        for r in legacy:amounts[r['id']]=r['raw']
        if inferred and not precise:
            amounts.update(_daily_minutes(inferred, legacy_total))
        elif inferred:
            raw_total=sum(r['raw'] for r in inferred)
            budget=max(Fraction(0),max(r['raw'] for r in inferred)-legacy_total-precise_total)
            for r in inferred:amounts[r['id']]=budget*r['raw']/raw_total if raw_total else Fraction(0)
        allocated=_rounded_allocation(amounts)
        raw_rounded=_rounded_allocation({r['id']:r['raw'] for r in group})
        for row in sorted(group,key=lambda r:r['id']):
            if row['task_id'] not in wanted:continue
            data={k:v for k,v in row.items() if k not in ('interval','weight','raw')}
            value=allocated.get(row['id'],0);raw=raw_rounded[row['id']]
            data.update(minutes=value,raw_minutes=raw,deduplicated_minutes=max(0,raw-value),allocation_basis=BASIS)
            rows.append(SimpleNamespace(**data))
    return sorted(rows,key=lambda r:(r.work_date,r.id))


def effort_fields(db, task, logs, row=None, cached=False):
    if not cached:row=db.get(DateEffort,task.id)
    manual=sum(w.minutes for w in logs if w.source=='manual');derived=sum(w.minutes for w in logs if w.source=='date_derived')
    return dict(actual_minutes=manual+derived,manual_minutes=manual,date_derived_minutes=derived,effort_basis=DESCRIPTION,allocation_basis=BASIS,effort_status=row.status if row else 'not_calculated',effort_reason=row.reason if row else '',raw_minutes=sum(getattr(w,'raw_minutes',w.minutes) for w in logs),deduplicated_minutes=sum(getattr(w,'deduplicated_minutes',0) for w in logs))


def latest_snapshot(db,key):
    from task_center.integrations.records import ReportSnapshot
    ident=db.scalar(select(ReportSnapshot.id).where((ReportSnapshot.snapshot_key==key)|ReportSnapshot.snapshot_key.startswith(key+':revision:')).order_by(ReportSnapshot.revision.desc()).limit(1))
    return db.get(ReportSnapshot,ident) if ident else None


def revise_reports(db, actor):
    """全部已有快照追加新版本，不改原内容、不创建投递；自身含提交。"""
    from task_center.integrations.records import ReportSnapshot
    from task_center.integrations.personal_reporting import personal_snapshot
    from task_center.extended import weekly_snapshot
    if actor.role!='admin' or actor.agent_id:raise AppError('FORBIDDEN','报告批量修订仅限管理员',403)
    originals=list(db.scalars(select(ReportSnapshot).where(ReportSnapshot.cadence=='weekly').order_by(ReportSnapshot.revision.desc())))
    seen=set();created=[]
    for old in originals:
        base=old.snapshot_key.split(':revision:')[0]
        if base in seen:continue
        seen.add(base)
        if old.subject_user_id:
            report=personal_snapshot(db,actor,old.team_id,old.subject_user_id,old.week_start,True,recalculate=True)
        else:report=weekly_snapshot(db,actor,old.team_id,old.week_start,[],True,recalculate=True)
        created.append(report['snapshot_id'])
    return {'revised':len(created),'snapshot_ids':created}


PLANNING_BASIS='person_planned_date_union_v1'
PLANNING_DESCRIPTION='预计投入按计划开始至截止日期含首尾自然日、每天8小时推算，执行人和协作者均分；同一成员同一天的并行计划先去重再分配，切换项目或任务筛选后，工时分摊保持一致。周报只计该周计划投入；缺日期、逆序或未分配执行人的任务单独说明，不使用原始估时替代。任务负责人关系不等于执行投入。'


def planning_issue(task):
    value=lambda key:task.get(key) if isinstance(task,dict) else getattr(task,key,None)
    if not value('start_date'):return 'missing_start'
    if not value('due_date'):return 'missing_due'
    try:first=business_date(value('start_date'));last=business_date(value('due_date'))
    except (ValueError,TypeError,OverflowError):return 'invalid_date'
    if last<first:return 'end_before_start'
    if not value('assignee_id') and not value('collaborator_ids'):return 'unassigned'
    return ''


def planned_worklogs(db,task_ids, *, start: str | None = None, end: str | None = None):
    """按成员、自然日全局分摊后筛选任务。可提前跳过区间外的日期，结束日不包含在内。"""
    if not task_ids:return []
    wanted=set(task_ids)
    source=list(db.execute(select(Task.id,Task.assignee_id,Task.start_date,Task.due_date).join(Project,Task.project_id==Project.id).where(Task.status.not_in(['paused','draft','cancelled']),Project.status!='paused').order_by(Task.id)).all())
    collaborators=list(db.execute(select(TaskCollaborator.task_id,TaskCollaborator.user_id).where(TaskCollaborator.task_id.in_([row.id for row in source])).order_by(TaskCollaborator.task_id,TaskCollaborator.user_id)).all())
    signature=(start,end,tuple(tuple(row) for row in source),tuple(tuple(row) for row in collaborators))
    cached=db.info.get('planned_worklogs_cache')
    if cached and cached['signature']==signature:return [row for row in cached['rows'] if row.task_id in wanted]
    people=defaultdict(set)
    for row in collaborators:people[row.task_id].add(row.user_id)
    from_day=date.fromisoformat(start) if start else date.min
    until=date.fromisoformat(end) if end else None
    groups=defaultdict(list)
    for task in source:
        users=sorted(people[task.id]|({task.assignee_id} if task.assignee_id else set()))
        if not users or not task.start_date or not task.due_date:continue
        try:first=business_date(task.start_date);last=business_date(task.due_date)
        except (ValueError,TypeError,OverflowError):continue
        if last<first:continue
        share,remainder=divmod(480,len(users))
        day=max(first,from_day)
        start_date,end_date=first.isoformat(),last.isoformat()
        while day<=last and (until is None or day<until):
            work_date=day.isoformat()
            for index,user in enumerate(users):
                groups[(user,work_date)].append({'id':f'plan:{task.id}:{user}:{work_date}','task_id':task.id,'user_id':user,'work_date':work_date,'raw':share+(index<remainder),'start_date':start_date,'end_date':end_date})
            day+=timedelta(days=1)
    rows=[]
    for group in groups.values():
        allocated=_daily_minutes(group)
        for item in group:
            raw=int(item['raw']);value=allocated[item['id']]
            rows.append(SimpleNamespace(**{key:value for key,value in item.items() if key!='raw'},minutes=value,raw_minutes=raw,deduplicated_minutes=raw-value,source='plan_derived',allocation_basis=PLANNING_BASIS,basis=PLANNING_BASIS,interval_precision='date_only',note='计划日期去重分摊'))
    rows.sort(key=lambda row:(row.work_date,row.id));db.info['planned_worklogs_cache']={'signature':signature,'rows':rows}
    return [row for row in rows if row.task_id in wanted]
