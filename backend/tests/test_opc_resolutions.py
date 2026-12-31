"""仅本人可答，草稿比较不能推进。答复、换版、待处理事件必须同生共灭。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from sqlalchemy import select, text

from task_center.core.errors import AppError
from test_api import api_ctx  # noqa: F401
from test_opc_decisions import conflict, evidence, inbox, team_mail
from test_opc_goals import API, ok, solo, setup_space  # noqa: F401
from test_opc_grants import approval, authorize
from test_opc_manual import current, start, operate
from test_opc_plans import reload_goal
from test_opc_protocol import linked  # noqa: F401
from test_opc_roles import change
from test_opc_runner import ready, tick
from test_opc_schedule import reservations, stamp, turn


def choice(g, option, *refs):
    card=next(r for r in g["decisions"] if r["state"]=="open")
    return {**card["revision"],"option":option,"materials":list(refs)}


def url(g):
    return API+"/decisions/"+g["decisions"][0]["id"]


def answer(s,g,option,*refs,rid="respond"):
    data=choice(g,option,*refs)
    preview=ok(s.web.post(url(g)+"/preview",json=data))
    assert preview["before"]["title"]==g["title"] and preview["option"]==option
    return dict(**data,fingerprint=preview["fingerprint"],request_id=rid,confirmed=True)


def submit(s,g,payload):
    return s.web.post(url(g)+"/resolve",json=payload)


def resolved(s,g,option,*refs,**kw):
    data=answer(s,g,option,*refs,**kw)
    r=ok(submit(s,g,data))
    assert r==ok(submit(s,g,data))
    return reload_goal(s,g)


def test_generic_keeps_one_reservation_then_new_evidence_keeps_s2(linked):
    s=linked
    ctx,d=ready(s)
    g=conflict(s,device=d)
    assert turn(s)==1
    g=resolved(s,g,"generic")
    assert turn(s)==0 and len(reservations(s))==1
    assert inbox(s)["unread"]==0 and len(inbox(s)["items"])==1
    assert current(g,"S3")["state"]==current(g,"S4")["state"]=="waiting"
    assert g["decisions"][0]["answer"]["option"]=="generic"
    assert "generic" not in g["decisions"][0]["options"]
    assert tick(ctx)["code"]=="S2" and turn(s)==0
    g=reload_goal(s,g)
    skeleton=current(g,"S2")["attempt"]["id"]
    f=evidence(s,"现场证据","2.1",1)
    data=answer(s,g,"evidence",f,rid="supplement")
    assert submit(s,g,{**data,"confirmed":False}).status_code==409
    assert submit(s,g,{**data,"fingerprint":"0"*64}).status_code==409
    record=ok(submit(s,g,data))
    assert record["plan_version"]==2 and record["reapprove"] and record==ok(submit(s,g,data))
    assert not inbox(s)["items"] and turn(s)==0
    g=reload_goal(s,g)
    assert not g["task"]["ai_execution_confirmed"] and g["authorization"]["status"]=="outdated"
    assert g["decisions"][0]["state"]=="answered" and g["materials"][0]["name"]=="现场证据"
    assert current(g,"S2")["attempt"]["id"]==skeleton and current(g,"S2")["state"]=="passed"
    assert "approve_plan" in g["allowed_actions"]
    g=authorize(s,approval(s,g),devices=[d])
    assert turn(s)==1 and tick(ctx)["code"]=="S1"
    assert turn(s)==1 and reservations(s)[-1].code=="S3"


def test_new_goal_preserves_one_task_and_requires_new_approval(linked):
    s=linked
    ctx,d=ready(s)
    before=team_mail(s)
    g=conflict(s,device=d)
    task=g["task"]["id"]
    v=ok(s.web.post(url(g)+"/preview",json=choice(g,"change")))
    assert v["before"]["criteria"]!=v["after"]["criteria"] and not v["after"]["materials"]
    g=resolved(s,g,"change")
    assert "通用手册" in g["title"] and g["task"]["id"]==task and g["task"]["status"]=="todo"
    assert g["plan"]["version"]==2 and g["plan"]["template"]=="single"
    assert not g["task"]["ai_execution_confirmed"] and not g["materials"]
    assert current(g,"D1")["actions"]==[] and "approve_plan" in g["allowed_actions"]
    start(s,g,"D1",fail="STEP_NOT_READY")
    assert turn(s)==0 and tick(ctx)["state"]=="idle"
    g=approval(s,g)
    assert "start" in current(g,"D1")["actions"]
    g=authorize(s,g,devices=[d])
    assert turn(s)==1 and tick(ctx)["code"]=="D1"
    assert turn(s)==1 and tick(ctx)["code"]=="S6"
    after=reload_goal(s,g)
    assert after["task"]["status"]=="pending_review" and not after["submissions"][0]["decision"]
    with s.factory() as db:
        row=db.execute(text("SELECT title,acceptance_criteria FROM tasks WHERE id=:t"),{"t":task}).one()
        assert tuple(row)==(g["title"],g["criteria"][0])
    assert team_mail(s)==before


def test_two_clients_decide_once_and_replay_keeps_exact_original_receipt(solo):
    s=solo
    g=conflict(s)
    data=answer(s,g,"pause")
    barrier=Barrier(2)
    def write(i):
        barrier.wait(timeout=5)
        return s.web.post(url(g)+"/resolve",json={**data,"request_id":str(i)},
                          headers={"user-agent":("DevFlowDesktop/1" if i else "Mozilla/5.0")})
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows=list(pool.map(write,[0,1]))
    codes=[r.status_code for r in rows]
    assert sorted(codes)==[200,409]
    assert rows[codes.index(409)].json()["details"]["changed"]
    win=codes.index(200)
    retry={**data,"request_id":str(win)}
    assert ok(submit(s,g,retry))==rows[win].json()
    bad=submit(s,g,{**retry,"option":"generic"})
    assert bad.status_code==409 and bad.json()["details"]["changed"]
    assert reload_goal(s,g)["task"]["status"]=="paused"
    with s.factory() as db:
        assert db.scalar(text("SELECT count(*) FROM opc_answers"))==1
        assert db.scalar(text("SELECT count(*) FROM opc_events WHERE kind='decision_answered'"))==1


@pytest.mark.parametrize("mode",["sources","cost","scope","expired","other","replay"])
def test_changed_terms_or_wrong_identity_must_not_answer(solo,monkeypatch,mode):
    from task_center.opc import decisions
    s=solo
    g=conflict(s)
    data=answer(s,g,"change")
    if mode=="sources":
        a=evidence(s,"补充记录","2.3",1)
        b=evidence(s,"现场记录","2.4",1)
        newer=operate(s,g,"sources",materials=[a,b])
    if mode=="cost":
        change(s,"manager",max_minutes=90)
    if mode=="scope":
        data["scope_digest"]="1"*64
    if mode=="expired":
        monkeypatch.setattr(decisions,"utcnow",lambda:stamp()+timedelta(days=7200))
    if mode=="other":
        setup_space(s.web,s.login,"bob")
    if mode=="replay":
        data["fact_digest"]="1"*64
    denied=submit(s,g,data)
    if mode=="other":
        assert denied.status_code==404 and g["title"] not in denied.text
    else:
        assert denied.status_code==409 and denied.json()["details"]["changed"]
        if mode=="sources":
            assert denied.json()["details"]["current_id"]==newer["decisions"][0]["id"]
        if mode=="cost":
            assert "quote_digest" in denied.json()["details"]["changed"]
    with s.factory() as db:
        assert not db.scalar(text("SELECT count(*) FROM opc_answers"))


def test_invalid_scope_and_error_at_enqueue_are_rolled_back(linked,monkeypatch):
    from task_center.opc import events
    s=linked
    ctx,d=ready(s)
    g=conflict(s,device=d)
    assert turn(s)==1
    foreign=s.post("/spaces/"+s.space["id"]+"/customers",name="客户乙",request_id="other")
    strange=s.material(customer_id=foreign["id"],request_id="different")
    ref=dict(id=strange["id"],version=1,location="全文")
    assert s.web.post(url(g)+"/preview",json=choice(g,"evidence",ref)).status_code==404
    f=evidence(s,"听取现场","2.1",1)
    data=answer(s,g,"evidence",f)
    original=events.enqueue
    def interrupt(*a,**kw):
        original(*a,**kw)
        raise AppError("INJECTED","模拟提交前中断",409)
    before=reload_goal(s,g)
    monkeypatch.setattr(events,"enqueue",interrupt)
    assert submit(s,g,data).json()["code"]=="INJECTED"
    assert reload_goal(s,g)==before
    assert inbox(s)["unread"]==1 and reservations(s)[0].slot_goal==g["id"]
    with s.factory() as db:
        assert not db.scalar(text("SELECT count(*) FROM opc_answers"))
    monkeypatch.setattr(events,"enqueue",original)
    assert ok(submit(s,g,data))["reapprove"]


def test_pause_while_claimed_keeps_device_until_confirmed_stop(linked):
    from test_opc_protocol import KEY, invoke
    from test_opc_leases import claim, stop, facts
    s=linked
    ctx,d=ready(s)
    c=ctx[1].c
    g=conflict(s,device=d)
    assert turn(s)==1
    offer,=invoke(c,"list_opc_steps",device_key=KEY)["items"]
    lease=claim(c,offer)
    g=reload_goal(s,g)
    assert g["decisions"][0]["options"]==["pause"]
    g=resolved(s,g,"pause")
    assert g["control"]["waiting"] and g["control"]["latest"]["action"]=="pause"
    assert g["task"]["status"]=="in_progress" and not g["authorization"]["permitted"]
    assert facts(s)["active"]==1 and not turn(s)
    assert not invoke(c,"list_opc_steps",device_key=KEY)["items"]
    stop(c,lease,outcome="interrupted")
    g=reload_goal(s,g)
    assert g["task"]["status"]=="paused" and not g["task"]["ai_execution_confirmed"]
    assert not facts(s)["active"] and not reservations(s)[0].slot_goal
    assert not turn(s)


@pytest.mark.parametrize("identity",[{"agent_id":"opc-device"},{"delegated_by":"admin"}])
def test_device_or_delegated_principal_cannot_replay_web_answer(solo,identity):
    from task_center.core.security import Principal
    from task_center.opc.api import Answer
    from task_center.opc.resolutions import Resolutions
    s=solo
    g=conflict(s)
    data=Answer(**answer(s,g,"change"))
    with s.factory() as db:
        service=Resolutions(db,Principal("alice","member","经营者",**identity))
        with pytest.raises(AppError) as error:
            service.resolve_decision(g["decisions"][0]["id"],data)
        assert error.value.status in (403,404)
        assert not db.scalar(text("SELECT count(*) FROM opc_answers"))
    assert reload_goal(s,g)==g


def test_change_reapproval_also_applies_to_manual_and_expired_proof(solo):
    s=solo
    g=conflict(s)
    g=resolved(s,g,"change")
    assert g["authorization"]["status"]=="unapproved" and "approve_plan" in g["allowed_actions"]
    start(s,g,"D1",fail="STEP_NOT_READY")
    approved=approval(s,g)
    assert "authorize" not in approved["allowed_actions"]
    assert current(start(s,approved,"D1"),"D1")["state"]=="running"
