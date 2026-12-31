"""质量返工不改图或验收项。真实尝试编号和输入快照决定旧证据是否可继续使用。"""
from sqlalchemy import select

from task_center.agent_runner.opc_document import document_issue, special_review
from task_center.models import now, uid
from task_center.opc import advice, autonomy, costs, schedule
from task_center.opc.execution import checked_file, require
from task_center.opc.goals import digest
from task_center.opc.grants import current_grant
from task_center.opc.models import CostCall, Decision, Reservation, Rework


def used(db,goal):
    return bool(db.scalar(select(Rework.id).filter_by(auto_slot=goal.id)))


def waiting(db,goal):
    return db.scalar(select(Decision.id).filter_by(goal_id=goal.id,kind="quality",state="open"))


def verify(run,grant,result):
    checks=result["verdicts"]
    failed={k:v.get("issue") for k,v in checks.items() if not v["passed"]}
    require(all(v["evidence"].strip() and (not v.get("issue") or not v["passed"]) for v in checks.values()),
            "REVIEW_INCOMPLETE","请逐项说明依据，不能将未解决的问题标为通过")
    special = run.spec.get("special_checks")
    if not failed and not grant.snapshot.get("quality_rework") and not special:
        return None
    documents={}
    for code in ("S3","S4"):
        attempt=run.current(code)
        require(attempt and run.states[code]=="passed","EVIDENCE_CHANGED","请使用当前有效产物")
        run.check_outputs(code,attempt)
        for ref in run.outputs[attempt.id]:
            _,record=checked_file(run.db,run.goal,ref)
            documents[ref["kind"]]=dict(ref,text=record["text"] or "")
    pair=run.current("S1").result
    issues = []
    if special:
        rows, issues = special_review(documents["checklist"], special)
        require(rows == result.get("special_review"), "REVIEW_INCOMPLETE", "专项意见与本轮检查表逐项复核不一致")
    actual=document_issue(documents,pair["version_from"],pair["version_to"],issues)
    require((not actual and not failed) or (actual and failed=={actual[0]:actual[1]}),
            "REVIEW_INCOMPLETE","核对意见需与当前文件、位置和预期一致")
    if not actual:
        return None
    key,issue=actual
    ref=documents[issue["kind"]]
    if issues and issue["rule"].startswith("special_"):
        issue = dict(issue, special_review=rows, special_checks=special)
    return dict(issue,criterion=key,file_id=ref["id"],filename=ref["filename"],
                target="S4" if issue["kind"]=="reply_draft" else "S3")


def capture(run,attempt,calls):
    return dict(id=attempt.id,plan_id=attempt.plan_id,generation=attempt.generation,
                input_digest=attempt.input_digest,result_digest=digest(attempt.result),
                files=run.outputs[attempt.id],call_id=calls.get(attempt.id))


def call_index(db,goal):
    return dict(db.execute(select(Reservation.attempt_id,CostCall.id)
                .join(CostCall,CostCall.reservation_id==Reservation.id)
                .where(Reservation.goal_id==goal.id,Reservation.attempt_id.is_not(None))).all())


def remember(run,key,mode,reason,targets,*,issue=None,note="",estimate=None):
    db,goal=run.db,run.goal
    event=digest([mode,key])
    old=db.scalar(select(Rework).filter_by(goal_id=goal.id,trigger_key=event))
    if old:
        return old
    impacted=advice.affected(run.spec["nodes"],targets)
    keep=[k for k in run.nodes if k not in impacted and run.states[k]=="passed"]
    calls=call_index(db,goal)
    before={k:capture(run,run.current(k),calls) for k in run.nodes if run.current(k)}
    grant=current_grant(db,goal)
    row=Rework(id=uid(),goal_id=goal.id,plan_id=run.plan.id,grant_id=grant.id if grant else None,
               trigger_key=event,mode=mode,reason=reason,auto_slot=goal.id if mode=="auto" else None,
               snapshot=dict(plan_version=run.plan.version,targets=targets,affected=impacted,kept=keep,
                             before=before,issue=issue,note=note,estimate=estimate),
               created_at=now())
    db.add(row)
    db.flush()
    return row


