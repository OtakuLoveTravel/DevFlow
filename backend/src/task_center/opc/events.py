"""同库事件。消费者只读业务事实并计算就绪状态，不在事务内联系模型或设备。"""
from datetime import datetime,timezone
import logging
import os

from sqlalchemy import func, select

from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.entrypoints.mcp.models import TaskLease
from task_center.models import Task,User,now,uid
from task_center.opc.execution import RETRY_STATES,Run
from task_center.opc.goals import Goals,digest
from task_center.opc.grants import current_grant,permission
from task_center.opc.models import Attempt,BusinessEvent,Goal,Grant,Output,Submission,Wake
from task_center.opc.plans import latest
from task_center.opc.service import SpaceService

logger=logging.getLogger(__name__)
_restored=False


def disabled(db=None,space_id=None):
    if os.getenv("TASK_CENTER_OPC_ENABLED")!="1":
        return "pilot_off"
    if os.getenv("TASK_CENTER_DISABLE_SCHEDULER")=="1":
        return "scheduler_off"
    if os.getenv("TASK_CENTER_OPC_AUTOMATION")!="1":
        return "automation_off"
    if db is not None and space_id is not None:
        from task_center.opc.gates import held
        if held(db,space_id,"dispatch"):
            return "dispatch_paused"
    return ""


def enqueue(db,goal,kind,key,*,due=None):
    scope=dict(goal_id=goal.id,event_key=digest([kind,key]))
    old=db.scalar(select(BusinessEvent).filter_by(**scope))
    if old:
        from task_center.opc.replays import count
        count(db,goal.id,"event")
        return old
    plan=latest(db,goal)
    if not plan:
        raise AppError("PLAN_REQUIRED","待处理事件必须绑定已保存计划",409)
    grant=current_grant(db,goal)
    seq=db.scalar(select(func.max(BusinessEvent.sequence)).filter_by(goal_id=goal.id)) or 0
    stamp=now()
    row=BusinessEvent(id=uid(),**scope,kind=kind,plan_id=plan.id,goal_version=goal.version,
                      grant_version=grant.version if grant else 0,sequence=seq+1,created_at=stamp,
                      due_at=due.astimezone(timezone.utc).isoformat() if due else stamp)
    db.add(row)
    db.flush()
    return row


def device_returned(db,actor,device):
    if os.getenv("TASK_CENTER_OPC_ENABLED")!="1":
        return
    task=Task.__table__.c
    query=select(Goal).join(Grant,Grant.goal_id==Goal.id).join(Task.__table__,task.id==Goal.task_id).where(
        Goal.owner_id==actor.id,Grant.action=="authorized",task.status.in_(("todo","in_progress"))).distinct()
    for goal in db.scalars(query):
        grant=current_grant(db,goal)
        if grant.action=="authorized" and device.id in grant.snapshot["devices"]:
            enqueue(db,goal,"device_returned",[device.id,device.last_seen_at])


def cursor_for(db,goal):
    return db.scalar(select(Wake).filter_by(goal_id=goal.id))


def close_goal(db,goal,status):
    """同事务结束提醒、预约、重试及未来事件。保留历史和本次核对依据。"""
    from task_center.opc.models import Decision
    from task_center.opc import schedule
    stamp=now()
    schedule.release_pending(db,goal,status)
    for card in db.scalars(select(Decision).filter_by(goal_id=goal.id,state="open")):
        card.state,card.closed_at,card.active_key=status,stamp,None
        card.version+=1
    for item in db.scalars(pending(db,goal)):
        item.processed_at,item.result=stamp,"closed"
    q=schedule.item(db,goal)
    if q:
        q.reason,q.next_at,q.pinned=status,None,False
    cursor=cursor_for(db,goal) or Wake(id=uid(),goal_id=goal.id)
    cursor.sequence=db.scalar(select(func.max(BusinessEvent.sequence)).filter_by(goal_id=goal.id)) or 0
    cursor.state,cursor.reason,cursor.ready,cursor.next_at="held",status,[],None
    cursor.checked_at,cursor.proof=stamp,proof(db,goal)
    db.add(cursor)
    db.flush()


