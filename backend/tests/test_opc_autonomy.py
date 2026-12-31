"""附录 C。低档不继承提级，较高档的派发仍受原范围、活状态和开关制约。"""
from copy import deepcopy
import json
from pathlib import Path

import pytest
from sqlalchemy import select, text

from test_api import api_ctx  # noqa: F401
from test_opc_goals import API, ok, solo  # noqa: F401
from test_opc_decisions import team_mail
from test_opc_grants import approval, authorize, choices, offer, configure
from test_opc_manual import endpoint, envelope, operate, publish
from test_opc_plans import reload_goal
from test_opc_protocol import linked, KEY, invoke, connection, beat  # noqa: F401
from test_opc_roles import change
from test_opc_runner import ready, tick
from test_opc_schedule import turn, reservations


def adjustable(s,monkeypatch,*,enable=True,level="bounded",**opts):
    if enable:
        monkeypatch.setenv("TASK_CENTER_OPC_ADJUSTMENTS","1")
    ctx,d=ready(s)
    # 文档员 v3 与 v4 的读写和技能完全一致，v3 的时间更短。
    change(s,"writer",v=2,limit_minutes=18)
    change(s,"writer",v=3,limit_minutes=25)
    change(s,"manager",v=2,ceiling=level)
    g=approval(s,publish(s,title="从 2.1 升级到 2.2，准备升级检查表"))
    return ctx,d,g


def bounded(s,g,d,**kw):
    return authorize(s,g,**{"level":"bounded","devices":[d],"extra_check":True,
                           "alternate_writer":3,"reorder":True,**kw})


def preview(s,g,**kw):
    return s.web.post(endpoint(g,"authorization-preview"),json={**envelope(g,"before"),**choices(**kw)})


def test_template_adjustment_is_preapproved_once_and_steps_and_delivery_match(linked,monkeypatch):
    s=linked
    before=team_mail(s)
    ctx,d,g=adjustable(s,monkeypatch)
    p=offer(s,g,level="bounded",devices=[d],extra_check=True,alternate_writer=3,reorder=True)
    assert p["scope"]["adjustment"]["read_only_step"]=="Q1"
    assert set(p["scope"]["adjustment"]["affected"])=={"S2","Q1","S3","S4","S5","S6"}
    orig=deepcopy(g["plan"])
    grant=bounded(s,g,d)
    assert turn(s)==1 and turn(s)==0
    g=reload_goal(s,g)
    assert g["plan"]["version"]==2 and g["plan"]["previous_id"]==orig["id"]
    assert g["plan"]["fingerprint"]==p["scope"]["adjustment"]["proposed_digest"]
    assert g["authorization"]["version"]==grant["authorization"]["version"] and g["authorization"]["permitted"]
    assert g["authorization"]["fingerprint"]==grant["authorization"]["fingerprint"]
    assert g["plan"]["role_versions"]["writer"]==3 and g["plan"]["roles"]["writer"]["limit_minutes"]==18
    assert g["autonomy"]["effective"]=="bounded"
    hist=ok(s.web.get(endpoint(g,"plans")))["items"]
    assert len(hist)==2 and orig in hist
    nodes={n["id"]:n for n in g["plan"]["nodes"]}
    assert len(nodes)==7 and nodes["Q1"]["requires"]==["S1"] and "Q1" in nodes["S3"]["requires"]
    assert nodes["Q1"]["materials"]==nodes["S1"]["materials"] and nodes["Q1"]["outputs"]==["source_check"]
    history=g["autonomy"]["history"]
    assert [row["outcome"] for row in history]==["scheduled","replanned"]
    assert history[1]["details"]["after_minutes"]<=g["authorization"]["scope"]["max_minutes"]
    sequence=[]
    for index in range(7):
        if index:
            assert turn(s)==1
        out=tick(ctx)
        sequence.append(out["code"])
        assert out["state"]=="stopped"
    assert sequence==["S2","S1","Q1","S3","S4","S5","S6"]
    assert turn(s)==0
    g=reload_goal(s,g)
    assert len(g["submissions"])==1 and g["task"]["status"]=="pending_review"
    assert len(g["submissions"][0]["manifest"]["steps"])==6 and len(g["submissions"][0]["manifest"]["files"])==3
    assert g["submissions"][0]["evidence_index"]["A"]["steps"]==["S1","Q1","S3","S5"]
    packets=[json.loads(p.read_text()) for p in Path(ctx[0]["state_dir"]).rglob("input.json")]
    q,=[p for p in packets if p["code"]=="Q1"]
    assert q["tools"]==["read_source","cite"] and len(q["materials"])==2
    assert all(p["role_version"]==3 for p in packets if p["role"]=="writer")
    assert team_mail(s)==before and len(ok(s.web.get(endpoint(g,"plans")))["items"])==2


