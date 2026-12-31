"""Word 保留项目式分析正文，Excel 可逐项核对进度、原因和结转。"""
from io import BytesIO
import re

from task_center.i18n import current_locale
from task_center.integrations.stage_english import (english_status, english_title, english_period, english_headings,
                                                    english_progress, localized_report)
from task_center.integrations.reporting import _completion_status, display_time
from task_center.integrations.weekly_contributions import contribution_table
from task_center.integrations.stage_content import headings, period_label, progress_line, report_title


def _xml(value):
    # 粘贴自日志、终端的控制字符不能写入 Office Open XML。
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]', '', str(value or ''))


def _index(number):
    digits = '零一二三四五六七八九'
    if number < 10:
        return digits[number]
    if number >= 100:
        return str(number)
    tens, units = divmod(number, 10)
    return (digits[tens] if tens > 1 else '') + '十' + (digits[units] if units else '')


def document_content(report: dict, locale: str) -> dict:
    english = locale == 'en-US'
    if report['cadence'] == 'daily':
        from task_center.integrations.daily_reporting import daily_content
        content = daily_content(report, english)
    else:
        report = localized_report(report, locale)
        content = dict(report['stage'], title=english_title(report) if english else report_title(report),
                       period=english_period(report) if english else period_label(report),
                       headings=english_headings(report) if english else headings(report))
        if progress_line(report):
            content['progress'] = english_progress(report) if english else progress_line(report)
        if report['cadence']=='weekly':
            content['contributions'] = contribution_table(report,english)
    labels = {'daily': '今日总结', 'weekly': '本周总结', 'monthly': '本月总结'}
    content['summary_label'] = 'Summary' if english else labels[report['cadence']]
    content['empty'] = 'No records.' if english else '暂无相关记录。'
    return content


def build_stage_word(report: dict) -> bytes:
    locale = current_locale.get()
    return word_document(document_content(report, locale), locale == 'en-US')


def word_document(stage: dict, english: bool) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = Cm(2.2)
    section.top_margin = section.bottom_margin = Cm(2)
    for name, size, bold, before, after in (
        ('Normal', 11, False, 0, 5), ('Title', 19, True, 0, 3),
        ('Subtitle', 10, False, 0, 9), ('Heading 1', 14, True, 11, 5), ('Heading 2', 12.5, True, 7, 4),
        ('List Bullet', 11, False, 0, 4), ('List Number', 11, False, 0, 5),
    ):
        style = doc.styles[name]
        font = style.font
        font.name, font.size, font.bold, font.italic = 'Arial', Pt(size), bold, False
        font.color.rgb = RGBColor.from_string('636B76' if name == 'Subtitle' else '15191F')
        fonts = style.element.get_or_add_rPr().rFonts
        for key in ('asciiTheme', 'hAnsiTheme', 'eastAsiaTheme'):
            fonts.attrib.pop(qn('w:' + key), None)
        fonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
        for border in style.element.xpath('./w:pPr/w:pBdr'):
            border.getparent().remove(border)
        fmt = style.paragraph_format
        fmt.space_before, fmt.space_after = Pt(before), Pt(after)
        fmt.line_spacing, fmt.widow_control = Pt(round(size * 1.58)), True
        fmt.keep_with_next = name in ('Title', 'Subtitle', 'Heading 1', 'Heading 2')
        if name.startswith('List'):
            fmt.left_indent, fmt.first_line_indent = Cm(.68), Cm(-.58)
    doc.core_properties.title = _xml(stage['title'])[:255]
    doc.add_heading(_xml(stage['title']), level=0).alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.add_paragraph(_xml(stage['period']), 'Subtitle').alignment = WD_ALIGN_PARAGRAPH.CENTER
    intro = doc.add_paragraph()
    intro.add_run(stage['summary_label'] + '　').bold = True
    intro.add_run(_xml(stage['summary']))
    if stage.get('progress'):
        doc.add_paragraph(stage['progress'], 'Subtitle')
    for key, label in stage['headings'].items():
        doc.add_heading(label, level=1)
        groups = stage['sections'][key]
        if not groups:
            doc.add_paragraph(stage['empty'])
        for index, group in enumerate(groups, 1):
            if key == 'next_plan':
                item = doc.add_paragraph(style='List Number')
                item.add_run(_xml(group['project_name'])).bold = True
                item.add_run('　' + _xml(''.join(group['points'])))
            else:
                doc.add_heading((f'{index}. ' if english else _index(index) + '、') + _xml(group['project_name']), level=2)
                for point in group['points']:
                    doc.add_paragraph(_xml(point), 'List Bullet')
    if roles := stage.get('contributions'):
        doc.add_paragraph(roles['title']).runs[0].bold = True
        table = doc.add_table(rows=0, cols=4)
        table.style = 'Light Shading Accent 1'
        for values in (roles['headings'], *roles['rows']):
            for cell, value in zip(table.add_row().cells, values):
                cell.text = _xml(str(value))
        for name, detail in roles['records']:
            doc.add_paragraph(_xml(f"{roles['headings'][3]} · {name} · {detail}"), 'List Bullet')
        doc.add_paragraph(roles['note'], 'Subtitle')
    note = doc.add_paragraph(stage['note'], 'Subtitle')
    note.paragraph_format.keep_with_next = False
    note.paragraph_format.space_before = Pt(10)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    field = OxmlElement('w:fldSimple')
    field.set(qn('w:instr'), 'PAGE')
    footer._p.append(field)
    output = BytesIO()
    doc.save(output)
    return output.getvalue()


