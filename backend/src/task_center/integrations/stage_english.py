"""从已授权的阶段快照生成英文视图。保留原始任务、交付说明和历史月报摘录。"""
from datetime import date, timedelta

from task_center.i18n import current_locale
from task_center.integrations.reporting import display_time
from task_center.integrations.stage_content import _work

STATUSES = {'accepted': 'Completed', 'in_progress': 'In progress',
            'pending_review': 'In review', 'todo': 'To do'}


def english_status(row: dict) -> str:
    if row.get('recorded_by_self'):
        return 'Self-recorded, not reviewed'
    return STATUSES.get(row['status'], row['status'])


def _english_task(row: dict) -> dict:
    title = row['title']
    reason = row['reason']
    if not row['blocked_reason']:
        reason = {'未记录未完成原因': 'No reason recorded', '已送验，等待验收': 'Awaiting review',
                  '验收退回，本版未含原因': 'Returned for changes without a recorded reason'}.get(reason, reason)
        if reason.startswith('验收退回，'):
            reason = 'Returned for changes: ' + reason.split('，', 1)[1]
    progress = '' if row['progress'] is None else f" ({row['progress']}%)"
    summary = f"{title} — {english_status(row)}{progress}"
    if reason:
        summary += '. ' + reason
    # 历史月报只保留合成后的证据短句，不能对用户提供的工作说明做字符串替换。
    if row['summary'] and row['summary'] != _work(row, ''):
        summary += ' · ' + row['summary']
    plan = ''
    if row['plan_kind'] == 'scheduled':
        plan = f"{title} — scheduled to start {row['start_date']}" if row['start_date'] else f"{title} — due {row['due_date']}"
    elif row['plan_kind']:
        plan = ('Follow up on review: ' if row['status'] == 'pending_review' else 'Continue: ') + title
        if row['blocked_reason']:
            plan += ' · Blocked: ' + row['blocked_reason']
    return dict(row, reason=reason, summary=summary, plan=plan)


def localized_report(report: dict, locale: str | None = None) -> dict:
    """仅替换对外展示字段，不向 SQLAlchemy 的 JSON 列写入翻译结果。"""
    if (current_locale.get() if locale is None else locale) != 'en-US' or 'stage' not in report:
        return report
    source = report['stage']
    stage = dict(source, sections={})
    for key in ('completed', 'unfinished', 'next_plan'):
        rows = {row['id']: _english_task(row) for row in source[key]}
        stage[key] = list(rows.values())
        field = 'plan' if key == 'next_plan' else 'summary'
        stage['sections'][key] = []
        for group in source['sections'][key]:
            items = [rows[tid] for tid in group['task_ids']]
            points = [row[field] for row in items]
            recorded = sum(bool(row.get('recorded_by_self')) for row in items)
            if recorded:
                points.insert(0, f'Completed {len(items)} tasks. Self-recorded, not reviewed: {recorded}.')
            stage['sections'][key].append(dict(group, points=points))
    counts = stage['totals']
    lines = [f"Completed {counts['completed']} of {counts['total']} tasks."]
    if stage['completed']:
        lines.append('Completed work: ' + ', '.join(
            t['title'] + (' (Self-recorded, not reviewed)' if t.get('recorded_by_self') else '')
            for t in stage['completed'][:3]) + '.')
    blocked = next((row for row in stage['unfinished'] if row['blocked_reason']), None)
    if blocked:
        lines.append(f"Blocked: {blocked['title']} — {blocked['blocked_reason']}.")
    elif stage['unfinished']:
        lines.append('Follow up: ' + stage['unfinished'][0]['title'] + '.')
    scheduled = next((row for row in stage['next_plan'] if row['plan_kind'] == 'scheduled'), None)
    if scheduled:
        lines.append('Next: ' + scheduled['plan'] + '.')
    stage['summary'] = ' '.join(lines)
    note = 'Completion dates use Beijing time. Progress and reasons reflect the report cutoff. Plans include carryovers and scheduled work.'
    if report.get('subject_user_id') and report.get('cadence') == 'weekly':
        if report.get('execution_scope'):
            note += ' Monday to Sunday. Includes execution or recorded work. Ownership or review alone does not qualify.'
        elif report.get('snapshot'):
            note += ' This historical version may include tasks you only owned or reviewed.'
    if display_time(report.get('cutoff'))[:10] >= report['end']:
        note += ' Open tasks reflect generation time. The earlier end-of-period state cannot be reconstructed.'
    stage['note'] = note
    return dict(report, stage=stage)


def english_title(report: dict) -> str:
    personal = report.get('report_type') == 'personal'
    name = report.get('subject_user_name') if personal else report.get('team_name')
    period = 'Monthly' if report['cadence'] == 'monthly' else 'Weekly'
    return f"{name or ('Personal' if personal else 'Team')} · {period} report"


def english_period(report: dict) -> str:
    last_day = date.fromisoformat(report['end']) - timedelta(days=1)
    return f"{report['start']} – {last_day}    As of {display_time(report.get('cutoff'))} (Beijing time)"


def english_headings(report: dict) -> dict[str, str]:
    period = 'month' if report['cadence'] == 'monthly' else 'week'
    return {'completed': f'Completed this {period}', 'unfinished': 'Unfinished work and reasons',
            'next_plan': f'Next {period}’s plan'}


def english_progress(report: dict) -> str:
    counts = report['stage']['totals']
    return f"Completed {counts['completed']} · Unfinished {counts['unfinished']} · Completion rate {counts['progress']:g}%"


def english_stage_email(report: dict) -> str:
    from task_center.integrations.stage_content import compose_stage
    from task_center.integrations.stage_reporting import period_bounds

    if report['cadence'] == 'weekly':
        report = dict(report)
        report['start'], report['end'], report['next_end'] = period_bounds('weekly', report['week_start'])
        if 'stage' not in report:
            report['stage'] = compose_stage(report)
    stage = localized_report(report, 'en-US')['stage']
    lines = [english_title(report), english_period(report), '', 'Summary', stage['summary'], english_progress(report)]
    for key, label in english_headings(report).items():
        lines.extend(['', label])
        for index, group in enumerate(stage['sections'][key], 1):
            lines.append(f"{index}. {group['project_name']}")
            lines.extend('• ' + point for point in group['points'])
        if not stage['sections'][key]:
            lines.append('No records.')
    if report['cadence']=='weekly':
        from task_center.integrations.weekly_contributions import contribution_table, contribution_lines
        lines.extend(['',*contribution_lines(contribution_table(report,True))])
    return '\n'.join([*lines, '', stage['note']])
