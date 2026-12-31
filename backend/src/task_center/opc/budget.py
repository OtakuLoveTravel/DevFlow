"""本人网页确认预算和实际账单。只写个人计量，不创建支出、工时或付款记录。"""
from datetime import datetime, timezone

from sqlalchemy import select

from task_center.models import now, uid
from task_center.opc import autonomy, costs, events, schedule
from task_center.opc.execution import Run, require
from task_center.opc.goals import missing
from task_center.opc.grants import Grants, current_grant, delivery_round, plan_bound
from task_center.opc.models import BudgetPolicy, CostCall, CostRecord
from task_center.opc.plans import latest
from task_center.opc.service import _version


def totals(svc,space,goal):
    db = svc.db
    task = svc.task(space,goal)
    grant = current_grant(db,goal)
    scope = grant.snapshot if grant and grant.action=="authorized" else {}
    plan = latest(db,goal)
    pinned = (plan.snapshot["policy"] if plan else next(r["policy"] for r in svc.revisions(space,"manager")
                                                      if r["version"]==goal.manager_version))
    live = svc.current_role(space,"manager")["policy"]
    minutes = min(pinned["max_minutes"],live["max_minutes"],scope.get("max_minutes",pinned["max_minutes"]))
    tries,elapsed = schedule.usage(db,goal)
    info = costs.summary(db,goal)
    row = schedule.active(db,goal)
    cap = min(12,scope.get("max_attempts",12))
    step = row.code if row else None
    next_seconds = 0
    next_kind = "planning" if task["status"]=="draft" else None
    if plan and task["status"] in ("todo","in_progress"):
        run = Run(svc,space,goal,task,plan)
        if not row and scope:
            state,_,ready = events.assess(db,goal,grant,plan,events.proof(db,goal),datetime.now(timezone.utc))
            if state=="ready":
                default = schedule.priority(run.spec["nodes"],ready)[0][1]
                step = autonomy.order(run,grant,set(ready),default)
        if step and step in run.nodes:
            next_kind = costs.category(step)
            next_seconds = run.nodes[step]["timeout"]*60
    if next_kind=="planning":
        next_seconds = costs.MODEL_SECONDS
    reason,needed = costs.money(info,next_kind,existing=bool(row)) if next_kind else ("",0)
    short_seconds = max(0,elapsed+info["reserved_seconds"]+(0 if row else next_seconds)-minutes*60)
    short_tries = max(0,tries+info["reserved_attempts"]+int(bool(step and not row))-cap)
    if short_seconds or short_tries:
        reason = "budget" if short_seconds else "attempt_limit"
    return dict(info,attempts=tries,seconds=elapsed,max_minutes=minutes,max_attempts=cap,max_steps=8,
                max_quality_rounds=1,concurrency=1,max_model_calls=2,next_code=step,next_kind=next_kind,
                next_seconds=next_seconds,needed_seconds=short_seconds,needed_attempts=short_tries,
                needed_micros=needed,reason=reason,goal_version=goal.version,task_version=task["version"],
                revisions=[dict(r.settings,version=r.version,at=r.created_at) for r in db.scalars(
                    select(BudgetPolicy).filter_by(goal_id=goal.id).order_by(BudgetPolicy.version.desc()))])


