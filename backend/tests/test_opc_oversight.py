"""按单追溯与分级回退，全部使用隔离合成库和真实应用权限检查。"""
from datetime import timedelta
import json
import pytest
from sqlalchemy import text

from test_api import api_ctx  # noqa: F401
from test_opc_goals import API,ok,solo,setup_space  # noqa: F401
from test_opc_protocol import linked,deny,reserved  # noqa: F401
from test_opc_autonomy import adjustable,bounded
from test_opc_controls import control
from test_opc_leases import claim,change,stop,facts
from test_opc_plans import reload_goal
from test_opc_grants import approval,authorize
from test_opc_manual import complete,publish
from test_opc_delivery import submit,review
from test_opc_decisions import conflict,evidence,team_mail
from test_opc_resolutions import resolved
from test_opc_recovery import at_step,disconnect
from test_opc_runner import tick,ready
from test_opc_schedule import turn,stamp,reservations


def operations(s):
    return API+"/spaces/"+s.space["id"]+"/operations"


def overview(s):
    return ok(s.web.get(operations(s)))


def gate(s,channel,paused,*,body=None,fail=None):
    view=overview(s)
    switches=view["switches"]
    payload=body or dict(channel=channel,paused=paused,expected_version=switches["version"],confirmed=True,
                         fingerprint=view["fingerprint"],request_id=channel+str(switches["version"]))
    path=operations(s)+"/limits"
    response=s.web.post(path,json=payload)
    if fail:
        assert response.status_code in (409,422) and response.json()["code"]==fail
        return
    result=ok(response)
    assert result==ok(s.web.post(path,json=payload))
    return result


def audit(s,g):
    return ok(s.web.get(operations(s)+"/audit/"+g["task"]["number"]))


def test_no_configuration_is_off_entry_alone_never_dispatches(linked,monkeypatch):
    s=linked
    for name in ("TASK_CENTER_OPC_AUTOMATION","TASK_CENTER_OPC_ADJUSTMENTS","TASK_CENTER_DISABLE_SCHEDULER"):
        monkeypatch.delenv(name,raising=False)
    ctx,d=ready(s)
    g=authorize(s,approval(s,publish(s)),devices=[d])
    result=overview(s)
    assert result["switches"]["effective"]==dict(entry=True,dispatch=False,adjustments=False)
    assert not turn(s) and tick(ctx)["state"]=="online"
    assert not facts(s)["attempts"] and not reservations(s)
    gate(s,"dispatch",True)
    gate(s,"dispatch",False)
    assert not overview(s)["switches"]["effective"]["dispatch"]
    assert not reload_goal(s,g)["task"]["ai_execution_confirmed"]
    monkeypatch.delenv("TASK_CENTER_OPC_ENABLED")
    assert s.web.get(operations(s)).status_code in (403,404)


def test_adjustment_denied_separately_fixed_grant_remains_possible(linked,monkeypatch):
    s=linked
    ctx,d,g=adjustable(s,monkeypatch)
    g=bounded(s,g,d)
    before=overview(s)
    assert before["impact"]["adjustments"]==before["impact"]["dispatch"]==1
    result=gate(s,"adjustments",True)
    assert result["interrupted"]==1 and not result["waiting"]
    assert overview(s)["switches"]["effective"]==dict(entry=True,dispatch=True,adjustments=False)
    assert not turn(s)
    g=reload_goal(s,g)
    assert g["plan"]["version"]==1 and g["autonomy"]["maximum"]=="fixed"
    g=authorize(s,approval(s,g),devices=[d])
    assert turn(s)==1 and tick(ctx)["code"]=="S1"
    gate(s,"adjustments",False)
    assert reload_goal(s,g)["plan"]["version"]==1
    assert overview(s)["switches"]["effective"]["adjustments"]


