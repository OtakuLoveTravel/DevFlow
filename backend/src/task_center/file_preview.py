"""授权附件的本地有界预览；文档内容不执行脚本、宏或外部请求。"""
import base64
import io
import math
from html import escape
from pathlib import Path
from urllib.parse import quote
from fastapi import APIRouter,Depends,Query
from fastapi.responses import Response,HTMLResponse
from task_center.core.database import get_db
from task_center.core.security import get_principal
from task_center.core.errors import AppError
from task_center.models import File
from task_center.services import TaskService
from task_center import files

router=APIRouter(prefix='/api/v1')
HEADERS={'Cache-Control':'no-store','X-Frame-Options':'SAMEORIGIN','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Content-Security-Policy':"sandbox allow-same-origin; frame-ancestors 'self'; default-src 'none'; script-src 'none'; connect-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"}
ROWS=50;MAX_ROWS=2000;MAX_COLS=30


def read_file(db,actor,ident):
    record=db.get(File,ident)
    if not record or not record.ready or not TaskService(db,actor).file_access(record):raise AppError('NOT_FOUND','附件不存在或无权访问',404)
    root=(files.DATA_DIR/'files').resolve();path=(root/record.storage_key).resolve()
    if not path.is_relative_to(root) or not path.is_file():raise AppError('NOT_FOUND','文件暂不可用',404)
    if Path(record.filename).suffix.lower()=='.pptx':raise AppError('PREVIEW_UNAVAILABLE','演示文稿请下载原件查看',422)
    if path.stat().st_size>files.MAX_FILE:raise AppError('PREVIEW_LIMIT','附件过大，请下载原件查看',422)
    return record,path.read_bytes()


def validated(record,raw):
    try:
        if Path(record.filename).suffix.lower()=='.pdf':
            from pypdf import PdfReader
            from pypdf.generic import IndirectObject
            if not raw.startswith(b'%PDF-'):raise ValueError()
            reader=PdfReader(io.BytesIO(raw))
            if reader.is_encrypted or len(reader.pages)>1000:raise ValueError()
            seen=set();count=[0];forbidden={'/JS','/JavaScript','/Launch','/OpenAction','/AA','/URI','/SubmitForm','/GoToR','/ImportData','/EmbeddedFile','/EmbeddedFiles','/RichMedia','/XFA'}
            def inspect(value):
                if isinstance(value,IndirectObject):value=value.get_object()
                if not isinstance(value,(dict,list)):return
                if id(value) in seen:return
                seen.add(id(value));count[0]+=1
                if count[0]>10000:raise ValueError()
                if isinstance(value,dict):
                    if forbidden.intersection(value):raise ValueError()
                    for child in value.values():inspect(child)
                else:
                    for child in value:inspect(child)
            inspect(reader.trailer)
        else:files.validate_and_parse(record.filename,raw)
    except Exception:raise AppError('PREVIEW_UNAVAILABLE','文件损坏、含不支持内容或超出预览限制，请下载原件核对',422)
    return Path(record.filename).suffix.lower()


def spreadsheet(raw,sheet):
    from openpyxl import load_workbook
    book=load_workbook(io.BytesIO(raw),read_only=True,data_only=False,keep_links=False)
    names=book.sheetnames[:20]
    if not 0<=sheet<len(names):book.close();raise AppError('VALIDATION_ERROR','工作表不存在',422)
    ws=book[names[sheet]]
    return book,ws,{'sheets':names,'sheet':sheet,'pages':max(1,math.ceil(min(ws.max_row or 1,MAX_ROWS)/ROWS)),'row_limit':MAX_ROWS,'column_limit':MAX_COLS}


