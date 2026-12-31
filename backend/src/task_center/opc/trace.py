"""仅投影服务生成的标识、受控枚举和计量值。不回传输入、工具参数、回复、令牌及账单原号。"""
from sqlalchemy import select

from task_center.opc import costs
from task_center.opc.models import (Adjustment,Attempt,Checkpoint,Control,CostRecord,Decision,DecisionAnswer,
    Gate,Grant,Plan,PlanningCall,Replay,Reservation,Rework,StepDenial,StepLease,Submission)


STEPS={"S1","S2","S3","S4","S5","S6","Q1","D1"}
REASONS=set("""PROPOSAL_INVALID CHECKS_INVALID PLAN_SPECIAL_LIMIT PLAN_STEP PLAN_CRITERIA PLAN_CYCLE PLAN_DEPENDENCY PLAN_FIELD PLAN_LIMIT PLAN_ROLE PLAN_UNREACHABLE
multiple_consistent_sources PLAN_INVALID INVALID_PLAN VERSION_CONFLICT PRIOR_CHANGED FORBIDDEN TASK_STATE PLAN_CHANGED
VALIDATION_ERROR SCOPE_CHANGED PLAN_SCOPE MODEL_CONTRACT ROLE_SCOPE ROLE_DISABLED CHECKPOINT_CONFLICT
INPUT_CHANGED ATTEMPT_CHANGED LEASE_CONFLICT STOP_REQUIRED GRANT_CHANGED IDEMPOTENCY_KEY_REUSED
RECEIPT_REQUIRED INVENTORY_REQUIRED FILE_CHANGED EVIDENCE_CHANGED BUDGET_EXHAUSTED OPC_LEASE_REQUIRED
REVIEW_INCOMPLETE OUTPUT_CONFLICT FILE_REJECTED VERSION_EVIDENCE RESULT_INVALID RESULT_CONFLICT
approval_required changed generic_first consistent_sources multi_source multiple_sources backup_device
unclear_sources preview_changed insufficient_limit customer recipient sources directory criteria deadline budget
permissions quality_limit quote_missing money_limit currency_mismatch settlement_required attempt_limit
transient permission interrupted failed revoke control decision disabled revoked plan_changed task_state
quality_decision invalid_issue active_lease expired offline waiting_inputs stop_unknown
version_conflict missing_evidence device_unavailable task_confirmation ceiling review_failed quality
authority_changed source_changed role_disabled role_changed grant_changed due scope invalid_receipt""".split())


def reason(value):
    return value if isinstance(value,str) and value in REASONS else "other"


def steps(nodes):
    return [dict(code=n["id"],requires=[v for v in n.get("requires",[]) if v in STEPS])
            for n in nodes if isinstance(n,dict) and n.get("id") in STEPS]


