"""受限自治。原授权永不改写。只允许重放本人预览过的确定性计划差异。"""
from copy import deepcopy
import os

from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.models import now, uid
from task_center.opc import advice
from task_center.opc.execution import require
from task_center.opc.goals import digest
from task_center.opc.grants import Grants, current_grant, delivery_round, plan_bound, signed_plan
from task_center.opc.models import Adjustment, Attempt, Plan, Step
from task_center.opc.plans import compare, validate_sources
from task_center.opc.roles import Roles

LEVELS = ("suggest", "fixed", "bounded")
SCOPE_FIELDS = ("customer", "recipient", "sources", "directory", "criteria", "deadline", "budget", "permissions")


def enabled(db=None,space_id=None):
    from task_center.opc import events, gates
    return (os.getenv("TASK_CENTER_OPC_ADJUSTMENTS") == "1" and not events.disabled()
            and (db is None or not gates.held(db,space_id,"adjustments")))


def minimum(*levels):
    return LEVELS[min(LEVELS.index(level) if level in LEVELS else 0 for level in levels)]


def ceiling(live, spec, db=None, space_id=None):
    return minimum(live["ceiling"], spec["policy"]["ceiling"], "bounded" if enabled(db,space_id) else "fixed")


def alternatives(svc, space, spec):
    # 只允许同一账号、同一岗位、同一技能与权限的短时限修订。不能替换核验人或执行渠道。
    writer = spec["roles"]["writer"]
    if writer["profile"] != "codex" or writer["skill_version"] != 1:
        return {}
    rows = Roles(svc.db, svc.actor).revisions(space, "writer")
    return {r["version"]:r for r in rows if r["enabled"] and r["version"] < writer["version"]
            and r["limit_minutes"] < writer["limit_minutes"]
            and dict(r, version=writer["version"], limit_minutes=writer["limit_minutes"]) == writer}


def operation_scope(svc, run, data, pairs):
    spec = run.spec
    selected = data.quality_rework or data.extra_check or data.alternate_writer is not None or data.reorder
    require(not selected or data.level == "bounded", "AUTONOMY_LIMIT", "固定计划不能启用自主调整")
    if data.extra_check or "Q1" in run.nodes:
        require(all("source_check_v1" in pairs[k][0].capabilities for k in data.devices),
                "DEVICE_SCOPE", "所选设备未声明只读交叉核对能力")
    if data.level == "fixed":
        return {}
    require(enabled(svc.db,run.space.id) and spec["template"] == "G17", "AUTONOMY_LIMIT", "当前仅 G17 允许限定调整")
    writer = None
    if data.alternate_writer is not None:
        writer = alternatives(svc, run.space, spec).get(data.alternate_writer)
        require(writer and not any(run.current(n["id"]) for n in spec["nodes"] if n["role"]=="writer"),
                "ROLE_SCOPE", "只可选尚未开始办理的同权短时限文档员")
    if data.extra_check:
        require("Q1" not in run.nodes and len(run.nodes)+1 <= min(8, data.max_attempts)
                and data.max_minutes >= min(5, run.nodes["S1"]["timeout"])
                and not any(run.current(k) for k in ("S3","S4","S5","S6")),
                "GRANT_LIMIT", "仅能在写文档前增加一次交叉核对，须保留一次尝试及核对时间")
    if data.quality_rework:
        from task_center.opc.quality import used
        require(not used(svc.db,run.goal),"QUALITY_LIMIT","本单自动质量返工次数已用完")
    rule = dict(read_only_step="Q1" if data.extra_check else None, writer=writer, reorder=data.reorder,
                quality_rework=data.quality_rework,
                condition="multiple_consistent_sources", additional_permissions=[], additional_fee=None)
    proposed = build(run.plan, rule) if writer or data.extra_check else spec
    changes = proposed["authorization_diff"]
    impacts = advice.affected(proposed["nodes"], changes["added"]+changes["changed"]) if proposed!=spec else []
    return dict(rule, proposed_digest=proposed["fingerprint"], affected=impacts)


def consistent(db, space, goal):
    refs = goal.materials
    if len({r["id"] for r in refs}) < 2:
        return False
    rows = validate_sources(db, space, goal, refs)
    versions = {tuple(advice.versions(row.content)) for row in rows}
    return len(versions)==1 and len(next(iter(versions)))==1


