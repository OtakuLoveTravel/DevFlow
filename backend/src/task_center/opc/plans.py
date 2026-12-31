"""G17 模板。预演只读，保存前在同一写事务内重新解析岗位、材料与图。"""
from copy import deepcopy
from hashlib import sha256

from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.models import Project, now, uid
from task_center.opc import advice, semantics
from task_center.opc.special_checks import bind_checks
from task_center.opc.goals import digest
from task_center.opc.models import Material, Plan, PlanningCall, Step
from task_center.opc.roles import Roles, TEMPLATES, disclosure
from task_center.opc.service import _version


# 岗位、必要前置、必交产物、对应验收项。后两步复核所有验收项。
G17 = {
    "S1": ("checker", [], ["version_evidence"], ["A"]),
    "S2": ("writer", [], ["skeleton"], ["B"]),
    "S3": ("writer", ["S1", "S2"], ["checklist", "rollback"], ["A", "B"]),
    "S4": ("writer", ["S1"], ["reply_draft"], ["C"]),
    "S5": ("reviewer", ["S3", "S4"], ["verification"], ["A", "B", "C"]),
    "S6": ("manager", ["S5"], ["manifest"], ["A", "B", "C"]),
}
FORBIDDEN = ["send", "overwrite_sources", "business_write", "final_accept", "payment", "external_commitment"]
CHECKS = {"S1":"cite_version", "S2":"no_customer_version", "S3":"matching_versions",
          "S4":"draft_only", "S5":"review_all", "S6":"all_evidence"}


def latest(db, goal):
    return db.scalar(select(Plan).filter_by(goal_id=goal.id).order_by(Plan.version.desc()).limit(1))


def plan_view(plan):
    return dict(**plan.snapshot, id=plan.id, version=plan.version, previous_id=plan.previous_id,
                created_at=plan.created_at, reason=plan.reason)


def validate_sources(db, space, goal, refs):
    result = []
    for ref in refs:
        row = db.scalar(select(Material).filter_by(space_id=space.id, customer_id=goal.customer_id, id=ref["id"]))
        if (not row or row.version != ref["version"] or row.sha256 != ref["sha256"]
                or row.customer_id != ref["customer_id"] or sha256(row.content.encode()).hexdigest() != row.sha256):
            raise AppError("PLAN_MATERIAL", "请重新确认材料归属、版本和内容摘要", 409)
        result.append(row)
    return result


def g17_nodes(roles, materials, criteria):
    result = []
    for code, (key, needs, outputs, checks) in G17.items():
        role = roles[key]
        refs = [m["id"] for m in materials] if code in ("S1", "S5") else []
        result.append(dict(id=code, type="document", role=key, requires=needs.copy(), outputs=outputs.copy(),
                           criteria=list(criteria) if code in ("S5", "S6") else checks.copy(),
                           check=CHECKS[code], condition="always", materials=refs, timeout=role["limit_minutes"],
                           retries=1 if role["profile"]=="manual" else 2, on_failure="owner", manual=role["profile"]=="manual"))
    return result


def invalid(code, message, step=""):
    raise AppError("PLAN_"+code, (step+" " if step else "")+message, 422, {"step":step})


