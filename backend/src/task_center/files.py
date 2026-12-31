"""受控附件上传、类型检查及有界解析。"""
import hashlib
import io
import os
import zipfile
import shutil
from urllib.parse import urlsplit
from xml.etree import ElementTree
import anyio
from pathlib import Path
from fastapi import UploadFile
from sqlalchemy import select, func
from task_center.core.database import DATA_DIR
from task_center.core.errors import AppError
from task_center.models import File, Task, AuditEvent, uid
from task_center.services import TaskService, serialize, invalidate_task_leases

MAX_FILE = int(os.getenv('TASK_CENTER_MAX_FILE_BYTES',20*1024*1024))
MAX_STORAGE = int(os.getenv('TASK_CENTER_MAX_STORAGE_BYTES',10*1024**3))
PARSE_LIMITER=anyio.CapacityLimiter(2)
TYPES={'.txt':'text/plain','.md':'text/plain','.csv':'text/csv','.json':'application/json','.docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document','.pptx':'application/vnd.openxmlformats-officedocument.presentationml.presentation','.xlsx':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','.pdf':'application/pdf','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg'}

OFFICE_EXTENSIONS = frozenset({'.docx','.xlsx','.pptx'})
DOCUMENT_EXTENSIONS = OFFICE_EXTENSIONS | {'.pdf'}
LARGE_PARSE_LIMITER = anyio.CapacityLimiter(1)


def check_upload_size(filename, size):
    if size <= 0:
        raise AppError('FILE_REJECTED','不能上传空文件')
    if size > MAX_STORAGE:
        raise AppError('QUOTA_EXCEEDED','总存储容量不足')
    if Path(filename).suffix.lower() not in DOCUMENT_EXTENSIONS and size > MAX_FILE:
        raise AppError('QUOTA_EXCEEDED',f'单文件上限 {MAX_FILE//1024//1024} MiB')


def pdf_stream(raw):
    stream = io.BytesIO(raw) if isinstance(raw, bytes) else raw
    stream.seek(0)
    if stream.read(5) != b'%PDF-':
        raise AppError('FILE_REJECTED','PDF 文件签名不匹配')
    tail = b''
    while chunk := stream.read(1024*1024):
        block = tail + chunk
        if any(x in block for x in (b'/JavaScript',b'/JS ',b'/Launch',b'/EmbeddedFile',b'/OpenAction')):
            raise AppError('FILE_REJECTED','PDF 含可执行动作或嵌入文件')
        tail = block[-16:]
    stream.seek(0)
    return stream


def validate_agent_filename(task, filename):
    suffix = Path(filename).suffix.lower()
    if task.type == 'document' and suffix not in DOCUMENT_EXTENSIONS:
        raise AppError('DOCUMENT_FORMAT_UNSUPPORTED', '文档任务须交付 DOCX、XLSX 或 PPTX，PDF 仅作附加件')
    if suffix not in TYPES:
        raise AppError('FILE_REJECTED', '不支持此附件格式')


def _passive_docx_links(archive, relationships):
    """Only allow explicit, click-only HTTPS links in the main Word document."""
    rel_ns = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    link_tag = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}hyperlink'
    ids = set()
    for rel in relationships:
        target = rel.get('Target', '')
        rid = rel.get('Id')
        if (rel.tag != '{http://schemas.openxmlformats.org/package/2006/relationships}Relationship'
                or rel.get('Type') != rel_ns + '/hyperlink' or not rid or rid in ids
                or rel.get('TargetMode') != 'External' or '\\' in target
                or any(ord(c) < 32 for c in target)):
            return False
        try:
            url = urlsplit(target)
            if url.scheme != 'https' or not url.hostname or url.username is not None:
                return False
        except ValueError:
            return False
        ids.add(rid)
    from lxml import etree
    root = etree.fromstring(archive.read('word/document.xml'),
                            etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True))
    if root.getroottree().docinfo.doctype:
        return False
    used = set()
    for node in root.iter():
        for attr, value in node.attrib.items():
            if value in ids and attr.startswith('{' + rel_ns + '}'):
                if node.tag != link_tag or attr != '{' + rel_ns + '}id':
                    return False
                used.add(value)
    return used == ids


