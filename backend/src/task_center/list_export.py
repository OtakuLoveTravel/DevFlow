"""任务清单下载复核。筛选字段仅缩小已授权、已选中的任务范围。"""
from datetime import date

from task_center.core.errors import AppError
from task_center.report_dates import report_day
from task_center.today_plan import mark_personal_holds, today

DATE_FIELDS = {'due_date','created_at','updated_at','latest_delivery_at','completed_at'}
QUICK_FILTERS = {'all','execution','handover','review','ready','waiting','claimable','todo',
                 'in_progress','overdue','blocked','ai_unconfirmed'}
OPEN = {'todo','in_progress','pending_review'}


def validate(quick, field, start, end):
    if quick and quick not in QUICK_FILTERS:
        raise AppError('VALIDATION_ERROR','请选择有效的任务快捷筛选')
    if not (field or start or end):
        return
    if field not in DATE_FIELDS or not (start or end):
        raise AppError('VALIDATION_ERROR','请选择日期字段和范围')
    try:
        for value in (start,end):
            if value and date.fromisoformat(value).isoformat()!=value:
                raise ValueError()
        if start and end and start>end:
            raise ValueError()
    except ValueError:
        raise AppError('VALIDATION_ERROR','任务筛选日期须为有效的 YYYY-MM-DD 范围')


def _quick_matches(t, key, user_id, personal, day):
    status, actions = t['status'], t['allowed_actions']
    opened = status in OPEN
    paused = t['project_status']=='paused'
    blocked = opened and any(t.get(k) for k in (
        'blocked_reason','dependency_blocked','stage_stale','needs_coordination'))
    executes = user_id in (t['assignee_id'], *t['collaborator_ids'])
    reviewer = (status=='pending_review' and not t['recorded_by_self'] and
                user_id in (t['acceptor_id'], *t['owner_ids']) and ('accept' in actions or 'reject' in actions))
    if personal or key in ('ready','waiting','claimable'):
        # 顺序对应网页 personalGroup，暂缓优先于待审和认领。
        group = ''
        if opened:
            if t.get('plan_hold') and (executes or reviewer):
                group = 'waiting'
            elif reviewer:
                group = 'waiting' if blocked or paused else 'review'
            elif (status=='todo' and not t['assignee_id'] and not blocked and not paused
                  and not t.get('execution_reserved') and 'claim_start' in actions):
                group = 'claimable'
            elif executes:
                group = 'waiting' if status=='pending_review' or blocked or paused or t.get('execution_reserved') else 'ready'
        if key in ('ready','waiting','claimable','review'):
            return group == key
        if not group or group=='claimable':
            return False
    if key=='execution':
        return executes
    if key=='handover':
        return t.get('assignment_blocked') and (opened or status=='paused')
    if key=='review':
        return reviewer and not blocked and not paused
    if key=='blocked':
        return blocked
    if key=='overdue':
        deadline = report_day(t['due_date'])
        return opened and not paused and bool(deadline) and deadline < day
    if key=='ai_unconfirmed':
        return (not t['ai_execution_confirmed'] and 'set_ai_execution' in actions and not paused
                and t['execution_mode']!='remote' and t['agent_execution_reason'] not in (
                    'remote_requires_human','execution_disabled','project_paused'))
    return key=='all' or status==key


def recheck(db, actor, tasks, filters):
    quick = filters.get('quick_filter')
    field, start, end = (filters.get(k) for k in ('date_field','date_start','date_end'))
    validate(quick, field, start, end)
    personal = bool(filters.get('mine') and not filters.get('mine_history'))
    if filters.get('claimable') or (quick and (personal or quick in ('waiting','ready','claimable'))):
        mark_personal_holds(db, actor, tasks)
    day = today().isoformat()
    changed = AppError('NOT_FOUND','部分任务已不在当前列表，请刷新后重新选择',404)
    for row in tasks:
        if filters.get('claimable') and not _quick_matches(row,'claimable',actor.id,True,day):
            raise changed
        if quick and not _quick_matches(row,quick,actor.id,personal,day):
            raise changed
        if field:
            value = (row.get('accepted_at') or row.get('completed_at')) if field=='completed_at' else row.get(field)
            current = report_day(value)
            if not current or (start and current<start) or (end and current>end):
                raise changed
