"""附录 A 的 E41。证据、队列和岗位通过原个人接口进入同一个隔离库。"""
from datetime import timedelta
import json
from pathlib import Path

import pytest
from sqlalchemy import select, text

from test_api import api_ctx  # noqa: F401
from test_opc_goals import API, ok, solo, setup_space  # noqa: F401
from test_opc_grants import approval, authorize
from test_opc_manual import current, operate, start
from test_opc_plans import save_plan, reload_goal
from test_opc_protocol import linked  # noqa: F401
from test_opc_runner import ready, tick
from test_opc_schedule import reservations, stamp, status, turn


def evidence(s, name, value, number):
    for i in range(number):
        f=s.material(name=name, content=f"已核对 当前版本 {value}", request_id=f"{name}-{i}")
    return dict(id=f["id"], version=number, location="第1页")


def conflict(s, *, device=None, **kw):
    refs=[evidence(s,"登记表.txt","2.1",4), evidence(s,"实施记录.txt","2.2",2)]
    g=s.goal(materials=refs, **{"title":"客户甲升级到 2.2，准备回退说明", **kw})
    save_plan(s,g)
    g=operate(s,reload_goal(s,g),"publish")
    return authorize(s,approval(s,g),devices=[device]) if device else g


def inbox(s):
    return ok(s.web.get(API+"/decisions"))


def team_mail(s):
    with s.factory() as db:
        return [db.execute(text("SELECT * FROM "+t+" ORDER BY 1")).all()
                for t in ("notification_outbox","notification_attempts","inbox_states")]


def test_e41_three_deliveries_get_one_notice_and_one_independent_skeleton(linked,monkeypatch):
    from task_center.integrations import providers
    from task_center.opc import events
    from task_center.opc.models import Goal
    s=linked
    monkeypatch.setattr(providers,"stream_provider",lambda *a,**kw:pytest.fail("不能重复唤醒模型"))
    ctx,d=ready(s)
    before=team_mail(s)
    g=conflict(s,device=d,criteria=["版本来源","客户甲回退 2.1 或 2.2","草稿"])
    ids=[]
    for _ in range(3):
        with s.factory() as db:
            ids.append(events.enqueue(db,db.get(Goal,g["id"]),"request_decision","E41").id)
            db.commit()
        turn(s)
    assert len(set(ids))==1
    assert [r.code for r in reservations(s)]==["S2"]
    row,=inbox(s)["items"]
    assert row["href"]=="/opc#decision="+row["id"]
    assert all(t not in str(row) for t in ("客户甲","登记表","实施记录","2.1","2.2",g["title"]))
    details,=reload_goal(s,g)["decisions"]
    assert details==ok(s.web.get(API+"/decisions/"+row["id"]))
    assert details["direct"]==["S1","S3","S4"] and details["indirect"]==["S5","S6"]
    assert details["independent"]==["S2"] and details["ready"]==["S2"]
    assert [(a["version"],a["value"]) for a in details["sources"]]==[(4,"2.1"),(2,"2.2")]
    assert details["recommendation"]=="evidence" and details["due_at"]==g["due_at"]
    assert details["cost"]["amount"] is None and details["cost"]["max_minutes"]==120
    assert set(details["options"])=={"evidence","generic","change","pause"}
    assert tick(ctx)["code"]=="S2"
    packet,=Path(ctx[0]["state_dir"]).rglob("input.json")
    payload=json.loads(packet.read_text())
    assert not payload["materials"] and not payload["predecessors"] and not payload["title"] and not payload["criteria"]
    assert not any(v in str(payload) for v in ("客户甲","2.1","2.2","登记表","实施记录"))
    for _ in range(3):
        assert turn(s)==0 and tick(ctx)["state"]=="idle"
    assert status(s,g)["reason"]=="waiting_inputs" and len(reservations(s))==1
    assert inbox(s)==dict(items=[row],unread=1)
    assert reload_goal(s,g)["decisions"][0]["ready"]==[]
    with s.factory() as db:
        from task_center.opc.models import DecisionStep, DecisionNotice
        assert len(db.scalars(select(DecisionStep)).all())==6
        assert len(db.scalars(select(DecisionNotice)).all())==1
        assert not db.scalar(events.pending(db,db.get(Goal,g["id"])))
    assert team_mail(s)==before


