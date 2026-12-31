"""个人 MCP 入口。凭证只允许访问明确列出的操作，不能借该入口执行网页决定。"""
from datetime import datetime,timedelta,timezone
from hmac import compare_digest

from pydantic import ValidationError
from sqlalchemy import delete,select

from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.devices import Device,ONLINE_SECONDS,device_for,key_hash
from task_center.entrypoints.mcp.models import IdempotencyRecord
from task_center.models import Project,User,now,uid
from task_center.opc import events,schedule
from task_center.opc.contract import CLIENTS,PROTOCOL,allowed
from task_center.opc.execution import Execution,Run,checked_file,require
from task_center.opc.goals import digest,missing
from task_center.opc.grants import current_grant,instant,permission
from task_center.opc.models import Goal,Reservation,Rework
from task_center.opc.plans import latest,validate_sources


def heartbeat(svc,space,key,args):
    db=svc.db
    if args["protocol"]!=PROTOCOL or (args["client"],args["version"]) not in CLIENTS:
        raise AppError("OPC_CLIENT","当前版本未开放个人步骤，请在本人网页办理",409)
    at=datetime.now(timezone.utc)
    recent=at-timedelta(seconds=ONLINE_SECONDS)
    d=device_for(db,key)
    proof=key_hash(args["device_key"])
    if d and (d.client!=args["client"] or not compare_digest(d.key_hash,proof)):
        raise AppError("DEVICE_CONFLICT","本机身份不匹配",409)
    identity=dict(credential_id=key.id,tool="opc_device_heartbeat",request_id=args["request_id"])
    old=db.scalar(select(IdempotencyRecord).filter_by(**identity))
    if old:
        require(d and old.parameter_hash==digest(args),"IDEMPOTENCY_KEY_REUSED","请使用新的请求编号")
        return old.result
    if d and (instant(d.last_seen_at)<=recent or not args["enabled"] or not args["workspace_ready"]):
        # 恢复心跳先核对上一次空窗，不让新心跳抹去未确认的停机。
        from task_center.opc.leases import row_for,uncertain
        held=db.scalar(select(Reservation).filter_by(device_id=d.id).where(Reservation.slot_goal.is_not(None)))
        if held and held.attempt_id:
            uncertain(db,svc.find(space,held.goal_id),held,row_for(db,held))
    recovered=d and (not d.enabled or instant(d.last_seen_at)<=recent or
                     "opc_workspace_ready" not in d.capabilities)
    if not d:
        d=Device(id="opc-"+uid(),credential_id=key.id,key_hash=proof,client=args["client"],name=key.name)
        db.add(d)
    d.version=args["version"]
    d.last_seen_at=at.isoformat()
    d.enabled=args["enabled"]
    d.capabilities=["execute",PROTOCOL]+(["opc_workspace_ready"] if args["workspace_ready"] else [])
    for capability in ("source_check_v1", "special_checks_v1", "context_refs_v1"):
        if args.get(capability) is True:
            d.capabilities.append(capability)
    db.flush()
    if recovered and d.enabled and args["workspace_ready"]:
        events.device_returned(db,svc.actor,d)
    response=dict(id=d.id,protocol=PROTOCOL,connection_id=key.id,user_id=key.user_id,enabled=d.enabled and not d.paused,
                  last_seen_at=d.last_seen_at,dispatch_disabled=events.disabled(db,space.id))
    db.add(IdempotencyRecord(**identity,parameter_hash=digest(args),result=response))
    db.execute(delete(IdempotencyRecord).where(IdempotencyRecord.credential_id==key.id,
        IdempotencyRecord.tool=="opc_device_heartbeat",
        IdempotencyRecord.created_at<(at-timedelta(hours=1)).isoformat()))
    return response


def machine(db,key,args):
    d=device_for(db,key)
    if not d or not compare_digest(d.key_hash,key_hash(args["device_key"])):
        raise AppError("DEVICE_CONFLICT","请先在绑定的设备确认连接",409)
    return d


def binding(record,run,grant):
    return dict(reservation_id=record.id,input_digest=record.input_digest,grant_version=grant.version,
                goal_version=run.goal.version,task_version=run.task["version"],plan_version=run.plan.version)


