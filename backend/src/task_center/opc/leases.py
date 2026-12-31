"""一个主任务始终只有一份 TaskLease。步骤绑定不另授写权。"""
from datetime import datetime,timedelta,timezone
import logging

from sqlalchemy import func,select

from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.devices import Device,ONLINE_SECONDS
from task_center.entrypoints.mcp.models import IdempotencyRecord,TaskLease
from task_center.models import User,now,uid
from task_center.opc import events,protocol,schedule
from task_center.opc.contract import BIND,LEASE
from task_center.opc.execution import Execution,Run,checked_file,require
from task_center.opc.goals import digest,missing
from task_center.opc.grants import current_grant,instant,permission
from task_center.opc.models import Attempt,Goal,Grant,Reservation,StepDenial,StepLease
from task_center.opc.plans import latest
from task_center.opc.service import SpaceService

logger=logging.getLogger(__name__)
ACTIVE=("running","reported")
SECONDS=180


def clock():
    return datetime.now(timezone.utc)


def main_row(db,goal):
    table=TaskLease.__table__
    return db.execute(select(table).where(table.c.task_id==goal.task_id)).mappings().one_or_none()


def matches(main,row):
    return (main and main["active"] and main["id"]==row.lease_id and main["version"]==row.lease_version
            and main["task_id"]==row.task_id and main["credential_id"]==row.credential_id)


def bound(row):
    return dict(reservation_id=row.reservation_id,attempt_id=row.attempt_id,generation=row.generation,
                input_digest=row.input_digest,task_version=row.task_version,goal_version=row.goal_version,
                plan_version=row.plan_version,grant_version=row.grant_version,
                lease_id=row.lease_id,lease_version=row.lease_version)


def term(row):
    return dict(binding=bound(row),epoch=row.epoch,expires_at=row.expires_at,timeout_at=row.timeout_at)


def row_for(db,r):
    return db.scalar(select(StepLease).filter_by(reservation_id=r.id))


def check_binding(row,args):
    if not row:
        raise AppError("OPC_LEASE_REQUIRED","请先领取预约",409)
    require(bound(row)=={k:args[k] for k in LEASE if k!="device_key"},
            "LEASE_CONFLICT","租约、输入或步骤代次已发生变化")


def snapshot(svc,space,goal,r,row,d):
    db=svc.db
    a=db.get(Attempt,row.attempt_id)
    plan=latest(db,goal)
    grant=db.get(Grant,r.grant_id)
    task=svc.task(space,goal)
    require(d.id==r.device_id==row.device_id and d.credential_id==row.credential_id and
            r.task_id==row.task_id==goal.task_id and r.slot_goal==goal.id and
            r.slot_device==schedule.slot(space.owner_id,d) and
            plan and plan.id==r.plan_id==a.plan_id and plan.version==row.plan_version and
            a.goal_id==goal.id and a.generation==row.generation and a.code==r.code and a.mode=="auto"
            and r.attempt_id==a.id and grant.version==row.grant_version,
            "LEASE_CONFLICT","设备或尝试绑定已变化")
    run=Run(svc,space,goal,task,plan)
    expected=run.inputs[r.code]
    if a.inputs.get("predecessors")==expected["predecessors"] and "evidence_digests" in a.inputs:
        require(a.inputs["evidence_digests"]==expected.get("evidence_digests"),
                "EVIDENCE_CHANGED","原前置尝试的证据已变化，不能继续回报或送验")
    require(run.current(r.code)==a and a.input_digest==r.input_digest==row.input_digest
            and a.inputs==run.inputs[r.code] and digest(a.inputs)==row.input_digest,
            "LEASE_CONFLICT","当前输入或尝试已变化")
    return run,a,grant


def invalid(db,goal,row,d,at):
    main=main_row(db,goal)
    if not matches(main,row) or main["assignee_id"]!=goal.owner_id:
        return True
    return (instant(main["expires_at"])<=at or instant(row.expires_at)<=at or instant(row.timeout_at)<=at
            or not d or not d.enabled or d.paused or instant(d.last_seen_at)<=at-timedelta(seconds=ONLINE_SECONDS))


