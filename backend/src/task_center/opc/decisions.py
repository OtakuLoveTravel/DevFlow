"""同一事实只存一张本人待决卡。与团队通知、已读和验收完全分开。"""
from sqlalchemy import select

from task_center.models import now, uid
from task_center.opc import advice
from task_center.opc.execution import RETRY_STATES, Run, require
from task_center.opc.goals import Goals, digest, missing
from task_center.opc.grants import current_grant, instant, utcnow
from task_center.opc.models import Decision, DecisionAnswer, DecisionNotice, DecisionStep, Goal, Step
from task_center.opc.plans import latest, validate_sources
from task_center.opc.service import _version


def context(db, space, goal, plan):
    spec = plan.snapshot
    if spec["template"] != "G17" or not spec["gaps"]:
        return None
    materials = validate_sources(db, space, goal, goal.materials)
    reason = advice.gap(materials)
    # 只有互斥的明确版本应阻断本来可以手工判读的材料。
    if reason not in ("version_conflict", "source_required"):
        return None
    sources = []
    for ref, m in zip(goal.materials, materials):
        values = advice.versions(m.content)
        sources.append(dict(**ref, value=values[0] if values else None))
    facts = sorted((r["id"], r["version"], r["sha256"], r["value"]) for r in sources)
    key = digest([goal.id, reason, facts])
    nodes = spec["nodes"]
    blocked = advice.affected(nodes, ["S1"])
    direct = [n["id"] for n in nodes if n["id"] == "S1" or "S1" in n["requires"]]
    return dict(fact_digest=key, kind=reason, sources=sources, plan_version=plan.version,
                plan_digest=spec["fingerprint"], due_at=goal.due_at, direct=direct,
                indirect=[code for code in blocked if code not in direct],
                independent=[n["id"] for n in nodes if n["id"] not in blocked],
                options=["evidence", "generic", "change", "pause"], recommendation="evidence")


def sync(db, space, goal, plan):
    """调用方持有目标写事务。发布或换版时登记，其他事件只校验关联关系。"""
    details = context(db, space, goal, plan)
    active = list(db.scalars(select(Decision).filter_by(goal_id=goal.id, state="open")))
    stamp = now()
    for card in active:
        if details and card.active_key == details["fact_digest"] and card.plan_id == plan.id:
            return card
        card.active_key, card.state, card.closed_at = None, "superseded", stamp
        card.version += 1
    if not details:
        return None
    db.flush()
    return create_card(db,space,goal,plan,details)


def create_card(db,space,goal,plan,details):
    stamp = now()
    key = details["fact_digest"]
    old = db.scalar(select(Decision).filter_by(goal_id=goal.id, plan_id=plan.id, fact_digest=key))
    if old:
        return old
    card = Decision(id=uid(), goal_id=goal.id, plan_id=plan.id, kind=details["kind"],
                    context=details, fact_digest=key, active_key=key, state="open", version=1, created_at=stamp)
    db.add(card)
    db.flush()
    steps = {step.code:step.id for step in db.scalars(select(Step).filter_by(plan_id=plan.id))}
    for impact in ("direct", "indirect", "independent"):
        for code in details[impact]:
            db.add(DecisionStep(id=uid(), decision_id=card.id, step_id=steps[code], impact=impact))
    db.add(DecisionNotice(id=uid(), decision_id=card.id, owner_id=space.owner_id, created_at=stamp))
    db.flush()
    return card


def personal(db, space):
    return (select(Decision, DecisionNotice, Goal)
            .join(DecisionNotice, DecisionNotice.decision_id == Decision.id)
            .join(Goal, Goal.id == Decision.goal_id)
            .where(Goal.space_id == space.id, Goal.owner_id == space.owner_id,
                   DecisionNotice.owner_id == space.owner_id)
            .order_by(Decision.created_at.desc(), Decision.id.desc()))


def inbox(db, space, items):
    """通知不复制标题、客户、材料或正文。链接再次走当前登录人的权限检查。"""
    index = {item["id"]: item for item in items}
    entries = []
    for card, notice, goal in db.execute(personal(db, space).where(Decision.state == "open")):
        row = index.get(goal.id)
        if not row or row["group"] in ("closed", "review") or row["status"]=="paused" or row.get("waiting_stop"):
            continue
        entries.append(dict(id=card.id, href="/opc#decision="+card.id, read=bool(notice.read_at),
                            summary="个人目标有待决事项，请回本人页面核对", created_at=notice.created_at))
        row.update(group="decision", decision_id=card.id, impact=len(card.context["direct"])+len(card.context["indirect"]),
                   next="decide" if space.status=="active" else "read", waiting_since=card.created_at)
    return dict(items=entries, unread=sum(not r["read"] for r in entries))


def quote(db, run):
    from task_center.opc.roles import Roles
    from task_center.opc.schedule import usage
    grant = current_grant(db, run.goal)
    policy = Roles(db, run.svc.actor).current_role(run.space, "manager")["policy"]
    limit = min(run.spec["cost"]["max_minutes"], policy["max_minutes"])
    from task_center.opc.autonomy import applicable_scope
    from task_center.opc import costs
    if grant and grant.action=="authorized" and applicable_scope(db,run.space,run.goal,run.plan,grant):
        limit = min(limit, grant.snapshot["max_minutes"])
    attempts, seconds = usage(db, run.goal)
    info = costs.summary(db,run.goal)
    return dict(max_minutes=limit, amount=None, attempts=attempts, elapsed=seconds,
                price_version=digest([policy, run.spec["cost"], grant.fingerprint if grant else "",
                                      info["policy"],info["ledger_version"],info["actual"],info["commitments"]]))


