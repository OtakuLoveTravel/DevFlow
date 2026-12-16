"""即时生成受控下载，不留服务端文件。"""
from io import BytesIO
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document
from openpyxl import Workbook


def export(report, fmt, english=False):
    title = ('Delivery brief' if english else '交付简报') + f" · {report['start']} – {report['end_exclusive']} " + (
        '(exclusive)' if english else '（不含）')
    headers = ('Task','Title','Status','Accepted','Risk','Next','Evidence') if english else (
        '任务号','标题','当前状态','通过时间','风险','下一步','证据')
    labels = {} if english else dict(todo='待开始',in_progress='进行中',pending_review='待验收',accepted='已通过',
        paused='暂停',done='完成',resume='恢复',unblock='排障',review='验收',blocked='阻塞',overdue='逾期',
        submitted='已送验',risks='风险',next='下一步',**{'continue':'推进'})
    rows = []
    for item in report['items']:
        proof = '\n'.join(f"{x['at']} {x['kind']} {x.get('outcome') or ''} {x.get('source','')} {x.get('ref',x['id'])}" for x in item['evidence'])
        rows.append([item['number'],item['title'],labels.get(item['status'],item['status']),item['accepted_at'] or '',
                     labels.get(item['risk'],item['risk']) or '', labels.get(item['next_step'],item['next_step']),
                     ('Missing' if english else '缺证据') if item['missing'] else proof])
    lines = [labels.get(key,key) + ' · ' + (', '.join(values) or '—') for key,values in report['standup'].items()]
    if fmt == 'txt':
        return '\n'.join([title,*lines,*(' · '.join(row) for row in rows)]).encode()
    if fmt == 'pptx':
        return slides(title, lines, rows)
    out = BytesIO()
    if fmt == 'docx':
        doc = Document()
        doc.add_heading(title,0)
        for line in lines:
            doc.add_paragraph(line)
        for row in rows:
            doc.add_heading(' · '.join(row[:2]),1)
            for label, value in zip(headers[2:],row[2:]):
                if value:
                    doc.add_paragraph(label + '  ' + value)
        doc.save(out)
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
        book.create_sheet('Summary').append([title,*lines])
        book.save(out)
    return out.getvalue()


def slides(title, lines, rows):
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
    pages = [lines] + [[' · '.join([r[0],r[1][:23],r[2],r[4],r[5]]) for r in rows[i:i+5]] for i in range(0,len(rows),5)]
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
                color,size = ('126862',2600) if not j else ('193353',1700)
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
