"""将有效 S6 清单固定到原任务交付。经营者逐版决定，不推断任何外部业务结果。"""
from copy import deepcopy

from sqlalchemy import func, select

from task_center.core.errors import AppError
from task_center.models import Delivery, Task, now, uid
from task_center.opc.execution import ATTACHMENTS, Execution, require, checked_file
from task_center.opc.goals import digest
from task_center.opc.models import Goal, Submission, StepDenial, StepLease


EXTERNAL = ("send", "implementation", "deployment", "settlement")
RETURN_TO = {"A":"S1", "B":"S3", "C":"S4"}


def verify_receipt(run,code,a):
    """沿用旧轮成果时仍要核实对应的独立回执。本人手工步骤不要求虚构设备。"""
    from task_center.opc.leases import inventory
    row=run.db.scalar(select(StepLease).filter_by(attempt_id=a.id,task_id=run.goal.task_id))
    ack=row.receipt if row else {}
    require(ack and row.status=="stopped" and row.stop and row.stop.get("outcome")=="completed"
            and row.stopped_at and row.epoch==ack["epoch"] and ack["attempt_id"]==a.id
            and ack["code"]==code and ack["generation"]==a.generation==row.generation
            and ack["input_digest"]==a.input_digest==row.input_digest
            and ack["result_digest"]==digest(a.result) and ack["files"]==inventory(run,a),
            "EVIDENCE_CHANGED",code+" 回执与本次证据不符，请核对尝试、输入及文件")


def index_for(pack):
    if any(r["code"]=="D1" for r in pack["steps"]):
        return {"A":dict(steps=["D1"],kinds=["document"],sources=False)}
    mapping={"A":(["S1","S3","S5"],["checklist","rollback"]),
             "B":(["S2","S3","S5"],["checklist","rollback"]),
             "C":(["S4","S5"],["reply_draft"])}
    if any(r["code"]=="Q1" for r in pack["steps"]):
        mapping["A"][0].insert(1,"Q1")
    result={}
    for key in pack["criteria"]:
        steps,kinds=mapping.get(key,(["S5"],[]))
        result[key]=dict(steps=steps,kinds=kinds,sources=key=="A")
    return result


def verified_summary(pack):
    if not pack["versions"]:
        return "已按本轮计划核对文档及其依据，等待本人验收。未外发，未实施、部署或结算。"
    return ("已核对起始版本、目标版本和来源，附检查表、回退说明与客户回复草稿。"
            "逐项复核依据见交付清单，等待本人验收。回复未外发，未实施、部署或结算。")


def delivery_gaps(run):
    """详情页给出可恢复的缺口。写入时重新核查，不依赖这次读结果。"""
    gaps=[]
    if run.task["status"] not in ("in_progress","pending_review"):
        return gaps
    def add(step,code,recovery,filename=""):
        gaps.append(dict(step=step,code=code,recovery=recovery,filename=filename))
    try:
        run.check_sources()
    except AppError as err:
        add("S1",err.code,"source")
    for k,state in run.states.items():
        a=run.current(k)
        if not a:
            continue
        if state in ("returned","invalid","failed","held_result","stopping"):
            add(k,state,"stop" if state in ("held_result","stopping") else "rework")
            continue
        if state=="running" and a.mode=="auto":
            reason=run.db.scalar(select(StepDenial.reason).join(StepLease,StepLease.id==StepDenial.execution_id)
                .where(StepLease.attempt_id==a.id,StepDenial.reason.in_(("REVIEW_INCOMPLETE","STEP_FILE_MISSING",
                       "VERSION_EVIDENCE","DRAFT_ONLY"))).order_by(StepDenial.created_at.desc()).limit(1))
            if reason:
                add(k,reason,"rework")
        if state not in ("passed","reported"):
            continue
        try:
            if k in ATTACHMENTS:
                run.check_outputs(k,a)
            if k=="S5":
                run.checked_special(a.result)
                verdicts=a.result.get("verdicts",{})
                require(set(verdicts)==set(run.spec["criteria"]) and all(
                    v.get("passed") is True and (v.get("evidence") or "").strip() for v in verdicts.values()),
                    "REVIEW_INCOMPLETE","请逐项复核")
            if state=="passed" and a.mode=="auto":
                verify_receipt(run,k,a)
        except AppError as err:
            unavailable=False
            for ref in run.outputs[a.id]:
                try:
                    checked_file(run.db,run.goal,ref)
                except AppError as file_err:
                    add(k,file_err.code,"restore",ref["filename"])
                    unavailable=True
            if not unavailable:
                add(k,err.code,"rework")
    return gaps


