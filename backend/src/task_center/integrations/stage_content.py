"""从同一份已授权的快照或预览提炼正文，不访问动态任务、外部模型或附件。"""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import re

from task_center.models import ARCHIVED_DELIVERY
from task_center.integrations.reporting import _task_brief, display_time, effective_completion_time, in_period

_ACTION = re.compile(r'^(补充|补齐|修复|调整|完善|核对|排查|整理|编写|完成|优化|新增|开发|实现|更新|梳理|统一|改造|验证|清理|对接|发布|升级|解决|测试|修改|设计|搭建|支持)(.{3,})$')
_MISSING_REASON = '未记录未完成原因'


def _subject(title):
    """区分动作和名词短语，避免在“排查…”等标题前再次加“启动、推进”。"""
    match = _ACTION.match(title)
    return match.groups() if match else ('', title)


def _recorded(value, report):
    if not in_period(value, report['start'], report['end']):
        return False
    cutoff = report.get('cutoff')
    if not cutoff:
        return True
    if len(str(value)) == 10:
        return value <= display_time(cutoff)[:10]
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        limit = datetime.fromisoformat(cutoff.replace('Z', '+00:00'))
        return stamp.replace(tzinfo=stamp.tzinfo or timezone.utc) <= limit.replace(tzinfo=limit.tzinfo or timezone.utc)
    except (TypeError, ValueError):
        return False


def _brief(value, limit=72):
    """只选取记录中的短句，不把任务要求推测为交付结果。"""
    if not isinstance(value, str):
        return ''
    value = re.sub(r'https?://\S+', '', value)
    value = re.sub(r'^\s*(?:[-*#•]+\s*|(?:交付说明|工作记录|进度说明|进度更新)[：:]\s*)+', '', value)
    text = re.split(r'[。！？\r\n]', value, maxsplit=1)[0]
    text = ' '.join(text.replace('**', '').split()).strip('，,。；; ')
    if len(text) > limit:
        last = max(text.rfind(c, 0, limit) for c in '，,；;')
        text = text[:last] if last > limit // 2 else text[:limit - 1] + '…'
    return text


def _evidence(task, logs, report):
    subject = report.get('subject_user_id')
    delivered = [d for d in task.get('deliveries', []) if _recorded(d.get('created_at'), report)
                 and (not subject or d.get('created_by', subject) == subject)]
    events = [e for e in task.get('events', []) if _recorded(e.get('created_at'), report)
              and (not subject or e.get('actor_id', subject) == subject)]
    delivered.sort(key=lambda d: (d.get('version') or 0, d['created_at']), reverse=True)
    events.sort(key=lambda e: e['created_at'], reverse=True)
    records = [d.get('summary') for d in delivered if d.get('summary') != ARCHIVED_DELIVERY]
    records.extend((e.get('details') or {}).get('note') for e in events if e.get('action') == 'progress')
    records.extend(w.get('note') for w in sorted(logs, key=lambda w: w['work_date'], reverse=True))
    return evidence_excerpt(_task_brief(task.get('title')), records)


def evidence_excerpt(title, records):
    for value in records:
        # “已完成。”等简短开场不应把后面的实际交付说明挤掉。
        if not isinstance(value, str):
            continue
        for sentence in re.split(r'[。！？\r\n]', value):
            fact = _brief(sentence)
            if fact and fact not in (title, '完成', '已完成', '已提交', '完成任务', '已处理', '无'):
                return fact
    return ''


def _reason(task):
    if (task.get('blocked_reason') or '').strip():
        return task['blocked_reason'].strip()
    if task.get('status') == 'pending_review':
        return '已送验，等待验收'
    if task.get('returned_for_changes'):
        review = max((e for e in task.get('events', []) if e.get('action') in ('reject','return_accepted')),
                     key=lambda e: e.get('created_at', ''), default={})
        reason = task.get('return_reason') or (review.get('details') or {}).get('reason')
        return f'验收退回，{reason.strip()}' if isinstance(reason, str) and reason.strip() else '验收退回，本版未含原因'
    return _MISSING_REASON


