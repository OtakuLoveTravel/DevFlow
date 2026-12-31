from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from test_core import ctx, draft
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.models import Task
from task_center.services import TaskService


def day(offset=0):
    return (datetime.now(ZoneInfo("Asia/Shanghai")).date() + timedelta(days=offset)).isoformat()


def paused(ctx, origin="todo", start="2024-02-28", due="2024-03-01"):
    db, admin, alice, *_ = ctx
    lead = TaskService(db, principal_for_user(admin))
    member = TaskService(db, principal_for_user(alice))
    row = draft(db, admin)
    task = db.get(Task, row["id"])
    task.start_date, task.due_date = start, due
    db.commit()
    row = lead.action(task.id, "publish", {"expected_version": row["version"]})
    if origin in ("in_progress", "pending_review"):
        row = member.action(task.id, "start", {"expected_version": row["version"]})
    if origin == "pending_review":
        row = member.action(task.id, "submit", {"expected_version": row["version"], "summary": "首版"})
    row = lead.action(task.id, "pause", {"expected_version": row["version"], "reason": "需求暂缓"})
    return lead, member, row


@pytest.mark.parametrize("origin", ["todo", "in_progress", "pending_review"])
def test_resume_moves_plan_keeps_stage_and_evidence(ctx, origin):
    lead, _, row = paused(ctx, origin)
    assert {"resume", "cancel"} <= set(row["allowed_actions"])
    resumed = lead.action(row["id"], "resume", {"expected_version": row["version"]})
    assert (resumed["start_date"], resumed["due_date"]) == (day(), day(2))
    assert resumed["status"] == origin and "_paused_from" not in resumed["fields"]
    assert [v["start_date"] for v in resumed["plan_versions"]] == ["2024-02-28", day()]
    changes = lead.list_events(row["id"])[-1]["details"]
    assert changes["old_plan"]["due_date"] == "2024-03-01"
    assert changes["new_plan"]["due_date"] == day(2)
    if origin == "pending_review":
        assert lead.list_deliveries(row["id"])[0]["summary"] == "首版"


@pytest.mark.parametrize("start,due,expected", [(None, None, 0), (None, day(-4), 0), (None, day(4), 4), (day(-1), None, 0)])
def test_imported_paused_task_without_previous_stage(ctx, start, due, expected):
    lead, _, row = paused(ctx, start=start, due=due)
    db = ctx[0]
    db.get(Task, row["id"]).fields = {"source": {"line": 15}}
    db.commit()
    with pytest.raises(AppError) as err:
        lead.action(row["id"], "resume", {"expected_version": row["version"]})
    assert err.value.code == "VALIDATION_ERROR"
    resumed = lead.action(row["id"], "resume", {"expected_version": row["version"],
                                                   "start_date":day(), "due_date":day(expected)})
    assert (resumed["status"], resumed["start_date"], resumed["due_date"]) == ("todo", day(), day(expected))
    assert resumed["fields"]["source"] == {"line": 15}


def test_resume_explicit_plan_and_version_are_validated_together(ctx):
    lead, member, row = paused(ctx)
    params = dict(expected_version=row["version"], start_date=day(1), due_date=day(7))
    for values in [dict(start_date=day(-1)), dict(due_date=day()), dict(due_date=None),
                   dict(start_date="2026-02-30"), dict(start_date=123), dict(start_date="20990801")]:
        with pytest.raises(AppError, match=".+") as err:
            lead.action(row["id"], "resume", {**params, **values})
        assert err.value.code == "VALIDATION_ERROR"
    for actor, data, code in [(member, params, "FORBIDDEN"), (lead, dict(params, expected_version=1), "VERSION_CONFLICT")]:
        with pytest.raises(AppError) as err:
            actor.action(row["id"], "resume", data)
        assert err.value.code == code
    assert lead.get_task(row["id"])["version"] == row["version"]
    resumed = lead.action(row["id"], "resume", params)
    assert (resumed["start_date"], resumed["due_date"]) == (day(1), day(7))
    assert len(resumed["plan_versions"]) == 2


def test_cancel_from_pause_retains_evidence_and_never_resumes(ctx):
    lead, member, row = paused(ctx, "pending_review")
    payload = {"expected_version": row["version"], "reason": "  需求下线  "}
    for actor, data, code in [(lead, dict(payload, reason="  "), "VALIDATION_ERROR"),
                              (lead, dict(payload, reason=True), "VALIDATION_ERROR"),
                              (member, payload, "FORBIDDEN"), (lead, dict(payload, expected_version=1), "VERSION_CONFLICT")]:
        with pytest.raises(AppError) as err:
            actor.action(row["id"], "cancel", data)
        assert err.value.code == code
    ended = lead.action(row["id"], "cancel", payload)
    assert ended["status"] == "cancelled" and not ended["completed_at"]
    # 留档后仍可维护负责人，不能重开执行。
    assert ended["allowed_actions"] == ["set_owners"]
    with pytest.raises(AppError) as err:
        lead.action(row["id"], "set_execution_mode", dict(execution_mode="remote", expected_version=ended["version"]))
    assert err.value.code == "INVALID_TRANSITION"
    assert lead.list_events(row["id"])[-1]["details"]["reason"] == "需求下线"
    assert len(lead.list_deliveries(row["id"])) == 1
    with pytest.raises(AppError) as err:
        lead.action(row["id"], "resume", {"expected_version": ended["version"]})
    assert err.value.code == "INVALID_TRANSITION"