def check_graph(nodes, base):
    if (len(nodes) != len(base) or any(not isinstance(n,dict) or not isinstance(n.get("id"),str) for n in nodes)
            or {n["id"] for n in nodes} != {n["id"] for n in base}):
        invalid("STEP", "请保留完整、不重复的办理步骤和汇总步骤")
    graph = {n["id"]:n for n in nodes}
    for spec in base:
        code = spec["id"]
        n = graph[code]
        if set(n) != set(spec):
            invalid("FIELD", "缺少字段或含有模板外的操作", code)
        for field, reason, message in (
            ("type","TYPE","仅可使用文件任务"), ("role","ROLE","岗位与该步骤不符"),
            ("materials","MATERIAL","仅能使用本客户已确认的输入版本"),
            ("condition","CONDITION","条件未确认，不能跳过步骤"),
            ("outputs","OUTPUT","必交文件或证据不完整"),
            ("criteria","CRITERIA","验收项遗漏或错配"),
            ("check","CHECK","核验要求不能被替换"), ("on_failure","FAILURE","此处失败须交还本人")
        ):
            if n[field] != spec[field]:
                invalid(reason, message, code)
        if type(n["manual"]) is not bool or (spec["manual"] and not n["manual"]):
            invalid("ROLE", "没有配置执行端，须由本人办理", code)
        if (type(n["timeout"]) is not int or not 1 <= n["timeout"] <= spec["timeout"]
                or type(n["retries"]) is not int or not 0 <= n["retries"] <= 2):
            invalid("LIMIT", "请核对超时与重试上限", code)
        edges=n["requires"]
        if (not isinstance(edges,list) or any(not isinstance(k,str) or k not in graph for k in edges)
                or len(set(edges)) != len(edges)):
            invalid("DEPENDENCY","前置编号不存在或重复",code)
    visiting, done = set(), set()
    def visit(code):
        if code in visiting:
            invalid("CYCLE", "存在循环依赖", code)
        if code not in done:
            visiting.add(code)
            for key in graph[code]["requires"]:
                visit(key)
            visiting.remove(code)
            done.add(code)
    visit("S6")
    reach = done.copy()
    for code in graph:
        visit(code)
    for spec in base:
        code = spec["id"]
        if code == "S6" and reach != set(graph):
            invalid("UNREACHABLE", "汇总无法覆盖 "+", ".join(sorted(set(graph)-reach)), "S6")
        if not set(spec["requires"]) <= set(graph[code]["requires"]):
            needed = sorted(set(spec["requires"])-set(graph[code]["requires"]))
            invalid("DEPENDENCY", "缺少必要前置步骤 "+", ".join(needed), code)
        if not spec["requires"] and graph[code]["requires"]:
            invalid("DEPENDENCY","资料与通用骨架必须可独立开始",code)
    return [graph[s["id"]] for s in base]


def compare(previous, candidate):
    if not previous:
        return []
    before = previous.snapshot
    differences=[]
    for field in ("policy", "materials", "criteria", "forbidden", "cost", "special_checks"):
        if before.get(field) != candidate.get(field):
            differences.append(dict(target=field, before=before.get(field), after=candidate.get(field)))
    for role, revision in candidate["role_versions"].items():
        old = before["role_versions"].get(role)
        if revision != old:
            differences.append(dict(target=role, before=old, after=revision))
    old_nodes = {n["id"]:n for n in before["nodes"]}
    for n in candidate["nodes"]:
        old = old_nodes.get(n["id"],{})
        for field in n:
            if n[field] != old.get(field):
                differences.append(dict(target=n["id"]+"."+field, before=old.get(field), after=n[field]))
    return differences