def _work(row, fact):
    title = _task_brief(row['title'])
    verb, topic = _subject(title)
    if row['status'] == 'accepted':
        # 成果本身已交代对象时直接保留原句，避免逐句重复标题和“已完成”。
        if fact.startswith(('现在', '可以', '已在')) and topic not in fact:
            return f'{topic}{fact}。'
        terms = (title[i:i + 2] for i in range(len(title) - 1))
        if title in fact or (len(fact) >= 10 and any(term in fact for term in terms)):
            return fact + '。'
        if fact.startswith(('新增', '补充', '支持', '完善', '增加', '补齐', '接入', '移除', '改为', '已')):
            return f'{topic}{fact}。'
        if fact:
            return f'{topic}已完成，{fact}。'
        return (f'{verb}了{topic}' if verb else f'{title}已完成') + '。'
    if row['status'] == 'pending_review':
        text = topic + '已送验'
    elif row['progress'] is None:
        text = title + '尚未登记进度'
    elif not row['progress'] and row['status'] == 'todo':
        text = '尚未开始' + title if verb else title + '尚未开始'
    else:
        text = f'{topic}当前进度 {row["progress"]}%'
    if fact and fact not in text:
        text += '，' + fact
    if row['status'] == 'pending_review' and not row['blocked_reason']:
        return text + '，等待验收。'
    reason = _brief(row['reason'], 64)
    if reason != _MISSING_REASON and reason not in text:
        text += '，' + reason
    return text + '。'


def _plan(row):
    title = _task_brief(row['title'])
    verb, topic = _subject(title)
    if row['plan_kind'] == 'scheduled':
        day = date.fromisoformat(row['start_date'] or row['due_date'])
        when = ('起' if verb else '启动') if row['start_date'] else ('前' if verb else '前完成')
        return f'{day.month} 月 {day.day} 日{when}{title}。'
    if row['status'] == 'pending_review':
        return f'跟进{topic}的验收结果。'
    action = '继续' + ('' if verb else '推进') + title
    if row['blocked_reason']:
        pending = _brief(row['blocked_reason'], 42)
        if pending.startswith('等待') and len(pending) > 2:
            condition = pending[2:]
            if condition.endswith(('窗口', '时间', '日期', '排期')):
                condition += '确定'
            return f'待{condition}后，{action}。'
        return f'解除阻塞后，{action}。'
    if row['status'] == 'todo' and not row['progress']:
        return title + '。' if verb else f'跟进{title}的启动安排。'
    return action + '。'


def _project_points(items, section):
    key = 'plan' if section == 'next_plan' else 'summary'
    focused = list(dict.fromkeys(t[key] for t in items))
    if section == 'completed':
        # 只有标题的已验收工作合并叙述，把有交付证据的工作放在前面。
        plain = [t for t in items if t['summary'] == _work(t, '')]
        if len(plain) > 1:
            plain_points = {t['summary'] for t in plain}
            focused = [point for point in focused if point not in plain_points]
            extra = f'等 {len(plain)} 项工作' if len(plain) > 3 else ''
            focused.append('，'.join(t['summary'].rstrip('。') for t in plain[:3]) + extra + '。')
    if section == 'unfinished' or len(focused) <= 4:
        return focused
    # 归并同一项目下的其余事项。逐项原文和证据仍可在页面明细、Excel 中查阅。
    names = list(dict.fromkeys(_task_brief(t['title']) for t in items if t[key] not in focused[:3]))
    more = '、'.join(names[:3]) + (f'等 {len(names)} 项工作' if len(names) > 3 else '')
    return [*focused[:3], ('还完成了' if section == 'completed' else '另需跟进') + more + '。']


def _group(tasks, section):
    groups = defaultdict(list)
    for row in tasks:
        groups[row['project_id']].append(row)
    return [dict(project_id=pid, project_name=items[0]['project_name'], points=_project_points(items, section),
                 task_ids=[row['id'] for row in items])
            for pid, items in sorted(groups.items(), key=lambda item: (-len(item[1]), item[1][0]['project_name']))]