def authority(svc,space,goal,r,row,d,at):
    run,a,grant=snapshot(svc,space,goal,r,row,d)
    require(row.status!="stop_unknown","STOP_REQUIRED","等待原设备确认停止")
    require(row.status in ACTIVE and r.status==row.status and a.state==row.status and
            not invalid(svc.db,goal,row,d,at),"LEASE_CONFLICT","写租约已结束或设备失联")
    require(not events.disabled() and goal.version==row.goal_version and run.task["version"]==row.task_version
            and grant==current_grant(svc.db,goal) and "opc_workspace_ready" in d.capabilities
            and not permission(svc,space,goal,run.task,run.plan,grant,device_id=d.id,at=at),
            "GRANT_CHANGED","本轮范围或任务已变化，停止办理并核对")
    return run,a,grant


def claim(svc,space,goal,r,d,args,at):
    db=svc.db
    require(r.status=="reserved","LEASE_CONFLICT","此预约已被领取或结束")
    from task_center.opc import costs
    costs.lock(db,goal)
    eligible=protocol.ready(svc,space,d,r,at)
    require(eligible,"GRANT_CHANGED","请核对授权、设备和前置条件")
    run,grant=eligible
    require(protocol.binding(r,run,grant)=={k:args[k] for k in BIND if k!="device_key"},
            "VERSION_CONFLICT","预约所依据的版本或输入已变化")
    timeout=min(at+timedelta(minutes=run.nodes[r.code]["timeout"]),
                instant(grant.snapshot["expires_at"]),instant(goal.due_at))
    expires=min(at+timedelta(seconds=SECONDS),timeout).isoformat()
    with svc.ledger(space,goal.customer_id) as ledger:
        lease=ledger.db.scalar(select(TaskLease).filter_by(task_id=goal.task_id))
        require(not lease or not lease.active,"LEASE_CONFLICT","原设备未停止")
        if run.task["status"]=="todo":
            ledger.action(goal.task_id,"start",dict(expected_version=r.task_version))
        if not lease:
            lease=TaskLease(id=uid(),task_id=goal.task_id,version=0)
            ledger.db.add(lease)
        lease.created_at=at.isoformat()
        lease.assignee_id=space.owner_id
        lease.credential_id=d.credential_id
        lease.active=True
        lease.version+=1
        lease.expires_at=expires
    epoch=1+(db.scalar(select(func.max(StepLease.epoch)).filter_by(task_id=goal.task_id)) or 0)
    attempt=svc.allocate(run,r.code,"auto")
    attempt.started_at=attempt.updated_at=at.isoformat()
    goal.version+=1
    db.flush()
    task=svc.task(space,goal)
    costs.step_claimed(db,r)
    r.status,r.started_at,r.attempt_id="running",at.isoformat(),attempt.id
    row=StepLease(id=uid(),reservation_id=r.id,task_id=goal.task_id,attempt_id=attempt.id,device_id=d.id,
        credential_id=d.credential_id,lease_id=lease.id,lease_version=lease.version,epoch=epoch,
        grant_version=grant.version,task_version=task["version"],goal_version=goal.version,
        plan_version=run.plan.version,generation=attempt.generation,input_digest=attempt.input_digest,
        status="running",created_at=at.isoformat(),expires_at=expires,timeout_at=timeout.isoformat())
    db.add(row)
    q=schedule.item(db,goal)
    q.reason,q.next_at="running",None
    db.flush()
    events.enqueue(db,goal,"step_claimed",row.id)
    return row


def renew(svc,space,goal,row,at):
    expires=min(at+timedelta(seconds=SECONDS),instant(row.timeout_at)).isoformat()
    with svc.ledger(space,goal.customer_id) as ledger:
        main=ledger.db.get(TaskLease,row.lease_id)
        require(main and main.active and main.version==row.lease_version and main.credential_id==row.credential_id,
                "LEASE_CONFLICT","请刷新租约")
        main.version+=1
        row.lease_version=main.version
        row.expires_at=main.expires_at=expires
    return term(row)


def inventory(run,attempt):
    return sorted((dict(kind=f["kind"],id=f["id"],sha256=f["sha256"]) for f in run.outputs[attempt.id]),
                  key=lambda f:f["kind"])