def validate_and_parse(filename,raw):
    ext=Path(filename).suffix.lower()
    if ext not in TYPES:raise AppError('FILE_REJECTED','仅支持 DOCX、XLSX、PPTX、PDF、文本及图片文件')
    evidence=[];text='';status='parsed'
    if ext in OFFICE_EXTENSIONS:
        try:
            stream = io.BytesIO(raw) if isinstance(raw, bytes) else raw
            z=zipfile.ZipFile(stream);infos=z.infolist()
            if len(infos)>3000 or sum(i.file_size for i in infos)>100*1024*1024:raise AppError('FILE_REJECTED','文档解压大小或条目超限')
            required={'.docx':'word/document.xml','.xlsx':'xl/workbook.xml','.pptx':'ppt/presentation.xml'}[ext]
            if required not in z.namelist():raise AppError('FILE_REJECTED','扩展名与实际文档类型不符')
            for info in infos:
                name=info.filename.lower()
                if 'vbaproject' in name or '/embeddings/' in name or name.endswith(('.exe','.js','.vbs')):raise AppError('FILE_REJECTED','文档含宏、嵌入程序或脚本')
                if name.endswith('.rels'):
                    rels=z.read(info)
                    if b'<!DOCTYPE' in rels.upper() or b'<!ENTITY' in rels.upper():raise AppError('FILE_REJECTED','文档关系含禁止的实体声明')
                    root=ElementTree.fromstring(rels)
                    external = [r for r in root.iter() if r.get('TargetMode','').strip().lower() == 'external']
                    if external and not (ext == '.docx' and info.filename == 'word/_rels/document.xml.rels'
                                         and _passive_docx_links(z, external)):
                        raise AppError('FILE_REJECTED','文档含外部引用')
            if ext=='.docx':
                from docx import Document
                stream.seek(0)
                doc=Document(stream);pieces=[]
                for i,p in enumerate(doc.paragraphs):
                    if p.text:
                        loc=f'段落 {i+1}';pieces.append(f'[{loc}] {p.text}');evidence.append({'location':loc,'text':p.text[:2000]})
                for ti,table in enumerate(doc.tables):
                    for ri,row in enumerate(table.rows):
                        line=' | '.join(c.text for c in row.cells);loc=f'表格 {ti+1} 行 {ri+1}'
                        pieces.append(f'[{loc}] {line}');evidence.append({'location':loc,'text':line[:2000]})
                text='\n'.join(pieces)
            elif ext=='.pptx':
                from lxml import etree
                root=etree.fromstring(z.read(required),etree.XMLParser(resolve_entities=False,load_dtd=False,no_network=True))
                if root.getroottree().docinfo.doctype or root.tag!='{http://schemas.openxmlformats.org/presentationml/2006/main}presentation':
                    raise AppError('FILE_REJECTED','演示文稿类型不符')
                status='stored';text='PowerPoint 文件已保存，请下载原件查看。'
            else:
                status='stored';text='Excel 文件已保存，首期不将电子表格单元格作为模型材料自动解析。'
        except AppError:raise
        except Exception:raise AppError('FILE_REJECTED','文档损坏或类型不符')
    elif ext=='.pdf':
        stream=pdf_stream(raw)
        try:
            from pypdf import PdfReader
            reader=PdfReader(stream)
            if reader.is_encrypted or len(reader.pages)>1000:raise AppError('FILE_REJECTED','不支持加密或超大 PDF')
            pieces=[]
            for i,page in enumerate(reader.pages):
                value=(page.extract_text() or '')[:100000]
                pieces.append(f'[页 {i+1}] {value}');evidence.append({'location':f'页 {i+1}','text':value[:2000]})
            text='\n'.join(pieces)
            if not any(e['text'].strip() for e in evidence):status='needs_manual';text='扫描件或无可提取文本，请人工补充内容。'
        except AppError:raise
        except Exception:raise AppError('FILE_REJECTED','无法读取 PDF')
    elif ext in ('.png','.jpg','.jpeg'):
        if ext=='.png' and not raw.startswith(b'\x89PNG\r\n\x1a\n'):raise AppError('FILE_REJECTED','图片签名不匹配')
        if ext in ('.jpg','.jpeg') and not raw.startswith(b'\xff\xd8\xff'):raise AppError('FILE_REJECTED','图片签名不匹配')
        status='needs_manual';text='图片已保存，请人工补充文字；首期不进行 OCR。'
    else:
        try:text=raw.decode('utf-8-sig')
        except UnicodeDecodeError:raise AppError('FILE_REJECTED','文本文件须为 UTF-8 编码')
        if '\0' in text:raise AppError('FILE_REJECTED','文本文件含二进制内容')
        evidence=[{'location':f'行 {i+1}','text':v[:2000]} for i,v in enumerate(text.splitlines()[:10000]) if v.strip()]
    return TYPES[ext],text[:1000000],status,evidence[:5000]

