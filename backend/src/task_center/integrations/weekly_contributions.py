"""仅从已授权的周报快照整理输出行，不读取当前任务、成员或代录证据。"""
from task_center.integrations.reporting import enrich_weekly_report


def _text(value):
    return ' '.join(str(value or '').split())


def contribution_table(report, english=False, *, enriched=False):
    if report.get('cadence','weekly') != 'weekly' or not report.get('week_start'):
        return None
    if not enriched:
        # 与周报正文使用相同的本期任务范围，个人纯代录条目由快照单独保存。
        stage = report.get('stage')
        if stage:
            included = {t['id'] for group in ('completed','unfinished') for t in stage[group]}
            report = dict(report,tasks=[t for t in report.get('tasks',[]) if t['id'] in included])
        report = enrich_weekly_report(report)
    headings = (['Member','Primary completions','Participated','Recorded only'] if english else
                ['成员','主办完成','共同参与','仅代录'])
    rows, records = [], []
    legacy = report.get('legacy_attribution',False)
    for member in report.get('member_analysis',[]):
        counts = member.get('contribution_counts')
        if not counts:
            legacy = True
            continue
        name = _text(member.get('name')) or ('Unnamed member' if english else '未命名成员')
        rows.append([name,counts['primary'],counts['participant'],counts['record_only']])
        for task in member.get('recorded_tasks',[]):
            label = ' '.join(filter(None, (_text(task.get('number')),_text(task.get('title')))))
            if label:
                records.append([name,label])
    note = ('Recorded-only tasks are excluded from execution totals. A shared task counts once for the team.'
            if english else '仅代录不计执行成果。多人参与的任务在团队合计中只计一次。')
    if legacy:
        note += (' Older deliveries did not distinguish recording from participation.' if english else
                 '旧交付未区分代录和本人参与，沿用原记录。')
    return dict(title='Weekly contributions' if english else '本周完成任务归属',
                headings=headings,rows=rows,records=records,note=note)


def contribution_lines(table):
    if not table:
        return []
    labels = table['headings']
    lines = [table['title']]
    for name, *counts in table['rows']:
        lines.append(' · '.join([name, *(f'{key} {value}' for key,value in zip(labels[1:],counts))]))
    lines.extend(f"{labels[3]} · {name} · {task}" for name,task in table['records'])
    return [*lines,table['note']]
