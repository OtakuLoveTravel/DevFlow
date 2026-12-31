"""按需运行。绑定本机临时回环端口和发布包，默认回归不启动本机服务。"""
from datetime import datetime,timezone
import json
import os
from pathlib import Path
from time import monotonic,sleep

import pytest
from sqlalchemy import text

from opc_host import endpoint,team_snapshot,stamp,versions
from opc_samples import leased_task
from task_center.opc import events
from test_api import api_ctx  # noqa: F401
from test_opc_goals import ok,API,solo  # noqa: F401
from test_opc_protocol import linked  # noqa: F401
from test_opc_plans import reload_goal
from test_opc_delivery import review

pytestmark=pytest.mark.skipif(os.getenv("DEVFLOW_OPC_HOST_TESTS")!="1",reason="requires approved local loopback pilot")


def test_real_bundle_smoke(linked):
    s=linked
    with endpoint(s) as h:
        g=h.order()
        assert h.scan()["code"]=="S1" and h.scan()["code"]=="S2"
        assert h.scan()["code"]=="S3"
        assert h.wire.calls["put_opc_output"]==2
        assert reload_goal(s,g)["task"]["status"]=="in_progress"



def test_large_docx_transport_is_personal_only_with_team_limit_unchanged(linked):
    from base64 import b64encode
    from hashlib import sha256
    from io import BytesIO
    from zipfile import ZipFile
    from uuid import uuid4
    import httpx
    from opc_host import loopback
    from test_opc_final import to_step
    from test_opc_protocol import KEY
    from test_opc_manual import docx
    s=linked
    key,g,a=to_step(s,3)
    _,_,team_key=leased_task(s.factory)
    def data(padding):
        body=BytesIO(docx("从 2.1 到 2.2 的检查表"))
        with ZipFile(body,"a") as z:
            z.writestr("customXml/size-sample.xml",b"<doc>"+b" "*padding+b"</doc>")
        return body.getvalue()
    raw=data(3*1024*1024-len(data(0)))
    assert len(raw)==3*1024*1024
    with loopback() as (url,wire):
        req={"jsonrpc":"2.0","method":"tools/call","id":17,
             "params":{"name":"put_opc_output","arguments":{**a["binding"],"device_key":KEY,
                "kind":"checklist","filename":"checklist.docx","request_id":uuid4().hex,
                "sha256":sha256(raw).hexdigest(),"content":b64encode(raw).decode()}}}
        def post(token):
            return httpx.post(url+"/",json=req,timeout=15,trust_env=False,headers={
                "Authorization":"Bearer "+token,"Accept":"application/json, text/event-stream",
                "MCP-Protocol-Version":"2025-11-25"})
        assert post(team_key).status_code==413
        result=post(key["token"])
        assert result.status_code==200
        assert result.json()["result"]["structuredContent"]["data"]["file"]["sha256"]==sha256(raw).hexdigest()
        req["params"]["arguments"]["content"]+="eA=="
        above=post(key["token"])
        assert above.status_code in (200,400,413)
        if above.status_code==200:
            assert not above.json().get("result",{}).get("structuredContent",{}).get("ok")
    with s.factory() as db:
        assert db.scalar(text("SELECT count(*) FROM files"))==1



def since(iso):
    return (datetime.now(timezone.utc)-datetime.fromisoformat(iso)).total_seconds()


def wait_until_eligible(h,result,index):
    """真实等待。不移动系统或业务时钟，等待期间仍检查不能提前预约。"""
    from task_center.opc.schedule import active
    from task_center.opc.models import Goal
    s=h.s
    start=monotonic()
    wait=(30,120)[index]
    latest=h.timeline[-1]
    due=result["retry_at"]
    delta=datetime.fromisoformat(due)-datetime.fromisoformat(latest["stopped"])
    assert delta.total_seconds()==wait
    with s.factory() as db:
        goal=db.query(Goal).one()
    tests=0
    print("BACKOFF",wait,due,flush=True)
    while since(due)<-.4:
        events.cycle(s.factory)
        with s.factory() as db:
            assert not active(db,goal)
            assert db.scalar(text("SELECT count(*) FROM opc_attempts"))==index+1
        tests+=1
        sleep(min(5,max(.05,-since(due)-.2)))
    sleep(max(0,-since(due))+.06)
    assert since(due)>=0
    return dict(seconds=wait,checks=tests,blocked_early=True,waited=round(monotonic()-start,3))


def facts(s,g):
    with s.factory() as db:
        def count(query):
            return db.scalar(text("SELECT count(*) FROM "+query),{"id":g["id"],"t":g["task"]["id"]})
        return dict(tasks=count("tasks WHERE id=:t"),starts=count("task_events WHERE task_id=:t AND action='start'"),
                    attempts=count("opc_attempts WHERE goal_id=:id"),files=count("files WHERE task_id=:t"),
                    received=count("opc_step_leases WHERE task_id=:t AND status='stopped'"),
                    open_slots=count("opc_reservations WHERE goal_id=:id AND slot_goal IS NOT NULL"),
                    active=count("task_leases WHERE task_id=:t AND active=1"),
                    pending=count("tasks WHERE id=:t AND status='pending_review'"),
                    submissions=count("deliveries WHERE task_id=:t"),
                    decisions=count("task_reviews WHERE task_id=:t"),
                    calls=count("opc_planning_calls WHERE goal_id=:id"))


