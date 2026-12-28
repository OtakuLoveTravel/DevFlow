"""即时生成受控下载，不留服务端文件。"""
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document
from docx.shared import Pt, RGBColor, Inches
from docx.oxml.ns import qn
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment


def local_time(value):
    if not value or len(value) <= 10:
        return value or ''
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=UTC)
    return instant.astimezone(ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M:%S')


def _sections(report, english, names):
    """每个任务只出现在一个分段里。历史送验和原始事件保留在附录。"""
    cadence = report.get('cadence', 'week')
    def tr(zh, en):
        return en if english else zh
    done = {'week':tr('本周完成','Completed this week'), 'month':tr('本月完成','Completed this month'),
            'day':tr('当天完成','Completed that day')}[cadence]
    groups = [(heading, []) for heading in (done, tr('当前进度','In progress'),
              tr('接下来要做','Up next'), tr('需要帮助','Needs help'), tr('待核对','Needs verification'))]
    for task in report['items']:
        status, risk = task['status'], task.get('risk')
        accepted = status == 'accepted' and task.get('accepted_at')
        personal = task.get('recorded_by_self')
        bucket = 4 if status == 'unknown' else 0 if accepted or personal else 3 if risk else 2 if status == 'todo' else 1
        if personal:
            status_line = tr('本人补录，未经评审', 'Self-recorded, not reviewed') + ' ' + task['completed_at']
        elif accepted:
            status_line = tr('验收通过', 'Accepted') + ' ' + local_time(accepted)[:10]
        elif status == 'in_progress' and task.get('progress') is not None:
            status_line = tr('已完成 ', 'Progress ') + str(task['progress']) + '%'
        elif status == 'in_progress':
            status_line = tr('进行中，进度比例未记录','In progress, percentage not recorded')
        elif status == 'unknown':
            status_line = tr('缺少记录，请核对期末状态','Not enough records to verify the closing status')
        elif status == 'pending_review':
            status_line = tr('已送验，等待验收', 'Submitted for review')
        else:
            status_line = names.get(status, status)
        notes = [status_line]
        if risk and risk != status:
            notes.append(task.get('blocked_reason') or names.get(risk,risk))
        if status != 'accepted':
            if task.get('due_date'):
                notes.append(tr('截止 ', 'Due ') + task['due_date'])
            commits = sum(fact['kind'] == 'git' for fact in task['evidence'])
            if commits:
                notes.append(str(commits) + tr(' 次代码提交',' commit' if commits == 1 else ' commits'))
            check = max((fact for fact in task['evidence'] if fact['kind']=='ci' and fact.get('outcome')),
                        key=lambda fact: local_time(fact['at']), default=None)
            if check:
                notes.append(tr('最近一次自动检查', 'Latest check ') + names.get(check['outcome'],check['outcome']))
            if task.get('next_step') == 'unblock':
                notes.append(tr('协调解决阻塞','Resolve the blocker'))
            elif task.get('next_step') == 'resume':
                notes.append(tr('确认何时恢复','Agree on a restart date'))
            elif risk == 'overdue' and status != 'pending_review':
                notes.append(tr('跟进交付时间','Check the delivery date'))
            elif status == 'todo':
                notes.append(tr('安排开始时间','Set a start date'))
            elif task['missing'] and not risk and status != 'unknown':
                notes.append(tr('本期暂无工作记录','No recorded activity this period'))
        groups[bucket][1].append((task['title'], '，'.join(notes) if not english else ', '.join(notes)))
    visible = [(name, items) for name, items in groups if items]
    return visible or [(tr('这段时间没有可以汇报的任务。', 'No tasks to report for this period.'), [])]


def _document(out, title, period, sections, sources, rows):
    doc = Document()
    section = doc.sections[0]
    section.left_margin = section.right_margin = Inches(1)
    for name, size in [('Normal',12),('Title',18),('Heading 1',15),('Heading 2',12),('Caption',10)]:
        style = doc.styles[name]
        style.font.name = 'Times New Roman'
        style.font.color.rgb = RGBColor.from_string('363F3C' if name=='Caption' else '111A18')
        style.font.size = Pt(size)
        style.font.italic = False
        fonts = style.element.get_or_add_rPr().rFonts
        for attr in ('asciiTheme','eastAsiaTheme','hAnsiTheme'):
            fonts.attrib.pop(qn('w:'+attr),None)
        fonts.set(qn('w:eastAsia'), '宋体' if name in ('Normal','Caption') else '黑体')
        style.paragraph_format.space_after = Pt(6)
        style.paragraph_format.line_spacing = 1.1
    for border in doc.styles['Title'].element.xpath('./w:pPr/w:pBdr/w:bottom'):
        border.set(qn('w:val'),'nil')
    doc.core_properties.title = title
    doc.add_heading(title,0)
    doc.add_paragraph(period + '  (UTC+8)', style='Caption')
    for heading, items in sections:
        doc.add_heading(heading,1)
        for subject, details in items:
            line = doc.add_paragraph()
            line.paragraph_format.keep_together = True
            line.add_run(subject).bold = True
            line.add_run('    ' + details)
    if rows:
        doc.add_heading(sources,1).paragraph_format.page_break_before = True
        for row in rows:
            doc.add_heading(row[1] + '  (' + row[0] + ')',2)
            doc.add_paragraph('    '.join(dict.fromkeys(value for value in row[2:5] if value)))
            for event in row[-1].splitlines():
                doc.add_paragraph(event,style='Caption')
    doc.save(out)


def export(report, fmt, english=False):
    last_day = date.fromisoformat(report['end_exclusive']) - timedelta(days=1)
    period = report['start'] if str(last_day)==report['start'] else f"{report['start']} – {last_day}"
    cadence = report.get('cadence','week')
    if english:
        title = ('Team ' if report.get('team') else 'Personal ') + {'day':'daily','week':'weekly','month':'monthly'}[cadence] + ' report'
    else:
        title = ('团队' if report.get('team') else '个人') + {'day':'日报','week':'周报','month':'月报'}[cadence]
    sources = 'Work records' if english else '工作记录'
    headers = ('Task','Title','Status','Accepted','Risk','Next','Evidence') if english else (
        '任务号','标题','期内状态','通过时间','风险','下一步','证据')
    labels = dict(in_progress='In progress', pending_review='Pending review', todo='To do',
                  submitted='Submitted', accepted='Accepted', risks='Risks', next='Next steps') if english else dict(todo='待开始',in_progress='进行中',pending_review='待验收',accepted='已通过',
        paused='暂停',done='完成',resume='恢复',unblock='排障',review='验收',blocked='阻塞',overdue='逾期',
        submitted='已送验',risks='风险',next='下一步',**{'continue':'推进'})
    if english:
        labels.update(unknown='Unknown',verify='Verify status',paused='Paused',done='Done',resume='Resume',unblock='Unblock',review='Review',
                      blocked='Blocked',overdue='Overdue',succeeded='Succeeded',failed='Failed',**{'continue':'Continue'})
    else:
        labels.update(unknown='状态未记录',verify='核对状态',succeeded='成功',failed='失败')
    sections = _sections(report, english, labels)
    proof_labels = {} if english else dict(git='提交',merge='合并请求',review='审查',ci='持续集成',build='构建',
        deploy='部署',document='文档',ai='智能体成果',test='测试',case='案例引用',block='阻塞',unblock='解除阻塞',
        intervention='人工介入',start='开始',progress='更新进度',submit='送验',accept='验收通过',
        reject='退回',return_accepted='验收后退回',failed='失败',succeeded='成功',manual='手动')
    def proof_line(fact):
        pieces = [local_time(fact['at'])]
        for field in ('kind', 'outcome', 'source'):
            if fact.get(field):
                pieces.append(proof_labels.get(fact[field], fact[field]))
        if fact.get('version') is not None:
            pieces.append('v'+str(fact['version']))
        pieces.append(fact.get('ref') or fact['id'])
        return ' '.join(pieces)
    rows = []
    for item in report['items']:
        proof = '\n'.join(proof_line(fact) for fact in item['evidence'])
        status=labels.get(item['status'],item['status'])
        if item.get('recorded_by_self'):
            status=('Self-recorded' if english else '本人补录')+' '+item['completed_at']
            proof=(('Recorded on ' if english else '登记时间 ')+local_time(item['recorded_at'])+'\n'+proof).strip()
        rows.append([item['number'],item['title'],status,local_time(item['accepted_at']),
                     labels.get(item['risk'],item['risk']) or '', labels.get(item['next_step'],item['next_step']),
                     ('No recorded activity this period' if english else '本期暂无工作记录') if item['missing'] else proof])
    lines = [title, period + ' (UTC+8)']
    for section, items in sections:
        lines.extend(['', section, *(subject+'    '+outcome for subject,outcome in items)])
    if fmt == 'txt':
        if rows:
            lines.extend(['', sources])
            for row in rows:
                lines.extend(['', row[1] + ' (' + row[0] + ')', '    '.join(dict.fromkeys(value for value in row[2:5] if value)), row[-1]])
        return '\n'.join(lines).encode()
    if fmt == 'pptx':
        return slides(title, period, sections)
    out = BytesIO()
    if fmt == 'docx':
        _document(out, title, period, sections, sources, rows)
    else:
        book = Workbook()
        sheet = book.active
        sheet.freeze_panes = 'B2'
        for index,row in enumerate([headers,*rows],1):
            for col,value in enumerate(row,1):
                cell = sheet.cell(index,col,value)
                cell.data_type = 's'
        sheet.auto_filter.ref = sheet.dimensions
        for column,width in zip('ABCDEFG',(20,44,20,30,18,20,72)):
            sheet.column_dimensions[column].width = width
        summary = book.create_sheet('Summary' if english else '摘要')
        for i, line in enumerate(lines,1):
            cell = summary.cell(i,1,line)
            cell.data_type = 's'
            cell.alignment = Alignment(wrap_text=True,vertical='center')
            cell.font = Font(bold=i==1 or not lines[i-2], size=14 if i==1 else 11)
        summary.column_dimensions['A'].width = 96
        source = book.create_sheet('Evidence' if english else '工作记录')
        source.append([headers[0], headers[1], headers[-1]])
        source.freeze_panes = 'B2'
        index = 1
        for item in report['items']:
            for fact in item['evidence']:
                index += 1
                for col, value in enumerate((item['number'], item['title'], proof_line(fact)), 1):
                    source.cell(index, col, value).data_type = 's'
        for col,width in zip('ABC',(20,44,90)):
            source.column_dimensions[col].width = width
        for data in (sheet,source):
            for cell in data[1]:
                cell.font=Font(bold=True, color='FFFFFF')
                cell.fill=PatternFill('solid', fgColor='25574D')
            for row in data.iter_rows(min_row=2):
                for cell in row:
                    cell.alignment=Alignment(wrap_text=True,vertical='top')
        book.save(out)
    return out.getvalue()


def slides(title, period, sections):
    """生成可编辑的宽屏草稿，复用 Word 自带的 DrawingML 主题。"""
    out = BytesIO()
    rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    ns = (f'xmlns:r="{rel}" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
          'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"')
    group = '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
    def links(*pairs):
        return ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
                ''.join(f'<Relationship Id="rId{i}" Type="{rel}/{kind}" Target="{target}"/>'
                        for i,(kind,target) in enumerate(pairs,1)) + '</Relationships>')
    # 一页只讲一类工作，每页最多四项，不把编号当成标题。
    def short(value, limit):
        clean = ' '.join(value.split())
        return clean if len(clean) <= limit else clean[:limit-1] + '…'
    pages = []
    for heading, items in sections:
        for offset in range(0, max(len(items),1), 4):
            pages.append([heading, *(short(name,32) + '    ' + short(result,52)
                                     for name,result in items[offset:offset+4])])
    title += '    ' + period
    with ZipFile(out,'w',ZIP_DEFLATED) as z:
        types = []
        def part(path, kind, content):
            types.append(f'<Override PartName="/ppt/{path}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.{kind}+xml"/>')
            z.writestr(f'ppt/{path}.xml',content)
        z.writestr('_rels/.rels',links(('officeDocument','ppt/presentation.xml')))
        theme = next(p.blob for p in Document().part.package.parts if str(p.partname)=='/word/theme/theme1.xml')
        z.writestr('ppt/theme/theme1.xml',theme)
        part('slideMasters/slideMaster1','slideMaster',f'<p:sldMaster {ns}><p:cSld><p:spTree>{group}</p:spTree></p:cSld>'
             '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
             '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst></p:sldMaster>')
        z.writestr('ppt/slideMasters/_rels/slideMaster1.xml.rels',links(('slideLayout','../slideLayouts/slideLayout1.xml'),('theme','../theme/theme1.xml')))
        part('slideLayouts/slideLayout1','slideLayout',f'<p:sldLayout {ns} type="blank"><p:cSld><p:spTree>{group}</p:spTree></p:cSld></p:sldLayout>')
        z.writestr('ppt/slideLayouts/_rels/slideLayout1.xml.rels',links(('slideMaster','../slideMasters/slideMaster1.xml')))
        ids = ''
        targets = [('slideMaster','slideMasters/slideMaster1.xml')]
        for i,page in enumerate(pages,1):
            ids += f'<p:sldId id="{255+i}" r:id="rId{i+1}"/>'
            targets.append(('slide',f'slides/slide{i}.xml'))
            shapes = ''
            for j,text in enumerate([title,*page]):
                color,size = ('213430',2500) if not j else ('166553',2200) if j == 1 else ('253A36',1800)
                shapes += (f'<p:sp><p:nvSpPr><p:cNvPr id="{j+2}" name="Line {j}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
                           f'<p:spPr><a:xfrm><a:off x="600000" y="{460000+j*1000000}"/><a:ext cx="11000000" cy="920000"/></a:xfrm>'
                           '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr><a:normAutofit/></a:bodyPr><a:lstStyle/>'
                           f'<a:p><a:r><a:rPr sz="{size}"><a:solidFill><a:srgbClr val="{color}"/></a:solidFill></a:rPr>'
                           f'<a:t>{escape(text)}</a:t></a:r></a:p></p:txBody></p:sp>')
            part(f'slides/slide{i}','slide',f'<p:sld {ns}><p:cSld><p:spTree>{group}{shapes}</p:spTree></p:cSld></p:sld>')
            z.writestr(f'ppt/slides/_rels/slide{i}.xml.rels',links(('slideLayout','../slideLayouts/slideLayout1.xml')))
        part('presentation','presentation.main',f'<p:presentation {ns}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
             f'<p:sldIdLst>{ids}</p:sldIdLst><p:sldSz cx="12192000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>')
        z.writestr('ppt/_rels/presentation.xml.rels',links(*targets))
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
                   + ''.join(types) + '</Types>')
    return out.getvalue()
