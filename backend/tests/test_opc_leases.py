"""同一主任务，一份原写租约。两端、旧代次、断线及撤销均走真实分发。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
import pytest
from sqlalchemy import text

from task_center.core.errors import AppError
from test_api import api_ctx  # noqa: F401
from test_opc_goals import solo  # noqa: F401
from test_opc_grants import approval,authorize,configure,publish,revoke
from test_opc_plans import reload_goal
from test_opc_protocol import KEY,linked,connection,beat,deny,invoke,reserved  # noqa: F401
from test_opc_schedule import reservations,turn,status


def claim(c,m,*,device_key=KEY,**extra):
    binding={k:v for k,v in m.items() if k not in ("goal_id","code")}
    return invoke(c,"claim_opc_step",**{**binding,"device_key":device_key,**extra})


def change(c,name,lease,*,device_key=KEY,**fields):
    return invoke(c,name,**{**lease["binding"],"device_key":device_key,**fields})


def stop(c,lease,**fields):
    return change(c,"stop_opc_step",lease,**{**dict(stopped=True,outcome="transient",
                  files=[],inventory="empty"),**fields})


def facts(s):
    with s.factory() as db:
        def count(table,where="1"):
            return db.scalar(text("SELECT count(*) FROM "+table+" WHERE "+where))
        lease=db.execute(text("SELECT id,active,version,credential_id,expires_at FROM task_leases "
                              "WHERE task_id IN (SELECT task_id FROM opc_goals)")).mappings().all()
        return dict(leases=lease,runs=count("opc_step_leases"),attempts=count("opc_attempts"),
                    starts=count("task_events","action='start'"),deliveries=count("deliveries"),
                    active=count("task_leases","active=1"),denied=count("opc_step_denials"))


def test_two_registered_machines_compete_one_lease_and_attempt(linked):
    s=linked
    devices={}
    for ident in (KEY,"z"*36):
        c=connection(s)
        devices[beat(c,device_key=ident)["id"]]=(c,ident)
    configure(s)
    g=authorize(s,approval(s,publish(s)),devices=list(devices))
    assert turn(s)==1
    winner=reservations(s)[0].device_id
    key,ident=devices[winner]
    meta,=invoke(key,"list_opc_steps",device_key=ident)["items"]
    def race(pair):
        try:
            return claim(pair[0],meta,device_key=pair[1],request_id="match")
        except AppError as exc:
            return exc.code
    with ThreadPoolExecutor(max_workers=2) as workers:
        attempts=list(workers.map(race,devices.values()))
    assert attempts.count("NOT_FOUND")==1
    received,=(a for a in attempts if isinstance(a,dict))
    assert received==claim(key,meta,device_key=ident,request_id="match")
    assert received["step"]["generation"]==1 and received["step"]["code"]=="S1"
    assert received["binding"]["task_version"]==reload_goal(s,g)["task"]["version"]
    assert not invoke(key,"list_opc_steps",device_key=ident)["items"]
    counts=facts(s)
    assert counts["attempts"]==counts["runs"]==counts["starts"]==counts["active"]==1
    assert counts["deliveries"]==0 and counts["leases"][0]["credential_id"]==key["id"]
    assert turn(s)==0
    other,=(pair for k,pair in devices.items() if k!=winner)
    deny("NOT_FOUND",stop,other[0],received,device_key=other[1])
    assert facts(s)["active"]==1


def test_renew_replay_old_versions_rejected_and_no_release_without_inventory(linked,monkeypatch):
    s=linked
    c,g,m=reserved(s)
    deny("VERSION_CONFLICT",claim,c,m,task_version=m["task_version"]+1)
    deny("VERSION_CONFLICT",claim,c,m,input_digest="0"*64)
    assert facts(s)["attempts"]==0
    a=claim(c,m,request_id="start")
    b=change(c,"renew_opc_step",a,request_id="renew")
    assert b==change(c,"renew_opc_step",a,request_id="renew")
    assert b["binding"]["lease_version"]==a["binding"]["lease_version"]+1
    deny("LEASE_CONFLICT",change,c,"renew_opc_step",a)
    deny("LEASE_CONFLICT",stop,c,a)
    deny("LEASE_CONFLICT",stop,c,b,generation=2)
    deny("LEASE_CONFLICT",stop,c,b,input_digest="f"*64)
    deny("STOP_REQUIRED",stop,c,b,stopped=False)
    deny("INVENTORY_REQUIRED",stop,c,b,inventory="pending")
    deny("RECEIPT_REQUIRED",stop,c,b,outcome="completed")
    assert facts(s)["active"]==1 and facts(s)["denied"]>=6
    result=stop(c,b,request_id="done")
    assert result==stop(c,b,request_id="done")
    assert result["stopped"] and result["status"]=="failed" and result["retry_at"]
    assert facts(s)["active"]==0 and turn(s)==0
    due=datetime.fromisoformat(result["retry_at"])
    assert turn(s,due)==1
    monkeypatch.setattr("task_center.opc.leases.clock",lambda:due)
    next_meta,=invoke(c,"list_opc_steps",device_key=KEY)["items"]
    fresh=claim(c,next_meta)
    assert fresh["binding"]["generation"]==2
    assert fresh["binding"]["lease_version"]>b["binding"]["lease_version"]
    deny("LEASE_CONFLICT",stop,c,b)
    counts=facts(s)
    assert counts["active"]==len(counts["leases"])==counts["starts"]==1
    assert counts["attempts"]==counts["runs"]==2 and counts["deliveries"]==0
    assert status(s,g)["attempts"]==2


@pytest.mark.parametrize("problem",["heartbeat","expired","grant","revoked"])
def test_expiry_is_not_a_stop_and_only_original_can_confirm(linked,problem):
    from task_center.opc import leases
    s=linked
    c,g,m=reserved(s)
    a=claim(c,m)
    if problem=="revoked":
        revoke(s,reload_goal(s,g))
    else:
        with s.factory() as db:
            db.execute(text({"heartbeat":"UPDATE agent_devices SET last_seen_at='2002-01-01T00:00:00Z'",
                            "expired":"UPDATE task_leases SET expires_at='2002-01-01T00:00:00Z'",
                            "grant":"UPDATE opc_grants SET action='revoked' WHERE action='authorized'"}[problem]))
            db.commit()
    assert leases.expire(s.factory)==1
    assert leases.expire(s.factory)==0
    assert status(s,g)["reason"]=="stop_unknown" and turn(s)==0
    beat(c)
    deny("STOP_REQUIRED",change,c,"renew_opc_step",a)
    assert facts(s)["active"]==1 and reservations(s)[0].slot_device
    result=stop(c,a,outcome="interrupted")
    assert result["stopped"] and result["status"]=="failed"
    assert facts(s)["active"]==0 and facts(s)["deliveries"]==0
    assert not reservations(s)[0].slot_device and turn(s)==0
    if problem=="revoked":
        assert not reload_goal(s,g)["task"]["ai_execution_confirmed"]


def test_start_and_claim_rollback_together_if_step_write_fails(linked):
    from sqlalchemy.exc import IntegrityError
    s=linked
    c,g,m=reserved(s)
    with s.factory() as db:
        db.execute(text("CREATE TRIGGER fail_lease BEFORE INSERT ON opc_step_leases "
                        "BEGIN SELECT RAISE(ABORT,'test interrupt'); END"))
        db.commit()
    with pytest.raises((IntegrityError,AppError)):
        claim(c,m,request_id="claim")
    assert facts(s)["starts"]==facts(s)["attempts"]==facts(s)["active"]==0
    assert reload_goal(s,g)["task"]["status"]=="todo"
    assert reservations(s)[0].status=="reserved"
    with s.factory() as db:
        db.execute(text("DROP TRIGGER fail_lease"))
        db.commit()
    assert claim(c,m,request_id="claim")["step"]["generation"]==1


def test_heartbeats_do_not_resurrect_lost_acknowledgement_and_record_denials(linked):
    from test_opc_events import feed
    s=linked
    c,g,m=reserved(s)
    a=claim(c,m)
    with s.factory() as db:
        db.execute(text("UPDATE agent_devices SET last_seen_at='2000-01-01T00:00:00Z'"))
        db.commit()
    # 心跳先于核对周期恢复时，必须保留失联证据。
    beat(c)
    assert status(s,g)["reason"]=="stop_unknown"
    for _ in range(2):
        deny("STOP_REQUIRED",change,c,"renew_opc_step",a,request_id="late-request")
    archive=feed(s,g)["leases"]
    assert len(archive)==1 and archive[0]["status"]=="stop_unknown"
    assert archive[0]["denials"]==[dict(operation="renew_opc_step",reason="STOP_REQUIRED",generation=1,version=1)]
    assert c["id"] not in str(archive) and a["binding"]["lease_id"] not in str(archive)
    stop(c,a,outcome="interrupted")
    assert feed(s,g)["leases"][0]["stopped_at"]


def test_exact_same_device_parallel_claims_and_late_previous_generation(linked):
    s=linked
    c,g,m=reserved(s)
    with ThreadPoolExecutor(max_workers=2) as group:
        jobs=[group.submit(claim,c,m,request_id="same") for _ in range(2)]
        results=[job.result() for job in jobs]
    assert results[0]==results[1] and facts(s)["runs"]==facts(s)["starts"]==1
    deny("LEASE_CONFLICT",claim,c,m,request_id="new")
    stop(c,results[0],outcome="permission")
    deny("LEASE_CONFLICT",claim,c,m,request_id="same")
    assert status(s,g)["reason"]=="permission" and facts(s)["active"]==0


@pytest.mark.parametrize("withdraw",[False,True])
def test_verified_step_and_stop_receipt_before_another_role(linked,withdraw):
    """租约层单测。在服务端按步骤规则产生 S1 回执，分开验证回报与停止。"""
    from opc_samples import OWNER
    from task_center.opc import leases
    from task_center.opc.execution import Execution
    from task_center.opc.models import Goal,Reservation
    from task_center.devices import Device
    s=linked
    c,g,m=reserved(s)
    first=claim(c,m)
    with s.factory() as db:
        svc=Execution(db,OWNER)
        with svc._transaction():
            goal=db.get(Goal,g["id"])
            record=db.get(Reservation,m["reservation_id"])
            row=leases.row_for(db,record)
            d=db.get(Device,row.device_id)
            run,a,grant=leases.authority(svc,svc.home(),goal,record,row,d,leases.clock())
            result=svc.validate_result(run,"S1",a,dict(summary="版本出处已核",version_from="2.1",version_to="2.2"))
            receipt=leases.record_result(db,run,record,row,a,result,leases.clock())
    assert facts(s)["active"]==1 and turn(s)==0
    deny("RECEIPT_REQUIRED",stop,c,first,outcome="completed",receipt_id="other")
    deny("RECEIPT_REQUIRED",stop,c,first,outcome="transient")
    assert facts(s)["active"]==1
    if withdraw:
        revoke(s,reload_goal(s,g))
        deny("STOP_REQUIRED",stop,c,first,outcome="completed",receipt_id=receipt["id"])
        proof=stop(c,first,outcome="interrupted",receipt_id=receipt["id"])
        assert proof["status"]=="held_result" and proof["stopped"]
        assert not facts(s)["active"] and not facts(s)["deliveries"] and turn(s)==0
        return
    proof=stop(c,first,outcome="completed",receipt_id=receipt["id"])
    assert proof["status"]=="stopped" and not facts(s)["active"]
    assert turn(s)==1
    next_step,=invoke(c,"list_opc_steps",device_key=KEY)["items"]
    second=claim(c,next_step)
    assert second["step"]["code"]=="S2" and second["epoch"]==2
    assert second["binding"]["lease_version"]>first["binding"]["lease_version"]
    assert facts(s)["starts"]==facts(s)["active"]==1 and facts(s)["deliveries"]==0
    deny("LEASE_CONFLICT",change,c,"renew_opc_step",first)
    assert facts(s)["active"]==1


def test_team_lease_execution_owner_and_state_unchanged_with_personal_lease(linked):
    from opc_samples import leased_task
    s=linked
    team,t,_=leased_task(s.factory)
    def evidence():
        with s.factory() as db:
            return tuple(db.execute(text("SELECT l.id,l.credential_id,l.assignee_id,l.version,l.active,l.expires_at,"
                "t.status,t.version,t.assignee_id FROM task_leases l JOIN tasks t ON l.task_id=t.id WHERE t.id=:id"),
                {"id":team["id"]}).one())
    before=evidence()
    c,g,m=reserved(s)
    a=claim(c,m)
    assert before==evidence() and before[0]==t["lease_id"] and facts(s)["active"]==2
    b=change(c,"renew_opc_step",a)
    stop(c,b,outcome="permission")
    assert before==evidence() and facts(s)["active"]==1
