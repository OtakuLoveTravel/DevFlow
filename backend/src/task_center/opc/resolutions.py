"""本人答复以页面看到的依据、报价和执行范围为准。确认和入队使用一个写事务。"""
from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.models import now, uid
from task_center.opc import advice, decisions, events, schedule
from task_center.opc.decisions import Decisions, card_view
from task_center.opc.execution import require
from task_center.opc.goals import digest
from task_center.opc.grants import Grants, check_plan, current_grant, delivery_round, plan_bound
from task_center.opc.models import Decision, DecisionAnswer, Plan, Step
from task_center.opc.plans import latest, validate_sources
from task_center.opc.special_checks import compile_checks

GUIDE = "编制通用手册"
GUIDE_CHECKS = ["交付一份通用手册，不含客户资料和具体版本"]


def changed(db, run, keys):
    # 仅在已重新验证本人、主单、客户后返回当前问题和可见差异。
    current = db.scalar(select(Decision).filter_by(goal_id=run.goal.id, state="open"))
    raise AppError("DECISION_CHANGED", "依据、范围或问题状态已变化，请重新核对", 409,
                   dict(changed=keys, current_id=current.id if current else None, plan_version=run.plan.version,
                        current_title=run.goal.title, current_cost=decisions.quote(db, run)))