def proof(db,goal):
    # 不以过期推断停机，也不把模型请求成功当成交付回执。
    lease=TaskLease.__table__.c
    active=db.execute(select(lease.version,lease.active).where(lease.task_id==goal.task_id)).first()
    row=db.scalar(select(Submission).filter_by(goal_id=goal.id).order_by(Submission.round.desc()).limit(1))
    attempts=db.execute(select(Attempt.id,Attempt.state,Attempt.generation,Attempt.input_digest)
                        .filter_by(goal_id=goal.id).order_by(Attempt.id)).all()
    outputs=db.execute(select(Output.attempt_id,Output.kind,Output.sha256)
                       .join(Attempt,Attempt.id==Output.attempt_id).where(Attempt.goal_id==goal.id)
                       .order_by(Output.id)).all()
    return dict(lease_version=active.version if active else 0,lease_active=bool(active and active.active),
                delivery_version=row.delivery_version if row else 0,decision=row.decision if row else None,
                attempts=len(attempts),outputs=len(outputs),
                attempt_digest=digest([list(item) for item in [*attempts,*outputs]]))


def pending(db,goal):
    return select(BusinessEvent).filter_by(goal_id=goal.id,processed_at=None)


def progress(db,goal):
    from task_center.opc.leases import history
    cursor=cursor_for(db,goal)
    query=select(BusinessEvent).filter_by(goal_id=goal.id)
    return dict(disabled=disabled(db,goal.space_id),leases=history(db,goal),pending=db.scalar(select(func.count()).select_from(pending(db,goal).subquery())),
                cursor={k:getattr(cursor,k) for k in (
                    "sequence","state","reason","ready","proof","checked_at","next_at")} if cursor else None,
                events=[dict(sequence=e.sequence,kind=e.kind,due_at=e.due_at,result=e.result,processed_at=e.processed_at)
                        for e in db.scalars(query.order_by(BusinessEvent.sequence.desc()).limit(30))])


def assess(db,goal,grant,plan,current,at):
    if current["lease_active"]:
        from task_center.opc.models import StepLease
        row=db.scalar(select(StepLease).filter_by(task_id=goal.task_id,lease_version=current["lease_version"])
                      .where(StepLease.status.in_(("running","reported"))))
        reason="in_flight" if row and row.expires_at>at.isoformat() else "stop_unknown"
        return "held",reason,[]
    if current["delivery_version"] and current["decision"]!="reject":
        return "held","accepted" if current["decision"]=="accept" else "pending_review",[]
    user=db.get(User,goal.owner_id)
    if not user or not user.active or user.must_change_password or user.role=="viewer":
        return "held","disabled",[]
    svc=Goals(db,principal_for_user(user))
    try:
        space=svc.require(goal.space_id)
        task=svc.task(space,goal)
        reason=permission(svc,space,goal,task,plan,grant,at=at)
    except AppError:
        return "held","disabled",[]
    if reason:
        return "held",reason,[]
    run=Run(svc,space,goal,task,plan)
    if run.quality_pending:
        return "held","quality_decision",[]
    if "held_result" in run.states.values():
        return "held","held_result",[]
    if run.occupied:
        return "held","in_flight",[]
    ready=[k for k,state in run.states.items() if state in RETRY_STATES and not run.nodes[k]["manual"]
           and not any(g["step"]==k for g in run.spec["gaps"])]
    if ready:
        safe=[]
        for code in ready:
            try:
                run.check_predecessors(code)
                safe.append(code)
            except AppError:
                continue
        return ("ready","",safe) if safe else ("held","evidence_changed",[])
    return "held","waiting_inputs",[]


