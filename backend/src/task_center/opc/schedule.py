"""只预约，不代领。设备与目标的唯一槽位必须在同一个短事务内取得。"""
from datetime import datetime, timedelta, timezone
import logging
from math import ceil
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import object_session

from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.devices import ONLINE_SECONDS, Device, RunRequest, effective_reservations
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
from task_center.models import User, uid
from task_center.opc import events
from task_center.opc.advice import affected
from task_center.opc.execution import Execution, Run, require
from task_center.opc.goals import Goals, digest
from task_center.opc.grants import current_grant, instant, permission
from task_center.opc.models import Attempt, BusinessEvent, Goal, Grant, Plan, QueueItem, Reservation, Wake
from task_center.opc.plans import latest
from task_center.opc.service import SpaceService

logger=logging.getLogger(__name__)
BACKOFF=(30,120)


def slot(owner_id,device):
    return digest([owner_id,device.key_hash])


def guard_team_capacity(db,device,owner_id):
    # 试点关闭后，未确认停止的实例仍占用设备。原团队租约的续办不会进入这里。
    record=db.scalar(select(Reservation).filter_by(slot_device=slot(owner_id,device)))
    if record and record.status=="reserved" and events.disabled():
        release_pending(db,db.get(Goal,record.goal_id),"disabled")
        return
    if record:
        raise AppError("DEVICE_BUSY","本机尚有在途执行，请在设备空闲后再领取",409)


def busy(db,owner_id,device,*,own=None):
    from task_center.handoff import assignment_stop_ids
    occupied=db.scalar(select(Reservation).filter_by(slot_device=slot(owner_id,device)))
    if occupied and occupied!=own:
        return True
    machines=select(Device.id).join(AgentCredential).where(
        AgentCredential.user_id==owner_id,Device.key_hash==device.key_hash)
    if db.scalar(effective_reservations(RunRequest.id).where(RunRequest.device_id.in_(machines)).limit(1)):
        return True
    leases=db.execute(select(TaskLease.task_id,TaskLease.active).join(
        Device,Device.credential_id==TaskLease.credential_id).where(Device.id.in_(machines))).all()
    return any(x.active for x in leases) or bool(assignment_stop_ids(db,[x.task_id for x in leases]))


def active(db,goal):
    return db.scalar(select(Reservation).filter_by(slot_goal=goal.id))


def item(db,goal,at=None):
    q=db.scalar(select(QueueItem).filter_by(goal_id=goal.id))
    if not q and at:
        q=QueueItem(id=uid(),goal_id=goal.id,pinned=False,reason="waiting",waiting_since=at.isoformat())
        db.add(q)
    return q


def usage(db,goal):
    count=db.scalar(select(func.count(Attempt.id)).filter_by(goal_id=goal.id))
    extra,seconds=db.execute(select(func.count(Reservation.id).filter(Reservation.attempt_id.is_(None)),
        func.coalesce(func.sum(Reservation.elapsed),0)).where(
            Reservation.goal_id==goal.id,Reservation.started_at.is_not(None))).one()
    from task_center.opc.models import CostCall
    model_seconds=db.scalar(select(func.coalesce(func.sum(CostCall.elapsed),0)).filter_by(goal_id=goal.id,kind="planning"))
    return count+extra,seconds+model_seconds


def close(record,status,at):
    record.status=status
    record.ended_at=at.isoformat()
    record.slot_goal=record.slot_device=None
    if record.started_at:
        record.elapsed=max(1,ceil((at-instant(record.started_at)).total_seconds()))
    from task_center.opc.costs import close_step
    db=object_session(record)
    if db is not None:
        close_step(db,record)


def release_pending(db,goal,reason):
    record=active(db,goal)
    if record and record.status=="reserved":
        close(record,"withdrawn",datetime.now(timezone.utc))
        record.failure=reason
        item(db,goal).reason="revoked" if reason=="revoke" else "waiting"


def failure(db,record,reason,*,at,stopped):
    require(record.slot_goal and record.status in ("reserved","running","stop_unknown"),
            "RESERVATION_CLOSED","此预约已经结束")
    goal=db.get(Goal,record.goal_id)
    record.started_at=record.started_at or at.isoformat()
    record.failure=reason
    q=item(db,goal,at)
    q.next_at=None
    if not stopped:
        q.reason=record.status="stop_unknown"
        return
    close(record,"failed",at)
    if record.attempt_id:
        attempt=db.get(Attempt,record.attempt_id)
        attempt.state="failed"
        attempt.updated_at=at.isoformat()
    plan=db.get(Plan,record.plan_id)
    n=next(n for n in plan.snapshot["nodes"] if n["id"]==record.code)
    grant=db.get(Grant,record.grant_id)
    retries=min(n["retries"],grant.snapshot["max_retries"],len(BACKOFF))
    if reason!="transient" or grant!=current_grant(db,goal):
        q.reason=reason
    elif record.retry_index>=retries:
        q.reason="retry_exhausted"
    else:
        due=at+timedelta(seconds=BACKOFF[record.retry_index])
        q.reason="retry_wait"
        record.retry_at=q.next_at=due.isoformat()
        events.enqueue(db,goal,"retry_due",record.id,due=due)
    events.enqueue(db,goal,"attempt_failed",record.id)