def html_document(body,title):
    return '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+escape(title)+'</title><style>body{font:14px/1.75 system-ui,sans-serif;color:#263b35;margin:20px;overflow-wrap:anywhere}p{white-space:pre-wrap;margin:0 0 10px}table{border-collapse:collapse;max-width:100%;margin:12px 0}td,th{border:1px solid #dce4dc;padding:6px 10px;vertical-align:top;min-width:65px;white-space:pre-wrap}img{max-width:100%;height:auto;display:inline-block}pre{white-space:pre-wrap;font:13px/1.6 monospace}.note{color:#68776c;font-size:12px}</style></head><body>'+body+'</body></html>'


def word_html(raw):
    from docx import Document
    from docx.text.paragraph import Paragraph
    from docx.table import Table
    from docx.oxml.ns import qn
    doc=Document(io.BytesIO(raw));images=[0,0];blocks=[0];characters=[0]
    def paragraph(p):
        parts=[];blocks[0]+=1
        if blocks[0]>1500:return '<p class="note">[后续内容请下载查看]</p>'
        for node in p._p.iter():
            if node.tag==qn('w:t'):
                value=(node.text or '')[:max(0,500000-characters[0])];characters[0]+=len(value);parts.append(escape(value))
            elif node.tag==qn('w:tab'):parts.append('    ')
            elif node.tag==qn('w:br'):parts.append('<br>')
            elif node.tag==qn('a:blip'):
                ident=node.get(qn('r:embed'));rel=doc.part.rels.get(ident)
                if not rel or rel.is_external:continue
                blob=rel.target_part.blob;mime=rel.target_part.content_type
                valid=(mime=='image/png' and blob.startswith(b'\x89PNG\r\n\x1a\n')) or (mime=='image/jpeg' and blob.startswith(b'\xff\xd8\xff'))
                if valid and images[0]<20 and len(blob)<=2*1024*1024 and images[1]+len(blob)<=8*1024*1024:
                    images[0]+=1;images[1]+=len(blob);parts.append('<img alt="文档内图片" src="data:'+mime+';base64,'+base64.b64encode(blob).decode()+'">')
                else:parts.append('<span class="note">[图片格式或大小超出预览限制，请下载查看]</span>')
        return '<p>'+''.join(parts)+'</p>'
    def body(parent,container):
        output=[]
        for child in parent:
            blocks[0]+=1
            if blocks[0]>1500:output.append('<p class="note">内容较多，预览到此为止，请下载查看完整文档。</p>');break
            if child.tag==qn('w:p'):output.append(paragraph(Paragraph(child,container)))
            elif child.tag==qn('w:tbl'):
                table=Table(child,container);rows=[]
                for row in table.rows[:200]:rows.append('<tr>'+''.join('<td>'+''.join(paragraph(p) for p in cell.paragraphs[:50])+'</td>' for cell in row.cells[:MAX_COLS])+'</tr>')
                output.append('<table>'+''.join(rows)+'</table>')
        return ''.join(output)
    return body(doc.element.body,doc)


@router.get('/files/{ident}/preview')
def preview_info(ident:str,sheet:int=Query(0,ge=0,le=19),db=Depends(get_db),actor=Depends(get_principal)):
    record,raw=read_file(db,actor,ident);ext=validated(record,raw)
    result={'filename':record.filename,'kind':'document','pages':1,'sheet':sheet,'sheets':[]}
    if ext=='.xlsx':
        try:book,ws,meta=spreadsheet(raw,sheet);result.update(meta);book.close();result['kind']='spreadsheet'
        except AppError:raise
        except Exception:raise AppError('PREVIEW_UNAVAILABLE','无法预览此表格，请下载原件核对',422)
    elif ext=='.pdf':result['kind']='pdf'
    elif ext in ('.png','.jpg','.jpeg'):result['kind']='image'
    elif ext!='.docx':result['kind']='text'
    return result


@router.get('/files/{ident}/preview/content')
def preview_content(ident:str,sheet:int=Query(0,ge=0,le=19),page:int=Query(1,ge=1,le=40),db=Depends(get_db),actor=Depends(get_principal)):
    record,raw=read_file(db,actor,ident);ext=validated(record,raw)
    headers={**HEADERS,'Content-Disposition':"inline; filename*=UTF-8''"+quote(record.filename)}
    if ext in ('.pdf','.png','.jpg','.jpeg'):return Response(raw,media_type=files.TYPES[ext],headers=headers)
    try:
        if ext=='.docx':content=word_html(raw)
        elif ext=='.xlsx':
            book,ws,meta=spreadsheet(raw,sheet)
            try:
                if page>meta['pages']:raise AppError('VALIDATION_ERROR','预览页码不存在',422)
                first=(page-1)*ROWS+1;last=min(page*ROWS,MAX_ROWS,ws.max_row or 1)
                content='<p class="note">第 '+str(first)+'–'+str(last)+' 行；最多预览前2000行、30列，公式仅作文本展示。</p><table>'
                for index,values in enumerate(ws.iter_rows(min_row=first,max_row=last,max_col=min(ws.max_column or 1,MAX_COLS),values_only=True),first):content+='<tr><th>'+str(index)+'</th>'+''.join('<td>'+escape(str(value)[:10000])+'</td>' if value is not None else '<td></td>' for value in values)+'</tr>'
                content+='</table>'
            finally:book.close()
        else:content='<pre>'+escape(raw.decode('utf-8-sig')[:200000])+'</pre>'
    except AppError:raise
    except Exception:raise AppError('PREVIEW_UNAVAILABLE','无法预览此附件，请下载原件核对',422)
    return HTMLResponse(html_document(content,record.filename),headers=headers)