def test_read_timeout_and_manual_work_do_not_approve_or_notify_team(solo,monkeypatch):
    s=solo
    before=team_mail(s)
    g=conflict(s)
    [card]=g["decisions"]
    home=ok(s.web.get(API+"/goals"))
    assert home["items"][0]["group"]=="decision" and home["items"][0]["impact"]==5
    assert home["inbox"]==inbox(s) and inbox(s)["unread"]==1
    url="/decisions/"+card["id"]+"/read"
    read=dict(expected_version=card["version"],request_id="read")
    assert s.post(url,**read)==s.post(url,**read)
    assert inbox(s)["unread"]==0 and len(inbox(s)["items"])==1
    assert current(g,"S1")["state"]=="waiting"
    start(s,g,"S1",fail="STEP_NOT_READY")
    g=start(s,g,"S2")
    assert not g["task"]["ai_execution_confirmed"]
    from task_center.opc import decisions
    monkeypatch.setattr(decisions,"utcnow",lambda:stamp()+timedelta(days=7300))
    late,=reload_goal(s,g)["decisions"]
    assert late["overdue"] and late["state"]=="open" and late["read_at"]
    assert not late["ready"] and team_mail(s)==before
    assert not reload_goal(s,g)["submissions"]


def test_decisions_scope_and_mobile_fallback_do_not_leak_to_others(solo,monkeypatch):
    s=solo
    g=conflict(s)
    card,=g["decisions"]
    path=API+"/decisions/"+card["id"]
    setup_space(s.web,s.login,"bob")
    assert inbox(s)==dict(items=[],unread=0)
    assert s.web.get(path).status_code==404
    assert s.web.post(path+"/read",json=dict(expected_version=1,request_id="other")).status_code==404
    s.login("admin")
    assert s.web.get(path).status_code in (403,404)
    s.login("alice")
    assert inbox(s)["unread"]==1
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED","0")
    assert s.web.get(path).status_code in (403,404)
    assert s.web.get(API+"/decisions").status_code in (403,404)


def test_old_waiting_row_restores_once_replacement_expires_the_old_question(linked):
    from task_center.opc import events, decisions
    from task_center.opc.models import Decision, DecisionNotice, DecisionStep
    s=linked
    original=decisions.sync
    try:
        decisions.sync=lambda *a: None
        g=conflict(s)
    finally:
        decisions.sync=original
    assert not g["decisions"] and not inbox(s)["items"]
    events.reconcile(s.factory)
    events.reconcile(s.factory)
    old,=inbox(s)["items"]
    f=evidence(s,"现场版本","2.1",1)
    g=operate(s,g,"sources",materials=[f])
    assert g["decisions"][0]["state"]=="superseded" and not inbox(s)["items"]
    events.reconcile(s.factory)
    with s.factory() as db:
        assert db.scalars(select(Decision)).one().id==old["id"]
        assert db.scalars(select(DecisionNotice)).one().decision_id==old["id"]
        assert len(db.scalars(select(DecisionStep)).all())==6
    assert current(g,"S1")["state"]=="ready"


def test_source_version_change_replaces_once_and_read_is_bound_to_version(solo):
    s=solo
    g=conflict(s)
    card,=g["decisions"]
    ref=evidence(s,"现场版本","2.1",1)
    second={k:g["materials"][1][k] for k in ("id","version","location")}
    g=operate(s,g,"sources",materials=[ref,second])
    new,=inbox(s)["items"]
    assert new["id"]!=card["id"]
    assert [r["state"] for r in g["decisions"]]==["open","superseded"]
    path=API+"/decisions/"+card["id"]
    assert s.web.post(path+"/read",json=dict(expected_version=1,request_id="stale")).status_code==409
    assert ok(s.web.get(path))["state"]=="superseded"
    assert inbox(s)["unread"]==1