def record_result(db,run,r,row,a,result,at,*,payload_digest=None):
    """仅接受已经通过本步检查的结果。回执和停机分开，不在此释放租约。"""
    require(row.status==r.status==a.state=="running" and not row.receipt
            and r.attempt_id==row.attempt_id==a.id and a.input_digest==row.input_digest,
            "ATTEMPT_CHANGED","步骤已有结果或代次已变化")
    a.result=result
    a.opinion="执行端已提交，平台已核对本步输入和产物"
    a.updated_at=at.isoformat()
    r.status=row.status=a.state="reported"
    row.receipt=dict(id=uid(),attempt_id=a.id,code=a.code,generation=a.generation,
                     payload_digest=payload_digest or digest(result),result_digest=digest(result),
                     input_digest=a.input_digest,files=inventory(run,a),
                     at=at.isoformat(),epoch=row.epoch)
    db.flush()
    events.enqueue(db,run.goal,"step_reported",row.id)
    return row.receipt


def history(db,goal):
    from task_center.opc import recovery
    result=[]
    for row,code in db.execute(select(StepLease,Reservation.code).join(
            Reservation,Reservation.id==StepLease.reservation_id).where(StepLease.task_id==goal.task_id)
            .order_by(StepLease.epoch.desc()).limit(30)):
        denied=db.scalars(select(StepDenial).filter_by(execution_id=row.id)
                          .order_by(StepDenial.created_at.desc()).limit(20))
        result.append(dict(code=code,status=row.status,generation=row.generation,version=row.lease_version,
            epoch=row.epoch,started_at=row.created_at,expires_at=row.expires_at,stopped_at=row.stopped_at,
            receipt_id=row.receipt.get("id") if row.receipt else None,recovery=recovery.history(db,row),
            denials=[dict(operation=n.operation,version=n.version,generation=n.generation,reason=n.reason)
                     for n in denied]))
    return result


def validate_inventory(run,a,args):
    registered=inventory(run,a)
    require(args["inventory"]==("registered" if registered else "empty")
            and sorted(args["files"],key=lambda f:f["kind"])==registered,
            "INVENTORY_REQUIRED","请先确认本地无产物或登记全部产物并核对摘要")
    for ref in run.outputs[a.id]:
        checked_file(run.db,run.goal,ref)
    return registered


def drop_write(svc,space,goal,row):
    with svc.ledger(space,goal.customer_id) as ledger:
        lease=ledger.db.get(TaskLease,row.lease_id)
        require(lease and lease.active and lease.version==row.lease_version and lease.task_id==goal.task_id
                and lease.assignee_id==space.owner_id and lease.credential_id==row.credential_id,
                "LEASE_CONFLICT","原写入资格已发生变化")
        lease.active=False


