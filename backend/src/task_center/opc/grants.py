"""授权只针对本人、当前计划与当前送验轮。所有设备入口都要重新计算有效范围。"""
from datetime import datetime, timezone

from sqlalchemy import func, select

from task_center.core.errors import AppError
from task_center.devices import Device
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
from task_center.entrypoints.mcp.service import credential_expired
from task_center.models import Project, Task, User, now, uid
from task_center.opc.contract import CLIENTS,allowed
from task_center.opc import gates
from task_center.opc.execution import Execution, Run, require
from task_center.opc.goals import digest
from task_center.opc.models import Grant, Submission
from task_center.opc.plans import latest, validate_sources
from task_center.opc.roles import Roles
from task_center.opc.service import _version
from task_center.opc.special_checks import context_refs
from task_center.services import ai_execution_ready


def utcnow():
    return datetime.now(timezone.utc)


def instant(value):
    try:
        parsed=datetime.fromisoformat(value)
        if parsed.tzinfo:
            return parsed.astimezone(timezone.utc)
    except (TypeError,ValueError,OverflowError):
        pass
    raise AppError("VALIDATION_ERROR","请使用带时区的有效日期时间",422)


def current_grant(db,goal):
    return db.scalar(select(Grant).filter_by(goal_id=goal.id).order_by(Grant.version.desc()).limit(1))


def delivery_round(db,goal):
    return 1+(db.scalar(select(func.max(Submission.round)).filter_by(goal_id=goal.id)) or 0)


def eligible_devices(db,space,materials,spec):
    """订阅必须显式允许个人执行。普通团队订阅即使有所有项目范围也不会获权。"""
    user=db.get(User,space.owner_id)
    if not user or user.must_change_password or not user.active or user.role=="viewer":
        return {}
    devices={}
    required = {"execute", "opc_step_v1"}
    if spec.get("special_checks"):
        required.add("special_checks_v1")
    if context_refs(spec):
        required.add("context_refs_v1")
    rows=db.execute(select(Device,AgentCredential).join(AgentCredential).where(
        AgentCredential.user_id==space.owner_id,AgentCredential.created_by==space.owner_id,
        Device.enabled.is_(True),Device.paused.is_(False),AgentCredential.active.is_(True))
        .order_by(Device.id).execution_options(populate_existing=True))
    for d,c in rows:
        if (not allowed(c,"list_opc_steps") or not required <= set(d.capabilities)
                or d.mode!="automatic" or credential_expired(c) or not d.key_hash
                or (d.client,d.version) not in CLIENTS or c.project_ids!=[space.project_id]
                or c.source_file_ids and not {m["id"] for m in materials}<=set(c.source_file_ids)):
            continue
        devices[d.id]=(d,c)
    return devices


def binding(pair):
    device,credential=pair
    return digest([device.id,device.key_hash,device.client,device.version,credential.id])


def plan_bound(space,goal,plan,round_no):
    return dict(owner=space.owner_id, space=space.id, task=goal.task_id, customer=goal.customer_id,
                goal=goal.id, plan=plan.id, plan_version=plan.version, plan_digest=plan.snapshot["fingerprint"],
                round=round_no)


def signed_plan(plan):
    spec=dict(plan.snapshot)
    return spec.pop("fingerprint",None)==digest(spec)


def instructions(grant):
    return ("仅允许在本人确认的计划与文件范围内逐步办理，按步回报并等待本人终验。"
            "禁止对外发送、部署、付款或修改来源。授权摘要 "+grant.fingerprint)


def check_plan(svc,space,goal,task,plan,at):
    db=svc.db
    if space.status!="active" or not svc._enabled():
        return "disabled"
    from task_center.codex_relay import LIVE
    from task_center.workbench_models import CodexRelay
    relay=CodexRelay.__table__.c
    if db.scalar(select(relay.id).where(relay.task_id==goal.task_id,relay.state.in_(LIVE)).limit(1)):
        return "relay_busy"
    if task["status"] not in ("todo","in_progress") or task["blocked_reason"]:
        return "task_state"
    if db.scalar(select(Project.__table__.c.status).where(Project.__table__.c.id==space.project_id))!="active":
        return "project_paused"
    if instant(goal.due_at)<=at:
        return "due"
    if not signed_plan(plan) or latest(db,goal).id!=plan.id:
        return "plan_changed"
    spec=plan.snapshot
    if spec["materials"]!=goal.materials:
        return "source_changed"
    try:
        validate_sources(db,space,goal,goal.materials)
    except AppError:
        return "source_changed"
    if (spec["input_digest"]!=digest([goal.title,goal.customer_id,goal.criteria,goal.materials,goal.due_at])
            or spec["criteria"]!={chr(65+i):v for i,v in enumerate(goal.criteria)}):
        return "plan_changed"
    roles=Roles(db,svc.actor)
    for key,version in spec["role_versions"].items():
        try:
            if roles.resolve(space,key,version)!=spec["roles"][key]:
                return "role_changed"
        except AppError:
            return "role_disabled"
    return ""