def _reduce(db,goal,at):
    stamp=at.isoformat()
    batch=list(db.scalars(pending(db,goal).where(BusinessEvent.due_at<=stamp)
                          .order_by(BusinessEvent.sequence.desc())))
    if not batch:
        return 0
    cursor=cursor_for(db,goal)
    plan=latest(db,goal)
    grant=current_grant(db,goal)
    applied=False
    for event in batch:
        event.processed_at=stamp
        if (applied or cursor and cursor.sequence>=event.sequence or not plan or plan.id!=event.plan_id
                or (grant.version if grant else 0)!=event.grant_version or goal.version!=event.goal_version):
            event.result="superseded"
            continue
        record=proof(db,goal)
        if plan.snapshot["gaps"] and event.kind == "request_decision":
            from task_center.opc.decisions import sync_published
            sync_published(db, goal, plan)
        state,reason,ready=assess(db,goal,grant,plan,record,at)
        if state=="ready" and grant.snapshot["level"]=="bounded":
            from task_center.opc.autonomy import prepare
            replacement=prepare(db,goal,grant,plan)
            if replacement:
                event.result="adjusted"
                plan,event=replacement
                event.processed_at=stamp
                state,reason,ready=assess(db,goal,grant,plan,record,at)
        if state=="held":
            from task_center.opc.schedule import release_pending
            release_pending(db,goal,reason)
        if cursor is None:
            cursor=Wake(id=uid(),goal_id=goal.id)
            db.add(cursor)
        cursor.sequence=event.sequence
        cursor.checked_at=stamp
        cursor.state,cursor.reason,cursor.ready,cursor.proof=state,reason,ready,record
        cursor.next_at=db.scalar(select(func.min(BusinessEvent.due_at)).filter_by(
            goal_id=goal.id,processed_at=None,goal_version=goal.version,
            grant_version=event.grant_version,plan_id=plan.id).where(
                BusinessEvent.due_at>stamp,BusinessEvent.sequence>event.sequence))
        event.result="applied"
        applied=True
    return int(applied)


def consume(factory,*,at=None,limit=24):
    if disabled():
        return 0
    at=(at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    with factory() as db:
        work=db.scalars(select(BusinessEvent.goal_id).where(
            BusinessEvent.processed_at.is_(None),BusinessEvent.due_at<=at.isoformat())
            .group_by(BusinessEvent.goal_id).order_by(func.min(BusinessEvent.due_at),BusinessEvent.goal_id)
            .limit(limit)).all()
    count=0
    for ident in work:
        try:
            with factory() as db, SpaceService(db,None)._transaction():
                goal=db.get(Goal,ident)
                if goal:
                    applied=_reduce(db,goal,at)
            count+=applied if goal else 0
        except Exception:
            # 单目标失败不改游标、不吞待办，也不中止其他目标及原团队扫描。
            logger.error("OPC event consumption rolled back")
    return count


def reconcile(factory):
    if disabled():
        return
    from task_center.opc.decisions import restore
    restore(factory)
    with factory() as db:
        known=db.execute(select(Goal,Wake.proof).join(Wake,Wake.goal_id==Goal.id)
                         .where(Wake.reason.notin_(("accepted","cancelled","revoked")))).all()
        ids=[goal.id for goal,stored in known if proof(db,goal)!=stored]
    for ident in ids:
        with factory() as db, SpaceService(db,None)._transaction():
            goal=db.get(Goal,ident)
            if goal is None:
                continue
            record=proof(db,goal)
            if record!=cursor_for(db,goal).proof:
                enqueue(db,goal,"reconcile",[goal.version,record])


def cycle(factory):
    global _restored
    if disabled():
        return 0
    if not _restored:
        reconcile(factory)
        _restored=True
    from task_center.opc.schedule import dispatch
    from task_center.opc.leases import expire
    expire(factory)
    count=consume(factory)
    dispatch(factory)
    return count