def stop(svc,space,goal,r,row,d,args,at):
    db=svc.db
    if (r.code=="S6" and row.status=="stopped" and row.stop and row.stop.get("delivery")
            and args["outcome"]=="completed" and args["stopped"] and args["inventory"]=="empty"
            and not args["files"] and args.get("receipt_id")==row.receipt["id"]):
        # 只读回放。调用方已经核对连接、设备和完整的原租约绑定。
        return row.stop
    require(row.status in (*ACTIVE,"stop_unknown"),"LEASE_CONFLICT","此前尝试已关闭")
    require(args["stopped"],"STOP_REQUIRED","需要原设备完成停机核实")
    run,a,grant=snapshot(svc,space,goal,r,row,d)
    files=validate_inventory(run,a,args)
    outcome=args["outcome"]
    from task_center.opc.controls import pending
    from task_center.opc.recovery import checkpoint
    cmd=pending(db,goal,row)
    proof=checkpoint(db,a.id)
    if cmd:
        require(outcome=="interrupted","STOP_REQUIRED","控制期间仅可保全本地清单并确认停机")
    if args.get("never_started"):
        require(cmd and not proof and not files and not row.receipt and row.status=="stop_unknown",
                "STOP_REQUIRED","已有进程或成果登记，不能按未开工处理")
    missing_files=[]
    if proof:
        by_kind={f["kind"]:f["sha256"] for f in proof["files"]}
        require(all(by_kind.get(f["kind"])==f["sha256"] for f in files),
                "INVENTORY_REQUIRED","本机和平台清单不一致")
        missing_files=sorted(set(by_kind)-{f["kind"] for f in files})
    if missing_files or "checkpoint_id" in args:
        require(cmd and proof and proof["stopped"] and args.get("checkpoint_id")==proof["id"],
                "INVENTORY_REQUIRED","请原端核对本轮本地清单，禁止以空目录代替未上传文件")
    success=outcome=="completed"
    eligible=True
    try:
        authority(svc,space,goal,r,row,d,at)
    except AppError:
        eligible=False
    delivery=None
    held=bool(row.receipt and not eligible and outcome=="interrupted")
    if success:
        require(eligible,"STOP_REQUIRED","仅可核实停机，不能继续业务写入")
    if success or held:
        require(row.status in ("reported","stop_unknown") and row.receipt and args.get("receipt_id")==row.receipt["id"]
                and row.receipt["attempt_id"]==a.id and row.receipt["generation"]==a.generation
                and row.receipt["input_digest"]==a.input_digest and row.receipt["epoch"]==row.epoch
                and row.receipt["result_digest"]==digest(a.result) and row.receipt["files"]==files,
                "RECEIPT_REQUIRED","必须先取得并核对本步回执")
        run.check_outputs(a.code,a)
        # 已收成果遇撤权或失联，只存保全记录，不代替本人决定是否采用。
        a.state,a.updated_at=("held_result" if held else "passed"),at.isoformat()
        if success and a.code=="S6":
            from task_center.opc.delivery import Deliveries,verified_summary
            db.flush()
            fresh=Run(svc,space,goal,run.task,run.plan)
            submitted=Deliveries(db,svc.actor).freeze(space,goal,fresh,verified_summary(a.result),a.id,
                                                      device_lease=row)
            main=main_row(db,goal)
            require(main and main["id"]==row.lease_id and not main["active"]
                    and main["version"]==row.lease_version,"LEASE_CONFLICT","送验后主租约未释放")
            svc.action(space,goal,svc.task(space,goal),"set_ai_execution",ai_execution_confirmed=False)
            delivery=dict(id=submitted.delivery_id,version=submitted.delivery_version,round=submitted.round,
                          fingerprint=submitted.fingerprint,status="pending_review")
        goal.version+=1
        schedule.close(r,"held_result" if held else "done",at)
        schedule.item(db,goal).reason="held_result" if held else "pending_review" if delivery else "waiting"
        if success and a.code=="S5":
            from task_center.opc.quality import finalize
            finalize(run,a,grant,at.isoformat())
    else:
        require(not row.receipt,"RECEIPT_REQUIRED","已有成果，请核对原回执，不得按故障重跑")
        reason=outcome if eligible else "interrupted"
        if reason=="transient" and files:
            reason="interrupted"
        goal.version+=1
        schedule.failure(db,r,reason,stopped=True,at=at)
    if not delivery:
        drop_write(svc,space,goal,row)
    current=current_grant(db,goal)
    if current and current.action=="revoked" and run.task["ai_execution_confirmed"]:
        svc.action(space,goal,run.task,"set_ai_execution",ai_execution_confirmed=False)
        if current.snapshot.get("pause_on_stop") and not cmd:
            svc.action(space,goal,svc.task(space,goal),"pause",reason="本人要求暂停，原端停机已核实")
    row.stopped_at=at.isoformat()
    row.status="held_result" if held else "stopped" if success else "failed"
    row.stop=dict(stopped=True,status=row.status,attempt_id=a.id,epoch=row.epoch,at=row.stopped_at,
                  registered=len(files),outcome=outcome if success or held else r.failure,retry_at=r.retry_at)
    if delivery:
        row.stop={**row.stop,"delivery":delivery}
    if missing_files:
        row.stop={**row.stop,"local_only":missing_files,"checkpoint_id":proof["id"]}
    if args.get("never_started"):
        row.stop={**row.stop,"never_started":True}
    db.flush()
    events.enqueue(db,goal,"step_stopped",row.id)
    from task_center.opc.controls import finish_stop
    finish_stop(svc,space,goal,row)
    return row.stop


def uncertain(db,goal,r,row):
    if row.status not in ACTIVE:
        return
    row.status=r.status="stop_unknown"
    if not row.receipt:
        db.get(Attempt,row.attempt_id).state="stopping"
    schedule.item(db,goal).reason="stop_unknown"
    events.enqueue(db,goal,"stop_unknown",row.id)


def expire(factory,*,at=None):
    at=at or clock()
    with factory() as db:
        ids=db.scalars(select(StepLease.id).where(StepLease.status.in_(ACTIVE))).all()
    count=0
    for ident in ids:
        try:
            with factory() as db, SpaceService(db,None)._transaction():
                row=db.get(StepLease,ident)
                if row.status not in ACTIVE:
                    continue
                r=db.get(Reservation,row.reservation_id)
                goal=db.get(Goal,r.goal_id)
                d=db.get(Device,row.device_id)
                user=db.get(User,goal.owner_id)
                try:
                    svc=Execution(db,principal_for_user(user))
                    space=svc.require(goal.space_id)
                    authority(svc,space,goal,r,row,d,at)
                    continue
                except AppError:
                    uncertain(db,goal,r,row)
            count+=1
        except Exception:
            logger.error("OPC lease reconciliation rolled back")
    return count