def before_submit(run,row):
    """原子写入前再看一次时钟。逐个校验文件所花时间也计入租期。"""
    from task_center.devices import Device
    from task_center.opc import leases,events
    from task_center.opc.grants import current_grant,permission
    device=run.db.get(Device,row.device_id)
    at=leases.clock()
    require(not leases.invalid(run.db,run.goal,row,device,at) and row.goal_version==run.goal.version
            and row.task_version==run.task["version"] and row.plan_version==run.plan.version,
            "LEASE_CONFLICT","送验前租约或版本已变化，请重新核对")
    grant=current_grant(run.db,run.goal)
    require(not events.disabled() and grant and grant.version==row.grant_version
            and not permission(run.svc,run.space,run.goal,run.task,run.plan,grant,device_id=device.id,at=at),
            "GRANT_CHANGED","送验前本轮执行许可已失效")


def records(db,goal):
    return list(db.scalars(select(Submission).filter_by(goal_id=goal.id).order_by(Submission.round.desc())))


def delivery_view(svc,space,goal,task,view):
    entries = records(svc.db,goal)
    view["external"] = {name:"not_recorded" for name in EXTERNAL}
    view["submissions"] = [dict(delivery_id=r.delivery_id,delivery_version=r.delivery_version,round=r.round,
        fingerprint=r.fingerprint,created_at=r.created_at,decision=r.decision,criteria=r.criteria,
        opinion=r.opinion,decided_at=r.decided_at,**r.snapshot) for r in entries]
    if space.status!="active":
        return
    if (task["status"]=="in_progress" and view["execution"] and view["execution"]["manifest"]
            and not task["ai_execution_confirmed"]):
        view["allowed_actions"].append("submit")
    if task["status"]=="pending_review" and entries and not entries[0].decision:
        view["allowed_actions"].append("review")


