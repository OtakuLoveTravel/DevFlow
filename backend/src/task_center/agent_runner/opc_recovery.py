"""只续办原端、原轮、原尝试。先查平台，再核本机，最后只补缺件。"""
from datetime import datetime,timezone
import json

from .opc_steps import ID,digest,expect,safe_read,stamp


def local_proof(steps,record):
    job=steps.job
    packet=json.loads(safe_read(steps.workspace()/"input.json",20*1024*1024))
    files=sorted((dict(kind=f["kind"],sha256=f["sha256"]) for f in record["files"]),key=lambda f:f["kind"])
    return dict(round=packet["round"],saved_at=job["saved_at"],stopped=job["process"]["stopped"],
                elapsed_ms=job["process"]["elapsed_ms"],local_digest=job["result_digest"],
                payload_digest=digest(record["result"]),files=files)


def verify_proof(remote,local):
    expect(remote and ID.fullmatch(remote["id"]) and all(remote[k]==v for k,v in local.items()),"OPC_RECEIPT")


async def inspect(steps,packet):
    job=steps.job
    args=job["binding"]
    intent=job.get("intent") or ""
    renewal=intent=="renew_"+str(args["lease_version"])
    extra={"renewal_request_id":job["request_ids"][intent]} if renewal else {}
    found=await steps.call("get_opc_step_receipt",**args,round=packet["round"],epoch=job["epoch"],**extra)
    latest=found["binding"]
    expect(found["epoch"]==job["epoch"] and found["round"]==packet["round"] and found["code"]==job["code"]
           and (latest==args or renewal and latest==dict(args,lease_version=args["lease_version"]+1)),
           "OPC_RECEIPT")
    if latest!=args:
        steps.save(binding=latest,expires_at=found["expires_at"],intent=None)
    return found


async def renew_if_due(steps):
    """长时间断网后剩余租期可能不足一次传输，原端只续当前版本。"""
    job=steps.job
    remaining=(datetime.fromisoformat(job["expires_at"])-datetime.now(timezone.utc)).total_seconds()
    if remaining>=75:
        return
    binding=job["binding"]
    result=await steps.write("renew_"+str(binding["lease_version"]),"renew_opc_step")
    expect(result["binding"]==dict(binding,lease_version=binding["lease_version"]+1)
           and result["epoch"]==job["epoch"],"OPC_RECEIPT")
    steps.save(binding=result["binding"],expires_at=result["expires_at"],intent=None)


def verify_inventory(steps,record,remote):
    job=steps.job
    proof=local_proof(steps,record)
    registration=remote["checkpoint"]
    if registration:
        verify_proof(registration,proof)
    expect(not job.get("checkpoint") or job["checkpoint"]==registration,"OPC_RECEIPT")
    inventory=remote["files"]
    expected={f["kind"]:f["sha256"] for f in record["files"]}
    expect(len({f["kind"] for f in inventory})==len(inventory)==len({f["id"] for f in inventory})
           and all(ID.fullmatch(f["id"]) and expected.get(f["kind"])==f["sha256"] for f in inventory)
           and all(f in inventory for f in job["remote_files"])
           and (registration or not inventory and not remote["receipt"])
           and (not job.get("receipt") or job["receipt"]==remote["receipt"]),"OPC_RECEIPT")
    steps.save(checkpoint=registration,remote_files=inventory)
    if remote["receipt"]:
        expect(len(inventory)==len(expected),"OPC_RECEIPT")
        steps.accept_receipt({**remote,"status":"reported"},record)


async def reconcile(steps,device):
    job=steps.job
    expect(job["device_id"]==device["id"] and job["protocol"]=="opc_step_v1","OPC_CONNECTION")
    path=steps.workspace()
    packet=json.loads(safe_read(path/"input.json",20*1024*1024))
    remote=await inspect(steps,packet)
    allowed=remote["writable"] and device["enabled"] and not device["dispatch_disabled"]
    if job["state"]=="claimed" and remote.get("stop_request"):
        # 领取后尚未启动，只有目录和两侧登记均空，才能明确声明从未启动。
        expect(not any(remote[k] for k in ("checkpoint","files","receipt","stop"))
               and not list((path/"outputs").iterdir()) and not (path/"result.json").exists(),"OPC_CHECKPOINT")
        steps.save(process=dict(stopped=True,never_started=True,exit_code=1,elapsed_ms=0),state="process_stopped")
    if job["state"]=="claimed" and allowed:
        # 从未运行过。只有在未进入 executing、无产物、无回执时才可首次启动。
        from .opc_steps import validate
        validate(job["meta"],dict(step=packet,binding=job["binding"]))
        expect(remote["status"]=="running" and not any(remote[k] for k in ("checkpoint","files","receipt","stop"))
               and not list((path/"outputs").iterdir()) and not (path/"result.json").exists(),"OPC_CHECKPOINT")
        await renew_if_due(steps)
        return await steps.work(path,packet)
    process=job.get("process",{})
    if not process.get("stopped"):
        steps.save(state="stop_unknown",pause_reason="OPC_STOP_UNKNOWN")
        return dict(state="stop_unknown",code=job["code"],reason="OPC_STOP_UNKNOWN")
    if process["exit_code"]:
        expect(not remote["receipt"] and not remote["files"] and not remote["checkpoint"],"OPC_RECEIPT")
        outcome={75:"transient",77:"permission"}.get(process["exit_code"],"failed")
    else:
        expect(job.get("result_digest"),"OPC_CHECKPOINT_REQUIRED")
        record=steps.verify_local()
        if job["state"]=="saving":
            steps.save(state="saved",saved_at=stamp())
        expect(job.get("saved_at"),"OPC_CHECKPOINT_REQUIRED")
        verify_inventory(steps,record,remote)
        outcome="completed"
    if remote["stop"]:
        reply=remote["stop"]
        expect(reply["status"]==remote["status"] and reply["outcome"] in (outcome,"interrupted")
               and (reply["outcome"]!="completed" or job.get("receipt")),"OPC_RECEIPT")
        return steps.close(reply,reply["outcome"])
    if not allowed:
        if remote.get("stop_request"):
            if outcome=="completed" and not remote["checkpoint"]:
                proof=local_proof(steps,record)
                response=await steps.write("checkpoint","record_opc_checkpoint",**proof)
                expect(response["binding"]==job["binding"],"OPC_RECEIPT")
                verify_proof(response["checkpoint"],proof)
                steps.save(checkpoint=response["checkpoint"],intent=None)
            return await steps.stop("interrupted",preserve=True)
        # 已过期只允许保全。未登记的文件不能越权补传，也不能假报本地空目录。
        if len(job["remote_files"])!=len(job["local_files"]):
            steps.save(state="awaiting_owner",pause_reason=remote["reason"])
            return dict(state="awaiting_owner",code=job["code"],reason=remote["reason"])
        return await steps.stop("interrupted")
    expect(remote["status"]==("reported" if remote["receipt"] else "running"),"OPC_RECEIPT")
    await renew_if_due(steps)
    if outcome!="completed" or remote["receipt"]:
        return await steps.stop(outcome)
    return await steps.publish()