def limits(db,space,goal,run,grant,code,at):
    from task_center.opc.autonomy import applicable_scope
    scope=applicable_scope(db,space,goal,run.plan,grant)
    if not scope:
        return "step_scope"
    if (len(run.nodes)>min(8,scope["max_steps"]) or run.spec["nodes"]!=scope["steps"]
            or run.spec["role_versions"]!=scope["roles"] or run.nodes[code]["manual"]):
        return "step_scope"
    policy=run.spec["policy"]
    local=at.astimezone(ZoneInfo(space.timezone)).strftime("%H:%M")
    from task_center.opc.roles import Roles
    live=Roles(db,run.svc.actor).current_role(space,"manager")["policy"]
    if not all(p["work_start"]<=local<=p["work_end"] for p in (policy,live)):
        return "outside_hours"
    tries,elapsed=usage(db,goal)
    if tries>=min(12,scope["max_attempts"]):
        return "attempt_limit"
    if elapsed+run.nodes[code]["timeout"]*60>scope["max_minutes"]*60:
        return "budget"
    from task_center.opc.costs import check_step
    return check_step(db,goal,code,active(db,goal))


def device_block(db,svc,space,goal,run,grant,device_id,at,own=None):
    reason=permission(svc,space,goal,run.task,run.plan,grant,device_id=device_id,at=at)
    if reason:
        return reason
    d=db.get(Device,device_id)
    if instant(d.last_seen_at)<=at-timedelta(seconds=ONLINE_SECONDS):
        return "offline"
    if "opc_workspace_ready" not in d.capabilities:
        return "workspace"
    if busy(db,space.owner_id,d,own=own):
        return "capacity"
    return ""


def priority(nodes,ready):
    return sorted(((len(affected(nodes,[k])),k) for k in ready),key=lambda pair:(-pair[0],pair[1]))


def waiting(db):
    rows=db.execute(select(Goal,Wake,QueueItem,Plan).join(Wake,Wake.goal_id==Goal.id)
        .join(BusinessEvent,(BusinessEvent.goal_id==Goal.id)&(BusinessEvent.sequence==Wake.sequence))
        .join(Plan,Plan.id==BusinessEvent.plan_id).outerjoin(QueueItem,QueueItem.goal_id==Goal.id)
        .where(Wake.state=="ready",~select(Reservation.id).where(
            Reservation.slot_goal==Goal.id,Reservation.status!="reserved").exists()))
    order=[]
    for goal,wake,q,plan in rows:
        rank=priority(plan.snapshot["nodes"],wake.ready)
        order.append((not(q and q.pinned),instant(goal.due_at),-rank[0][0] if rank else 0,
                      q.waiting_since if q else wake.checked_at,goal.created_at,goal.id,goal.version,wake.sequence))
    return sorted(order)