def test_stop_dispatch_with_active_partial_work_then_manual_and_recover(linked,monkeypatch):
    s=linked
    monkeypatch.setenv("TASK_CENTER_OPC_ADJUSTMENTS","1")
    before=team_mail(s)
    ctx,g=at_step(s,3)
    job,_=disconnect(ctx,"put_opc_output","after")
    assert overview(s)["metrics"]["active"]==1
    gate(s,"adjustments",True)
    assert overview(s)["metrics"]["active"]==1
    result=gate(s,"dispatch",True)
    assert result["interrupted"]==result["waiting"]==1 and facts(s)["active"]==1
    assert overview(s)["metrics"]["waiting_stop"]==1
    from test_opc_manual import endpoint
    for op in ("queue","events"):
        assert ok(s.web.get(endpoint(g,op)))["disabled"]=="dispatch_paused"
    assert reload_goal(s,g)["authorization"]["scheduler"]=="dispatch_paused"
    gate(s,"dispatch",False,fail="STOP_REQUIRED")
    assert tick(ctx)["stopped"] and not turn(s)
    g=reload_goal(s,g)
    assert g["control"]["latest"]["proof"]["directory"]==job["directory"]+"/outputs"
    assert not g["task"]["ai_execution_confirmed"]
    for code in ("S3","S4","S5","S6"):
        g=complete(s,g,code)
    g=review(s,submit(s,g))
    assert g["task"]["status"]=="accepted" and facts(s)["deliveries"]==1
    trace=audit(s,g)
    assert trace["number"]==g["task"]["number"] and trace["metrics"]["pending_costs"]==3
    assert {r["kind"] for r in trace["timeline"]}>={"control","receipt","attempt","delivery","review","cost","grant"}
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED","0")
    assert s.web.get(operations(s)).status_code in (403,404)
    assert s.web.get("/api/v1/tasks/"+g["task"]["id"]).status_code in (403,404)
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED","1")
    assert audit(s,g)==trace
    assert not overview(s)["switches"]["effective"]["dispatch"]
    gate(s,"dispatch",False)
    gate(s,"adjustments",False)
    assert not turn(s) and facts(s)["deliveries"]==1 and before==team_mail(s)


def test_decision_to_receipt_to_delivery_one_number_no_body_or_secrets(linked,caplog):
    s=linked
    ctx,d=ready(s)
    private="DUMMY_BODY_7a4e_do_not_display"
    g=conflict(s,device=d)
    board=overview(s)
    assert board["metrics"]["decisions"]==1 and board["metrics"]["oldest_seconds"]>=0
    assert all(set(alert)=={"number","reason"} for alert in board["alerts"])
    assert {"number":g["task"]["number"],"reason":"decision"} in board["alerts"]
    assert turn(s)==1 and tick(ctx)["code"]=="S2"
    g=reload_goal(s,g)
    replacement=evidence(s,private+".txt","2.1",1)
    g=resolved(s,g,"evidence",replacement)
    g=authorize(s,approval(s,g),devices=[d])
    for code in ("S1","S3","S4","S5","S6"):
        assert turn(s)==1
        assert tick(ctx)["code"]==code
    g=review(s,reload_goal(s,g),opinion=private+" reviewed")
    result=audit(s,g)
    raw=json.dumps(result,ensure_ascii=False)
    assert private not in raw+caplog.text and ctx[1].c["token"] not in raw+caplog.text
    assert not any(v in raw for v in (g["title"],"登记表.txt","客户甲",g["materials"][0]["name"]))
    assert result["metrics"]["duplicates"]>0 and result["metrics"]["decisions"]==0
    assert result["metrics"]["pending_costs"]==6
    rows=result["timeline"]
    assert {r["kind"] for r in rows}>={"decision","answer","grant","plan","reservation","attempt","receipt","delivery","review","cost","duplicate"}
    assert [r["at"] for r in rows]==sorted(r["at"] for r in rows)
    assert [r["id"] for r in rows if r["kind"]=="delivery"]==[g["submissions"][0]["delivery_id"]]
    assert len([r for r in rows if r["kind"]=="receipt"])==6