def test_fixed_never_inherits_space_increase_or_accepts_optional_operations(linked,monkeypatch):
    s=linked
    ctx,d,g=adjustable(s,monkeypatch,level="fixed")
    change(s,"manager",v=3,ceiling="bounded")
    assert preview(s,g,devices=[d],level="bounded",extra_check=True).status_code==409
    assert preview(s,g,devices=[d],level="fixed",alternate_writer=3).status_code==409
    g=authorize(s,g,devices=[d])
    assert turn(s)==1 and reservations(s)[0].code=="S1"
    assert not reload_goal(s,g)["autonomy"]["history"]
    assert reload_goal(s,g)["plan"]["version"]==1
    change(s,"manager",v=4,ceiling="suggest")
    assert not invoke(ctx[1].c,"list_opc_steps",device_key=KEY)["items"]
    assert turn(s)==0 and not reservations(s)[0].slot_goal
    assert reload_goal(s,g)["autonomy"]["effective"]=="suggest"


def test_bounded_grant_switch_and_device_capabilities_rechecked_before_claim(linked,monkeypatch):
    s=linked
    ctx,d,g=adjustable(s,monkeypatch,enable=False)
    assert preview(s,g,devices=[d],level="bounded",extra_check=True).status_code==409
    monkeypatch.setenv("TASK_CENTER_OPC_ADJUSTMENTS","1")
    assert preview(s,g,devices=[d],level="bounded",alternate_writer=1).status_code==409
    assert preview(s,g,devices=[d],level="bounded",alternate_writer=2).status_code==409
    assert preview(s,g,devices=[d],level="bounded",extra_check=True,max_attempts=6).status_code==409
    other=connection(s)
    legacy=beat(other,device_key="v"*36)["id"]
    assert preview(s,g,devices=[legacy],level="bounded",extra_check=True).status_code==409
    g=bounded(s,g,d)
    monkeypatch.delenv("TASK_CENTER_OPC_ADJUSTMENTS")
    assert turn(s)==0 and not reservations(s)
    assert reload_goal(s,g)["plan"]["version"]==1
    assert not reload_goal(s,g)["authorization"]["permitted"]


@pytest.mark.parametrize("field",["customer","recipient","sources","directory","criteria","deadline","budget","permissions"])
def test_scope_expansion_freezes_this_goal_and_never_applies_the_proposed_changes(linked,monkeypatch,field):
    s=linked
    ctx,d,g=adjustable(s,monkeypatch)
    g=bounded(s,g,d)
    assert turn(s)==1
    old=reload_goal(s,g)
    g=operate(s,old,"reconsider",confirmed=True,reason=field)
    assert not g["task"]["ai_execution_confirmed"] and g["authorization"]["status"]=="revoked"
    assert "approve_plan" in g["allowed_actions"] and g["plan"]==old["plan"]
    assert g["autonomy"]["history"][0]["reason"]==field
    assert not reservations(s)[0].slot_goal
    assert turn(s)==0 and tick(ctx)["state"]=="idle"
    assert g["task"]["id"]==old["task"]["id"] and not g["submissions"]


def test_offline_preferred_device_falls_back_only_to_explicit_choice(linked,monkeypatch):
    from task_center.devices import Device
    s=linked
    ctx,d,g=adjustable(s,monkeypatch)
    backup=beat(connection(s),device_key="a"*36,source_check_v1=True)["id"]
    excluded=connection(s)
    third=beat(excluded,device_key="b"*36,source_check_v1=True)["id"]
    g=bounded(s,g,d,devices=[d,backup])
    first,second=sorted([d,backup])
    with s.factory() as db:
        db.get(Device,first).last_seen_at="2020-01-01T00:00:00+00:00"
        db.commit()
    assert turn(s)==1 and reservations(s)[0].device_id==second!=third
    action=reload_goal(s,g)["autonomy"]["history"][0]
    assert action["reason"]=="backup_device" and action["details"]["reasons"]==["offline"]
    assert not invoke(excluded,"list_opc_steps",device_key="b"*36)["items"]


