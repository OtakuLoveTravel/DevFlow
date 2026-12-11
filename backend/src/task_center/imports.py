"""管理员专用工作簿导入档案；不向模型或外部服务传输源数据。"""
import hashlib
import json
import os
from pathlib import Path
from fastapi import APIRouter, Depends, UploadFile, File as Upload, Query
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select, func
from task_center.core.database import get_db, DATA_DIR
from task_center.core.security import get_principal
from task_center.core.errors import AppError
from task_center.import_workbook import parse_workbook, apply_workbook, require_admin, store_source, MAX_SOURCE
from task_center.models import ImportBatch, ImportRow, uid
from task_center.services import serialize

router=APIRouter(prefix='/api/v1')


def load_batch(db, actor, batch_id):
    require_admin(actor)
    batch=db.get(ImportBatch,batch_id)
    if batch is None:raise AppError('NOT_FOUND','导入批次不存在',404)
    return batch


def source_path(batch):
    key=batch.source_storage_key
    if not key or Path(key).name!=key:raise AppError('IMPORT_SOURCE_INVALID','归档工作簿不可用',409)
    path=DATA_DIR/'imports'/key
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=batch.source_sha256:
        raise AppError('IMPORT_SOURCE_CHANGED','归档工作簿缺失或校验失败',409)
    return path


@router.get('/imports')
def list_imports(actor=Depends(get_principal),db=Depends(get_db)):
    require_admin(actor)
    return [serialize(x) for x in db.scalars(select(ImportBatch).order_by(ImportBatch.created_at.desc()))]


@router.post('/imports/preview')
async def preview_import(file:UploadFile=Upload(...),actor=Depends(get_principal),db=Depends(get_db)):
    require_admin(actor)
    if not str(file.filename or '').lower().endswith('.xlsx'):
        raise AppError('IMPORT_SOURCE_INVALID','请选择xlsx工作簿')
    content=await file.read(MAX_SOURCE+1)
    if not content or len(content)>MAX_SOURCE:raise AppError('IMPORT_SOURCE_INVALID','工作簿为空或超过30MiB')
    folder=DATA_DIR/'tmp';folder.mkdir(parents=True,exist_ok=True)
    temporary=folder/(uid()+'.xlsx')
    try:
        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as out:out.write(content)
        parsed=parse_workbook(temporary)
        existing=db.scalar(select(ImportBatch).where(ImportBatch.source_sha256==parsed['source_sha256']))
        if existing:return serialize(existing)
        key=store_source(temporary,DATA_DIR,parsed['source_sha256'])
        batch=ImportBatch(id=uid(),source_name=Path(file.filename.replace('\\','/')).name[:200],source_sha256=parsed['source_sha256'],source_url='',source_storage_key=key,status='preview',summary=parsed['summary'],created_by=actor.id)
        db.add(batch);db.flush()
        for record in parsed['records']:
            db.add(ImportRow(batch_id=batch.id,row_number=record['row_number'],sheet_name=parsed['sheet_name'],raw={**record['raw'],'images':record['images']},warnings=record['warnings']))
        db.commit();return serialize(batch)
    except Exception:
        db.rollback();raise
    finally:temporary.unlink(missing_ok=True)


@router.get('/imports/{batch_id}')
def get_import(batch_id:str,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),actor=Depends(get_principal),db=Depends(get_db)):
    batch=load_batch(db,actor,batch_id)
    rows=db.scalars(select(ImportRow).where(ImportRow.batch_id==batch.id).order_by(ImportRow.sheet_name,ImportRow.row_number).offset(offset).limit(limit))
    total=db.scalar(select(func.count()).select_from(ImportRow).where(ImportRow.batch_id==batch.id))
    return {**serialize(batch),'rows':[serialize(x) for x in rows],'total':total,'limit':limit,'offset':offset}


@router.post('/imports/{batch_id}/apply')
def apply_import(batch_id:str,actor=Depends(get_principal),db=Depends(get_db)):
    batch=load_batch(db,actor,batch_id)
    parsed=parse_workbook(source_path(batch));parsed['source_name']=batch.source_name
    # Credentials are written before commit so a failed controlled-file write rolls back accounts.
    old_defer=db.info.get('defer_commit',False);db.info['defer_commit']=True
    pending=None
    try:
        result=apply_workbook(db,actor,parsed,DATA_DIR,batch_id=batch.id)
        credentials=result.pop('credentials')
        if credentials:
            pending=DATA_DIR/'imports'/(batch.id+'.credentials.json')
            fd=os.open(pending,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'w',encoding='utf-8') as out:
                json.dump(credentials,out,ensure_ascii=False);out.flush();os.fsync(out.fileno())
        db.commit()
        return {**result,'credentials_available':(DATA_DIR/'imports'/(batch.id+'.credentials.json')).exists()}
    except Exception:
        db.rollback()
        if pending:pending.unlink(missing_ok=True)
        raise
    finally:db.info['defer_commit']=old_defer


@router.get('/imports/{batch_id}/credentials')
def take_credentials(batch_id:str,actor=Depends(get_principal),db=Depends(get_db)):
    batch=load_batch(db,actor,batch_id)
    path=DATA_DIR/'imports'/(batch.id+'.credentials.json')
    claimed=DATA_DIR/'imports'/(batch.id+'.credentials.claimed.'+uid())
    try:os.rename(path,claimed)
    except FileNotFoundError:raise AppError('IMPORT_CREDENTIALS_UNAVAILABLE','初始账号清单不存在或已领取；请使用管理员重置密码',410)
    try:
        credentials=json.loads(claimed.read_text(encoding='utf-8'))
        return JSONResponse({'credentials':credentials},headers={'Cache-Control':'no-store','Pragma':'no-cache'})
    finally:claimed.unlink(missing_ok=True)


@router.get('/imports/{batch_id}/source')
def download_source(batch_id:str,actor=Depends(get_principal),db=Depends(get_db)):
    batch=load_batch(db,actor,batch_id)
    return FileResponse(source_path(batch),filename=batch.source_name,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Cache-Control':'no-store'})