def ready(svc,space,d,record,at):
    db=svc.db
    if (events.disabled(db,space.id) or record.status!="reserved" or d.id!=record.device_id
            or record.retry_index and instant(record.created_at)>at):
        return None
    goal=svc.find(space,record.goal_id)
    plan=latest(db,goal)
    grant=current_grant(db,goal)
    task=svc.task(space,goal)
    if (not grant or not plan or grant.id!=record.grant_id or task["id"]!=record.task_id
            or plan.id!=record.plan_id or record.goal_version!=goal.version or record.slot_goal!=goal.id
            or record.task_version!=task["version"] or record.slot_device!=schedule.slot(space.owner_id,d)):
        return None
    state,_,steps=events.assess(db,goal,grant,plan,events.proof(db,goal),at)
    if state!="ready" or record.code not in steps:
        return None
    run=Run(svc,space,goal,task,plan)
    if (record.input_digest!=digest(run.inputs[record.code])
            or schedule.limits(db,space,goal,run,grant,record.code,at)
            or schedule.device_block(db,svc,space,goal,run,grant,d.id,at,record)):
        return None
    return run,grant


def discover(svc,space,d):
    from task_center.opc.leases import clock
    at=clock()
    db=svc.db
    record=db.scalar(select(Reservation).join(Goal,Goal.id==Reservation.slot_goal).where(
        Reservation.device_id==d.id,Goal.space_id==space.id,Goal.owner_id==space.owner_id))
    eligible=ready(svc,space,d,record,at) if record else None
    if not eligible:
        return dict(items=[])
    run,grant=eligible
    return dict(items=[dict(**binding(record,run,grant),code=record.code,goal_id=record.goal_id)])


def package(run,grant,attempt,device,*,at=None):
    """仅用于成功领取后的响应。原始材料只随指定步骤进入本次执行目录。"""
    code=attempt.code
    require(code in run.nodes and attempt.goal_id==run.goal.id and attempt.plan_id==run.plan.id
            and attempt.inputs==run.inputs[code] and digest(attempt.inputs)==attempt.input_digest
            and attempt.state=="running" and attempt.mode=="auto" and run.current(code)==attempt
            and not permission(run.svc,run.space,run.goal,run.task,run.plan,grant,device_id=device.id,at=at),
            "ATTEMPT_CHANGED","步骤范围或尝试已变化")
    from task_center.opc.autonomy import applicable_scope
    scope=applicable_scope(run.db,run.space,run.goal,run.plan,grant)
    n=run.nodes[code]
    role=n["role"]
    require(n in scope["steps"] and n["role"] in scope["roles"] and not n["manual"]
            and scope["tools"][role]==run.spec["roles"][role]["tools"]
            and scope["materials"]==run.goal.materials,"GRANT_CHANGED","本轮授权范围已变化")
    refs=run.inputs[code]["materials"]
    sources=validate_sources(run.db,run.space,run.goal,refs)
    references=[dict(id=r.id,name=r.name,version=r.version,sha256=r.sha256,location=ref["location"],
                     text=r.content) for r,ref in zip(sources,refs)]
    predecessors={}
    # 额外等待条件仅影响排期，不能借由添加依赖扩大岗位读取范围。
    necessary={"Q1":{"S1"},"S3":{"S1","S2"},"S4":{"S1"},"S5":{"S3","S4"},"S6":{"S5","D1"}}
    for k,ident in run.inputs[code]["predecessors"].items():
        prev=run.current(k)
        require(prev and prev.id==ident and run.states[k]=="passed","ATTEMPT_CHANGED","前置步骤发生变化")
        if k not in necessary.get(code,()):
            continue
        # 文档中只标示获准来源的位置。对外草稿无来源路径，复核员也不读撰稿人的自评。
        fields={"S1":("version_from","version_to"),"S2":("summary",),
                "S5":("verdicts",),"D1":("summary",)}.get(k,())
        evidence={name:prev.result[name] for name in fields}
        if code=="S3" and k=="S1":
            evidence["sources"]=[{name:ref[name] for name in ("name","version","location")}
                                 for ref in prev.inputs["materials"]]
        files=[]
        if code=="S5":
            run.check_outputs(k,prev)
            for ref in run.outputs[ident]:
                _,file=checked_file(run.db,run.goal,ref)
                files.append(dict(kind=ref["kind"],sha256=ref["sha256"],text=file["text"]))
        predecessors[k]=dict(attempt_id=ident,result=evidence,files=files)
    extra={}
    if attempt.inputs.get("context_refs"):
        extra["context_refs"] = attempt.inputs["context_refs"]
    if code in ("S3","S5") and run.spec.get("special_checks"):
        extra["special_checks"]=run.spec["special_checks"]
        # 仅传递同单、同计划、同授权上一代已核实的缺项编号。复核意见的自由文本不进入文档员会话。
        if code=="S3" and attempt.generation>1 and grant.snapshot.get("quality_rework"):
            event=run.db.scalar(select(Rework).filter_by(auto_slot=run.goal.id,plan_id=run.plan.id,grant_id=grant.id))
            if event and event.snapshot["before"]["S3"]["generation"]==attempt.generation-1:
                issue=event.snapshot.get("issue") or {}
                failed={c["id"] for c in issue.get("special_review",[]) if not c["passed"]}
                ids=[c["id"] for c in extra["special_checks"] if c["id"] in failed]
                if ids:
                    extra["repair_ids"]=ids
    return dict(**extra,protocol=PROTOCOL,task_id=run.goal.task_id,goal_id=run.goal.id,round=scope["bound"]["round"],
                code=code,attempt_id=attempt.id,generation=attempt.generation,input_digest=attempt.input_digest,
                title=run.goal.title if code in ("S1","D1") else "",role=role,role_version=scope["roles"][role],
                skill=run.spec["roles"][role]["skill"],skill_version=run.spec["roles"][role]["skill_version"],
                fresh_session=True,materials=references,predecessors=predecessors,
                # S2 只接收通用骨架要求。自由填写的验收项可能直接含争议版本或客户信息。
                criteria={} if code=="S2" else run.inputs[code]["criteria"],
                outputs=n["outputs"],check=n["check"],tools=scope["tools"][role],timeout=n["timeout"],
                directory=scope["directory"].format(attempt=attempt.id),forbidden=scope["forbidden"])