def build_stage_excel(report: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    english = current_locale.get() == 'en-US'
    report = localized_report(report)
    stage = report['stage']
    sheet.title = 'Summary' if english else '报告摘要'
    sheet.append(['Report' if english else '报告', _xml(english_title(report) if english else report_title(report))])
    sheet.append(['Period' if english else '周期', english_period(report) if english else period_label(report)])
    sheet.append(['Summary' if english else '工作总结', _xml(stage['summary'])])
    metric_labels = {'total': 'Tasks in period', 'completed': 'Completed', 'unfinished': 'Unfinished',
                     'progress': 'Completion rate (%)', 'blocked': 'Blocked', 'carryover': 'Carried over',
                     'scheduled': 'Scheduled next period'}
    for key, label in (('total', '本期任务数'), ('completed', '已完成'), ('unfinished', '未完成'),
                       ('progress', '完成率（%）'), ('blocked', '受阻'), ('carryover', '结转'),
                       ('scheduled', '下期已排期')):
        sheet.append([metric_labels[key] if english else label, stage['totals'][key]])
    sheet.append(['Notes' if english else '统计说明', stage['note']])
    sheet.append(['Snapshot ID' if english else '固定快照', report.get('snapshot_id')])
    if report['cadence']=='weekly' and (roles := contribution_table(report,english)):
        sheet.append([])
        sheet.append(roles['headings'])
        for cell in sheet[sheet.max_row]:
            cell.font = Font(color='FFFFFF', bold=True)
            cell.fill = PatternFill('solid', fgColor='173F52')
        for name, *counts in roles['rows']:
            sheet.append([_xml(name),*counts])
        for name, detail in roles['records']:
            sheet.append([roles['headings'][3],_xml(f'{name} · {detail}')])
        sheet.append([roles['title'],roles['note']])
        for column in ('C','D'):
            sheet.column_dimensions[column].width = 19
    for key, label in (english_headings(report) if english else headings(report)).items():
        details = book.create_sheet(label)
        details.append(['Project', 'ID', 'Task', 'Assignee', 'Status', 'Progress (%)', 'Reason unfinished',
                        'Planned start', 'Due date', 'Completed at', 'Source',
                        'Next period' if key == 'next_plan' else 'Summary'] if english else ['项目', '编号', '任务', '执行人', '状态', '进度（%）', '未完成原因', '计划开始', '计划完成',
                        '实际完成', '计划来源', '下期安排' if key == 'next_plan' else '工作摘要'])
        for group in stage['sections'][key]:
            sheet.append([_xml(label + '　' + group['project_name']), _xml('\n'.join(group['points']))])
        show_recorded = any(row.get('recorded_by_self') for row in stage[key])
        if show_recorded:
            details.cell(1, 13, 'Logged at' if english else '登记时间')
        for task in stage[key]:
            sources = {'scheduled': 'Scheduled', 'carryover': 'Carryover'} if english else {'scheduled': '已排期', 'carryover': '本期结转'}
            source = sources.get(task['plan_kind'], '')
            details.append([_xml(task['project_name']), _xml(task['number']), _xml(task['title']),
                            _xml(task['assignee_name']), (english_status if english else _completion_status)(task), task['progress'],
                            _xml(task['reason']), task['start_date'], task['due_date'], display_time(task['completed_at']),
                            source,
                            _xml(task['plan'] if key == 'next_plan' else task['summary'])])
            if show_recorded and task.get('recorded_at'):
                details.cell(details.max_row, 13, display_time(task['recorded_at']))
        if show_recorded:
            details.column_dimensions['E'].width = 34
            details.column_dimensions['M'].width = 23
    for tab in book:
        tab.freeze_panes = 'A2'
        if tab != sheet:
            tab.auto_filter.ref = tab.dimensions
        widths = (28, 98) if tab == sheet else (23, 20, 42, 15, 14, 13, 36, 16, 16, 23, 18, 18, 15, 68)
        for index, width in enumerate(widths, 1):
            letter = get_column_letter(index)
            if letter not in tab.column_dimensions:
                tab.column_dimensions[letter].width = width
        for row in tab:
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = 's'
                cell.alignment = Alignment(vertical='top', wrap_text=True)
                if cell.row == 1:
                    cell.font = Font(color='FFFFFF', bold=True)
                    cell.fill = PatternFill('solid', fgColor='173F52')
    output = BytesIO()
    book.save(output)
    return output.getvalue()
