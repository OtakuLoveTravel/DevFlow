"""真实服务和隔离数据库。报价、账单、调用方与模型响应均为本地样例。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import text

from task_center.models import uid
from test_api import api_ctx  # noqa: F401
from test_opc_goals import API,ok,solo  # noqa: F401
from test_opc_grants import approval,authorize,configure,device,revoke
from test_opc_manual import endpoint,publish
from test_opc_plans import prepared,reload_goal
from test_opc_planning import server,decision,inspect,path
from test_opc_protocol import linked,KEY,invoke  # noqa: F401
from test_opc_runner import ready,tick
from test_opc_schedule import turn,reservations,status,stamp,fail


def budget(s,g):
    return ok(s.web.get(endpoint(g,"budget")))


def policy(s,g,**options):
    data={**dict(expected_version=g["version"],task_version=g["task"]["version"],request_id=uid(),confirmed=True,
                 mode="strict",currency="CNY",max_micros=1000000,planning=220000,execution=300000,review=450000),**options}
    url=endpoint(g,"budget")
    res=ok(s.web.post(url,json=data))
    assert ok(s.web.post(url,json=data))==res
    return reload_goal(s,g)


def billargs(s,g,call,**changes):
    return dict(**{**dict(call_id=call["id"],source=call["source"],sequence=1,reference=uid(),currency="CNY",
                      kind="increment",micros=100000,final=False,confirmed=True,request_id=uid(),
                      ledger_version=budget(s,g)["ledger_version"]),**changes})


def bill(s,g,call,**changes):
    data=billargs(s,g,call,**changes)
    url=endpoint(g,"bills")
    row=ok(s.web.post(url,json=data))
    assert ok(s.web.post(url,json=data))==row
    assert ok(s.web.post(url,json={**data,"request_id":uid()}))==row
    return row


def auto(s,**changes):
    ctx,d=ready(s)
    g=policy(s,publish(s,title="从 2.1 升级到 2.2，整理检查表与回退资料"),**changes)
    return ctx,d,authorize(s,approval(s,g),devices=[d])


def test_ordinary_package_attempts_unknown_cost_and_atomic_last_slot(linked):
    from task_center.opc import events,schedule
    s=linked
    ctx,d=ready(s)
    g=authorize(s,approval(s,publish(s,title="从 2.1 升级到 2.2，整理检查表")),devices=[d])
    assert budget(s,g)["policy"]["mode"]=="package"
    events.consume(s.factory)
    t=stamp()
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(lambda _:schedule.dispatch(s.factory,at=t),range(2)))==1
    data=budget(s,g)
    assert data["attempts"]==0 and data["reserved_attempts"]==1 and data["reserved_seconds"]==900
    assert data["max_attempts"]==12 and data["max_steps"]==8 and data["max_quality_rounds"]==1
    assert data["unknown"]==1 and data["calls"][0]["quote_micros"] is None and data["actual"]=={}
    assert tick(ctx)["state"]=="stopped"
    data=budget(s,g)
    assert data["unknown"]==1 and data["attempts"]==1 and data["seconds"]>=1
    assert data["reserved_seconds"]==data["reserved_attempts"]==0
    assert data["calls"][0]["status"]=="done" and data["pending"]==1


def test_strict_unknown_stops_only_this_goal_and_policy_replaces_authority(linked):
    from test_opc_runner import order
    s=linked
    ctx,d,g=auto(s,execution=None)
    assert turn(s)==0 and status(s,g)["reason"]=="quote_missing"
    assert not invoke(ctx[1].c,"list_opc_steps",device_key=KEY)["items"]
    other=order(s,d)
    assert turn(s)==1 and reservations(s)[0].goal_id==other["id"]
    assert tick(ctx)["code"]=="S1"
    revoke(s,reload_goal(s,other))
    g=policy(s,g,execution=100000)
    assert not g["task"]["ai_execution_confirmed"] and g["authorization"]["status"]=="revoked"
    assert turn(s)==0
    g=authorize(s,approval(s,g),devices=[d])
    assert g["authorization"]["scope"]["budget"]["version"]==2
    assert turn(s)==1 and budget(s,g)["committed"]==100000


def test_two_dispatchers_share_last_funded_call_and_failed_retry_waits_for_final_bill(linked):
    from task_center.opc import events,schedule
    s=linked
    ctx,d,g=auto(s,max_micros=300000)
    t=stamp()
    events.consume(s.factory,at=t)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(lambda _:schedule.dispatch(s.factory,at=t),[1,2]))==1
    entry,=budget(s,g)["calls"]
    assert entry["quote_micros"]==300000 and budget(s,g)["committed"]==300000
    fail(s,reservations(s)[0],"transient",t)
    assert turn(s,t+timedelta(seconds=31))==0 and status(s,g)["reason"]=="money_limit"
    assert budget(s,g)["attempts"]==1
    assert budget(s,g)["needed_micros"]==300000
    bill(s,g,entry,micros=0,final=True,kind="cumulative")
    assert turn(s,t+timedelta(seconds=32))==1
    nxt=budget(s,g)
    assert len(nxt["calls"])==2 and nxt["calls"][1]["retry"]==1 and nxt["reserved_attempts"]==1
    assert nxt["actual"]=={"CNY":0} and nxt["committed"]==300000


def test_cumulative_increment_duplicate_late_receipt_reversal_and_two_currencies(linked):
    s=linked
    ctx,d,g=auto(s)
    assert turn(s)==1 and tick(ctx)["state"]=="stopped"
    row,=budget(s,g)["calls"]
    bill(s,g,row,sequence=1,micros=100000)
    bill(s,g,row,kind="cumulative",sequence=3,micros=180000)
    bill(s,g,row,sequence=2,micros=80000)
    assert budget(s,g)["actual"]=={"CNY":180000}
    bill(s,g,row,sequence=4,micros=20000,final=True,reference="unit-4")
    data=budget(s,g)
    assert data["actual"]=={"CNY":200000} and data["committed"]==0 and data["pending"]==0
    assert data["estimates"]=={"CNY":300000} and data["ledger_version"]==4
    other=billargs(s,g,row,sequence=4,micros=20001,reference="unit-4")
    assert s.web.post(endpoint(g,"bills"),json=other).status_code==409
    bill(s,g,row,sequence=5,kind="reverse",micros=None,reverses="unit-4",final=True)
    assert budget(s,g)["actual"]=={"CNY":180000}
    twice=billargs(s,g,row,sequence=6,kind="reverse",micros=None,reverses="unit-4")
    assert s.web.post(endpoint(g,"bills"),json=twice).status_code==409
    bill(s,g,row,currency="USD",sequence=1,micros=56000,final=True)
    assert budget(s,g)["actual"]=={"CNY":180000,"USD":56000}
    assert turn(s)==0 and status(s,g)["reason"]=="currency_mismatch"


def test_release_after_revocation_and_late_charge_blocks_an_existing_offer(linked):
    s=linked
    ctx,d,g=auto(s,max_micros=400000)
    assert turn(s)==1
    g=revoke(s,g)
    data=budget(s,g)
    entry,=data["calls"]
    assert data["committed"]==data["pending"]==0 and entry["status"]=="withdrawn"
    g=authorize(s,approval(s,g),devices=[d])
    assert turn(s)==1
    assert invoke(ctx[1].c,"list_opc_steps",device_key=KEY)["items"]
    bill(s,g,entry,final=True,micros=250000)
    assert not invoke(ctx[1].c,"list_opc_steps",device_key=KEY)["items"]
    assert not turn(s) and status(s,g)["reason"]=="money_limit"
    data=budget(s,g)
    assert data["committed"]==0 and data["actual"]=={"CNY":250000} and data["needed_micros"]==150000
    assert not any(r.slot_goal for r in reservations(s)) and tick(ctx)["state"]=="idle"


@pytest.mark.parametrize("quote,max_calls,reason",[(None,0,"quote_missing"),(220000,1,"money_limit"),(100000,2,"")])
def test_reserve_before_model_and_repair_and_settle_when_stopped(solo,monkeypatch,quote,max_calls,reason):
    from task_center.opc.models import CostCall
    s=solo
    def bad(*a,**kw):
        with s.factory() as db:
            active=db.query(CostCall).filter_by(goal_id=g["id"],status="running").one()
            assert active.seconds>0 and active.tokens>0 and active.quote_micros==quote
        yield dict(type="text_delta",text="{}")
        yield dict(type="usage",usage=dict(total_tokens=101))
    calls,_=server(s,monkeypatch,bad)
    g=policy(s,prepared(s),max_micros=300000,planning=quote)
    data=inspect(s,g)
    r=s.post(path(g),**decision(data))
    assert len(calls)==max_calls==r["calls"]
    assert s.post(path(g),**decision(data))==r and len(calls)==max_calls
    info=budget(s,g)
    assert len(info["calls"])==max_calls and info["model_calls"]==max_calls
    assert info["used_tokens"]==101*max_calls and info["reserved_seconds"]==0
    assert info["committed"]==(quote or 0)*max_calls and info["seconds"]>=max_calls
    assert all(o["status"]=="done" and o["source"]=="provider" for o in info["calls"])
    if reason:
        assert r["status"]=="budget" and r["budget_reason"]==reason


def test_bills_are_owner_only_and_cannot_be_moved_between_goals(linked):
    from test_opc_runner import order
    s=linked
    ctx,d,g=auto(s)
    assert turn(s)==1 and tick(ctx)["state"]=="stopped"
    entry,=budget(s,g)["calls"]
    other=order(s,d)
    args=billargs(s,g,entry)
    assert s.web.post(endpoint(other,"bills"),json=args).status_code==404
    assert s.web.post(endpoint(g,"bills"),json={**args,"source":"provider"}).status_code==409
    assert s.web.post(endpoint(g,"bills"),json={**args,"confirmed":False}).status_code==409
    s.login("bob")
    assert s.web.get(endpoint(g,"budget")).status_code>=400
    assert s.web.post(endpoint(g,"bills"),json=args).status_code>=400
    s.login("alice")
    assert budget(s,g)["ledger_version"]==0


def test_review_requires_quote_in_its_own_right_and_retains_delivered_outputs(linked):
    s=linked
    ctx,d,g=auto(s,review=None,max_micros=3000000)
    for code in ("S1","S2","S3","S4"):
        assert turn(s)==1 and tick(ctx)["code"]==code
    assert turn(s)==0
    data=budget(s,g)
    assert data["next_code"]=="S5" and data["reason"]=="quote_missing"
    assert not invoke(ctx[1].c,"list_opc_steps",device_key=KEY)["items"]
    assert len(data["calls"])==4 and data["pending"]==4
    g=policy(s,reload_goal(s,g),max_micros=3000000)
    assert not turn(s) and not reload_goal(s,g)["submissions"]
    g=authorize(s,approval(s,g),devices=[d])
    assert turn(s)==1 and tick(ctx)["code"]=="S5"
    assert budget(s,g)["calls"][-1]["kind"]=="review"
    assert turn(s)==1 and tick(ctx)["code"]=="S6"
    assert len(reload_goal(s,g)["submissions"])==1


def test_no_more_automatic_calls_after_six_attempts_including_a_transient_retry(linked):
    from test_opc_leases import claim,stop
    from task_center.opc.models import Reservation,BusinessEvent
    from task_center.models import now
    s=linked
    ctx,d=ready(s)
    c=ctx[1].c
    g=authorize(s,approval(s,publish(s,title="从 2.1 升级到 2.2，整理检查表")),devices=[d],max_attempts=6)
    assert turn(s)==1
    step,=invoke(c,"list_opc_steps",device_key=KEY)["items"]
    stop(c,claim(c,step),outcome="transient")
    # 只把本地测试库中的闹钟提前，真实等待另在主机测试验证。
    with s.factory() as db:
        db.query(Reservation).update({"retry_at":now()})
        db.query(BusinessEvent).filter_by(kind="retry_due").update({"due_at":now()})
        db.commit()
    for code in ("S1","S2","S3","S4","S5"):
        assert turn(s,at=stamp()-timedelta(seconds=5))==1 and tick(ctx)["code"]==code
    assert turn(s)==0 and status(s,g)["reason"]=="attempt_limit"
    data=budget(s,g)
    assert data["attempts"]==6 and data["needed_attempts"]==1
    assert len(data["calls"])==6 and data["calls"][1]["retry"]==1
    assert not invoke(c,"list_opc_steps",device_key=KEY)["items"]


def test_same_goal_policy_is_locked_until_verified_stop_and_receipts_are_serial(linked):
    from test_opc_leases import claim,stop
    s=linked
    ctx,d,g=auto(s)
    assert turn(s)==1
    c=ctx[1].c
    offer,=invoke(c,"list_opc_steps",device_key=KEY)["items"]
    lease=claim(c,offer)
    g=reload_goal(s,g)
    change=dict(expected_version=g["version"],task_version=g["task"]["version"],request_id=uid(),confirmed=True,
                mode="package",currency="CNY")
    resp=s.web.post(endpoint(g,"budget"),json=change)
    assert resp.status_code==409 and resp.json()["code"]=="STOP_REQUIRED"
    assert budget(s,g)["calls"][0]["status"]=="running"
    stop(c,lease,outcome="interrupted")
    call,=budget(s,g)["calls"]
    a,b=[billargs(s,g,call,sequence=i) for i in (1,2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes=list(pool.map(lambda data:s.web.post(endpoint(g,"bills"),json=data).status_code,[a,b]))
    assert sorted(codes)==[200,409] and budget(s,g)["actual"]=={"CNY":100000}


def test_low_funds_prevent_optional_cross_check_from_using_core_budget(linked,monkeypatch):
    from test_opc_autonomy import adjustable,bounded
    s=linked
    ctx,d,g=adjustable(s,monkeypatch)
    g=policy(s,g,max_micros=1950000)
    g=bounded(s,approval(s,g),d)
    assert turn(s)==1
    g=reload_goal(s,g)
    assert g["plan"]["version"]==1 and not any(n["id"]=="Q1" for n in g["plan"]["nodes"])
    assert any(r["reason"]=="insufficient_limit" for r in g["autonomy"]["history"])


def test_cumulative_drop_without_reversal_does_not_free_up_funds(linked):
    s=linked
    ctx,d,g=auto(s)
    assert turn(s)==1 and tick(ctx)["state"]=="stopped"
    entry,=budget(s,g)["calls"]
    bill(s,g,entry,kind="cumulative",sequence=1,micros=150000)
    data=billargs(s,g,entry,kind="cumulative",sequence=2,micros=140000,final=True)
    assert s.web.post(endpoint(g,"bills"),json=data).status_code==409
    assert budget(s,g)["actual"]=={"CNY":150000}


def test_no_cost_or_slot_survives_transaction_failure(linked,monkeypatch):
    from task_center.opc import costs
    from task_center.core.errors import AppError
    s=linked
    ctx,d,g=auto(s)
    original=costs.reserve_step
    def problem(*args):
        original(*args)
        raise AppError("TEST_ABORT","合成事务回滚",409)
    monkeypatch.setattr(costs,"reserve_step",problem)
    assert not turn(s) and not reservations(s) and not budget(s,g)["calls"]
    monkeypatch.setattr(costs,"reserve_step",original)
    assert turn(s)==1 and len(budget(s,g)["calls"])==1


def test_accounting_after_offline_confirmation_retains_time_until_stop(linked):
    s=linked
    ctx,d,g=auto(s,max_micros=340000)
    assert turn(s)==1
    t=stamp()
    fail(s,reservations(s)[0],"transient",t,stopped=False)
    data=budget(s,g)
    assert data["reserved_seconds"]==900 and data["committed"]==300000
    assert not turn(s,t+timedelta(minutes=30)) and len(reservations(s))==1
    fail(s,reservations(s)[0],"interrupted",t+timedelta(seconds=18))
    data=budget(s,g)
    assert data["seconds"]==18 and data["reserved_seconds"]==0 and data["committed"]==300000


def test_planner_transport_is_bounded_and_no_retry_after_cancel(solo,monkeypatch):
    from task_center.opc import planning
    s=solo
    clock=[20.]
    def stalled(*args,**opts):
        assert args[0]["timeout_seconds"]<=60 and not opts["cancel"]()
        clock[0]+=61
        assert opts["cancel"]()
        yield dict(type="text_delta",text="{}")
    calls,cfg=server(s,monkeypatch,stalled)
    cfg["timeout_seconds"]=250
    monkeypatch.setattr(planning,"monotonic",lambda:clock[0])
    g=prepared(s)
    r=s.post(path(g),**decision(inspect(s,g)))
    assert len(calls)==1 and r["status"]=="unavailable" and cfg["timeout_seconds"]==250
    data=budget(s,g)
    assert data["reserved_seconds"]==0 and data["unmeasured_tokens"]>0
    assert data["unknown"]==1 and data["pending"]==1