class Budgets(Grants):
    def view_budget(self,goal_id):
        space = self.home(active=False)
        return totals(self,space,self.find(space,goal_id))

    def revise_budget(self,goal_id,data):
        with self._transaction():
            db = self.db
            space = self.home()
            goal = self.find(space,goal_id)
            costs.lock(db,goal)
            receipt = self._receipt("budget",data.request_id,goal.id,data.model_dump())
            if receipt.result_id:
                old = db.get(BudgetPolicy,receipt.result_id)
                if not old or old.goal_id!=goal.id:
                    missing()
                return dict(version=old.version)
            task = self.task(space,goal)
            _version(goal.version,data.expected_version)
            _version(task["version"],data.task_version)
            require(data.confirmed and task["status"] in ("draft","todo","in_progress"),
                    "BUDGET_STATE","本单暂不能修改额度，须由本人核对")
            require((data.mode=="strict")==(data.max_micros is not None),"BUDGET_STATE","严格金额请填写总上限，套餐无需填写")
            require(not self._leased(goal) and not any(r["status"]=="running" for r in costs.summary(db,goal)["calls"]),
                    "STOP_REQUIRED","本单仍在运行，请先撤权并核实原端停止")
            plan,grant = latest(db,goal),current_grant(db,goal)
            schedule.release_pending(db,goal,"budget_changed")
            if grant and grant.action in ("approved","authorized"):
                bound = plan_bound(space,goal,plan,delivery_round(db,goal))
                self._record(goal,plan,"revoked",dict(bound=bound,reason="budget"))
                autonomy.log(db,goal,receipt.id,"owner","reapproval","budget",
                             dict(waiting_stop=False,affected=[n["id"] for n in plan.snapshot["nodes"]]),plan=plan,grant=grant)
            if task["ai_execution_confirmed"]:
                self.action(space,goal,task,"set_ai_execution",ai_execution_confirmed=False)
            version = costs.policy(db,goal)["version"]+1
            policy = BudgetPolicy(id=uid(),goal_id=goal.id,actor_id=self.actor.id,version=version,
                      settings=data.model_dump(include={"mode","currency","max_micros","planning","execution","review"}),
                      created_at=now())
            db.add(policy)
            goal.version += 1
            self._save(receipt,space.id,policy.id)
            db.flush()
            if plan:
                events.enqueue(db,goal,"budget_changed",policy.id)
            return dict(version=version)

    def record_bill(self,goal_id,data):
        with self._transaction():
            db = self.db
            space = self.home()
            goal = self.find(space,goal_id)
            costs.lock(db,goal)
            self.task(space,goal)
            receipt = self._receipt("bill",data.request_id,goal.id,data.model_dump())
            call = db.scalar(select(CostCall).filter_by(id=data.call_id,goal_id=goal.id))
            if not call:
                missing()
            require(data.confirmed and call.source==data.source,"BILL_SOURCE","请本人核实原调用和账单来源")
            values = data.model_dump(exclude={"request_id","confirmed","ledger_version"})
            rows = list(db.scalars(select(CostRecord).filter_by(goal_id=goal.id)))
            prior = [r for r in rows if r.call_id==call.id and r.source==data.source]
            old = next((r for r in prior if r.reference==data.reference),None)
            if old:
                require(costs.charge_view(old)==values,"BILL_CONFLICT","原账单号已登记其他内容")
                self._save(receipt,space.id,old.id)
                return dict(id=old.id,reference=old.reference)
            _version(len(rows),data.ledger_version)
            require(not receipt.result_id and not any(r.currency==data.currency and r.sequence==data.sequence for r in prior),
                    "BILL_CONFLICT","相同调用、来源和币种的序号已使用")
            require(call.status!="reserved","BILL_STATE","本次预约尚未开始，不能登记调用账单")
            if data.kind=="reverse":
                target = next((r for r in prior if r.reference==data.reverses),None)
                require(target and target.kind!="reverse" and target.currency==data.currency
                        and data.sequence>target.sequence and data.micros is None
                        and not any(r.reverses==target.reference for r in prior),
                        "BILL_CONFLICT","请核对待冲正原记录、币种和序号，不能重复冲正")
            else:
                require(data.reverses is None and data.micros is not None,
                        "BILL_CONFLICT","实际金额不能为空，未知金额请保留待对账")
            entry = CostRecord(**values,id=uid(),goal_id=goal.id,actor_id=self.actor.id,created_at=now())
            costs.statements([*prior,entry])
            db.add(entry)
            self._save(receipt,space.id,entry.id)
            db.flush()
            r = schedule.active(db,goal)
            if r and r.status=="reserved" and (reason:=costs.check_step(db,goal,r.code,r)):
                schedule.release_pending(db,goal,reason)
                schedule.item(db,goal).reason = reason
            task = self.task(space,goal)
            if latest(db,goal) and task["status"] in ("todo","in_progress"):
                events.enqueue(db,goal,"bill_recorded",entry.id)
            return dict(id=entry.id,reference=entry.reference)