@pytest.mark.parametrize("scenario",["normal","disconnect","retry"])
def test_real_g17_lease_and_receipts(linked,scenario):
    s=linked
    before=versions()
    team,_,_=leased_task(s.factory)
    saved=team_snapshot(s,team["id"])
    assert saved["task_leases"] and saved["tasks"]
    with endpoint(s) as h:
        g=h.order()
        start=stamp()
        delay=[]
        outages=[]
        if scenario=="disconnect":
            h.wire.drop=["put_opc_output","stop_opc_step"]
        while len(h.timeline)<(8 if scenario=="retry" else 6):
            index=len(h.timeline)
            simulate=scenario=="retry" and index<2
            cut=scenario=="disconnect" and index in (2,5)
            result=h.scan(cut=cut,fail_worker=simulate)
            if cut:
                interrupted=h.job()
                assert interrupted["process"]["stopped"] and interrupted["result_digest"]
                state=facts(s,g)
                assert state["files"]==(1 if index==2 else 3) and state["submissions"]==int(index==5)
                assert len(h.wire.cuts)==len(outages)+1 and h.wire.cuts[-1]["committed"]
                s.factory.kw["bind"].dispose()
                outages.append(dict(**h.wire.cuts[-1],error=result["code"],pre_recovery=state))
                result=h.scan()
                assert result["reconciled"] and h.job()["process"]==interrupted["process"]
            if simulate:
                assert result["state"]=="failed" and result["exit_code"]==75 and result["retry_at"]
                delay.append(wait_until_eligible(h,result,index))
            else:
                assert result["state"]=="stopped" and result["exit_code"]==0
            assert team_snapshot(s,team["id"])==saved
        assert not h.wire.drop and h.wire.calls["put_opc_output"]==3
        assert h.wire.calls["report_opc_step"]==6
        assert h.wire.calls["claim_opc_step"]==len(h.timeline)==h.wire.calls["stop_opc_step"]
        assert h.wire.calls["submit_result"]==0 and h.wire.calls["get_opc_step_receipt"]==len(outages)
        assert [r["epoch"] for r in h.timeline]==list(range(1,len(h.timeline)+1))
        assert [r["step"] for r in h.timeline if r["receipt"]]==["S1","S2","S3","S4","S5","S6"]
        assert len({r["receipt"] for r in h.timeline if r["receipt"]})==6
        assert all(r["process"]["stopped"] for r in h.timeline)
        for a,b in zip(h.timeline,h.timeline[1:]):
            assert a["process"]["ended_at"]<=b["process"]["started_at"]
            if a["retry_at"]:
                assert a["retry_at"]<=b["process"]["started_at"]
        assert len(list(h.dir.rglob("input.json")))==len(h.timeline)
        assert len(list(h.dir.rglob("receipt.json")))==len(h.timeline)
        events.cycle(s.factory)
        assert h.run("scan")["state"]=="idle"
        pending=reload_goal(s,g)
        [entry]=pending["submissions"]
        assert not entry["decision"] and entry["delivery_id"]==h.timeline[-1]["delivery"]["id"]
        assert len(entry["manifest"]["files"])==3 and not pending["delivery_gaps"]
        assert set(pending["external"].values())=={"not_recorded"}
        assert not pending["task"]["ai_execution_confirmed"]
        proof=facts(s,g)
        assert proof==dict(tasks=1,starts=1,attempts=len(h.timeline),files=3,received=6,open_slots=0,
                           active=0,pending=1,submissions=1,decisions=0,calls=0)
        # 验证停在待本人审查后，单独以网页测试账号模拟本人验收。
        final=review(s,pending)
        assert final["task"]["status"]=="accepted" and facts(s,g)["decisions"]==1
        assert ok(s.web.get(API+"/business"))["accepted"]==1
        assert team_snapshot(s,team["id"])==saved
        assert versions()==before
        evidence=dict(version=before,scenario=scenario,start=start,finish=stamp(),task=g["task"]["number"],
                      plan=g["plan"]["fingerprint"],grant=g["authorization"]["version"],
                      timeline=h.timeline,processes=h.log,requests=dict(h.wire.calls),faults=outages,delays=delay,
                      initial=proof,simulated_owner="accept",team_equal=True,external=pending["external"],
                      delivery=entry["delivery_id"],sent_at=entry["created_at"],stopped=True)
    evidence["loopback_stopped"]=True
    output=Path(os.environ["DEVFLOW_OPC_PROOF"])
    (output/(scenario+".json")).write_text(json.dumps(evidence,ensure_ascii=False,indent=2))
    print("VERIFIED",scenario,proof,flush=True)