def revision(card, run, price):
    goal = run.goal
    scope = [goal.id, goal.customer_id, goal.title, goal.materials, goal.criteria, goal.due_at,
             run.plan.id, run.spec["fingerprint"], run.task["status"]]
    return dict(expected_version=card.version, goal_version=goal.version,
                plan_version=run.plan.version, task_version=run.task["version"],
                scope_digest=digest(scope), quote_digest=digest(price), fact_digest=card.fact_digest)


def card_view(db, card, notice, run):
    price = quote(db, run)
    answer = db.scalar(select(DecisionAnswer).filter_by(decision_id=card.id)
                       .order_by(DecisionAnswer.revision.desc()).limit(1))
    overdue = instant(card.context["due_at"]) <= utcnow()
    available = (card.state == "open" and run.plan.id == card.plan_id and run.active
                 and not overdue and not run.occupied)
    ready = [k for k in card.context["independent"] if available and run.states[k] in RETRY_STATES
             and run.available[run.nodes[k]["role"]]]
    options = list(card.context["options"])
    from task_center.opc.controls import pending
    if card.state != "open" or overdue or run.task["status"] not in ("todo", "in_progress") or pending(db,run.goal):
        options = []
    elif run.occupied:
        options = ["pause"] if run.task["ai_execution_confirmed"] else []
    elif "generic" in options and ("S2" not in ready or (answer and answer.option == "generic")):
        options.remove("generic")
    next_id = None
    if card.state != "open":
        next_id = db.scalar(select(Decision.id).filter_by(goal_id=card.goal_id, state="open"))
    return dict(card.context, id=card.id, goal_id=card.goal_id, version=card.version, current_id=next_id,
                state=card.state, created_at=card.created_at, closed_at=card.closed_at, read_at=notice.read_at,
                overdue=overdue, ready=ready, cost=answer.preview["before"]["cost"] if answer and card.state=="answered" else price,
                revision=revision(card, run, price),
                options=options, answer=answer.reply if answer else None)


def cards(svc, space, goal, task, plan):
    rows = svc.db.execute(personal(svc.db, space).where(Goal.id == goal.id)).all()
    if not rows:
        return []
    run = Run(svc, space, goal, task, plan)
    return [card_view(svc.db, card, notice, run) for card, notice, _ in rows]


class Decisions(Goals):
    def entry(self, space, ident):
        record = self.db.execute(personal(self.db, space).where(Decision.id == ident)).first()
        if not record:
            missing()
        card, notice, goal = record
        self.customer(space, goal.customer_id)
        task = self.task(space, goal)
        return card, notice, Run(self, space, goal, task, latest(self.db, goal))

    def detail_card(self, ident):
        space = self.home(active=False)
        return card_view(self.db, *self.entry(space, ident))

    def read(self, ident, data):
        with self._transaction():
            space = self.home()
            card, notice, _ = self.entry(space, ident)
            receipt = self._receipt("decision_read", data.request_id, ident, data.expected_version)
            if not receipt.result_id:
                _version(card.version, data.expected_version)
                require(card.state == "open", "QUESTION_CHANGED", "问题已变化，请重新查看")
                notice.read_at = notice.read_at or now()
                self._save(receipt, space.id, notice.id)
            return dict(id=card.id, read_at=notice.read_at)


def sync_published(db, goal, plan):
    from task_center.core.security import principal_for_user
    from task_center.models import User
    user = db.get(User, goal.owner_id)
    if not user or not user.active or user.must_change_password or user.role == "viewer":
        return
    svc = Goals(db, principal_for_user(user))
    if not svc._enabled():
        return
    space = svc.require(goal.space_id)
    if svc.task(space, goal)["status"] in ("todo", "in_progress"):
        sync(db, space, goal, plan)


def restore(factory):
    """首次开启时只为旧版本中已发布、仍等待补证的单补齐本人提醒。"""
    import logging
    from task_center.core.errors import AppError
    from task_center.models import Task
    from task_center.opc.models import Pilot, Plan, Space
    from task_center.opc.service import SpaceService
    task = Task.__table__.c
    current_plan = (select(Plan.id).where(Plan.goal_id == Goal.id).correlate(Goal)
                    .order_by(Plan.version.desc()).limit(1).scalar_subquery())
    with factory() as db:
        candidates = db.scalars(select(Goal.id).join(Plan, Plan.id == current_plan)
            .join(Task.__table__, task.id == Goal.task_id)
            .join(Space, Space.id == Goal.space_id).join(Pilot, Pilot.user_id == Goal.owner_id)
            .where(task.status.in_(("todo", "in_progress")), Space.status == "active", Pilot.enabled.is_(True),
                   Plan.snapshot["gaps"][0]["reason"].as_string().in_(("version_conflict", "source_required")),
                   ~select(Decision.id).where(Decision.plan_id == Plan.id).exists())).all()
    for ident in candidates:
        try:
            with factory() as db, SpaceService(db, None)._transaction():
                goal = db.get(Goal, ident)
                if goal:
                    sync_published(db, goal, latest(db, goal))
        except AppError:
            logging.getLogger(__name__).warning("个人待决依据已变化，跳过本单恢复")