async def save_upload(db,actor,upload: UploadFile,task_id=None,kind='output',shared=False,sensitive=False):
    service=TaskService(db,actor)
    if kind not in ('source','template','output'):raise AppError('VALIDATION_ERROR','附件用途无效')
    def load_for_upload():
        if actor.role != 'viewer':
            return service._load(task_id,True)
        task = service._load(task_id)
        db.refresh(task)
        if not service.viewer_author(task) or task.status != 'draft' or kind == 'output':
            raise AppError('FORBIDDEN','只读成员只能为自建草稿补充材料',403)
        return task

    if actor.role == 'viewer' and not task_id:
        raise AppError('FORBIDDEN','请先创建本人草稿，再上传材料',403)
    if task_id:
        task=load_for_upload()
        if kind!='output' and not (service.manages(task) or service.viewer_author(task)):raise AppError('FORBIDDEN','来源与模板仅主管可上传',403)
        if kind=='template' and task.status!='draft':raise AppError('INVALID_TRANSITION','发布后模板版本固定，不可替换')
        if kind=='output' and task.status not in ('todo','in_progress') and not service.manages(task):raise AppError('INVALID_TRANSITION','当前状态不能上传产出')
    elif actor.agent_id or (actor.role not in ('admin','manager') and not any(service.can_create_tasks(p['id']) for p in service.get_visible_projects())):raise AppError('FORBIDDEN','需要已授权项目才能上传任务材料',403)
    inspection=await inspect_upload(upload)
    service.write_lock()
    if task_id:
        task=load_for_upload();db.refresh(task)
        if kind=='template' and task.status!='draft':raise AppError('INVALID_TRANSITION','发布后模板版本固定，不可替换')
    return await store_inspected(service,upload,inspection,task_id,kind,shared,sensitive)


async def inspect_upload(upload):
    """在进入写事务前完成共享格式和体积检查。"""
    filename=Path((upload.filename or 'file').replace('\\','/')).name[:200]
    def inspect_file():
        stream=upload.file
        size=stream.seek(0,os.SEEK_END)
        check_upload_size(filename,size)
        stream.seek(0)
        digest=hashlib.file_digest(stream,'sha256').hexdigest()
        stream.seek(0)
        source=stream if Path(filename).suffix.lower() in DOCUMENT_EXTENSIONS else stream.read()
        return size,digest,validate_and_parse(filename,source)
    limiter=LARGE_PARSE_LIMITER if (upload.size or 0)>MAX_FILE else PARSE_LIMITER
    return filename, await anyio.to_thread.run_sync(inspect_file,limiter=limiter)


def check_capacity(service,task_id,size):
    db=service.db
    if task_id and len(service.task_files(task_id))>=20:raise AppError('QUOTA_EXCEEDED','单任务最多20个附件')
    # 实例物理容量覆盖所有空间。只读取总字节数，不能使用按团队过滤的文件列表。
    used=db.scalar(select(func.sum(File.__table__.c.size))) or 0
    if used+size>MAX_STORAGE:raise AppError('QUOTA_EXCEEDED','总存储容量不足')


def register_inspected(service,inspection,task_id,kind,shared,sensitive,storage_key):
    db,actor=service.db,service.actor
    filename,(size,digest,(content_type,text,status,evidence))=inspection
    record=File(id=uid(),task_id=task_id,kind=kind,filename=filename,storage_key=storage_key,sha256=digest,size=size,content_type=content_type,shared=bool(shared) if kind=='source' else True,sensitive=bool(sensitive),created_by=actor.id,text=text,parse_status=status,evidence=evidence,ready=True)
    if task_id and kind=='source' and shared:
        invalidate_task_leases(db,[task_id])
    db.add(record)
    from task_center.opc.scope import _LedgerSession
    if not isinstance(db,_LedgerSession):
        db.add(AuditEvent(actor_id=actor.agent_id or actor.id,action='file.upload',details={'file_id':record.id,'task_id':task_id,'kind':kind}))
    service.finish()
    return public_file(record)


async def store_inspected(service,upload,inspection,task_id,kind,shared,sensitive):
    """由完成任务权限复核并已持写锁的服务保存同一个已解析流。"""
    db=service.db
    check_capacity(service,task_id,inspection[1][0])
    storage_key=uid();path=DATA_DIR/'files'/storage_key
    try:
        def persist():
            upload.file.seek(0)
            with open(path,'xb') as f:
                shutil.copyfileobj(upload.file,f,1024*1024)
        await anyio.to_thread.run_sync(persist)
        return register_inspected(service,inspection,task_id,kind,shared,sensitive,storage_key)
    except Exception:
        db.rollback();path.unlink(missing_ok=True);raise

def public_file(file):
    data=serialize(file)
    for key in ('storage_key','text','evidence'):data.pop(key,None)
    return data