class Plans(Roles):
    def candidate(self, space, goal, data, *, proposal=None):
        _version(goal.version, data.expected_version)
        self.customer(space, goal.customer_id)
        task = self.task(space, goal)
        if task["status"] != "draft" or self.db.scalar(select(Project.__table__.c.status).where(
                Project.__table__.c.id == space.project_id)) != "active":
            raise AppError("PLAN_LOCKED", "当前主单不能直接改写计划", 409)
        return self._build(space, goal, task, data.nodes, proposal=proposal)

    def _build(self, space, goal, task, proposed_nodes, *, proposal=None):
        short = advice.simple(goal)
        if len(goal.criteria) < 3 and not short:
            invalid("CRITERIA", "G17 需要版本依据、升级回退和仅保存草稿三项要求")
        criteria = {chr(65+i):v for i,v in enumerate(goal.criteria)}
        prev = latest(self.db, goal)
        keys = ("manager","writer") if short else TEMPLATES
        roles = {key:self.resolve(space, key, goal.manager_version if key == "manager" else None) for key in keys}
        policy = roles["manager"]["policy"]
        materials = validate_sources(self.db, space, goal, goal.materials)
        base = advice.short_plan(roles) if short else g17_nodes(roles, goal.materials, criteria)
        nodes = check_graph(base if proposed_nodes is None else proposed_nodes, base)
        reason = "" if short else advice.gap(materials)
        gaps = [dict(step="S1", reason=reason)] if reason else []
        ready = [n["id"] for n in nodes if not n["requires"] and not any(g["step"]==n["id"] for g in gaps)]
        spec = dict(template="single" if short else "G17", goal_id=goal.id, goal_version=goal.version,
                    input_digest=digest([goal.title,goal.customer_id,goal.criteria,goal.materials,goal.due_at]),
                    task_version=task["version"], previous_version=prev.version if prev else 0,
                    nodes=nodes, roles=roles, role_versions={k:r["version"] for k,r in roles.items()},
                    materials=deepcopy(goal.materials), criteria=criteria, policy=policy, forbidden=FORBIDDEN.copy(),
                    review_disclosure="owner_review" if short else disclosure(roles), gaps=gaps, ready=ready,
                    affected=advice.affected(nodes, [g["step"] for g in gaps]),
                    verification=advice.proof_map(nodes, criteria),
                    intent="request_decision" if gaps else "propose_plan",
                    cost=dict(max_minutes=policy["max_minutes"], model_calls=0))
        bind_checks(spec, materials)
        if proposal:
            if proposal.packet["purpose"] == semantics.PURPOSE:
                semantics.merge(spec, proposal.result["facts"], proposal.packet["withheld"], materials)
            spec["proposal_id"] = proposal.id
            spec["cost"]["model_calls"] = proposal.calls
            spec["cost"]["planning_tokens"] = sum(v["estimated_tokens"] for v in proposal.usage)
        spec["authorization_diff"] = advice.delta(prev,spec)
        spec["changes"] = compare(prev, spec)
        spec["fingerprint"] = digest(spec)
        return spec

    def _proposal(self, goal_id, ident, *, saving=None):
        from task_center.opc.planning import Planning
        call = self.db.scalar(select(PlanningCall).filter_by(
            id=ident, goal_id=goal_id, actor_id=self.actor.id, consent=True, status="received"))
        checks = bool(call and call.packet.get("purpose") == semantics.PURPOSE)
        live = Planning(self.db, self.actor).details(goal_id, checks=checks)
        if (not call or not live["can_send"] or live["fingerprint"] != call.fingerprint
                or not checks and (saving is None or
                    call.result.get("proposal", {}).get("fingerprint") != saving.fingerprint)):
            raise AppError("PREVIEW_CHANGED", "规划建议或授权已失效，请重新核对", 409)
        if checks and saving is not None and not saving.scope_reviewed:
            raise AppError("CHECKS_REVIEW", "请先核对语义建议、未采纳片段和本地保留项", 409)
        return call

    def preview(self, goal_id, data):
        space = self.home()
        goal = self.find(space, goal_id)
        call = self._proposal(goal_id, data.proposal_id) if getattr(data, "proposal_id", None) else None
        return self.candidate(space, goal, data, proposal=call)

    def store_plan(self, goal_id, data):
        with self._transaction():
            space = self.home()
            row = self.find(space, goal_id)
            # 保持旧版保存请求的幂等摘要。
            fields = data.model_dump(exclude={"scope_reviewed"} if not data.scope_reviewed else set())
            receipt = self._receipt("plan", data.request_id, goal_id, digest(fields))
            if receipt.result_id:
                plan = self.db.scalar(select(Plan).filter_by(id=receipt.result_id, goal_id=row.id))
                if not plan:
                    raise AppError("NOT_FOUND", "计划不存在", 404)
                return plan_view(plan)
            call = self._proposal(goal_id, data.proposal_id, saving=data) if data.proposal_id else None
            spec = self.candidate(space, row, data, proposal=call)
            _version(spec["previous_version"],data.previous_version)
            if spec["fingerprint"] != data.fingerprint:
                raise AppError("PREVIEW_CHANGED", "材料、岗位或计划已变动，请重新预演", 409)
            previous = latest(self.db, row)
            plan = Plan(id=uid(), goal_id=row.id, version=data.previous_version+1, snapshot=spec, created_at=now(),
                        previous_id=previous.id if previous else None, reason=data.reason)
            self.db.add(plan)
            self.db.flush()
            for n in spec["nodes"]:
                self.db.add(Step(id=uid(), plan_id=plan.id, code=n["id"], definition=n))
            self._save(receipt, space.id, plan.id)
            row.version += 1
            return plan_view(plan)

    def history(self, goal_id):
        space = self.home(active=False)
        row = self.find(space, goal_id)
        self.task(space,row)
        return dict(items=[plan_view(p) for p in self.db.scalars(
            select(Plan).filter_by(goal_id=row.id).order_by(Plan.version.desc()))])
