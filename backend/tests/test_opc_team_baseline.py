"""P0-01 团队基线。刻意锁定旧行为，不代表个人模式应沿用这些限制。"""
import json
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select

from opc_baseline import ADMIN, DAY, VIEWER, WORKER, team_case, team_template  # noqa: F401
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
from task_center.execution_records import FlowRun
from task_center.feature05 import Command, operate
from task_center.flow_templates import SaveFlow, Simulate, save_flow, simulate
from task_center.integrations.daily_reporting import DailyScope
from task_center.knowledge import Draft, Review, review_knowledge, save_knowledge_draft
from task_center.models import Delivery, File, Task, TaskReview
from task_center.orchestration import suggest_flow
from task_center.services import TaskService


BASELINE = json.loads((Path(__file__).parent / "baselines/opc_team.json").read_text(encoding="utf-8"))


def _plan(task):
    return Simulate(project_id=task["project_id"], task_id=task["id"], nodes=[
        dict(id="manual", title="编写操作手册", role="文档员", mode="ai", owner_id=task["assignee_id"],
             workspace="manual", output="一份操作手册"),
        dict(id="review", title="验收手册", role="本人", mode="human", review=True,
             owner_id=ADMIN.id, output="核对手册", after=["manual"]),
    ])


def _fields(row, *keys):
    return {key: row[key] for key in keys}


def test_historical_delivery_and_subscription_survive_upgrade(team_case):
    with team_case.factory() as db:
        credential = db.scalars(select(AgentCredential)).one()
        assert (credential.user_id, credential.project_ids, credential.active) == ("worker", ["team"], True)
        if not team_case.legacy:
            assert db.get(Task, "old") is None
            return
        task = TaskService(db, ADMIN).get_task("old")
        assert _fields(task, "status", "version", "customer_id", "assignee_id", "acceptor_id",
                       "owner_ids", "delivery_count") == BASELINE["legacy"]
        delivery = db.get(Delivery, "old-v1")
        assert (delivery.version, delivery.summary, delivery.created_by) == (1, "原始交付", "worker")
        if hasattr(Delivery, "attribution"):
            assert delivery.attribution is None
        review = db.get(TaskReview, "old-review")
        assert (review.reviewer_id, review.result, review.delivery_id) == ("owner", "accept", delivery.id)
    # 执行人可见不代表旧订阅自动继承了 AI 执行授权。
    assert team_case.read(task)["version"] == 7
    with pytest.raises(AppError) as error:
        team_case.subscription("get_task", task)
    assert error.value.code == "NOT_FOUND"


def test_one_person_can_review_a_delivery_but_not_a_flow_or_knowledge(team_case):
    root = team_case.create("单人手册", project="solo", kind="document")
    task = team_case.action(root, "publish")
    with team_case.factory() as db:
        with pytest.raises(AppError) as error:
            suggest_flow(db, ADMIN, db.get(Task, task["id"]), str(uuid4()), "zh-CN")
        assert error.value.code == "NO_ELIGIBLE_TEAM"
        plan = simulate(db, ADMIN, _plan(task))
        assert plan["ready"] is False
        assert sorted(plan["gaps"]) == BASELINE["solo"]["gaps"]
        assert db.get(FlowRun, task["id"]) is None
    states = [root["status"], task["status"]]
    for action, payload in [("start", {}), ("submit", {"summary": "合成手册已核对"}), ("accept", {})]:
        task = team_case.action(task, action, **payload)
        states.append(task["status"])
    assert states == BASELINE["solo"]["states"]
    assert task["assignee_id"] == task["acceptor_id"] == ADMIN.id
    with team_case.factory() as db:
        entry = save_knowledge_draft(db, ADMIN, Draft(
            project_id="solo", request_id=str(uuid4()), source_id=task["id"], source_version=task["version"],
            symptom="模拟升级", cause="操作步骤易遗漏", solution="保留回退说明",
            verification="模拟通过", caution="合成案例", applies="演示版",
        ))
        db.commit()
        with pytest.raises(AppError) as error:
            review_knowledge(db, ADMIN, Review(project_id="solo", request_id=str(uuid4()),
                                                entry_id=entry["id"], decision="publish"))
        assert (error.value.code, error.value.message) == ("FORBIDDEN", "不可自审")