def test_wire_dual_identity_pause_revoke_and_unsupported_clients(linked):
    from uuid import uuid4
    import asyncio
    from task_center.agent_runner.client import connect,PlatformError
    from test_opc_protocol import connection
    from test_opc_grants import revoke
    from test_opc_schedule import reservations
    s=linked
    with endpoint(s) as h:
        other=connection(s)
        key=uuid4().hex
        checks={}
        async def run():
            async with connect(h.url,h.identity["token"]) as first,connect(h.url,other["token"]) as second:
                async def call(conn,op,**args):
                    try:
                        return await conn.call(op,args)
                    except PlatformError as exc:
                        return exc.code
                def rid():
                    return uuid4().hex
                async def beat(conn,hw,**changes):
                    return await call(conn,"opc_device_heartbeat",**{**dict(
                        client="codex",version="1.0.0",protocol="opc_step_v1",device_key=hw,
                        enabled=True,workspace_ready=True,request_id=rid()),**changes})
                other_device=await beat(second,key)
                hkey=h.device.read_text()
                devices={h.device_id:(first,hkey),other_device["id"]:(second,key)}
                checks["old_client"]=await beat(first,hkey,version="0.1.0")
                checks["unsupported"]=await beat(second,key,protocol="opc_step_v0")
                assert checks["old_client"]==checks["unsupported"]=="OPC_CLIENT"
                g=h.order(devices=list(devices))
                checks["team_tool"]=await call(first,"get_task",task_id=g["task"]["id"])
                assert checks["team_tool"]=="FORBIDDEN"
                events.cycle(s.factory)
                selected=reservations(s)[0].device_id
                winner,hardware=devices[selected]
                loser,otherhw=next(v for k,v in devices.items() if k!=selected)
                listed=await call(winner,"list_opc_steps",device_key=hardware)
                item,=listed["items"]
                payload={k:v for k,v in item.items() if k not in ("goal_id","code")}
                async def claim(conn,hw):
                    return await call(conn,"claim_opc_step",request_id=rid(),device_key=hw,**payload)
                with s.factory() as db:
                    db.execute(text("UPDATE projects SET status='paused' WHERE id=:p"),dict(p=s.space["project_id"]))
                    db.commit()
                checks["project_paused"]=await claim(winner,hardware)
                assert checks["project_paused"] in ("FORBIDDEN","NOT_FOUND","GRANT_CHANGED")
                with s.factory() as db:
                    db.execute(text("UPDATE projects SET status='active' WHERE id=:p"),dict(p=s.space["project_id"]))
                    db.execute(text("UPDATE agent_devices SET last_seen_at='2001-01-01T00:00:00Z' WHERE id=:d"),dict(d=selected))
                    db.commit()
                checks["offline"]=await claim(winner,hardware)
                assert checks["offline"]=="GRANT_CHANGED"
                await beat(winner,hardware)
                # 只在这一处并发两个针对同一合成预约的请求。实际步骤仍只能被领取一次。
                one,two=await asyncio.gather(claim(winner,hardware),claim(loser,otherhw))
                assert isinstance(one,dict) and two=="NOT_FOUND"
                checks["competing_device"]=two
                checks["claims"]=facts(s,g)["attempts"]
                assert checks["claims"]==1
                await beat(winner,hardware,enabled=False)
                events.cycle(s.factory)
                assert facts(s,g)["active"]==1 and not (await call(loser,"list_opc_steps",device_key=otherhw))["items"]
                params=one["binding"]
                checks["unknown_stop"]=await call(winner,"report_opc_step",**params,device_key=hardware,
                    request_id=rid(),result=dict(summary="测试",version_from="2.1",version_to="2.2"),files=[])
                assert checks["unknown_stop"]=="STOP_REQUIRED"
                checks["wrong_release"]=await call(loser,"stop_opc_step",**params,device_key=otherhw,request_id=rid(),
                    stopped=True,outcome="interrupted",inventory="empty",files=[])
                assert checks["wrong_release"]=="NOT_FOUND"
                revoke(s,reload_goal(s,g))
                checks["revoked_renewal"]=await call(winner,"renew_opc_step",**params,device_key=hardware,request_id=rid())
                assert checks["revoked_renewal"] in ("GRANT_CHANGED","STOP_REQUIRED")
                stop=await call(winner,"stop_opc_step",**params,device_key=hardware,request_id=rid(),
                    stopped=True,outcome="interrupted",inventory="empty",files=[])
                assert stop["stopped"] and facts(s,g)["active"]==0
                checks["late"]=await call(winner,"report_opc_step",**params,device_key=hardware,
                    request_id=rid(),result=dict(summary="测试",version_from="2.1",version_to="2.2"),files=[])
                assert checks["late"]=="LEASE_CONFLICT"
                assert not facts(s,g)["received"] and not facts(s,g)["submissions"]
                checks.update(unauthorized_writes=0,stopped=True)
        asyncio.run(run())
    (Path(os.environ["DEVFLOW_OPC_PROOF"])/"controls.json").write_text(json.dumps(checks,indent=2))