def timeline(db,goal):
    rows=[]
    def owned(model):
        return db.scalars(select(model).filter_by(goal_id=goal.id))
    def add(at,kind,ident,status,**facts):
        rows.append(dict(at=at,kind=kind,id=ident,status=status,**facts))

    add(goal.created_at,"goal",goal.id,"created")
    for call in owned(PlanningCall):
        proposal=call.result.get("proposal") or {}
        add(call.created_at,"model",call.id,call.status,calls=call.calls,consent=call.consent,
            steps=steps(proposal.get("nodes",[])),errors=[reason(v) for v in call.result.get("errors",[])])
    for plan in owned(Plan):
        add(plan.created_at,"plan",plan.id,"saved",version=plan.version,previous_id=plan.previous_id,
            steps=steps(plan.snapshot["nodes"]))
    for change in owned(Adjustment):
        add(change.created_at,"adjustment",change.id,change.outcome,reason=reason(change.reason),
            source=change.source,plan_id=change.before_id,next_id=change.after_id,grant_id=change.grant_id)
    for g in owned(Grant):
        add(g.created_at,"grant",g.id,g.action,version=g.version,plan_id=g.plan_id,
            level=g.snapshot.get("level"),round=g.snapshot.get("bound",{}).get("round"))
    for card in owned(Decision):
        add(card.created_at,"decision",card.id,card.kind,plan_id=card.plan_id)
        if card.closed_at:
            add(card.closed_at,"decision_closed",card.id,card.state)
    query=select(DecisionAnswer).join(Decision,Decision.id==DecisionAnswer.decision_id)
    for entry in db.scalars(query.where(Decision.goal_id==goal.id)):
        add(entry.created_at,"answer",entry.id,entry.option,decision_id=entry.decision_id,version=entry.revision)
    for r in owned(Reservation):
        add(r.created_at,"reservation",r.id,"reserved",plan_id=r.plan_id,grant_id=r.grant_id,code=r.code,
            retry=r.retry_index,attempt_id=r.attempt_id)
        if r.ended_at:
            add(r.ended_at,"release",r.id,r.status,elapsed=r.elapsed,reason=reason(r.failure) if r.failure else None)
    for a in owned(Attempt):
        add(a.started_at,"attempt",a.id,a.mode,code=a.code,plan_id=a.plan_id,generation=a.generation)
        if a.state!="running":
            add(a.updated_at,"result",a.id,a.state,code=a.code,generation=a.generation)
    attempts=select(Attempt.id).filter_by(goal_id=goal.id)
    for saved in db.scalars(select(Checkpoint).where(Checkpoint.attempt_id.in_(attempts))):
        add(saved.observed_at,"checkpoint",saved.id,"registered",attempt_id=saved.attempt_id,
            round=saved.round,files=len(saved.proof["files"]))
    leased=select(StepLease).where(StepLease.task_id==goal.task_id,StepLease.attempt_id.in_(attempts))
    for lease in db.scalars(leased):
        add(lease.created_at,"execution",lease.id,"claimed",epoch=lease.epoch,reservation_id=lease.reservation_id,
            attempt_id=lease.attempt_id,generation=lease.generation)
        if lease.receipt:
            add(lease.receipt["at"],"receipt",lease.receipt["id"],"received",execution_id=lease.id,
                attempt_id=lease.attempt_id,files=len(lease.receipt["files"]))
        if lease.stopped_at:
            add(lease.stopped_at,"stop",lease.id,lease.status,epoch=lease.epoch,attempt_id=lease.attempt_id)
    for refusal in db.scalars(select(StepDenial).where(
            StepDenial.execution_id.in_(leased.with_only_columns(StepLease.id)))):
        add(refusal.created_at,"denial",refusal.id,refusal.operation,reason=reason(refusal.reason),
            execution_id=refusal.execution_id,version=refusal.version,generation=refusal.generation)
    for cmd in owned(Control):
        add(cmd.created_at,"control",cmd.id,cmd.action,version=cmd.version,execution_id=cmd.execution_id)
        if cmd.applied_at:
            add(cmd.applied_at,"applied",cmd.id,cmd.action,execution_id=cmd.execution_id)
    for gate in db.scalars(select(Gate).filter_by(space_id=goal.space_id,owner_id=goal.owner_id)):
        if goal.id in gate.impact["targets"]:
            add(gate.created_at,"limit",gate.id,gate.channel,version=gate.version)
    for row in owned(Rework):
        add(row.created_at,"rework",row.id,row.mode,reason=reason(row.reason),grant_id=row.grant_id,plan_id=row.plan_id)
    for entry in owned(Submission):
        add(entry.created_at,"delivery",entry.delivery_id,"pending_review",round=entry.round,
            version=entry.delivery_version,attempt_id=entry.attempt_id)
        if entry.decision:
            add(entry.decided_at,"review",entry.delivery_id,entry.decision,round=entry.round,version=entry.delivery_version)
    for call in costs.summary(db,goal)["calls"]:
        add(call["created_at"],"cost",call["id"],call["status"],code=call["code"],source=call["kind"],
            currency=call["currency"],quote_micros=call["quote_micros"],reserved_micros=call["reserved_micros"],
            settled=call["settled"],elapsed=call["elapsed"],reservation_id=call["reservation_id"],
            planning_id=call["planning_id"],actual=call["actual"])
    for entry in owned(CostRecord):
        add(entry.created_at,"bill",entry.id,entry.kind,call_id=entry.call_id,sequence=entry.sequence,
            currency=entry.currency,micros=entry.micros,final=entry.final)
    for replay in owned(Replay):
        add(replay.last_at,"duplicate",replay.id,replay.operation,count=replay.count)
    return sorted(rows,key=lambda r:r["at"])