def test_two_people_can_preview_but_document_fields_do_not_propagate(team_case):
    task = team_case.action(team_case.create("双人手册", kind="document", customer_id="a", require_file=True),
                            "publish")
    with team_case.factory() as db:
        plan = _plan(task)
        preview = simulate(db, ADMIN, plan)
        assert preview["ready"] and not preview["gaps"]
        suggested = suggest_flow(db, ADMIN, db.get(Task, task["id"]), str(uuid4()), "zh-CN")
        assert [node.title for node in suggested.nodes] == BASELINE["team_template"]["steps"]
        saved = save_flow(db, ADMIN, SaveFlow(project_id="team", name="文件流程",
                                               request_id=str(uuid4()), nodes=plan.nodes))
        db.commit()
        args = dict(action="instantiate", target=saved["id"], request_id=str(uuid4()),
                    expected_version=task["version"])
        confirm = operate(task["id"], Command(**args), db, ADMIN)
        assert db.get(FlowRun, task["id"]) is None
        operate(task["id"], Command(**args, confirmation=confirm["confirmation"]), db, ADMIN)
        child_id = db.get(FlowRun, task["id"]).children["manual"]
        child = TaskService(db, WORKER).get_task(child_id)
        parent = TaskService(db, ADMIN).get_task(task["id"])
        assert _fields(parent, "type", "customer_id", "require_file") == BASELINE["team_template"]["parent"]
        assert _fields(child, "type", "customer_id", "require_file", "status", "assignee_id",
                       "ai_execution_confirmed") == BASELINE["team_template"]["child"]


def _authorize(case, task):
    confirmed = case.action(task, "set_ai_execution", WORKER, ai_execution_confirmed=True,
                            ai_instructions="只对照本轮合成材料，保留版本和验证结果。")
    assert confirmed["ai_execution_confirmed"] and confirmed["ai_confirmed_by"] == WORKER.id
    return confirmed


def _claim(case, task, key):
    return case.subscription("claim_task", task, request_id=key, expected_version=task["version"])


def _submit(case, claimed, version):
    args = dict(request_id=f"send-{version}", expected_version=claimed["version"],
                lease_id=claimed["lease_id"], summary=f"核对升级和回退说明，第 {version} 版",
                test_evidence="逐项比较登记表和回退说明。", delivery_review="已核对版本、客户和范围。")
    result = case.subscription("submit_result", claimed, **args)
    assert case.subscription("submit_result", claimed, **args) == result
    assert result["delivery_version"] == version
    with case.factory() as db:
        assert not db.get(TaskLease, claimed["lease_id"]).active
    return result