def _summary(stage, monthly):
    done, open_tasks, plans = (stage[k] for k in ('completed', 'unfinished', 'next_plan'))
    current, following = ('本月', '下月') if monthly else ('本周', '下周')
    lines = []
    if done:
        projects = stage['sections']['completed']
        for index, project in enumerate(projects[:2]):
            rows = [t for t in done if t['project_id'] == project['project_id']]
            topics = []
            for task in rows[:2 if not index else 1]:
                verb, topic = _subject(_task_brief(task['title']))
                topics.append((verb or '完成') + '了' + topic)
            name = _brief(project['project_name'], 18)
            intro = (current + '在' + name if len(projects) > 1 else current) if not index else name + '方面，'
            lines.append(intro + '，'.join(dict.fromkeys(topics)) + '。')
    elif not open_tasks:
        lines.append(f'{current}暂无已完成或仍需跟进的任务记录。')
    blocked = next((t for t in open_tasks if t['blocked_reason']), None)
    if blocked:
        _, topic = _subject(_task_brief(blocked['title']))
        progress = f'已推进至 {blocked["progress"]}%，' if blocked['progress'] else ''
        lines.append(f'{topic}{progress}目前受阻，{_brief(blocked["blocked_reason"], 42)}。')
    elif open_tasks:
        item = open_tasks[0]
        prefix = '' if done else current
        if item['status'] == 'pending_review':
            lines.append(f'{prefix}{_task_brief(item["title"])}已送验，等待验收。')
        else:
            progress = f'，当前进度 {item["progress"]}%' if item['progress'] is not None else ''
            lines.append(f'{prefix}仍需跟进{_task_brief(item["title"])}{progress}。')
    scheduled = next((t for t in plans if t['plan_kind'] == 'scheduled'), None)
    if scheduled:
        verb, topic = _subject(_task_brief(scheduled['title']))
        action = verb or ('启动' if scheduled['start_date'] else '完成')
        lines.append(f'{following}计划{action}{topic}。')
    return ''.join(lines)


