"""P3 本机验收。使用隔离回环 MCP、生成的客户端包和真实本地文档进程。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from copy import copy
import json
import os
from pathlib import Path
from threading import Barrier

import pytest
from sqlalchemy import text

from opc_host import Host, endpoint, stamp, team_snapshot, versions
from opc_samples import leased_task
from test_api import api_ctx  # noqa: F401
from test_opc_controls import control
from test_opc_decisions import conflict, evidence, inbox, team_mail
from test_opc_delivery import review, submit
from test_opc_goals import API, ok, solo  # noqa: F401
from test_opc_grants import approval, authorize
from test_opc_host import facts
from test_opc_manual import complete, current
from test_opc_oversight import audit, gate, overview
from test_opc_plans import reload_goal
from test_opc_protocol import linked  # noqa: F401
from test_opc_resolutions import answer, url
from test_opc_schedule import status, turn

pytestmark = pytest.mark.skipif(os.getenv("DEVFLOW_OPC_HOST_TESTS") != "1",
                                reason="requires approved local loopback matrix")


@contextmanager
def scenario(s, name):
    team, _, _ = leased_task(s.factory)
    saved = team_snapshot(s, team["id"])
    mail = team_mail(s)
    assert saved["task_leases"] and saved["tasks"]
    proof = dict(scenario=name, version=versions(), start=stamp())
    with endpoint(s) as host:
        yield host, proof
        assert host.run("scan")["state"] == "idle"
        assert not host.wire.drop
        assert all(item["process"]["stopped"] for item in host.timeline)
        assert all(a["process"]["ended_at"] <= b["process"]["started_at"]
                   for a, b in zip(host.timeline, host.timeline[1:]))
        assert team_snapshot(s, team["id"]) == saved and team_mail(s) == mail
        assert versions() == proof["version"]
        proof.update(steps=[item["step"] for item in host.timeline], faults=host.wire.cuts,
                     requests=dict(host.wire.calls), processes=host.log, team_equal=True)
    proof.update(loopback_stopped=True, finish=stamp())
    folder = Path(os.environ["DEVFLOW_OPC_PROOF"])
    (folder / (name + ".json")).write_text(json.dumps(proof, ensure_ascii=False, indent=2))
    print("MATRIX", name, proof["steps"], flush=True)


def automatic(host, codes):
    for code in codes:
        result = host.scan()
        assert result["state"] == "stopped" and result["code"] == code


def signed(s, g, rounds):
    pending = reload_goal(s, g)
    assert pending["task"]["status"] == "pending_review"
    assert len(pending["submissions"]) == rounds and not pending["submissions"][0]["decision"]
    assert facts(s, g)["decisions"] == rounds - 1
    final = review(s, pending)
    assert set(final["external"].values()) == {"not_recorded"}
    assert final["task"]["status"] == "accepted"
    counts = facts(s, g)
    assert counts["tasks"] == 1 and counts["submissions"] == counts["decisions"] == rounds
    assert not any(counts[k] for k in ("active", "open_slots", "pending", "calls"))
    report = ok(s.web.get(API + "/business"))
    assert report["goals"] == report["accepted"] == len(report["items"]) == 1
    assert report["deliveries"] == rounds and report["items"][0]["round"] == rounds
    return dict(task=g["task"]["number"], before_signoff="pending_review", simulated_owner="accept",
                accepted=report["accepted"], external=final["external"], final=counts)


def test_real_one_question_two_answers_one_effect(linked):
    s = linked
    with scenario(s, "conflict") as (host, proof):
        goal = conflict(s, device=host.device_id)
        assert len(inbox(s)["items"]) == 1
        automatic(host, ["S2"])
        assert turn(s) == 0 and host.run("scan")["state"] == "idle"
        goal = reload_goal(s, goal)
        skeleton = current(goal, "S2")["attempt"]["id"]
        assert len(goal["decisions"]) == 1 and goal["decisions"][0]["independent"] == ["S2"]
        ref = evidence(s, "现场证据", "2.1", 1)
        data = answer(s, goal, "evidence", ref)
        sync = Barrier(2)
        route = url(goal) + "/resolve"

        def reply(i):
            sync.wait(timeout=5)
            return s.web.post(route, json={**data, "request_id": "decision-" + str(i)},
                              headers={"user-agent": ("DevFlowDesktop/1" if i else "Mozilla/5.0")})

        # 两个请求竞争同一条答复，不并发运行任何工作步骤。
        with ThreadPoolExecutor(2) as pool:
            rows = list(pool.map(reply, (0, 1)))
        codes = [r.status_code for r in rows]
        assert sorted(codes) == [200, 409] and rows[codes.index(409)].json()["details"]["changed"]
        win = codes.index(200)
        replay = ok(s.web.post(route, json={**data, "request_id": "decision-" + str(win)}))
        assert replay == rows[win].json() and replay["reapprove"]
        with s.factory() as db:
            assert db.scalar(text("SELECT count(*) FROM opc_answers")) == 1
            assert db.scalar(text("SELECT count(*) FROM opc_events WHERE kind='decision_answered'")) == 1
        goal = reload_goal(s, goal)
        assert not inbox(s)["items"] and not goal["task"]["ai_execution_confirmed"]
        assert not turn(s) and host.run("scan")["state"] == "idle"
        goal = authorize(s, approval(s, goal), devices=[host.device_id])
        automatic(host, ["S1", "S3", "S4", "S5", "S6"])
        assert current(reload_goal(s, goal), "S2")["attempt"]["id"] == skeleton
        proof.update(signed(s, goal, 1), questions=1, responses=sorted(codes), effects=1,
                     repeated_receipt=True, retained=["S2"])


@pytest.mark.parametrize("criterion,redo", [("B", ["S3", "S5", "S6"]),
                                          ("A", ["S1", "S3", "S4", "S5", "S6"])])
def test_real_return_partial_or_source_two_rounds(linked, criterion, redo):
    s = linked
    with scenario(s, "return-" + criterion) as (host, proof):
        goal = host.order()
        steps = ["S1", "S2", "S3", "S4", "S5", "S6"]
        automatic(host, steps)
        first = reload_goal(s, goal)
        assert first["task"]["status"] == "pending_review" and facts(s, goal)["decisions"] == 0
        prior = first["submissions"][0]
        returned = review(s, first, "reject", [criterion])
        assert not returned["task"]["ai_execution_confirmed"]
        assert not turn(s) and host.run("scan")["state"] == "idle"
        kept = [code for code in steps if code not in redo]
        event = returned["quality"]["history"][0]
        assert event["affected"] == redo and event["kept"] == kept
        goal = authorize(s, approval(s, returned), devices=[host.device_id])
        automatic(host, redo)
        second = reload_goal(s, goal)
        assert second["task"]["id"] == first["task"]["id"]
        latest, older = second["submissions"]
        assert older["decision"] == "reject" and older["manifest"] == prior["manifest"]
        assert latest["delivery_id"] != older["delivery_id"]
        for code in steps:
            same = current(first, code)["attempt"]["id"] == current(second, code)["attempt"]["id"]
            assert same == (code in kept)
        proof.update(signed(s, goal, 2), triggered=criterion, retained=kept, rerun=redo,
                     old_manifest_preserved=True, changed_files=latest["changed_files"])


def test_real_budget_too_low_for_first_step(linked):
    s = linked
    with scenario(s, "budget") as (host, proof):
        goal = host.order(max_minutes=1)
        assert turn(s) == 0 and status(s, goal)["reason"] == "budget"
        assert host.run("scan")["state"] == "idle"
        counts = facts(s, goal)
        assert not any(v for k, v in counts.items() if k != "tasks")
        proof.update(reason="budget", max_minutes=1, counts=counts)


def test_real_two_profiles_no_second_writer_before_stop_and_reapproval(linked):
    """同机两份相互独立的发布包、工作目录和授权。停止后换端，从未通过的步骤续办。"""
    s = linked
    with scenario(s, "handover") as (first, proof):
        goal = first.order()
        automatic(first, ["S1", "S2"])
        first.wire.drop = ["put_opc_output"]
        first.scan(cut=True)
        interrupted = first.job()
        assert interrupted["code"] == "S3" and facts(s, goal)["active"] == 1
        peer = copy(s)
        peer.root = s.root / "second-profile"
        peer.root.mkdir(mode=0o700)
        with closing(Host(peer, first.url, first.wire)) as second:
            second.start()
            assert first.device_id != second.device_id and first.dir != second.dir
            goal = control(s, reload_goal(s, goal), "takeover")
            assert goal["control"]["waiting"] and turn(s) == 0
            assert second.run("scan")["state"] == "idle" and facts(s, goal)["active"] == 1
            assert facts(s, goal)["attempts"] == 3 and first.wire.calls["put_opc_output"] == 1
            assert first.scan()["stopped"] and facts(s, goal)["active"] == 0
            goal = reload_goal(s, goal)
            assert not goal["control"]["waiting"] and not goal["task"]["ai_execution_confirmed"]
            assert not turn(s) and second.run("scan")["state"] == "idle"
            goal = authorize(s, approval(s, goal), devices=[second.device_id])
            automatic(second, ["S3", "S4", "S5", "S6"])
            assert second.timeline[0]["generation"] == 2
            assert first.timeline[-1]["stopped"] <= second.timeline[0]["process"]["started_at"]
            assert all(item["process"]["stopped"] for item in second.timeline)
            assert second.run("scan")["state"] == "idle"
            proof.update(signed(s, goal, 1), profiles=2, devices_physical=1,
                         before_stop="idle", before_reapproval="idle", new_generation=2,
                         resumed=[item["step"] for item in second.timeline], second_processes=second.log)


def test_real_stop_after_one_upload_then_complete_by_hand(linked):
    s = linked
    with scenario(s, "stop") as (host, proof):
        goal = host.order()
        automatic(host, ["S1", "S2"])
        host.wire.drop = ["put_opc_output"]
        host.scan(cut=True)
        assert facts(s, goal)["files"] == 1 and facts(s, goal)["active"] == 1
        response = gate(s, "dispatch", True)
        assert response["interrupted"] == response["waiting"] == 1
        assert overview(s)["metrics"]["waiting_stop"] == 1
        gate(s, "dispatch", False, fail="STOP_REQUIRED")
        assert host.scan()["stopped"] and not turn(s)
        job = host.job()
        assert job["process"]["stopped"] and job["stop"]["outcome"] == "interrupted"
        assert host.wire.calls["put_opc_output"] == 1 and not facts(s, goal)["active"]
        goal = reload_goal(s, goal)
        assert goal["control"]["latest"]["proof"]["directory"] == job["directory"] + "/outputs"
        assert not goal["task"]["ai_execution_confirmed"] and facts(s, goal)["submissions"] == 0
        manual = ["S3", "S4", "S5", "S6"]
        for code in manual:
            goal = complete(s, goal, code)
        goal = submit(s, goal)
        proof.update(signed(s, goal, 1), waiting=1, uploads_before_stop=1,
                     local_only=job["stop"]["local_only"], manual=manual)
        assert audit(s, goal)["metrics"]["pending_costs"] == 3
        gate(s, "dispatch", False)
        assert not turn(s)