def test_authorized_subscription_rework_and_frozen_daily_report(team_case):
    draft = team_case.create("订阅资料核对", customer_id="a")
    published = team_case.action(draft, "publish")
    checkpoints = {}

    def record(label):
        view = team_case.read(draft)
        with team_case.factory() as db:
            lease = db.scalars(select(TaskLease).filter_by(task_id=draft["id"], active=True)).one_or_none()
            checkpoints[label] = dict(authorized_by=view["ai_confirmed_by"],
                                      lease_holder=lease.assignee_id if lease else None,
                                      deliveries=view["delivery_count"])

    record("published")
    with pytest.raises(AppError) as error:
        _claim(team_case, published, "premature-claim")
    assert error.value.code == "NOT_FOUND"
    confirmed = _authorize(team_case, published)
    record("authorized")
    claim = _claim(team_case, confirmed, "claim-v1")
    record("first_claim")
    assert _claim(team_case, confirmed, "claim-v1") == claim
    with team_case.factory() as db:
        lease = db.scalars(select(TaskLease)).one()
        assert lease.active and lease.id == claim["lease_id"] and lease.assignee_id == WORKER.id
        assert lease.task_id == draft["id"]
    first = _submit(team_case, claim, 1)
    record("first_submission")
    with team_case.factory() as db:
        before = DailyScope(db, ADMIN, "team", "team", None).report(DAY, generate=True)
        assert before["sections"]["pending_review"] == [draft["id"]]
        assert before["sections"]["completed"] == []
    with pytest.raises(AppError) as error:
        team_case.action(first, "accept", WORKER, delivery_id=first["delivery_id"])
    assert error.value.code == "FORBIDDEN"
    back = team_case.action(first, "reject", delivery_id=first["delivery_id"], reason="补回退说明")
    new_claim = _claim(team_case, back, "claim-v2")
    record("rework_claim")
    assert new_claim["lease_id"] != claim["lease_id"]
    second = _submit(team_case, new_claim, 2)
    record("second_submission")
    assert checkpoints == BASELINE["subscription"]["checkpoints"]
    with pytest.raises(AppError) as error:
        team_case.action(second, "accept", delivery_id=first["delivery_id"])
    assert error.value.code == "VERSION_CONFLICT"
    assert team_case.read(second)["status"] == "pending_review"
    accepted = team_case.action(second, "accept", delivery_id=second["delivery_id"])
    chain = [draft, published, confirmed, claim, first, back, new_claim, second, accepted]
    assert [row["status"] for row in chain] == BASELINE["subscription"]["states"]
    assert all(row["assignee_id"] == WORKER.id and row["acceptor_id"] == ADMIN.id for row in chain)
    with team_case.factory() as db:
        revisions = db.execute(select(Delivery.version, TaskReview.result, TaskReview.reviewer_id)
                               .join(TaskReview, TaskReview.delivery_id == Delivery.id)
                               .where(Delivery.task_id == draft["id"]).order_by(Delivery.version)).all()
        assert [list(row) for row in revisions] == BASELINE["subscription"]["reviews"]
        assert accepted["delivery_count"] == 2
        scope = DailyScope(db, ADMIN, "team", "team", None)
        after = scope.report(DAY, generate=True, refresh=True)
        assert after["sections"]["completed"] == [draft["id"]]
        assert after["totals"] == BASELINE["subscription"]["daily"]
        assert after["supersedes_id"] == before["snapshot_id"]
        assert scope.report(DAY, snapshot_id=before["snapshot_id"])["sections"] == before["sections"]


def _assert_waiting(case, child, key):
    current = case.read(child)
    assert current["dependency_blocked"] and current["status"] == "todo"
    with pytest.raises(AppError) as error:
        case.action(current, "start", WORKER)
    assert error.value.code == "DEPENDENCY_BLOCKED"
    with pytest.raises(AppError) as error:
        _claim(case, current, key)
    assert error.value.code == "DEPENDENCY_BLOCKED"
    assert case.read(child)["version"] == current["version"]
    with case.factory() as db:
        assert db.scalar(select(TaskLease).filter_by(task_id=child["id"])) is None


def test_unaccepted_and_reopened_prerequisite_blocks_manual_and_subscription_start(team_case):
    parent = team_case.action(team_case.create("待确认版本"), "publish")
    child = team_case.action(team_case.create("依赖已确认版本", dependency_ids=[parent["id"]]), "publish")
    child = _authorize(team_case, child)
    _assert_waiting(team_case, child, "wait-for-start")
    started = team_case.action(parent, "start", WORKER)
    first = team_case.action(started, "submit", WORKER, summary="版本初稿")
    _assert_waiting(team_case, child, "wait-for-decision")
    with team_case.factory() as db:
        delivery = db.scalars(select(Delivery).filter_by(task_id=parent["id"])).one()
    accepted = team_case.action(first, "accept", delivery_id=delivery.id)
    assert not team_case.read(child)["dependency_blocked"]
    reopened = team_case.action(accepted, "return_accepted", delivery_id=delivery.id, reason="版本待补证据")
    assert reopened["status"] == "in_progress"
    _assert_waiting(team_case, child, "wait-for-revision")
    revised = team_case.action(reopened, "submit", WORKER, summary="附版本证据")
    _assert_waiting(team_case, child, "wait-for-reacceptance")
    team_case.action(revised, "accept", delivery_version=2)
    assert not team_case.read(child)["dependency_blocked"]
    assert _claim(team_case, child, "ready-to-work")["status"] == "in_progress"