def compose_stage(report: dict) -> dict:
    """只以时间证据归属本期，状态和进度保留快照时的事实。"""
    start, end, next_end = report['start'], report['end'], report['next_end']
    work = defaultdict(list)
    subject = report.get('subject_user_id')
    for log in report.get('worklogs', []):
        if (not subject or log.get('user_id') == subject) and _recorded(log.get('work_date'), report):
            work[log['task_id']].append(log)
    done, unfinished, scheduled = [], [], []
    for task in report.get('tasks', []):
        status = task.get('status')
        if status not in ('todo', 'in_progress', 'pending_review', 'accepted') or task.get('project_status') == 'paused':
            continue
        logs = work[task['id']]
        completion = effective_completion_time(task) if status == 'accepted' else None
        plan_kind = None
        if status == 'accepted':
            if not _recorded(completion, report):
                continue
            target = done
        else:
            actual = bool(logs) or in_period(task.get('actual_start_at'), None, end)
            start_date = task.get('start_date')
            due = task.get('due_date')
            if not actual and (start_date or (status == 'todo' and not task.get('progress') and due)):
                first = start_date or due
                if first >= end:
                    if not in_period(first, end, next_end):
                        continue
                    plan_kind = 'scheduled'
            if plan_kind == 'scheduled':
                target = scheduled
            else:
                if not actual and not any(in_period(task.get(k), None, end) for k in ('created_at', 'start_date', 'due_date')):
                    continue
                plan_kind = 'carryover'
                target = unfinished
        value = task.get('progress')
        progress = value if type(value) in (int, float) and 0 <= value <= 100 else None
        row = dict(id=task['id'], number=task.get('number') or '', title=task.get('title') or task.get('number') or '',
                   project_id=task.get('project_id') or '', project_name=task.get('project_name') or '未记录项目',
                   assignee_name=task.get('assignee_name') or '未分配', status=status,
                   progress=100 if completion else progress, reason=_reason(task) if target is unfinished else '',
                   blocked_reason=(task.get('blocked_reason') or '').strip() if target is unfinished else '',
                   plan_kind=plan_kind, start_date=task.get('start_date'), due_date=task.get('due_date'),
                   completed_at=completion, actual_minutes=sum(w.get('minutes') or 0 for w in logs),
                   planned_minutes=task.get('period_planned_minutes') or 0)
        row['summary'] = _work(row, _evidence(task, logs, report)) if target is not scheduled else ''
        row['plan'] = _plan(row) if plan_kind else ''
        target.append(row)
    done.sort(key=lambda t: (display_time(t['completed_at']), t['number']), reverse=True)
    unfinished.sort(key=lambda t: (not t['blocked_reason'], t['due_date'] or '9999', t['number']))
    scheduled.sort(key=lambda t: (t['start_date'] or t['due_date'], t['number']))
    current = done + unfinished
    totals = dict(total=len(current), completed=len(done), unfinished=len(unfinished),
                  progress=round(100 * len(done) / len(current), 1) if current else 0,
                  blocked=sum(bool(t['blocked_reason']) for t in unfinished),
                  carryover=len(unfinished), scheduled=len(scheduled),
                  actual_minutes=sum(t['actual_minutes'] for t in current),
                  planned_minutes=sum(t['planned_minutes'] for t in current))
    stage = dict(completed=done, unfinished=unfinished, next_plan=unfinished + scheduled, totals=totals)
    stage['sections'] = {k: _group(stage[k], k) for k in ('completed', 'unfinished', 'next_plan')}
    stage['summary'] = _summary(stage, report.get('cadence') == 'monthly')
    stage['note'] = ('完成时间按北京时间统计。进度和原因以报告截止时的记录为准。'
                     '下期计划包括本期结转和已排期工作。')
    if subject and report.get('cadence') == 'weekly':
        if report.get('execution_scope'):
            stage['note'] = '自然周为周一至周日。仅统计本人执行、共同执行或当周有实际执行记录的任务，仅负责或验收的任务不计入。' + stage['note']
        elif report.get('snapshot'):
            stage['note'] = '该历史版本可能包含仅负责或验收的任务。' + stage['note']
    missing = sum(t['reason'] == _MISSING_REASON for t in unfinished)
    if missing:
        stage['note'] = f'有 {missing} 项工作尚未填写未完成原因，正文仅列出已登记的进度。' + stage['note']
    if display_time(report.get('cutoff'))[:10] >= end:
        stage['note'] += '历史回溯只列出截至报告生成时仍未完成的任务，无法还原当期期末状态。'
    return stage


def headings(report: dict) -> dict[str, str]:
    monthly = report.get('cadence') == 'monthly'
    return {'completed': '本月完成工作' if monthly else '本周完成工作',
            'unfinished': '未完成工作与原因', 'next_plan': '下月工作计划' if monthly else '下周工作计划'}


def report_title(report: dict) -> str:
    name = report.get('team_name') or '团队'
    if report.get('report_type') == 'personal':
        name = (report.get('subject_user_name') or '我') + '的'
    elif not name.endswith('团队'):
        name += '团队'
    return name + ('月报' if report.get('cadence') == 'monthly' else '周报')


def progress_line(report: dict) -> str:
    counts = report['stage']['totals']
    if not counts['total']:
        return ''
    return (f"已完成 {counts['completed']} 项　未完成 {counts['unfinished']} 项　"
            f"完成率 {counts['progress']:g}%")


def period_label(report: dict) -> str:
    last_day = date.fromisoformat(report['end']) - timedelta(days=1)
    return f"{report['start']} 至 {last_day}    北京时间截至 {display_time(report.get('cutoff'))}"


def stage_text(report: dict) -> str:
    stage = report['stage']
    label = '个人' if report.get('report_type') == 'personal' else '团队'
    lines = [report_title(report), period_label(report), '', label + '总结', stage['summary']]
    if progress_line(report):
        lines.append(progress_line(report))
    for key, title in headings(report).items():
        lines.extend(['', title])
        for i, group in enumerate(stage['sections'][key], 1):
            lines.append(f"{i}. {group['project_name']}")
            lines.extend('• ' + point for point in group['points'])
        if not stage['sections'][key]:
            lines.append('暂无相关记录。')
    return '\n'.join([*lines, '', stage['note']])