def permission(svc,space,goal,task,plan,grant,*,device_id=None,at=None):
    at=at or utcnow()
    db=svc.db
    if not grant or grant.action!="authorized":
        return "revoked" if grant and grant.action=="revoked" else "approval_required"
    if gates.held(db,space.id,"dispatch"):
        return "dispatch_paused"
    if grant!=current_grant(db,goal) or grant.created_by!=goal.owner_id or grant.task_id!=goal.task_id:
        return "grant_changed"
    from task_center.opc.autonomy import applicable_scope, ceiling, minimum
    scope=applicable_scope(db,space,goal,plan,grant)
    if not scope:
        return "grant_changed"
    if scope["bound"]!=plan_bound(space,goal,plan,delivery_round(db,goal)):
        return "round_changed"
    if instant(scope["expires_at"])<=at:
        return "expired"
    blocked=check_plan(svc,space,goal,task,plan,at)
    if blocked:
        return blocked
    from task_center.opc import costs
    if scope.get("budget",costs.DEFAULT)!=costs.policy(db,goal):
        return "budget_changed"
    if (scope["directory"]!=f"opc/{goal.id}/{scope['bound']['round']}/{{attempt}}/outputs"
            or scope["materials"]!=goal.materials or scope["steps"]!=plan.snapshot["nodes"]
            or scope["roles"]!=plan.snapshot["role_versions"] or scope["forbidden"]!=plan.snapshot["forbidden"]
            or scope["tools"]!={k:r["tools"] for k,r in plan.snapshot["roles"].items()}):
        return "grant_changed"
    current=Roles(db,svc.actor).current_role(space,"manager")["policy"]
    if scope["level"] not in ("fixed","bounded") or minimum(scope["level"],ceiling(current,plan.snapshot,db,space.id))!=scope["level"]:
        return "ceiling"
    if scope["max_minutes"]>current["max_minutes"]:
        return "limit"
    with svc.ledger(space,goal.customer_id) as tasks:
        parent=tasks.db.get(Task,goal.task_id)
        entry=(parent.ai_confirmations or {}).get(svc.actor.id,{}) if parent else {}
        if (not task["ai_execution_confirmed"] or not parent or not ai_execution_ready(parent,svc.actor.id)
                or entry.get("relay_id") or entry.get("instructions")!=instructions(grant)):
            return "task_confirmation"
    pairs=eligible_devices(db,space,goal.materials,plan.snapshot)
    if any(n["id"]=="Q1" for n in scope["steps"]) or scope.get("adjustment",{}).get("read_only_step"):
        pairs={k:p for k,p in pairs.items() if "source_check_v1" in p[0].capabilities}
    candidates=[device_id] if device_id else scope["devices"]
    if not any(k in pairs and scope["bindings"].get(k)==binding(pairs[k]) for k in candidates):
        return "device_unavailable"
    return ""