def _reserve(db,goal,version,sequence,at):
    from task_center.opc import costs
    costs.lock(db,goal)
    wake=events.cursor_for(db,goal)
    current=active(db,goal)
    if current and current.status!="reserved":
        return 0
    if not wake or wake.state!="ready" or wake.sequence!=sequence or goal.version!=version:
        return 0
    if db.scalar(events.pending(db,goal).where(BusinessEvent.due_at<=at.isoformat()).limit(1)):
        return 0
    q=item(db,goal,at)

    def hold(reason,until=None):
        if current:
            release_pending(db,goal,reason)
        q.reason,q.next_at=reason,until
        return 0

    plan,grant=latest(db,goal),current_grant(db,goal)
    stamp=db.scalar(select(BusinessEvent).filter_by(goal_id=goal.id,sequence=sequence))
    if (not grant or not plan or stamp.goal_version!=version or stamp.grant_version!=grant.version
            or stamp.plan_id!=plan.id):
        return hold("changed")
    state,reason,ready=events.assess(db,goal,grant,plan,events.proof(db,goal),at)
    if state!="ready":
        return hold(reason)
    svc=Goals(db,principal_for_user(db.get(User,goal.owner_id)))
    space=svc.require(goal.space_id)
    run=Run(svc,space,goal,svc.task(space,goal),plan)
    eligible=set(wake.ready).intersection(ready)
    if not eligible:
        return hold("waiting_inputs")
    from task_center.opc import autonomy
    default=priority(run.spec["nodes"],eligible)[0][1]
    code=autonomy.order(run,grant,eligible,default)
    retry_index=0
    last=db.scalar(select(Reservation).filter_by(goal_id=goal.id,grant_id=grant.id,plan_id=plan.id)
                   .where(Reservation.started_at.is_not(None)).order_by(Reservation.ordinal.desc()).limit(1))
    if last and last.status=="failed":
        if not last.retry_at:
            return hold("retry_exhausted" if last.failure=="transient" else last.failure)
        if instant(last.retry_at)>at:
            return hold("retry_wait",last.retry_at)
        if last.code not in eligible or digest(run.inputs[last.code])!=last.input_digest:
            return hold("changed")
        code,retry_index=last.code,last.retry_index+1
    reason=limits(db,space,goal,run,grant,code,at)
    if reason:
        return hold(reason)
    devices=[current.device_id] if current else grant.snapshot["devices"]
    reasons=[]
    for ident in devices:
        reason=device_block(db,svc,space,goal,run,grant,ident,at,current)
        if reason:
            reasons.append(reason)
            continue
        inputs=digest(run.inputs[code])
        if current:
            if (current.task_version!=run.task["version"] or current.goal_version!=version
                    or current.input_digest!=inputs or current.grant_id!=grant.id):
                return hold("changed")
            return 0
        ordinal=1+(db.scalar(select(func.max(Reservation.ordinal)).filter_by(goal_id=goal.id)) or 0)
        if grant.snapshot["level"]=="bounded" and (code!=default or reasons):
            autonomy.log(db,goal,["slot",ordinal],"template","scheduled","backup_device" if reasons else "generic_first",
                         dict(step=code,default=default,device=ident,reasons=reasons,attempt=ordinal),plan=plan,grant=grant)
        reservation=Reservation(id=uid(),goal_id=goal.id,task_id=goal.task_id,plan_id=plan.id,grant_id=grant.id,
            ordinal=ordinal,
            device_id=ident,slot_goal=goal.id,slot_device=slot(space.owner_id,db.get(Device,ident)),code=code,
            input_digest=inputs,status="reserved",retry_index=retry_index,created_at=at.isoformat(),
            elapsed=0,goal_version=goal.version,task_version=run.task["version"])
        db.add(reservation)
        db.flush()
        costs.reserve_step(db,goal,reservation,run.nodes[code]["timeout"]*60)
        q.reason,q.next_at="reserved",None
        return 1
    return hold("capacity" if "capacity" in reasons else reasons[0])


def dispatch(factory,*,at=None):
    if events.disabled():
        return 0
    at=(at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    with factory() as db:
        candidates=waiting(db)
    count=0
    for *_,ident,version,sequence in candidates:
        try:
            with factory() as db, SpaceService(db,None)._transaction():
                taken=_reserve(db,db.get(Goal,ident),version,sequence,at)
            count+=taken
        except AppError:
            logger.warning("OPC queue state changed")
    return count


class Queue(Execution):
    def state(self,goal_id):
        space=self.home(active=False)
        goal=self.find(space,goal_id)
        self.task(space,goal)
        row=active(self.db,goal)
        q=item(self.db,goal)
        grant=current_grant(self.db,goal)
        wake=events.cursor_for(self.db,goal)
        tries,elapsed=usage(self.db,goal)
        reason=q.reason if q else "waiting"
        if wake and wake.state=="held":
            reason=wake.reason
        if not grant or grant.action!="authorized":
            reason="revoked" if grant and grant.action=="revoked" else "approval_required"
        if wake and wake.reason in ("accepted","cancelled"):
            reason=wake.reason
        if row:
            reason=row.status
        waiting=reason in {"waiting","offline","capacity","workspace","outside_hours","waiting_inputs","retry_wait"}
        return dict(reason=reason,code=row.code if row else None,pinned=bool(q and q.pinned),
                    can_pin=bool(waiting and grant and grant.action=="authorized" and not row and space.status=="active"),
                    next_at=q.next_at if q else None,attempts=tries,seconds=elapsed,disabled=events.disabled(self.db,space.id))

    def pin(self,goal_id,data):
        with self._transaction():
            space,goal,run,receipt=self._begin(goal_id,"pin",data)
            if not run:
                return self.view(space,goal)
            require(self.state(goal_id)["can_pin"],"QUEUE_STATE","只能调整本人等待中的目标")
            item(self.db,goal,datetime.now(timezone.utc)).pinned=data.pinned
            return self._finish(space,goal,receipt)