def view(run):
    db,goal=run.db,run.goal
    rows=list(db.scalars(select(Rework).filter_by(goal_id=goal.id).order_by(Rework.created_at.desc(),Rework.id.desc())))
    result=dict(used=int(any(row.auto_slot for row in rows)),maximum=1,history=[])
    if not rows:
        return result
    calls=call_index(db,goal)
    for row in rows:
        snap=row.snapshot
        after={}
        for code in snap["affected"]:
            previous=snap["before"].get(code,{}).get("generation",0)
            # 对照紧邻的后继代次。后续再次返工时不改写上一次的对照。
            newer=next((a for a in run.attempts[code] if a.generation==previous+1),None)
            if newer:
                after[code]=capture(run,newer,calls)
        result["history"].append(dict(snap,id=row.id,after=after,mode=row.mode,reason=row.reason,at=row.created_at))
    return result


def check_budget(run,grant,targets):
    db,goal=run.db,run.goal
    tries,elapsed=schedule.usage(db,goal)
    steps=[run.nodes[k] for k in advice.affected(run.spec["nodes"],targets)]
    price=costs.policy(db,goal)
    quotes=[price[costs.category(n["id"])] for n in steps]
    estimate=dict(attempts=len(steps),seconds=60*sum(n["timeout"] for n in steps),
                  max_micros=sum(quotes) if None not in quotes else None,currency=price["currency"],
                  attempts_used=tries,elapsed=elapsed,budget_version=price["version"])
    scope=grant.snapshot
    if used(db,goal):
        return "quality_limit",estimate
    if not autonomy.enabled(db,goal.space_id) or scope["level"]!="bounded" or not scope.get("quality_rework"):
        return "approval_required",estimate
    if tries+len(steps)>min(12,scope["max_attempts"]):
        return "attempt_limit",estimate
    if elapsed+estimate["seconds"]>scope["max_minutes"]*60:
        return "budget",estimate
    if not costs.can_add_check(db,goal,steps):
        return "money_limit",estimate
    return "",estimate


def finalize(run,attempt,grant,stamp):
    """只在原端提交完整停机回执后失效旧尝试，已校验本轮授权及主租约。"""
    issue=verify(run,grant,attempt.result)
    if not issue:
        return
    db,goal=run.db,run.goal
    target=issue["target"]
    reason,estimate=check_budget(run,grant,[target])
    row=remember(run,attempt.id,"owner" if reason else "auto",reason or "verified_defect",[target],
                 issue=issue,note=attempt.result["verdicts"][issue["criterion"]]["evidence"],estimate=estimate)
    for a in (run.current(target),attempt):
        a.state,a.opinion,a.updated_at="returned",row.snapshot["note"],stamp
    db.flush()
    if reason:
        from task_center.opc.decisions import create_card
        affected=row.snapshot["affected"]
        key=digest([goal.id,attempt.id,issue])
        details=dict(kind="quality",fact_digest=key,plan_version=run.plan.version,
                     plan_digest=run.spec["fingerprint"],due_at=goal.due_at,sources=[],direct=[target],
                     indirect=[k for k in affected if k!=target],independent=row.snapshot["kept"],
                     options=["manual","pause"],recommendation="manual",issue=issue,reason=reason,review_id=attempt.id)
        create_card(db,run.space,goal,run.plan,details)
        schedule.item(db,goal).reason="quality_decision"


def verify_decision(run,card):
    if card.kind!="quality":
        return False
    review=run.current("S5")
    issue=card.context["issue"]
    return bool(review and review.id==card.context["review_id"] and review.state=="returned"
                and run.current(issue["target"]).state=="returned"
                and digest([run.goal.id,review.id,issue])==card.fact_digest
                and any(r["id"]==issue["file_id"] and r["sha256"]==issue["sha256"]
                        for r in run.outputs[run.current(issue["target"]).id]))