def grant_view(svc,space,goal,task,plan,view):
    from task_center.opc.autonomy import applicable_scope, summary
    from task_center.opc.quality import waiting
    from task_center.opc.events import disabled
    row=current_grant(svc.db,goal)
    reason=permission(svc,space,goal,task,plan,row)
    status=row.action if row else "unapproved"
    if row and (not applicable_scope(svc.db,space,goal,plan,row) or row.snapshot["bound"]["round"]!=delivery_round(svc.db,goal)):
        status="outdated"
    view["autonomy"]=summary(svc,space,goal,plan)
    authorized=status=="authorized"
    allowed=view["allowed_actions"]
    options=[]
    if space.status=="active" and task["status"] in ("todo","in_progress","paused"):
        if task["ai_execution_confirmed"] or authorized or status=="approved":
            allowed.append("revoke")
        if task["status"]!="paused" and not task["ai_execution_confirmed"] and not authorized and not waiting(svc.db,goal):
            if status=="approved" and not (plan.snapshot.get("reapproval") and any(
                    node["manual"] for node in plan.snapshot["nodes"])):
                allowed.append("authorize")
                options=[dict(id=d.id,name=d.name,client=d.client,version=d.version)
                         for d,c in eligible_devices(svc.db,space,goal.materials,plan.snapshot).values()]
            elif status!="approved" and (plan.snapshot["policy"]["ceiling"]!="suggest" or plan.snapshot.get("reapproval")):
                allowed.append("approve_plan")
    if authorized:
        options=[dict(id=d.id,name=d.name,client=d.client,version=d.version)
                 for d,c in eligible_devices(svc.db,space,goal.materials,plan.snapshot).values()
                 if d.id in row.snapshot.get("devices",[]) and row.snapshot.get("bindings",{}).get(d.id)==binding((d,c))]
    scheduler=disabled(svc.db,space.id)
    if "authorize" in allowed and gates.held(svc.db,space.id,"dispatch"):
        allowed.remove("authorize")
    view["authorization"]=dict(status=status, version=row.version if row else 0, scheduler=scheduler,
        permitted=not reason, reason=reason, devices=options,
        scope=row.snapshot if row else None, fingerprint=row.fingerprint if row else "",
        history=[dict(version=r.version,action=r.action,at=r.created_at,plan_id=r.plan_id,fingerprint=r.fingerprint)
                 for r in svc.db.scalars(select(Grant).filter_by(goal_id=goal.id).order_by(Grant.version.desc()))])
    if view.get("control",{}).get("waiting"):
        allowed[:]=[k for k in allowed if k not in ("approve_plan","authorize","revoke")]