def test_late_returns_expiry_duplicate_and_backlog_without_writes_on_read(linked,monkeypatch):
    from task_center.opc import leases
    s=linked
    c,g,m=reserved(s)
    assert overview(s)["metrics"]["backlog"]==1
    a=claim(c,m,request_id="first-claim")
    duplicate=overview(s)["metrics"]["duplicates"]
    assert claim(c,m,request_id="first-claim")==a
    assert overview(s)["metrics"]["duplicates"]==duplicate+1
    later=stamp()+timedelta(days=1)
    assert leases.expire(s.factory,at=later)==1
    monkeypatch.setattr("task_center.opc.oversight.utcnow",lambda:later)
    deny("STOP_REQUIRED",change,c,"renew_opc_step",a)
    view=overview(s)
    assert view["metrics"]["expired"]==view["metrics"]["denied"]==1
    assert view==overview(s) and audit(s,g)==audit(s,g)
    assert {"expired","denied","waiting_stop"}<={i["reason"] for i in view["alerts"]}
    stop(c,a,outcome="interrupted")
    assert not overview(s)["metrics"]["expired"] and facts(s)["attempts"]==1


def test_owner_only_scope_and_no_stale_preview_or_unconfirmed_bulk_change(linked):
    s=linked
    c,g,m=reserved(s)
    original=overview(s)
    def data(confirmed):
        return dict(expected_version=0,channel="dispatch",paused=True,confirmed=confirmed,
                    request_id="old",fingerprint=original["fingerprint"])
    gate(s,"dispatch",True,body=data(False),fail="OWNER_CONFIRMATION")
    claim(c,m)
    gate(s,"dispatch",True,body=data(True),fail="PREVIEW_CHANGED")
    assert overview(s)["switches"]["version"]==0 and facts(s)["active"]==1
    for who in ("admin","bob"):
        s.login(who)
        assert s.web.get(operations(s)).status_code in (403,404)
        assert s.web.post(operations(s)+"/limits",json=data(True)).status_code in (403,404)
        assert s.web.get(operations(s)+"/audit/"+g["task"]["number"]).status_code in (403,404)
    other,_=setup_space(s.web,s.login,"bob")
    own=API+"/spaces/"+other["id"]+"/operations"
    assert s.web.get(own+"/audit/"+g["task"]["number"]).status_code==404
    assert not ok(s.web.get(own))["alerts"]
    s.login("alice")
    assert overview(s)["switches"]["version"]==0


@pytest.mark.parametrize("bad",[False,True])
def test_model_suggestion_or_rejection_without_request_or_provider_secrets(solo,monkeypatch,caplog,bad):
    from test_opc_planning import server,inspect,path,decision
    from test_opc_proposals import respondent
    from test_opc_plans import prepared
    s=solo
    sentinel="synthetic-never-expose-original"
    stream=respondent(lambda item:item.update(secret=sentinel)) if bad else None
    calls,_=server(s,monkeypatch,stream=stream)
    g=prepared(s)
    result=s.post(path(g),**decision(inspect(s,g),True,request_id=sentinel))
    assert len(calls)>=1 and result["status"]==("invalid" if bad else "received")
    row=audit(s,g)
    raw=json.dumps(row,ensure_ascii=False)+caplog.text
    for v in (sentinel,"opc.example.invalid","TEST_OPC_SERVER_KEY","unpublished-synthetic-key","登记表","客户甲"):
        assert v not in raw
    model,=[r for r in row["timeline"] if r["kind"]=="model"]
    if bad:
        assert model["errors"][0]=="PROPOSAL_INVALID" and not model["steps"]
        assert any(r["kind"]=="adjustment" and r["reason"]=="PROPOSAL_INVALID" for r in row["timeline"])
    else:
        assert [n["code"] for n in model["steps"]]==["S1","S2","S3","S4","S5","S6"]
    assert not facts(s)["active"]


