"""只从已授权固定快照生成可直接阅读的周报邮件，不查新数据或调用模型。"""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from math import isfinite

from task_center.integrations.reporting import enrich_weekly_report, STATUS_NAMES, display_time, in_period


def text(value):
    return ' '.join(value.split()) if isinstance(value, str) else ''


def hours(minutes):
    return f'{round((minutes or 0) / 60, 1):g} 小时'


def progress(task):
    if task.get('status') == 'accepted':
        return '100%'
    try:
        value = float(task.get('progress') or 0)
        return f'{min(100, max(0, value)):g}%' if isfinite(value) else '未记录'
    except (ValueError, TypeError):
        return '未记录'


def within_week(value, report):
    start = report['week_start']
    end = (date.fromisoformat(start) + timedelta(days=7)).isoformat()
    if not in_period(value, start, end):
        return False
    cutoff = report.get('cutoff')
    if not cutoff:
        return True
    if len(str(value)) == 10:
        return str(value) <= display_time(cutoff)[:10]
    try:
        stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        boundary = datetime.fromisoformat(str(cutoff).replace('Z', '+00:00'))
        return stamp.replace(tzinfo=stamp.tzinfo or timezone.utc) <= boundary.replace(tzinfo=boundary.tzinfo or timezone.utc)
    except (ValueError, TypeError):
        return False


def task_name(task):
    return text(task.get('title')) or text(task.get('number')) or '未命名任务'


def summary_lines(tasks, counts):
    done = [task for task in tasks if task.get('completed_this_week')]
    active = [task for task in tasks if task.get('status') not in ('accepted', 'cancelled', 'draft')]
    lines = []
    if done:
        lines.append('这周完成了' + '、'.join('“' + task_name(t) + '”' for t in done[:3]) + ('等工作。' if len(done) > 3 else '。'))
    if active:
        lines.append('还在跟进' + '、'.join('“' + task_name(t) + '”' for t in active[:3]) + ('等任务，具体进度见下面的明细。' if len(active) > 3 else '，具体进度见下面的明细。'))
    if not lines:
        lines.append('本周暂无已完成或进行中的工作记录。草稿仅表示待确认的安排，不作为实际成果。')
    lines.append(f"本周涉及 {counts['total']} 项任务，完成 {counts['completed']} 项，完成率 {counts['completion_rate']}%。预计投入 {hours(counts['planned_minutes'])}，实际投入 {hours(counts['actual_minutes'])}。")
    efficiency = counts.get('completion_efficiency')
    lines.append('完成效率：' + (f'{efficiency:g}%（仅比较有计划和实际投入的同一批已完成任务）。' if efficiency is not None else '暂不计算，当前没有可完整对比的已完成任务投入记录。'))
    return lines