class Grants(Execution):
    def _record(self,goal,plan,action,snapshot):
        previous=current_grant(self.db,goal)
        row=Grant(id=uid(),goal_id=goal.id,task_id=goal.task_id,plan_id=plan.id,created_by=self.actor.id,
                  version=1+(previous.version if previous else 0),action=action,snapshot=snapshot,
                  fingerprint=digest(snapshot),created_at=now())
        self.db.add(row)
        self.db.flush()
        return row

    def approve(self,goal_id,data):
        with self._transaction():
            space,goal,run,receipt=self._begin(goal_id,"approve_plan",data)
            if not run:
                return self.view(space,goal)
            require(data.confirmed and data.plan_digest==run.spec["fingerprint"],
                    "OWNER_CONFIRMATION","请重新核对并批准当前计划")
            require(not run.quality_pending and not run.task["ai_execution_confirmed"] and not run.occupied
                    and not check_plan(self,space,goal,run.task,run.plan,utcnow()),
                    "APPROVAL_STATE","请先发布并核对在途状态")
            prev=current_grant(self.db,goal)
            bound=plan_bound(space,goal,run.plan,delivery_round(self.db,goal))
            require(not prev or prev.action=="revoked" or prev.snapshot["bound"]!=bound,
                    "APPROVAL_STATE","本轮已批准")
            self._record(goal,run.plan,"approved",dict(bound=bound))
            return self._finish(space,goal,receipt)

    def _preview(self,space,goal,run,data):
        require(not gates.held(self.db,space.id,"dispatch"),"DISPATCH_PAUSED","本人已暂停本空间派发，请先核实在途执行")
        row=current_grant(self.db,goal)
        bound=plan_bound(space,goal,run.plan,delivery_round(self.db,goal))
        require(row and row.action=="approved" and row.snapshot==dict(bound=bound)
                and row.created_by==space.owner_id and digest(row.snapshot)==row.fingerprint,
                "APPROVAL_REQUIRED","请先批准本轮计划")
        at=utcnow()
        require(not run.quality_pending and not run.occupied and not run.task["ai_execution_confirmed"] and
                not check_plan(self,space,goal,run.task,run.plan,at),"APPROVAL_STATE","计划或主单条件已变化")
        current=self.current_role(space,"manager")["policy"]
        spec=run.spec
        from task_center.opc.autonomy import ceiling, minimum, operation_scope
        require(minimum(data.level,ceiling(current,spec,self.db,space.id))==data.level,
                "AUTONOMY_LIMIT","已超出当前空间或本单上限")
        require(all(not n["manual"] for n in run.nodes.values()),"MANUAL_PLAN","此计划含手动步骤，请由本人办理")
        expires=instant(data.expires_at)
        require(at<expires<=instant(goal.due_at),"GRANT_EXPIRY","授权必须在交付期限内有效")
        require(data.max_minutes<=min(current["max_minutes"],spec["policy"]["max_minutes"])
                and len(run.nodes)<=8 and len(run.nodes)<=data.max_attempts,
                "GRANT_LIMIT","请核对总时间、步骤数和尝试限额")
        pairs=eligible_devices(self.db,space,goal.materials,spec)
        require(len(data.devices)==len(set(data.devices)) and set(data.devices)<=pairs.keys(),
                "DEVICE_SCOPE","仅能选择本人获准的执行设备")
        rule=operation_scope(self,run,data,pairs)
        choice=dict(devices=sorted(data.devices),expires_at=expires.isoformat(),level=data.level,
                    max_minutes=data.max_minutes,max_attempts=data.max_attempts)
        if rule:
            choice.update(reorder=data.reorder,extra_check=data.extra_check,alternate_writer=data.alternate_writer,
                          quality_rework=data.quality_rework)
        from task_center.opc import costs
        scope=dict(**choice,bound=bound,budget=costs.policy(self.db,goal),bindings={k:binding(pairs[k]) for k in choice["devices"]},
                   materials=goal.materials,roles=spec["role_versions"],steps=spec["nodes"],
                   tools={k:r["tools"] for k,r in spec["roles"].items()},
                   directory=f"opc/{goal.id}/{bound['round']}/{{attempt}}/outputs",
                   forbidden=spec["forbidden"],max_steps=8,concurrency=1,max_retries=2)
        if rule:
            scope["adjustment"]=rule
        previous=self.db.scalar(select(Grant).filter_by(goal_id=goal.id,action="authorized")
                                .order_by(Grant.version.desc()).limit(1))
        old=previous.snapshot if previous else {}
        return dict(grant_version=row.version,choice=choice,scope=scope,fingerprint=digest(scope),
                    changes=[k for k,val in scope.items() if val!=old.get(k)])

    def preview_grant(self,goal_id,data):
        space=self.home()
        goal=self.find(space,goal_id)
        task=self.task(space,goal)
        plan=latest(self.db,goal)
        _version(goal.version,data.expected_version)
        _version(task["version"],data.task_version)
        _version(plan.version if plan else 0,data.plan_version)
        return self._preview(space,goal,Run(self,space,goal,task,plan),data)

    def authorize(self,goal_id,data):
        with self._transaction():
            space,goal,run,receipt=self._begin(goal_id,"authorize",data)
            if not run:
                return self.view(space,goal)
            require(data.confirm_task and data.confirm_scope,"OWNER_CONFIRMATION","请本人分别确认主单和计划范围")
            preview=self._preview(space,goal,run,data)
            _version(preview["grant_version"],data.grant_version)
            require(preview["fingerprint"]==data.fingerprint,"PREVIEW_CHANGED","授权预览已变化")
            require(not self._leased(goal),"STOP_REQUIRED","须先核对原端停机")
            row=self._record(goal,run.plan,"authorized",preview["scope"])
            self.action(space,goal,run.task,"set_ai_execution",ai_execution_confirmed=True,
                        ai_instructions=instructions(row))
            require(not permission(self,space,goal,self.task(space,goal),run.plan,row),
                    "GRANT_CHANGED","未形成有效双层授权")
            return self._finish(space,goal,receipt)

    def _leased(self,goal):
        t=TaskLease.__table__.c
        return self.db.scalar(select(t.id).where(t.task_id==goal.task_id,t.active.is_(True)))

    def revoke(self,goal_id,data):
        with self._transaction():
            space,goal,run,receipt=self._begin(goal_id,"revoke",data)
            if not run:
                return self.view(space,goal)
            row=current_grant(self.db,goal)
            _version(row.version if row else 0,data.grant_version)
            require(run.task["ai_execution_confirmed"] or row and row.action in ("approved","authorized"),
                    "APPROVAL_STATE","没有可撤回的授权")
            bound=plan_bound(space,goal,run.plan,delivery_round(self.db,goal))
            self._record(goal,run.plan,"revoked",dict(bound=bound,reason=data.reason))
            # 原任务撤权会释放旧租约。尚未核实停机时，先撤销计划许可，保留写入占用。
            if run.task["ai_execution_confirmed"] and not self._leased(goal):
                self.action(space,goal,run.task,"set_ai_execution",ai_execution_confirmed=False)
            return self._finish(space,goal,receipt)
