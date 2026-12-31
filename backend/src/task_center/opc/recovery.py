"""核对原尝试的结果，不返回原文、文件内容、其他轮次或新租约。"""
from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import IdempotencyRecord
from task_center.models import uid
from task_center.opc import leases
from task_center.opc.execution import ATTACHMENTS, checked_file, reference, require
from task_center.opc.goals import digest,missing
from task_center.opc.grants import instant
from task_center.opc.models import Attempt,Checkpoint,Grant,Output,Reservation,Submission


def checkpoint(db,attempt_id):
    row=db.scalar(select(Checkpoint).filter_by(attempt_id=attempt_id))
    if row:
        return dict(id=row.id,round=row.round,observed_at=row.observed_at,**row.proof)


def register(db,r,a,args,at,*,stopping=False):
    existing=checkpoint(db,a.id)
    proof={k:args[k] for k in ("local_digest","payload_digest","files","saved_at","elapsed_ms","stopped")}
    files=proof["files"]
    instant(proof["saved_at"])
    require(proof["stopped"] is True and a.state==("stopping" if stopping else "running") and args["round"]==round_for(db,r)
            and [f["kind"] for f in files]==sorted(ATTACHMENTS.get(a.code,()))
            and len(set(f["sha256"] for f in files))==len(files),
            "CHECKPOINT_CONFLICT","请核对本轮停止证明和本地文件摘要")
    if existing:
        require(all(existing[k]==v for k,v in proof.items()),"CHECKPOINT_CONFLICT","本地成果已有不同登记")
        return existing
    require(not db.scalar(select(Output.id).filter_by(attempt_id=a.id).limit(1)),
            "CHECKPOINT_CONFLICT","文件上传后不能补写本地登记")
    row=Checkpoint(id=uid(),attempt_id=a.id,round=args["round"],proof=proof,observed_at=at.isoformat())
    db.add(row)
    db.flush()
    return checkpoint(db,a.id)


def round_for(db,r):
    grant=db.get(Grant,r.grant_id)
    require(grant and grant.goal_id==r.goal_id and grant.task_id==r.task_id,"LEASE_CONFLICT","请核对授权目标")
    return grant.snapshot["bound"]["round"]


def submitted(db,row):
    if not (row.stop and row.stop.get("delivery")):
        return None
    link=row.stop["delivery"]
    entry=db.scalar(select(Submission).filter_by(attempt_id=row.attempt_id,delivery_id=link["id"]))
    require(entry and (entry.round,entry.delivery_version,entry.fingerprint)==
            (link["round"],link["version"],link["fingerprint"]) and
            digest([entry.goal_id,entry.delivery_id,entry.delivery_version,entry.round,entry.snapshot])==entry.fingerprint,
            "EVIDENCE_CHANGED","交付与原回执不符，须本人核实")
    return entry


def get(svc,space,d,args):
    db=svc.db
    r=db.scalar(select(Reservation).filter_by(id=args["reservation_id"],device_id=d.id))
    if not r:
        missing()
    goal=svc.find(space,r.goal_id)
    svc.task(space,goal)
    row=leases.row_for(db,r)
    require(row and row.credential_id==d.credential_id and row.device_id==d.id and row.task_id==goal.task_id
            and row.epoch==args["epoch"] and round_for(db,r)==args["round"]
            and row.attempt_id==r.attempt_id and row.attempt_id==args["attempt_id"],
            "LEASE_CONFLICT","原端、尝试或交付轮次不一致")
    if row.lease_version!=args["lease_version"] and args.get("renewal_request_id"):
        last=db.scalar(select(IdempotencyRecord).filter_by(credential_id=d.credential_id,tool="renew_opc_step",
                       request_id=args["renewal_request_id"]))
        require(last and last.result==leases.term(row) and row.lease_version==args["lease_version"]+1,
                "LEASE_CONFLICT","续租回执已失效")
        args={**args,"lease_version":row.lease_version}
    leases.check_binding(row,args)
    a=db.get(Attempt,row.attempt_id)
    require(a and a.goal_id==goal.id and a.generation==row.generation and a.input_digest==row.input_digest
            and a.code==r.code and a.mode=="auto","LEASE_CONFLICT","尝试已变化")
    registered=[]
    for item in db.scalars(select(Output).filter_by(attempt_id=a.id).order_by(Output.kind)):
        ref=reference(item)
        checked_file(db,goal,ref)
        registered.append({k:ref[k] for k in ("id","kind","sha256")})
    if row.receipt:
        require(row.receipt["files"]==registered and row.receipt["result_digest"]==digest(a.result),
                "EVIDENCE_CHANGED","结果和原回执不匹配，不能重新执行")
    reason=""
    if row.stopped_at:
        reason="closed"
    else:
        try:
            leases.authority(svc,space,goal,r,row,d,leases.clock())
        except AppError as exc:
            reason=exc.code
    entry=submitted(db,row)
    from task_center.opc.controls import pending
    cmd=pending(db,goal,row)
    return dict(**leases.term(row),status=row.status,round=args["round"],code=r.code,writable=not reason,
                stop_request=cmd.action if cmd else None,
                reason=reason,checkpoint=checkpoint(db,a.id),files=registered,receipt=row.receipt,stop=row.stop,
                decision=entry.decision if entry else None)


def history(db,row):
    """供本人核对四种独立事实，只有服务端实际收到的本机声明才显示为已登记。"""
    local=checkpoint(db,row.attempt_id)
    files=db.scalars(select(Output).filter_by(attempt_id=row.attempt_id).order_by(Output.kind)).all()
    seen={o.kind:o.sha256 for o in files}
    remaining=[f["kind"] for f in local["files"] if f["sha256"]!=seen.get(f["kind"])] if local else []
    entry=db.scalar(select(Submission).filter_by(attempt_id=row.attempt_id))
    action=("reviewed" if entry and entry.decision else "await_owner" if entry else
            "check" if row.status in ("stop_unknown","held_result","failed") else
            "closed" if row.stopped_at else "confirm_stop" if row.receipt else
            "complete_upload" if remaining else "report" if local else "local_check")
    return dict(local=local,received=sorted(seen),missing=remaining,action=action,
                delivery=dict(id=entry.delivery_id,version=entry.delivery_version,round=entry.round,
                              at=entry.created_at) if entry else None,
                decision=entry.decision if entry else None,decided_at=entry.decided_at if entry else None)