def test_two_customers_and_read_only_attachment_permissions(team_case):
    first = team_case.action(team_case.create("客户甲材料", customer_id="a", require_file=True), "publish")
    second = team_case.action(team_case.create("客户乙材料", customer_id="b"), "publish")
    with team_case.factory() as db:
        for key, task, kind, shared, sensitive in [
            ("private", first, "source", False, False),
            ("shared", first, "source", True, False),
            ("sensitive", first, "source", True, True),
            ("result-a", first, "output", False, False),
            ("result-b", second, "output", False, False),
        ]:
            db.add(File(id=key, task_id=task["id"], filename=key + ".txt", storage_key=key,
                        kind=kind, ready=True, shared=shared, sensitive=sensitive,
                        created_by=ADMIN.id if kind == "source" else WORKER.id))
        db.commit()
    for actor in (ADMIN, WORKER, VIEWER):
        view = team_case.read(first, actor)
        assert view["customer_id"] == "a"
        assert sorted(view["source_file_ids"]) == BASELINE["sources"][actor.id]
    with pytest.raises(AppError) as error:
        team_case.action(first, "start", VIEWER)
    assert error.value.code == "FORBIDDEN"
    assert team_case.read(first)["version"] == first["version"]
    first = _authorize(team_case, first)
    visible = team_case.subscription("get_task", first)["files"]
    assert sorted(f["id"] for f in visible) == BASELINE["sources"]["subscription"]
    with pytest.raises(AppError) as error:
        team_case.subscription("get_task", second)
    assert error.value.code == "NOT_FOUND"
    started = team_case.action(first, "start", WORKER)
    for files, code in [([], "REQUIRED_FILE_MISSING"), (["result-b"], "VALIDATION_ERROR"),
                        (["shared"], "VALIDATION_ERROR")]:
        with pytest.raises(AppError) as error:
            team_case.action(started, "submit", WORKER, file_ids=files, summary="核对材料")
        assert error.value.code == code
        assert team_case.read(started)["delivery_count"] == 0
    submitted = team_case.action(started, "submit", WORKER, file_ids=["result-a"], summary="甲的回退说明")
    assert submitted["status"] == "pending_review"
    with team_case.factory() as db:
        assert db.scalars(select(Delivery).filter_by(task_id=first["id"])).one().file_ids == ["result-a"]


@pytest.mark.parametrize("interruption", ["expired", "revoked"])
def test_late_write_cannot_change_team_delivery(team_case, interruption):
    task = _authorize(team_case, team_case.action(team_case.create("中断检查"), "publish"))
    claimed = _claim(team_case, task, "first-claim")
    if interruption == "expired":
        with team_case.factory() as db:
            db.get(TaskLease, claimed["lease_id"]).expires_at = "2026-12-09T01:59:59+00:00"
            db.commit()
        expected = "LEASE_EXPIRED"
    else:
        team_case.action(claimed, "set_ai_execution", WORKER, ai_execution_confirmed=False)
        with pytest.raises(AppError) as error:
            _claim(team_case, task, "first-claim")
        assert error.value.code == "NOT_FOUND"
        expected = "NOT_FOUND"
    before = team_case.read(task)
    with pytest.raises(AppError) as error:
        team_case.subscription("submit_result", claimed, request_id="stale-result",
                               expected_version=before["version"], lease_id=claimed["lease_id"],
                               summary="过期结果不得进入验收")
    assert error.value.code == expected
    after = team_case.read(task)
    assert before["version"] == after["version"] and after["status"] == "in_progress"
    assert after["delivery_count"] == 0
    assert after["ai_execution_confirmed"] is (interruption == "expired")