def draft(svc,space,key,args):
    from task_center.opc.api import CreateGoal
    try:
        body=CreateGoal(**{k:v for k,v in args.items() if k!="request_id"},entry="plugin",space_id=space.id,
                        request_id=digest([key.id,args["request_id"]]),channel="personal_mcp")
    except ValidationError:
        raise AppError("VALIDATION_ERROR","请核对草稿字段") from None
    try:
        g=svc.create_goal(body)
    except AppError as exc:
        if exc.code=="GOAL_SIMILAR":
            raise AppError("GOAL_SIMILAR","请在个人网页核对相似草稿",409) from None
        raise
    return dict(goal_id=g["id"],task_id=g["task"]["id"],status=g["task"]["status"],version=g["version"])


def invoke(db,key,actor,name,args):
    user=db.get(User,actor.id)
    if (not user or not user.active or user.must_change_password or user.role=="viewer"
            or actor.agent_id!=key.id or key.user_id!=actor.id or not allowed(key,name)):
        raise AppError("FORBIDDEN","没有此项个人授权",403)
    # 仅用于核对委托人当前范围，禁止将网页动作名或任意任务参数透传给服务。
    svc=Execution(db,principal_for_user(user))
    space=svc.home()
    project=Project.__table__.c
    if key.project_ids!=[space.project_id] or db.scalar(select(project.status).where(project.id==space.project_id))!="active":
        missing()
    if name=="draft_opc_goal":
        return draft(svc,space,key,args)
    if name=="get_opc_goal":
        goal=svc.find(space,args["goal_id"])
        task=svc.task(space,goal)
        if "opc:execute" in key.scopes:
            d=device_for(db,key)
            grant=current_grant(db,goal)
            if (not d or not grant or d.id not in grant.snapshot.get("devices",[]) or
                    permission(svc,space,goal,task,latest(db,goal),grant,device_id=d.id)):
                missing()
        cursor=events.cursor_for(db,goal)
        return dict(goal_id=goal.id,status=task["status"],version=goal.version,
                    reason=cursor.reason if cursor else "",plan_version=latest(db,goal).version if latest(db,goal) else 0)
    if name=="opc_device_heartbeat":
        return heartbeat(svc,space,key,args)
    d=machine(db,key,args)
    if name=="list_opc_steps":
        return discover(svc,space,d)
    if name=="get_opc_step_receipt":
        from task_center.opc.recovery import get
        return get(svc,space,d,args)
    from task_center.opc.leases import handle
    return handle(svc,space,d,name,args)