class Resolutions(Decisions, Grants):
    def _preview_answer(self, card, notice, run, data):
        db, goal, plan = self.db, run.goal, run.plan
        view = card_view(db, card, notice, run)
        stale = [k for k,v in view["revision"].items() if getattr(data, k) != v]
        if card.state != "open" or card.plan_id != plan.id:
            stale.append("question")
        if view["overdue"]:
            stale.append("deadline")
        if data.option not in view["options"]:
            stale.append("option")
        if stale:
            changed(db, run, stale)
        # 业务状态与实际材料重新读取，不能只比较前端回传的摘要。
        reason = check_plan(self, run.space, goal, run.task, plan, decisions.utcnow())
        if reason and not (data.option == "pause" and reason in ("role_disabled", "project_paused")):
            changed(db, run, [reason])
        from task_center.opc.quality import verify_decision
        if card.kind=="quality" and not verify_decision(run,card):
            changed(db, run, ["fact_digest"])
        if card.kind!="quality" and decisions.context(db, run.space, goal, plan) != card.context:
            changed(db, run, ["fact_digest"])
        before = dict(title=goal.title, criteria=goal.criteria, materials=goal.materials, due_at=goal.due_at,
                      cost=view["cost"], steps=list(run.nodes))
        if run.spec.get("special_checks"):
            before["special_checks"] = run.spec["special_checks"]
        after = dict(before)
        if data.option == "evidence":
            refs = self.evidence(run.space, goal.customer_id, data.materials)
            require({r["id"] for r in refs} - {r["id"] for r in goal.materials},
                    "EVIDENCE_REQUIRED", "请先添加至少一份新的现场依据")
            sources = validate_sources(db, run.space, goal, refs)
            require(not advice.gap(sources) and all(len(advice.versions(m.content)) == 1 for m in sources),
                    "EVIDENCE_UNCLEAR", "所选来源仍有冲突或缺少起始版本，请核对保留范围")
            after["materials"] = refs
            after.pop("special_checks", None)
            checks = compile_checks(sources)
            if checks:
                after["special_checks"] = checks
        else:
            require(not data.materials, "SCOPE_CHANGED", "此选项不增加可读材料", 422)
        if data.option == "change":
            after.pop("special_checks", None)
            after.update(title=GUIDE, criteria=GUIDE_CHECKS, materials=[], steps=["D1", "S6"])
        reapprove = data.option in ("evidence", "change")
        if reapprove:
            policy = self.current_role(run.space, "manager")["policy"]
            after["cost"] = {**view["cost"], "amount":None,
                             "max_minutes":min(policy["max_minutes"], run.spec["policy"]["max_minutes"])}
        affected = (view["ready"] if data.option == "generic" else
                    [k for k in run.nodes if data.option != "evidence" or k not in card.context["independent"]])
        if card.kind=="quality":
            affected=card.context["direct"]+card.context["indirect"]
        preview = dict(option=data.option, before=before, after=after, reapprove=reapprove, affected=affected,
                       ready=view["ready"], in_flight=bool(self._leased(goal)), revision=view["revision"])
        return dict(**preview, fingerprint=digest([card.id, preview]))

    def preview_answer(self, ident, data):
        space = self.home()
        return self._preview_answer(*self.entry(space, ident), data)

    def _freeze(self, space, run, pause):
        goal = run.goal
        if pause:
            from task_center.opc.controls import Controls
            return Controls(self.db,self.actor).request(space,goal,run,"pause","本人从决策卡暂停办理")
        granted = current_grant(self.db, goal)
        require(not self._leased(goal), "STOP_REQUIRED", "请先核实原端停机")
        schedule.release_pending(self.db, goal, "decision")
        if granted and granted.action in ("approved", "authorized"):
            scope = plan_bound(space, goal, run.plan, delivery_round(self.db, goal))
            self._record(goal, run.plan, "revoked", dict(bound=scope, reason="本人决定改变执行条件"))
        if run.task["ai_execution_confirmed"]:
            self.action(space, goal, run.task, "set_ai_execution", ai_execution_confirmed=False)
        run.task = self.task(space, goal)
        return False

    def _guide(self, run):
        goal = run.goal
        with self.ledger(run.space, goal.customer_id) as tasks:
            tasks.update_task(goal.task_id, dict(expected_version=run.task["version"], title=GUIDE, description=GUIDE,
                              acceptance_criteria=GUIDE_CHECKS[0], deliverable="一份供本人核对的通用手册"))
        goal.title, goal.criteria, goal.materials = GUIDE, list(GUIDE_CHECKS), []
        task = self.task(run.space, goal)
        spec = self._build(run.space, goal, task, None)
        spec.pop("fingerprint")
        spec["reapproval"] = True
        spec["fingerprint"] = digest(spec)
        plan = Plan(id=uid(), goal_id=goal.id, version=run.plan.version+1, previous_id=run.plan.id, snapshot=spec,
                    reason="本人将交付范围改为通用手册", created_at=now())
        self.db.add(plan)
        self.db.flush()
        self.db.add_all(Step(id=uid(), plan_id=plan.id, code=n["id"], definition=n) for n in spec["nodes"])

    def resolve_decision(self, ident, data):
        with self._transaction():
            space = self.home()
            card, notice, run = self.entry(space, ident)
            goal = run.goal
            try:
                receipt = self._receipt("answer", data.request_id, card.id, digest(data.model_dump()))
            except AppError as exc:
                if exc.code == "IDEMPOTENCY_KEY_REUSED":
                    changed(self.db, run, ["request_id"])
                raise
            if receipt.result_id:
                record = self.db.get(DecisionAnswer, receipt.result_id)
                require(record and record.decision_id == card.id and record.actor_id == self.actor.id,
                        "QUESTION_CHANGED", "无法匹配原始答复")
                return record.reply
            preview = self._preview_answer(card, notice, run, data)
            if data.fingerprint != preview["fingerprint"] or not data.confirmed:
                changed(self.db, run, ["preview"])
            answer_id, stamp = uid(), now()
            waiting_stop = False
            if data.option != "generic":
                waiting_stop = self._freeze(space, run, data.option == "pause")
                if data.option == "evidence":
                    self.replace_sources(goal, run, preview["after"]["materials"], reapproval=True)
                if data.option == "change":
                    self._guide(run)
                goal.version += 1
            if preview["reapprove"] or data.option=="manual":
                card.state, card.active_key, card.closed_at = "answered", None, stamp
            notice.read_at = notice.read_at or stamp
            card.version += 1
            self.db.flush()
            reply = dict(id=answer_id, decision_id=card.id, version=card.version, option=data.option, at=stamp,
                         plan_version=latest(self.db, goal).version, reapprove=preview["reapprove"],
                         waiting_stop=waiting_stop, affected=preview["affected"])
            self.db.add(DecisionAnswer(id=answer_id, decision_id=card.id, actor_id=self.actor.id, created_at=stamp,
                                       option=data.option, revision=data.expected_version, preview=preview, reply=reply))
            self._save(receipt, space.id, answer_id)
            self.db.flush()
            events.enqueue(self.db, goal, "decision_answered", answer_id)
            return reply
