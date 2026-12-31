"""Browser credential administration and bearer-protected artifact transfer."""
from __future__ import annotations

import hashlib
import tempfile
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request, UploadFile
from sqlalchemy import select
from starlette.datastructures import Headers
from starlette.responses import FileResponse

from task_center.core import database
from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal
from task_center.models import AuditEvent, File
from task_center.services import TaskService
from .models import AgentCredential, AgentUpload, TaskLease
from .server import bearer
from .service import authorized_file, authenticate, credential_expired, credential_public, ensure_scope, human_credential_actor, issue_credential, scoped_task, utc, valid_lease, update_credential_scopes

from task_center.feature09 import router as workspace_change_router
from task_center.native_approval import router as native_approval_router

from .tools import PLATFORM_SCOPE

router = APIRouter(prefix='/api/v1', tags=['Agent MCP'])
router.include_router(workspace_change_router)
router.include_router(native_approval_router)


@router.get('/agent-credentials')
def list_credentials(db=Depends(get_db), actor=Depends(get_principal)):
    actor=human_credential_actor(db,actor,allow_viewer=True)
    query = select(AgentCredential).where(AgentCredential.active.is_(True), ~AgentCredential.id.startswith('opc-'))
    if actor.role != 'admin':
        query = query.where(AgentCredential.user_id == actor.id)
    return [credential_public(row) for row in db.scalars(query).all()
            if not credential_expired(row) and (actor.role!='viewer' or row.scopes==[PLATFORM_SCOPE])]


@router.post('/agent-credentials')
def create_credential(data: dict, db=Depends(get_db), actor=Depends(get_principal)):
    return issue_credential(db, actor, data)


@router.delete('/agent-credentials/{credential_id}')
def revoke_credential(credential_id: str, db=Depends(get_db), actor=Depends(get_principal)):
    actor=human_credential_actor(db,actor,allow_viewer=True)
    credential = db.get(AgentCredential, credential_id)
    if actor.role=='viewer' and (not credential or credential.scopes!=[PLATFORM_SCOPE]):
        raise AppError('FORBIDDEN','只读成员只能撤销本人的平台连接',403)
    if not credential or credential.id.startswith('opc-') or (actor.role != 'admin' and credential.user_id != actor.id):
        raise AppError('NOT_FOUND', '凭证不存在', 404)
    credential.active = False
    db.add(AuditEvent(actor_id=actor.id, action='agent.credential.revoke', details={'credential_id': credential.id}))
    for lease in db.scalars(select(TaskLease).where(TaskLease.credential_id == credential.id, TaskLease.active == True)):
        lease.active = False
    db.commit()
    return {'id': credential.id, 'active': False}


@router.patch('/agent-credentials/{credential_id}/scopes')
def change_credential_scopes(credential_id:str,data:dict,db=Depends(get_db),actor=Depends(get_principal)):
    return update_credential_scopes(db,actor,credential_id,data)


@router.put('/agent/uploads/{upload_id}')
async def upload_artifact(upload_id: str, request: Request):
    token = bearer(request.headers)
    # Authenticate before reading the body. Streaming enforces the limit even
    # without a Content-Length or when the sender lies about its size.
    with database.SessionLocal() as db:
        credential, actor = authenticate(db, token)
        ensure_scope(credential, 'files:write')
        upload = db.get(AgentUpload, upload_id)
        if not upload or upload.credential_id != credential.id:
            raise AppError('NOT_FOUND', '上传不存在', 404)
        valid_lease(db, credential, actor, upload.task_id, upload.lease_id)
        if utc(upload.expires_at) <= datetime.now(timezone.utc):
            raise AppError('LEASE_EXPIRED', '上传已过期', 409)
        expected_size, expected_digest = upload.size, upload.sha256
    from task_center.files import check_upload_size
    check_upload_size(upload.filename, expected_size)
    with tempfile.TemporaryFile(dir=database.DATA_DIR/'tmp') as spool:
        stream=UploadFile(filename=upload.filename,file=spool,size=0,headers=Headers({'content-type':upload.content_type}))
        digest=hashlib.sha256()
        async for chunk in request.stream():
            if stream.size+len(chunk)>expected_size:
                raise AppError('FILE_REJECTED','文件大小超出声明',413)
            digest.update(chunk)
            await stream.write(chunk)
        if stream.size!=expected_size or digest.hexdigest()!=expected_digest:
            raise AppError('FILE_REJECTED','文件大小或 SHA-256 不匹配')
        return await store_artifact(token,upload_id,stream)


async def store_artifact(token,upload_id,stream):
    from task_center.files import save_upload, validate_agent_filename
    with database.SessionLocal() as db:
        try:
            db.connection().exec_driver_sql('BEGIN IMMEDIATE')
            db.info['defer_commit'] = True
            credential, actor = authenticate(db, token)
            upload = db.get(AgentUpload, upload_id)
            if not upload or upload.credential_id != credential.id:
                raise AppError('NOT_FOUND', '上传不存在', 404)
            task, _ = valid_lease(db, credential, actor, upload.task_id, upload.lease_id)
            if upload.file_id:
                return {'upload_id': upload.id, 'received': True}
            validate_agent_filename(task, upload.filename)
            result = await save_upload(db, actor, stream, upload.task_id, kind='output')
            upload.file_id = result['id'] if isinstance(result, dict) else result.id
            upload.received = True
            db.commit()
            return {'upload_id': upload.id, 'received': True}
        except Exception:
            db.rollback()
            raise


@router.get('/agent/files/{file_id}/download')
def download_artifact(file_id: str, request: Request):
    with database.SessionLocal() as db:
        credential, actor = authenticate(db, bearer(request.headers))
        ensure_scope(credential, 'files:read')
        file = authorized_file(db, credential, actor, file_id)
        root = (database.DATA_DIR / 'files').resolve()
        path = (root / file.storage_key).resolve()
        if not path.is_relative_to(root) or not path.is_file() or not file.ready:
            raise AppError('NOT_FOUND', '文件内容不可用', 404)
        return FileResponse(path, media_type=file.content_type or 'application/octet-stream', filename=file.filename, headers={'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store'})


@router.post('/agent-credentials/{credential_id}/rotate')
def rotate_credential(credential_id: str, data: dict | None = None, db=Depends(get_db), actor=Depends(get_principal)):
    """Replace the secret without changing identity, leases or replay history."""
    import secrets
    from .service import token_digest, credential_expiry
    actor=human_credential_actor(db,actor)
    credential = db.get(AgentCredential, credential_id)
    if not credential or credential.id.startswith('opc-') or (actor.role != 'admin' and credential.user_id != actor.id):
        raise AppError('NOT_FOUND', '凭证不存在', 404)
    if PLATFORM_SCOPE in credential.scopes:
        raise AppError('FORBIDDEN','平台连接须由本人撤销后重新连接',403)
    if 'workbench:execute' in credential.scopes:
        raise AppError('FORBIDDEN', '交互插件请撤销后重新配对', 403)
    if credential.id.startswith('oauth_'):
        raise AppError('FORBIDDEN', 'OAuth 凭证只能撤销后重新授权', 403)
    expires_at=credential_expiry(data or {},previous=credential)
    if not credential.active:
        raise AppError('INVALID_TRANSITION', '已吊销凭证不能轮换，请重新创建独立身份')
    token = 'tc_agent_' + secrets.token_urlsafe(36)
    credential.token_hash = token_digest(token)
    credential.expires_at = expires_at
    db.add(AuditEvent(actor_id=actor.id, action='agent.credential.rotate', details={'credential_id': credential.id}))
    db.commit()
    return {**credential_public(credential), 'token': token}
