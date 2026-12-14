"""当前授权台账的闭环统计；只推导已提供任务，不查库、不扩大权限。"""
from datetime import datetime,date,timedelta,timezone
from zoneinfo import ZoneInfo
from decimal import Decimal,ROUND_HALF_UP

SHANGHAI=ZoneInfo('Asia/Shanghai')


def closure_percentage(numerator,denominator):
    return float((Decimal(numerator)*100/Decimal(denominator)).quantize(Decimal('0.1'),rounding=ROUND_HALF_UP)) if denominator else 0

def closure_statistics(tasks,user_id=None,as_of=None):
    stamp=datetime.fromisoformat(str(as_of).replace('Z','+00:00')) if as_of else datetime.now(SHANGHAI)
    stamp=stamp.replace(tzinfo=stamp.tzinfo or timezone.utc)
    today=stamp.astimezone(SHANGHAI).date();week_start=today-timedelta(days=today.weekday())
    effective=[];seen=set()
    for task in tasks:
        if task.get('status') not in ('todo','in_progress','pending_review','accepted') or task.get('project_status')=='paused':continue
        ident=task.get('id')
        if ident and ident in seen:continue
        if ident:seen.add(ident)
        effective.append(task)
    closed=[t for t in effective if t['status']=='accepted'];opened=[t for t in effective if t['status']!='accepted']
    pending=[t for t in opened if t['status']=='pending_review' and user_id and (t.get('acceptor_id')==user_id or user_id in (t.get('owner_ids') or []))]
    def completion(task):
        value=task.get('accepted_at') or task.get('completed_at')
        if not value:return None
        try:
            if len(str(value))==10:
                result=date.fromisoformat(value);return result if result<=today else None
            moment=datetime.fromisoformat(str(value).replace('Z','+00:00'));moment=moment.replace(tzinfo=moment.tzinfo or timezone.utc)
            return moment.astimezone(SHANGHAI).date() if moment<=stamp else None
        except (ValueError,TypeError):return None
    def future_completion(task):
        value=task.get('accepted_at') or task.get('completed_at')
        if not value:return False
        try:
            if len(str(value))==10:return date.fromisoformat(value)>today
            moment=datetime.fromisoformat(str(value).replace('Z','+00:00'));moment=moment.replace(tzinfo=moment.tzinfo or timezone.utc)
            return moment>stamp
        except (ValueError,TypeError):return False
    def due(task):
        try:return date.fromisoformat(task.get('due_date'))
        except (ValueError,TypeError):return None
    eligible=[t for t in closed if completion(t) and due(t)]
    ontime=[t for t in eligible if completion(t)<=due(t)]
    groups={'effective':effective,'closed':closed,'open':opened,'pending_acceptance':pending,'overdue_open':[t for t in opened if due(t) and due(t)<today],'blocked_open':[t for t in opened if t.get('blocked_reason')],'week_closed':[t for t in closed if completion(t) and week_start<=completion(t)<=today],'on_time_eligible':eligible,'on_time_closed':ontime}
    result={key+'_count':len(rows) for key,rows in groups.items()}
    result.update(closure_rate=closure_percentage(len(closed),len(effective)),on_time_closure_rate=closure_percentage(len(ontime),len(eligible)) if eligible else None,unknown_completion_count=sum(completion(t) is None and not future_completion(t) for t in closed),future_completion_count=sum(future_completion(t) for t in closed),week_start=week_start.isoformat(),as_of=stamp.isoformat(),task_ids={key:[t['id'] for t in rows if t.get('id')] for key,rows in groups.items()},definition='闭环率=已完成÷有效任务；有效任务仅含待开始、进行中、待验收、已完成，暂停项目及暂停任务、草稿、取消排除。周完成按北京时间和实际完成日期计算，不计未来完成。')
    return result