def test_administered_gate_prevents_previous_lease_even_if_host_resumes(linked,monkeypatch):
    s=linked
    c,g,m=reserved(s)
    before=overview(s)
    assert gate(s,"dispatch",True)["interrupted"]==1
    deny("LEASE_CONFLICT",claim,c,m)
    assert not reservations(s)[0].slot_goal and not facts(s)["active"]
    monkeypatch.setenv("TASK_CENTER_OPC_AUTOMATION","0")
    gate(s,"dispatch",False)
    assert not overview(s)["switches"]["effective"]["dispatch"]
    monkeypatch.setenv("TASK_CENTER_OPC_AUTOMATION","1")
    assert not turn(s)
    assert not reload_goal(s,g)["task"]["ai_execution_confirmed"] and before["impact"]["dispatch"]==1


@pytest.mark.parametrize("identity",[{"agent_id":"opc-device"},{"delegated_by":"admin"}])
def test_delegation_cannot_read_personal_audit(solo,identity):
    from task_center.core.security import Principal
    from task_center.core.errors import AppError
    from task_center.opc.oversight import Oversight
    s=solo
    g=publish(s)
    with s.factory() as db:
        svc=Oversight(db,Principal("alice","member","经营者",**identity))
        with pytest.raises(AppError) as exc:
            svc.audit(s.space["id"],g["task"]["number"])
        assert exc.value.status==403


def test_offline_recovery_of_private_delivery_and_limits_rejects_unaware_program(linked,monkeypatch):
    from pathlib import Path
    import sqlite3
    from contextlib import closing
    from task_center.core.errors import AppError
    from task_center import recovery
    from task_center.integrations import operations as ops
    from test_opc_delivery import manifest
    from opc_samples import ADMIN
    s=linked
    g=review(s,submit(s,manifest(s)))
    gate(s,"adjustments",True)
    gate(s,"dispatch",True)
    source=audit(s,g)
    with s.factory() as db:
        monkeypatch.setattr(ops,"engine",db.get_bind())
        monkeypatch.setattr(ops,"DATA_DIR",s.root)
        record=ops.create_backup(db,ADMIN)
    backup=s.root/"backups"/record["id"]
    manifest_hash=ops.sha256(backup/"manifest.json")
    snapshot_hash=ops.sha256(backup/"database.sqlite3")
    old=s.root/"legacy-backend"
    old.mkdir()
    with pytest.raises(AppError) as exc:
        recovery.restore(backup,s.root/"denied",expected_hash=manifest_hash,target_backend=old)
    assert exc.value.code=="OPC_INCOMPATIBLE" and not (s.root/"denied").exists()
    volume=s.root/"isolated"
    result=recovery.restore(backup,volume,expected_hash=manifest_hash,target_backend=Path(__file__).parents[1])
    assert result["files"]==3
    with closing(sqlite3.connect((volume/"db/task-center.sqlite3").as_uri()+"?mode=ro",uri=True)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()==("ok",)
        assert conn.execute("SELECT COUNT(*) FROM opc_submissions WHERE decision='accept'").fetchone()==(1,)
        assert conn.execute("SELECT COUNT(*) FROM opc_space_limits").fetchone()==(2,)
        assert conn.execute("SELECT COUNT(*) FROM opc_pilots WHERE enabled=1").fetchone()==(0,)
        for table,clause in (("web_sessions","1"),("task_leases","active"),("agent_credentials","active")):
            assert conn.execute("SELECT COUNT(*) FROM "+table+" WHERE "+clause).fetchone()==(0,)
        for key,sha in conn.execute("SELECT storage_key,sha256 FROM files"):
            assert ops.sha256(volume/"files"/key)==sha
    assert source==audit(s,g) and ops.sha256(backup/"database.sqlite3")==snapshot_hash