class Deliveries(Execution):
    def _validated(self,run,attempt_id):
        require(run.states.get("S6")=="passed","EVIDENCE_INCOMPLETE","请先完成逐项复核和 S6 清单")
        attempt=run.current("S6")
        require(attempt.id==attempt_id and attempt.plan_id==run.plan.id,
                "VERSION_CONFLICT","请选择当前计划的最新清单")
        pack=run.manifest()
        require(pack==attempt.result,"EVIDENCE_CHANGED","文件、引用或复核结果已变化")
        return pack

    def freeze(self,space,goal,run,summary,attempt_id,*,device_lease=None):
        require(run.task["status"]=="in_progress","SUBMISSION_STATE","只有进行中的主单可以送验")
        pack=self._validated(run,attempt_id)
        entries=records(self.db,goal)
        last=entries[0] if entries else None
        require(not last or (last.decision=="reject" and last.attempt_id!=attempt_id),
                "SUBMISSION_STATE","本次清单已有送验记录")
        old={r["kind"]:r["sha256"] for r in last.snapshot["manifest"]["files"]} if last else {}
        changed=sorted(r["kind"] for r in pack["files"] if old.get(r["kind"])!=r["sha256"])
        evidence="\n".join(k+" · "+v["evidence"] for k,v in pack["criteria"].items())
        file_ids=[r["id"] for r in pack["files"]]
        auto=device_lease is not None
        require(auto==(run.current("S6").mode=="auto"),"SUBMISSION_STATE","清单办理方式不一致")
        details=dict(expected_version=run.task["version"],summary=summary,file_ids=file_ids,test_evidence=evidence)
        if auto:
            require(device_lease.attempt_id==attempt_id and device_lease.status=="reported"
                    and device_lease.receipt["result_digest"]==digest(pack),
                    "RECEIPT_REQUIRED","汇总与设备回执不同，请重核")
            details["delivery_review"]="已逐项复查当前尝试、材料版本、附件摘要及复核结论。仅提请本人验收。"
        with self.ledger(space,goal.customer_id) as svc:
            if auto:
                before_submit(run,device_lease)
            svc.action(goal.task_id,"submit",details,model_submission=auto)
            delivery=svc.db.scalar(select(Delivery).filter_by(task_id=goal.task_id).order_by(Delivery.version.desc()))
            require(delivery and delivery.file_ids==file_ids and delivery.summary==summary,
                    "SUBMISSION_STATE","未能核对本次正式交付")
            round_no=last.round+1 if last else 1
            require(delivery.version==round_no,"SUBMISSION_STATE","主单交付版本与轮次不同")
            snap=dict(summary=summary,manifest=deepcopy(pack),changed_files=changed,
                      criteria_map=run.spec["criteria"],plan_version=run.plan.version,
                      origin="auto" if auto else "manual",evidence_index=index_for(pack),
                      unperformed=list(EXTERNAL),authorization_version=device_lease.grant_version if auto else None)
            row=Submission(id=uid(),goal_id=goal.id,attempt_id=attempt_id,round=round_no,
                           delivery_id=delivery.id,delivery_version=delivery.version,snapshot=snap,
                           fingerprint=digest([goal.id,delivery.id,delivery.version,round_no,snap]),created_at=now())
        self.db.add(row)
        self.db.flush()
        return row

    def submit(self,goal_id,data):
        with self._transaction():
            space,goal,run,receipt=self._begin(goal_id,"submit",data)
            if not run:
                return self.view(space,goal)
            require(not run.task["ai_execution_confirmed"],"INPUT_LOCKED","请先接管自动执行")
            self.freeze(space,goal,run,data.summary,data.manifest_id)
            return self._finish(space,goal,receipt)

    def review(self,goal_id,data):
        with self._transaction():
            space,goal,run,receipt=self._begin(goal_id,"review",data)
            if not run:
                return self.view(space,goal)
            require(data.confirmed,"OWNER_CONFIRMATION","请本人核对交付版本并明确确认")
            entries=records(self.db,goal)
            require(run.task["status"]=="pending_review" and entries and not entries[0].decision,
                    "SUBMISSION_STATE","当前无待验收版本")
            r=entries[0]
            require((data.delivery_id,data.delivery_version,data.round,data.fingerprint)==
                    (r.delivery_id,r.delivery_version,r.round,r.fingerprint)
                    and digest([goal.id,r.delivery_id,r.delivery_version,r.round,r.snapshot])==r.fingerprint,
                    "VERSION_CONFLICT","交付版本或清单摘要已变化，请刷新重读")
            selected=set(data.criteria)
            all_keys=set(r.snapshot["criteria_map"])
            require(selected and len(selected)==len(data.criteria) and selected<=all_keys
                    and (data.decision=="reject" or selected==all_keys),
                    "REVIEW_INCOMPLETE","通过前请逐项核对，退回时至少指定一个验收项")
            if data.decision=="accept":
                pack=self._validated(run,r.attempt_id)
                if r.snapshot["origin"]=="auto":
                    verify_receipt(run,"S6",run.current("S6"))
                require(r.snapshot["manifest"]==pack,"EVIDENCE_CHANGED","请核对提交时的证据")
            with self.ledger(space,goal.customer_id) as svc:
                delivery=svc.db.get(Delivery,r.delivery_id)
                require(delivery and delivery.task_id==goal.task_id and delivery.version==r.delivery_version,
                        "VERSION_CONFLICT","主单与交付不匹配")
                if data.decision=="accept":
                    require(delivery.file_ids==[o["id"] for o in pack["files"]]
                            and delivery.summary==r.snapshot["summary"],"EVIDENCE_CHANGED","本次交付内容已变化")
                svc.action(goal.task_id,data.decision,dict(expected_version=run.task["version"],
                           reason=data.opinion,delivery_id=r.delivery_id,delivery_version=r.delivery_version))
            if data.decision=="reject":
                from task_center.opc.quality import remember
                targets=sorted({"D1"} if "D1" in run.nodes else {RETURN_TO.get(c,"S5") for c in selected})
                remember(run,r.delivery_id,"owner_return","delivery_rejected",targets,note=data.opinion)
                for key in targets:
                    attempt=run.current(key)
                    attempt.state,attempt.opinion,attempt.updated_at="returned",data.opinion,now()
            r.decision,r.opinion,r.criteria,r.decided_at=data.decision,data.opinion,sorted(selected),now()
            return self._finish(space,goal,receipt)

    def business(self):
        space=self.home(active=False)
        t=Task.__table__.c
        q=select(Goal.id,Goal.title,t.id.label("task"),t.status,t.accepted_at,func.count(Submission.id).label("rounds"),
                 func.max(Submission.round).label("latest")).select_from(Goal).join(Task.__table__, t.id==Goal.task_id
                 ).outerjoin(Submission,Submission.goal_id==Goal.id).where(Goal.space_id==space.id,
                 Goal.owner_id==self.actor.id,t.created_by==self.actor.id,t.project_id==space.project_id,
                 t.owner_team_id==space.team_id,t.customer_id==Goal.customer_id).group_by(Goal.id).order_by(Goal.id)
        rows=self.db.execute(q).all()
        accepted=[dict(goal_id=r.id,title=r.title,task_id=r.task,accepted_at=r.accepted_at,round=r.latest)
                  for r in rows if r.status=="accepted" and r.latest]
        return dict(goals=len(rows),deliveries=sum(r.rounds for r in rows),accepted=len(accepted),items=accepted)