def build(original, rule):
    """纯函数。只改变声明过的岗位版本、时限和可选的只读边，逐次重算差异与摘要。"""
    spec = deepcopy(original.snapshot)
    spec.pop("fingerprint")
    nodes = spec["nodes"]
    writer = rule["writer"]
    if writer:
        spec["roles"]["writer"] = writer
        spec["role_versions"]["writer"] = writer["version"]
        for n in nodes:
            if n["role"] == "writer":
                n["timeout"] = min(n["timeout"], writer["limit_minutes"])
    if rule["read_only_step"]:
        source = next(n for n in nodes if n["id"] == "S1")
        check = dict(source, id="Q1", requires=["S1"], outputs=["source_check"], check="cross_check",
                     retries=0, timeout=min(5, source["timeout"]))
        for n in nodes:
            if n["id"] in ("S3","S4"):
                n["requires"].append("Q1")
        nodes.insert(nodes.index(source)+1, check)
    spec["previous_version"] = original.version
    spec["verification"] = advice.proof_map(nodes, spec["criteria"])
    spec["authorization_diff"] = advice.delta(original, spec)
    spec["changes"] = compare(original, spec)
    spec["fingerprint"] = digest(spec)
    return spec


def applicable_scope(db, space, goal, plan, grant):
    if not grant or not plan or digest(grant.snapshot) != grant.fingerprint:
        return None
    scope = grant.snapshot
    if plan.id == grant.plan_id:
        return scope
    if (scope.get("level") != "bounded" or not scope.get("adjustment") or grant.action != "authorized"
            or plan.previous_id != grant.plan_id or plan.goal_id != goal.id):
        return None
    original = db.get(Plan, grant.plan_id)
    if (not original or original.goal_id != goal.id or not signed_plan(original)
            or plan.version != original.version+1
            or scope["bound"] != plan_bound(space, goal, original, scope["bound"]["round"])):
        return None
    record = db.scalar(select(Adjustment).filter_by(goal_id=goal.id, grant_id=grant.id,
                       before_id=original.id, after_id=plan.id, outcome="replanned", source="template"))
    if (not record or record.details["grant_digest"] != grant.fingerprint
            or scope["adjustment"].get("proposed_digest") != plan.snapshot.get("fingerprint")
            or build(original, scope["adjustment"]) != plan.snapshot):
        return None
    return dict(scope, bound=plan_bound(space, goal, plan, scope["bound"]["round"]),
                steps=plan.snapshot["nodes"], roles=plan.snapshot["role_versions"])


def log(db, goal, key, source, outcome, reason, details, *, plan=None, after=None, grant=None):
    event_key = digest([source, key])
    old = db.scalar(select(Adjustment).filter_by(goal_id=goal.id, event_key=event_key))
    if old:
        return old
    entry = Adjustment(id=uid(), goal_id=goal.id, event_key=event_key, source=source, outcome=outcome,
                       reason=reason, details=details, before_id=plan.id if plan else None,
                       after_id=after.id if after else None, grant_id=grant.id if grant else None, created_at=now())
    db.add(entry)
    db.flush()
    return entry


def reject_model(db, goal, call_id, attempt, code):
    # 不复制模型内容，不创建待处理事件，也不替本人撤权或发布。
    return log(db, goal, [call_id, attempt], "model", "denied", code, dict(attempt=attempt))