def execute(svc,space,d,name,args,r,goal):
    db=svc.db
    at=clock()
    identity=dict(credential_id=d.credential_id,tool=name,request_id=args["request_id"])
    prior=db.scalar(select(IdempotencyRecord).filter_by(**identity))
    if prior:
        require(prior.parameter_hash==digest(args),"IDEMPOTENCY_KEY_REUSED","同号请求的参数不同")
        from task_center.opc.replays import count
        count(db,goal.id,name)
    row=row_for(db,r)
    if name=="claim_opc_step":
        if not prior:
            row=claim(svc,space,goal,r,d,args,at)
        elif row and row.status=="stop_unknown" and prior.result==term(row):
            # 领取回执可能在途中丢失。仅同一设备的同号重试可取得原停机绑定，绝不重发材料包。
            from task_center.opc.controls import pending
            from task_center.opc.recovery import round_for
            if (pending(db,goal,row) and row.credential_id==d.credential_id
                    and row.device_id==d.id and matches(main_row(db,goal),row)):
                return dict(**term(row),stop_only=True,task_id=goal.task_id,goal_id=goal.id,round=round_for(db,r))
        require(row and row.status=="running" and (not prior or prior.result==term(row)),
                "LEASE_CONFLICT","尝试或租约已变化")
        run,a,grant=authority(svc,space,goal,r,row,d,at)
        response=term(row)
        data=dict(**response,step=protocol.package(run,grant,a,d,at=at))
    elif prior:
        if name!="stop_opc_step":
            authority(svc,space,goal,r,row,d,at)
            require(prior.result.get("binding")==bound(row),"LEASE_CONFLICT","已产生新租约版本")
        return prior.result
    else:
        check_binding(row,args)
        if name=="stop_opc_step":
            response=stop(svc,space,goal,r,row,d,args,at)
        elif name=="record_opc_checkpoint" and row.status=="stop_unknown":
            from task_center.opc.controls import pending
            from task_center.opc.recovery import register
            require(pending(db,goal,row) and matches(main_row(db,goal),row),
                    "STOP_REQUIRED","仅在本人要求停止时允许登记原端已存位置")
            _,a,_=snapshot(svc,space,goal,r,row,d)
            response=dict(binding=bound(row),checkpoint=register(db,r,a,args,at,stopping=True))
        else:
            run,a,grant=authority(svc,space,goal,r,row,d,at)
            if name=="renew_opc_step":
                response=renew(svc,space,goal,row,at)
            elif name=="record_opc_checkpoint":
                from task_center.opc.recovery import register
                response=dict(binding=bound(row),checkpoint=register(svc.db,r,a,args,at))
            elif name in ("put_opc_output","report_opc_step"):
                from task_center.opc.reports import accept
                response=accept(svc,run,r,row,a,name,args,at)
            else:
                raise AppError("OPC_LEASE_REQUIRED","请先核对步骤回报条件",409)
        data=response
    # 凭证幂等表只存范围、代次和摘要。重放领取必须重新核对后构造材料包。
    if not prior:
        db.add(IdempotencyRecord(**identity,parameter_hash=digest(args),result=response))
        db.flush()
    return data


def handle(svc,space,d,name,args):
    db=svc.db
    r=db.scalar(select(Reservation).filter_by(id=args["reservation_id"],device_id=d.id))
    if not r:
        missing()
    goal=svc.find(space,r.goal_id)
    try:
        with db.begin_nested():
            return execute(svc,space,d,name,args,r,goal)
    except AppError as exc:
        # 回滚全部业务变化后，仅留同一绑定设备的迟到记录。不能借错误探查别人的预约。
        row=row_for(db,r)
        if row and row.credential_id==d.credential_id:
            where=dict(execution_id=row.id,operation=name,request_digest=digest(args))
            if not db.scalar(select(StepDenial.id).filter_by(**where)):
                db.add(StepDenial(id=uid(),**where,version=args.get("lease_version",0),
                    generation=args.get("generation",0),reason=exc.code,created_at=now()))
                db.commit()
        raise