@pytest.mark.parametrize("case",["plan","switch","ceiling","criteria","deadline","title","work_hours"])
def test_new_restrictions_and_changed_evidence_prevent_claim_after_reservation(linked,monkeypatch,case):
    from task_center.opc.models import Goal,Plan
    from task_center.opc.goals import digest
    from datetime import datetime
    from zoneinfo import ZoneInfo
    s=linked
    ctx,d,g=adjustable(s,monkeypatch)
    g=bounded(s,g,d)
    assert turn(s)==1
    g=reload_goal(s,g)
    if case=="switch":
        monkeypatch.delenv("TASK_CENTER_OPC_ADJUSTMENTS")
    elif case=="ceiling":
        change(s,"manager",v=3,ceiling="fixed")
    elif case=="work_hours":
        hour=(datetime.now(ZoneInfo(s.space["timezone"])).hour+4)%24
        change(s,"manager",v=3,work_start=f"{hour:02}:00",work_end=f"{hour:02}:40")
    else:
        with s.factory() as db:
            goal=db.get(Goal,g["id"])
            if case=="plan":
                plan=db.get(Plan,g["plan"]["id"])
                spec=deepcopy(plan.snapshot)
                del spec["fingerprint"]
                spec["nodes"][0]["timeout"]+=1
                spec["fingerprint"]=digest(spec)
                plan.snapshot=spec
            elif case=="deadline":
                goal.due_at="2040-03-03T18:00:00+08:00"
            elif case=="criteria":
                goal.criteria=["已变更",*goal.criteria[1:]]
            else:
                goal.title+=" 需改发另一接收方"
            db.commit()
    assert not invoke(ctx[1].c,"list_opc_steps",device_key=KEY)["items"]
    assert turn(s)==0 and not reservations(s)[0].slot_goal
    assert not reload_goal(s,g)["submissions"]


def test_changed_scope_during_claim_requires_old_device_to_stop_first(linked,monkeypatch):
    from test_opc_leases import claim,stop,facts
    s=linked
    ctx,d,g=adjustable(s,monkeypatch)
    c=ctx[1].c
    g=bounded(s,g,d)
    assert turn(s)==1
    job,=invoke(c,"list_opc_steps",device_key=KEY)["items"]
    lease=claim(c,job)
    g=operate(s,reload_goal(s,g),"reconsider",confirmed=True,reason="recipient")
    assert not g["authorization"]["permitted"] and g["autonomy"]["history"][0]["details"]["waiting_stop"]
    assert facts(s)["active"]==1 and not turn(s)
    assert not invoke(c,"list_opc_steps",device_key=KEY)["items"]
    stop(c,lease,outcome="interrupted")
    g=reload_goal(s,g)
    assert not g["task"]["ai_execution_confirmed"] and not facts(s)["active"]
    assert not reservations(s)[0].slot_goal and not turn(s)
    assert g["plan"]["version"]==2 and g["authorization"]["status"]=="revoked"
    assert "approve_plan" in g["allowed_actions"]


def test_ambiguous_additional_source_keeps_original_plan(linked,monkeypatch):
    from test_opc_plans import save_plan
    s=linked
    monkeypatch.setenv("TASK_CENTER_OPC_ADJUSTMENTS","1")
    _,d=ready(s)
    change(s,"manager",v=2,ceiling="bounded")
    refs=[dict(id=r["id"],version=1,location="第1页") for r in
          [s.material(),s.material(name="更新说明.txt",content="版本 2.1 或版本 2.0 尚待确认",request_id="two")]]
    g=s.goal(materials=refs)
    save_plan(s,g)
    g=approval(s,operate(s,reload_goal(s,g),"publish"))
    g=authorize(s,g,devices=[d],level="bounded",extra_check=True,reorder=True)
    assert turn(s)==1
    g=reload_goal(s,g)
    assert g["plan"]["version"]==1 and reservations(s)[0].code=="S1"
    assert g["autonomy"]["history"][0]["reason"]=="unclear_sources"