def prepare(db, goal, grant, plan):
    """仅消费通过权限校验的就绪事件。纯规则，不向模型或设备发送资料。"""
    scope = grant.snapshot
    rule = scope.get("adjustment")
    if (not enabled(db,goal.space_id) or scope["level"] != "bounded" or plan.id != grant.plan_id or not rule
            or not (rule["read_only_step"] or rule["writer"]) or plan.snapshot["gaps"]
            or len(goal.materials) < 2 or db.scalar(select(Attempt.id).filter_by(plan_id=plan.id).limit(1))):
        return None
    from task_center.opc import costs, events, schedule
    if schedule.active(db, goal):
        return None
    from task_center.opc.models import Space
    if not consistent(db, db.get(Space,goal.space_id), goal):
        log(db,goal,grant.id,"template","denied","unclear_sources",{},plan=plan,grant=grant)
        return None
    spec = build(plan, rule)
    if spec["fingerprint"] != rule.get("proposed_digest"):
        log(db,goal,grant.id,"template","denied","preview_changed",{},plan=plan,grant=grant)
        return None
    tries, seconds = schedule.usage(db, goal)
    if (tries + len(spec["nodes"]) > scope["max_attempts"]
            or (rule["read_only_step"] and not costs.can_add_check(db,goal,spec["nodes"]))
            or seconds + 60*sum(n["timeout"] for n in spec["nodes"] if n["id"]=="Q1") > scope["max_minutes"]*60):
        log(db,goal,grant.id,"template","denied","insufficient_limit",{},plan=plan,grant=grant)
        return None
    after = Plan(id=uid(), goal_id=goal.id, previous_id=plan.id, version=plan.version+1, snapshot=spec,
                 reason="按预先批准的多来源规则调整", created_at=now())
    db.add(after)
    db.flush()
    db.add_all(Step(id=uid(), plan_id=after.id, code=n["id"], definition=n) for n in spec["nodes"])
    changed = spec["authorization_diff"]
    impact = advice.affected(spec["nodes"], changed["added"]+changed["changed"])
    details = dict(before_version=plan.version, after_version=after.version, grant_digest=grant.fingerprint,
                   before_minutes=scope["max_minutes"], after_minutes=scope["max_minutes"],
                   optional_minutes=sum(n["timeout"] for n in spec["nodes"] if n["id"]=="Q1"),
                   fee_change=None, added=changed["added"], affected=impact,
                   writer_before=plan.snapshot["role_versions"]["writer"], writer_after=spec["role_versions"]["writer"])
    action = log(db, goal, grant.id, "template", "replanned", rule["condition"], details,
                 plan=plan, after=after, grant=grant)
    goal.version += 1
    db.flush()
    return after, events.enqueue(db, goal, "plan_adjusted", action.id)


def order(run, grant, eligible, default):
    if (enabled(run.db,run.space.id) and grant.snapshot["level"] == "bounded"
            and grant.snapshot.get("adjustment",{}).get("reorder")
            and {"S1", "S2"} <= eligible and consistent(run.db,run.space,run.goal)):
        return "S2"
    return default


def summary(svc, space, goal, plan):
    policy = Roles(svc.db, svc.actor).current_role(space, "manager")["policy"]
    max_level = ceiling(policy, plan.snapshot,svc.db,space.id)
    g = current_grant(svc.db, goal)
    approved = g.snapshot["level"] if g and g.action == "authorized" else "suggest"
    actions = svc.db.scalars(select(Adjustment).filter_by(goal_id=goal.id)
                             .order_by(Adjustment.created_at.desc(), Adjustment.id.desc()))
    return dict(enabled=enabled(svc.db,space.id), maximum=max_level, effective=minimum(approved,max_level),
                approved=approved, pinned=plan.snapshot["policy"]["ceiling"], live=policy["ceiling"],
                alternates=[dict(version=k, minutes=r["limit_minutes"])
                            for k,r in alternatives(svc, space, plan.snapshot).items()] if max_level=="bounded" else [],
                history=[dict(at=a.created_at, source=a.source, outcome=a.outcome, reason=a.reason, details=a.details)
                         for a in actions])


class Autonomy(Grants):
    def reconsider(self, goal_id, data):
        with self._transaction():
            space, goal, run, receipt = self._begin(goal_id, "reconsider", data)
            if not run:
                return self.view(space, goal)
            grant = current_grant(self.db, goal)
            require(data.confirmed and grant and grant.action in ("approved", "authorized")
                    and run.task["status"] in ("todo", "in_progress") and data.reason in SCOPE_FIELDS,
                    "APPROVAL_STATE", "请本人核对变更范围和当前授权")
            bound = plan_bound(space, goal, run.plan, delivery_round(self.db,goal))
            self._record(goal, run.plan, "revoked", dict(bound=bound, reason=data.reason))
            held = bool(self._leased(goal))
            if run.task["ai_execution_confirmed"] and not held:
                self.action(space, goal, run.task, "set_ai_execution", ai_execution_confirmed=False)
            log(self.db,goal,receipt.id,"owner","reapproval",data.reason,
                dict(waiting_stop=held,affected=list(run.nodes)),plan=run.plan,grant=grant)
            return self._finish(space, goal, receipt)