def render_weekly_email(report):
    data = enrich_weekly_report(report)
    personal = data.get('report_type') == 'personal'
    name = text(data.get('subject_user_name') if personal else data.get('team_name')) or ('成员' if personal else '团队')
    end = (date.fromisoformat(data['week_start']) + timedelta(days=6)).isoformat()
    tasks = data['task_details']
    counts = data['weekly_totals']
    lines = [f"{name} · {'个人' if personal else '团队'}周报", f"{data['week_start']} ～ {end}（周一至周日）", f"快照截止：{display_time(data.get('cutoff'))}", '', '本周工作小结', *summary_lines(tasks, counts), '', '工作明细与进度']
    if not tasks:
        lines.append('本周暂无符合时间范围的任务记录。')
    for index, task in enumerate(tasks, 1):
        status = STATUS_NAMES.get(task.get('status'), task.get('status') or '未记录')
        context = ' / '.join(text(task.get(key)) for key in ('project_name', 'customer_name') if text(task.get(key)))
        lines.extend(['', f"{index}. {text(task.get('number'))} {task_name(task)}".strip(), f"项目 / 客户：{context or '未记录'}", f"状态：{status} · 当前进度：{progress(task)}"])
        people = list(dict.fromkeys([text(task.get('assignee_name')), *[text(n) for n in task.get('collaborator_names', [])]]))
        lines.append('执行人：' + ('、'.join(n for n in people if n) or '未分配'))
        if task.get('due_date'):
            lines.append('截止时间：' + display_time(task['due_date']))
        if task.get('effective_completion_time'):
            lines.append('实际完成时间：' + display_time(task['effective_completion_time']))
        if task.get('description'):
            lines.append('工作内容：' + text(task['description']))
        records = []
        for work in data.get('worklogs', []):
            if work.get('task_id') == task['id'] and within_week(work.get('work_date'), data) and text(work.get('note')):
                records.append(f"{work['work_date']} 工作记录：{text(work['note'])}")
        for event in task.get('events', []):
            note = (event.get('details') or {}).get('note')
            if event.get('action') == 'progress' and within_week(event.get('created_at'), data) and text(note):
                records.append(f"{display_time(event['created_at'])} 进展：{text(note)}")
        for delivery in task.get('deliveries', []):
            if within_week(delivery.get('created_at'), data) and text(delivery.get('summary')):
                records.append(f"{display_time(delivery['created_at'])} 交付成果：{text(delivery['summary'])}")
        lines.extend(dict.fromkeys(records))
        if not records:
            lines.append('本周进展说明：暂无文字记录，以上为快照中已登记的任务内容与状态。')
        lines.append(f"本周实际投入：{hours(task.get('period_actual_minutes'))}")
        if task.get('blocked_reason'):
            lines.append('当前卡点：' + text(task['blocked_reason']))
        if task.get('status') == 'draft':
            lines.append('这项还在草稿阶段，尚未发布，不计作已完成成果。')
    if not personal:
        lines.extend(['', '项目进展（本周涉及任务）'])
        projects = defaultdict(list)
        for task in tasks:
            projects[task.get('project_id') or task.get('project_name') or '未记录'].append(task)
        for rows in projects.values():
            done = sum(bool(t.get('completed_this_week')) for t in rows)
            lines.append(f"{text(rows[0].get('project_name')) or '未记录项目'}：本周涉及 {len(rows)} 项，完成 {done} 项，完成率 {done / len(rows) * 100:.1f}%；仍需跟进 {sum(t.get('status') not in ('accepted','cancelled') for t in rows)} 项。")
        lines.extend(['', '成员工作情况'])
        for member in data.get('member_analysis', []):
            lines.extend(['', text(member.get('name')) or '未命名成员', *summary_lines(member['task_details'], member['weekly_totals'])])
    lines.extend(['', '个人总结（根据工作记录整理）' if personal else '团队总结'])
    lines.extend(summary_lines(tasks, counts)[:2])
    blocked = [task for task in tasks if task.get('blocked_reason') and task.get('status') not in ('accepted', 'cancelled')]
    if blocked:
        lines.append('当前需要协调：' + '；'.join(f"{task_name(t)}：{text(t['blocked_reason'])}" for t in blocked) + '。')
    lines.extend(['', '下周安排与改进建议'])
    unfinished = [task for task in tasks if task.get('status') not in ('accepted', 'cancelled', 'draft')]
    if unfinished:
        for task in sorted(unfinished, key=lambda t: (not bool(t.get('blocked_reason')), t.get('due_date') or '9999', t.get('number') or '')):
            suggestion = '先协调解除阻塞，再确认继续推进的时间。' if task.get('blocked_reason') else ('先核对验收反馈，把待验收事项收尾。' if task.get('status') == 'pending_review' else '继续推进，并补充本周进展和下一步安排。')
            lines.append(f"- {task_name(task)}（{progress(task)}）：{suggestion}")
    else:
        lines.append('暂无需要结转的进行中任务，下一步安排以新确认的任务为准。')
    lines.extend('- ' + text(item['action']) for item in data.get('improvements', []) if item.get('code') in ('missing_worklogs', 'efficiency_unavailable', 'unassigned'))
    lines.extend(['', '说明：内容来自固定快照，进度为快照截止时的记录；当前状态不代表历史周末状态。实际投入沿用系统去重口径，日期推算不等同于考勤；缺少记录时不推测已做成果。'])
    return '\n'.join(lines)


def weekly_mail_snapshot(db, note):
    """授权复核与正文渲染必须读取同一版本；旧队列才使用完整去重键。"""
    from sqlalchemy import select
    from task_center.core.errors import AppError
    from task_center.integrations.records import ReportSnapshot
    if note.snapshot_id:
        snapshot = db.get(ReportSnapshot, note.snapshot_id)
    elif note.dedupe_key.startswith('weekly:'):
        key = note.dedupe_key[len('weekly:'):].rsplit(':', 1)[0]
        snapshot = db.scalar(select(ReportSnapshot).where(ReportSnapshot.snapshot_key == key))
    else:
        snapshot = None
    if snapshot is None or snapshot.team_id != note.team_id:
        raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED', '周报快照已不可用或团队范围已变化', 403)
    return snapshot


def queued_weekly_email(db, note):
    """发送前重渲染旧队列；必须先由调用方完成原有收件人/快照授权复核。"""
    if not note.dedupe_key.startswith(('weekly:', 'personal:')):
        return note.body
    snapshot = weekly_mail_snapshot(db, note)
    return render_weekly_email({**snapshot.data, 'week_start': snapshot.week_start, 'cutoff': snapshot.cutoff})
