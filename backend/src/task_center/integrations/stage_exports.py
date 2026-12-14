"""Word 保留项目式分析正文，Excel 可逐项核对进度、原因和结转。"""
from io import BytesIO
import re

from task_center.integrations.reporting import STATUS_NAMES, display_time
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


def build_stage_word(report: dict) -> bytes:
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
    stage = report['stage']
    doc.core_properties.title = _xml(report_title(report))
    doc.add_heading(doc.core_properties.title, level=0).alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.add_paragraph(period_label(report), 'Subtitle').alignment = WD_ALIGN_PARAGRAPH.CENTER
    intro = doc.add_paragraph()
    intro.add_run('本月总结　' if report['cadence'] == 'monthly' else '本周总结　').bold = True
    intro.add_run(_xml(stage['summary']))
    if progress_line(report):
        doc.add_paragraph(progress_line(report), 'Subtitle')
    for key, label in headings(report).items():
        doc.add_heading(label, level=1)
        groups = stage['sections'][key]
        if not groups:
            doc.add_paragraph('暂无相关记录。')
        for index, group in enumerate(groups, 1):
            if key == 'next_plan':
                item = doc.add_paragraph(style='List Number')
                item.add_run(_xml(group['project_name'])).bold = True
                item.add_run('　' + _xml(''.join(group['points'])))
            else:
                doc.add_heading(_index(index) + '、' + _xml(group['project_name']), level=2)
                for point in group['points']:
                    doc.add_paragraph(_xml(point), 'List Bullet')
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
    sheet.title = '报告摘要'
    stage = report['stage']
    sheet.append(['报告', _xml(report_title(report))])
    sheet.append(['周期', period_label(report)])
    sheet.append(['工作总结', _xml(stage['summary'])])
    for key, label in (('total', '本期任务数'), ('completed', '已完成'), ('unfinished', '未完成'),
                       ('progress', '完成率（%）'), ('blocked', '受阻'), ('carryover', '结转'),
                       ('scheduled', '下期已排期'), ('planned_minutes', '本期计划分钟'), ('actual_minutes', '本期实际分钟')):
        sheet.append([label, stage['totals'][key]])
    sheet.append(['统计说明', stage['note']])
    sheet.append(['固定快照', report.get('snapshot_id')])
    for key, label in headings(report).items():
        details = book.create_sheet(label)
        details.append(['项目', '编号', '任务', '执行人', '状态', '进度（%）', '未完成原因', '计划开始', '计划完成',
                        '实际完成', '本期计划分钟', '本期实际分钟', '计划来源', '下期安排' if key == 'next_plan' else '工作摘要'])
        for group in stage['sections'][key]:
            sheet.append([_xml(label + '　' + group['project_name']), _xml('\n'.join(group['points']))])
        for task in stage[key]:
            source = {'scheduled': '已排期', 'carryover': '本期结转'}.get(task['plan_kind'], '')
            details.append([_xml(task['project_name']), _xml(task['number']), _xml(task['title']),
                            _xml(task['assignee_name']), STATUS_NAMES.get(task['status']), task['progress'],
                            _xml(task['reason']), task['start_date'], task['due_date'], display_time(task['completed_at']),
                            task['planned_minutes'], task['actual_minutes'], source,
                            _xml(task['plan'] if key == 'next_plan' else task['summary'])])
    for tab in book:
        tab.freeze_panes = 'A2'
        if tab != sheet:
            tab.auto_filter.ref = tab.dimensions
        widths = (28, 98) if tab == sheet else (23, 20, 42, 15, 14, 13, 36, 16, 16, 23, 18, 18, 15, 68)
        for index, width in enumerate(widths, 1):
            tab.column_dimensions[get_column_letter(index)].width = width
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
