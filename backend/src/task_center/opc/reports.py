"""步骤文件和结果回执。独立解析后在主租约事务内复核并登记。"""
from base64 import b64decode
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path

from sqlalchemy import select

from task_center import files
from task_center.core import database
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.service import authenticate
from task_center.models import uid
from task_center.opc import contract,leases,protocol
from task_center.opc.execution import ATTACHMENTS,checked_file,require
from task_center.opc.goals import digest,missing
from task_center.opc.models import Output,Reservation


def inspect_output(token,args):
    # 在取得写锁前完成解析，不在持锁期间解压文档。正式写入时再次认证及检查实时租约。
    with database.SessionLocal() as db:
        key,_=authenticate(db,token,mcp=True)
        if not contract.allowed(key,"put_opc_output"):
            raise AppError("FORBIDDEN","此连接没有该操作权限",403)
        d=protocol.machine(db,key,args)
        if not db.scalar(select(Reservation.id).filter_by(id=args["reservation_id"],device_id=d.id)):
            missing()
    name=args["filename"]
    require(Path(name).suffix.lower()==".docx" and name==name.strip()
            and not any(ch in name for ch in ("/","\\",":","\x00","\n","\r")),
            "FILE_REJECTED","请使用本步骤的普通 DOCX 文件名",422)
    try:
        raw=b64decode(args["content"],validate=True)
    except ValueError:
        raise AppError("FILE_REJECTED","无法解码本次文件",422) from None
    files.check_upload_size(name,len(raw))
    require(sha256(raw).hexdigest()==args["sha256"],"FILE_CHANGED","正文与文件摘要不一致")
    parsed=files.validate_and_parse(name,BytesIO(raw))
    require(parsed[1].strip(),"FILE_REJECTED","请提供可读正文",422)
    return raw,(name,(len(raw),args["sha256"],parsed))


def upload(svc,run,row,a,args,at):
    db=svc.db
    raw,inspection=db.info["opc_upload"]
    kind=args["kind"]
    require(a.state=="running" and kind in ATTACHMENTS.get(a.code,()),"OUTPUT_CONFLICT","不属于本步必交文件")
    old=next((ref for ref in run.outputs[a.id] if ref["kind"]==kind),None)
    if old:
        require(old["filename"]==args["filename"] and old["sha256"]==args["sha256"],
                "OUTPUT_CONFLICT","已登记其他内容，不能替换")
        checked_file(db,run.goal,old)
        ident=old["id"]
    else:
        storage_key=uid()
        with svc.ledger(run.space,run.goal.customer_id) as ledger:
            task=ledger._load(run.goal.task_id,True)
            require(task.status=="in_progress" and task.version==row.task_version,
                    "VERSION_CONFLICT","主单不在本步办理中")
            files.validate_agent_filename(task,inspection[0])
            files.check_capacity(ledger,task.id,len(raw))
            path=files.DATA_DIR/"files"/storage_key
            with path.open("xb") as stream:
                db.info["opc_new_path"]=path
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            ident=files.register_inspected(ledger,inspection,task.id,"output",False,True,storage_key)["id"]
        db.add(Output(id=uid(),attempt_id=a.id,kind=kind,file_id=ident,customer_id=run.goal.customer_id,
                      filename=args["filename"],sha256=args["sha256"],created_at=at.isoformat()))
        a.updated_at=at.isoformat()
        db.flush()
    return dict(binding=leases.bound(row),file=dict(kind=kind,id=ident,sha256=args["sha256"]))


def accept(svc,run,r,row,a,name,args,at):
    from task_center.opc.recovery import checkpoint
    local=checkpoint(svc.db,a.id)
    if name=="put_opc_output":
        if local:
            require(dict(kind=args["kind"],sha256=args["sha256"]) in local["files"],
                    "CHECKPOINT_CONFLICT","本地清单与上传文件不一致")
        return upload(svc,run,row,a,args,at)
    raw=args["result"]
    require(raw["summary"].strip(),"STEP_RESULT","请提供本步结论",422)
    submitted=sorted(args["files"],key=lambda f:f["kind"])
    if local:
        require(local["payload_digest"]==digest(raw) and local["files"]==[
            dict(kind=f["kind"],sha256=f["sha256"]) for f in submitted],
            "CHECKPOINT_CONFLICT","结果与本地登记不一致")
    if row.receipt:
        require(row.receipt["payload_digest"]==digest(raw) and row.receipt["files"]==submitted,
                "RESULT_CONFLICT","同一尝试已有不同的回执")
        run.check_outputs(a.code,a)
    else:
        run.check_outputs(a.code,a)
        require(submitted==leases.inventory(run,a),"INVENTORY_REQUIRED","请核对本步已登记文件清单")
        if a.code=="S6":
            require(set(raw)=={"summary"},"STEP_RESULT","汇总内容由平台按当前证据核验")
            result=run.manifest()
        else:
            result=svc.validate_result(run,a.code,a,deepcopy(raw))
        if a.code=="S5":
            from task_center.opc.grants import current_grant
            from task_center.opc.quality import verify
            verify(run,current_grant(svc.db,run.goal),result)
        leases.record_result(svc.db,run,r,row,a,result,at,payload_digest=digest(raw))
    return dict(status="reported",binding=leases.bound(row),receipt=row.receipt)
