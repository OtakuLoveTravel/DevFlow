"""个人步骤失联断点。网络错误只注入边界，平台回执、文件和进程均真实生成。"""
from pathlib import Path

import pytest
from sqlalchemy import text

from task_center.agent_runner.runner import Runner,RunnerError
from test_api import api_ctx  # noqa: F401
from test_opc_goals import solo  # noqa: F401
from test_opc_protocol import KEY,deny,invoke,linked  # noqa: F401
from test_opc_manual import current
from test_opc_leases import facts
from test_opc_runner import ready,order,tick
from test_opc_schedule import turn
from test_opc_grants import revoke
from test_opc_plans import reload_goal
from test_opc_delivery import review


def at_step(s,n):
    ctx,d=ready(s)
    g=order(s,d)
    for i in range(1,n):
        assert turn(s)==1
        assert tick(ctx)["code"]=="S"+str(i)
    assert turn(s)==1
    return ctx,g


def disconnect(ctx,operation,when,seq=1):
    cfg,client=ctx
    original=client.call
    requests=[]
    async def cut(name,args):
        if name==operation:
            requests.append(args["request_id"])
            if when=="before" and len(requests)==seq:
                raise ConnectionError("offline before remote transaction")
        result=await original(name,args)
        if name==operation and when=="after" and len(requests)==seq:
            raise ConnectionError("offline after remote commit")
        return result
    client.call=cut
    with pytest.raises(ConnectionError):
        tick(ctx)
    client.call=original
    assert len(requests)==seq
    runner=Runner(*ctx)
    return runner.state["opc"],requests[-1]


def receipt(ctx,job,**changes):
    return invoke(ctx[1].c,"get_opc_step_receipt",**{**job["binding"],"device_key":KEY,
                  "round":1,"epoch":job["epoch"],**changes})


@pytest.mark.parametrize("step,tool,side,local,registered,reported,delivered",[
    (3,"record_opc_checkpoint","before",False,0,False,False),
    (3,"record_opc_checkpoint","after",True,0,False,False),
    (3,"put_opc_output","after",True,1,False,False),
    (3,"report_opc_step","before",True,2,False,False),
    (3,"report_opc_step","after",True,2,True,False),
    (3,"stop_opc_step","after",True,2,True,False),
    (6,"stop_opc_step","after",True,0,True,True)])
def test_reboot_reads_before_writing_and_completes_only_missing_items(linked,step,tool,side,local,registered,reported,delivered):
    s=linked
    ctx,g=at_step(s,step)
    cfg,client=ctx
    team=Path(cfg["state_dir"])/"state.json"
    before=b'{"schema":1,"jobs":{"team":{"state":"running"}}}'
    team.write_bytes(before)
    job,rid=disconnect(ctx,tool,side)
    folder=Runner(*ctx).root/job["directory"]
    local_result=(folder/"result.json").read_bytes()
    assert job["process"]["stopped"] and job["process"]["exit_code"]==0
    first=receipt(ctx,job)
    assert bool(first["checkpoint"])==local and len(first["files"])==registered
    assert bool(first["receipt"])==reported and bool(facts(s)["deliveries"])==delivered
    assert "text" not in first and "materials" not in first and "result" not in first
    calls=[]
    initial=client.call
    async def remember(name,args):
        calls.append((name,args.get("request_id")))
        return await initial(name,args)
    client.call=remember
    result=tick(ctx)
    new=Runner(*ctx).state["opc"]
    assert result["state"]=="stopped" and result["reconciled"] and new["session"]==job["session"]
    assert new["process"]==job["process"] and (folder/"result.json").read_bytes()==local_result
    assert (folder/"receipt.json").exists() and team.read_bytes()==before
    assert calls[0][0]=="opc_device_heartbeat" and calls[1][0]=="get_opc_step_receipt"
    names=[k for k,_ in calls]
    assert "claim_opc_step" not in names and "list_opc_steps" not in names
    assert names.count("put_opc_output")==len(job["local_files"])-registered
    assert names.count("record_opc_checkpoint")==int(not local)
    assert names.count("report_opc_step")==int(not reported)
    assert names.count("stop_opc_step")==int(tool!="stop_opc_step")
    assert ((tool,rid) in calls)==(side=="before")
    assert facts(s)["attempts"]==step and facts(s)["active"]==0
    assert len(list(Runner(*ctx).root.rglob("input.json")))==step
    with s.factory() as db:
        assert db.scalar(text("SELECT count(*) FROM files"))==(2 if step==3 else 3)
        assert db.scalar(text("SELECT count(*) FROM opc_checkpoints"))==step
    if delivered:
        assert facts(s)["deliveries"]==1 and turn(s)==0
        old=receipt(ctx,new)
        assert not old["decision"] and old["stop"]["delivery"]["id"]==result["delivery"]["id"]
        accepted=review(s,reload_goal(s,g))
        assert accepted["task"]["status"]=="accepted" and facts(s)["deliveries"]==1
        assert receipt(ctx,new)["decision"]=="accept"
    else:
        assert not facts(s)["deliveries"] and current(reload_goal(s,g),"S3")["state"]=="passed"


def test_receipt_is_bound_to_original_machine_round_and_generation(linked):
    s=linked
    ctx,g=at_step(s,1)
    job,_=disconnect(ctx,"report_opc_step","after")
    deny("DEVICE_CONFLICT",receipt,ctx,job,device_key="y"*32)
    for changes in (dict(round=2),dict(generation=9),dict(attempt_id="other"),dict(epoch=99)):
        deny("LEASE_CONFLICT",receipt,ctx,job,**changes)
    proof=receipt(ctx,job)
    assert proof["writable"] and proof["status"]=="reported"
    revoke(s,reload_goal(s,g))
    assert not receipt(ctx,job)["writable"]
    held=tick(ctx)
    assert held["state"]=="held_result" and not facts(s)["active"]
    assert receipt(ctx,job)["receipt"]==proof["receipt"] and not facts(s)["deliveries"]
    assert turn(s)==0 and current(reload_goal(s,g),"S1")["state"]=="held_result"


def test_changed_local_file_or_remote_digest_stops_before_any_supplement(linked):
    s=linked
    ctx,g=at_step(s,3)
    client=ctx[1]
    job,_=disconnect(ctx,"put_opc_output","after")
    path=Runner(*ctx).root/job["directory"]/"outputs"/"rollback.docx"
    old=path.read_bytes()
    path.chmod(0o600)
    path.write_bytes(b"damaged")
    with pytest.raises(RunnerError,match="OPC_FILE"):
        tick(ctx)
    path.write_bytes(old)
    def changed(name,body):
        if name=="get_opc_step_receipt":
            body["files"][0]["sha256"]="0"*64
        return body
    client.reply=changed
    with pytest.raises(RunnerError,match="OPC_RECEIPT"):
        tick(ctx)
    assert client.calls.count("put_opc_output")==1 and facts(s)["active"]==1 and turn(s)==0
    client.reply=None
    assert tick(ctx)["state"]=="stopped" and client.calls.count("put_opc_output")==2



def test_lease_renewal_response_lost_does_not_give_old_version_access(linked):
    from datetime import datetime,timedelta,timezone
    s=linked
    ctx,g=at_step(s,1)
    job,_=disconnect(ctx,"record_opc_checkpoint","before")
    runner=Runner(*ctx)
    runner.state["opc"]["expires_at"]=(datetime.now(timezone.utc)+timedelta(seconds=10)).isoformat()
    runner.save()
    interrupted,rid=disconnect(ctx,"renew_opc_step","after")
    deny("LEASE_CONFLICT",receipt,ctx,job)
    deny("LEASE_CONFLICT",receipt,ctx,job,renewal_request_id="unrelated")
    found=receipt(ctx,job,renewal_request_id=rid)
    assert found["binding"]["lease_version"]==job["binding"]["lease_version"]+1
    assert tick(ctx)["state"]=="stopped" and facts(s)["attempts"]==1
    assert ctx[1].calls.count("renew_opc_step")==1


def test_stale_grant_after_partial_upload_is_read_only_and_cannot_free_slot(linked):
    s=linked
    ctx,g=at_step(s,3)
    job,_=disconnect(ctx,"put_opc_output","after")
    revoke(s,reload_goal(s,g))
    original=receipt(ctx,job)
    ctx[1].calls.clear()
    assert tick(ctx)["state"]=="awaiting_owner"
    assert Runner(*ctx).state["opc"]["state"]=="awaiting_owner"
    assert ctx[1].calls==["opc_device_heartbeat","get_opc_step_receipt"]
    assert not original["writable"] and len(original["files"])==1
    assert facts(s)["active"]==1 and turn(s)==0 and not facts(s)["deliveries"]
    assert (Runner(*ctx).root/job["directory"]/"result.json").exists()


def test_no_process_stop_proof_does_not_run_after_restart_or_switch_machine(linked,monkeypatch):
    from task_center.agent_runner import opc_steps
    from task_center.opc import leases
    s=linked
    ctx,g=at_step(s,1)
    def lost(*args):
        raise ConnectionError("lost before observing process exit")
    monkeypatch.setattr(opc_steps,"run_process",lost)
    with pytest.raises(ConnectionError):
        tick(ctx)
    assert tick(ctx)["state"]=="stop_unknown" and facts(s)["active"]==1
    assert Runner(*ctx).state["opc"]["state"]=="stop_unknown"
    with s.factory() as db:
        db.execute(text("UPDATE task_leases SET expires_at='2002-01-01T00:00:00Z'"))
        db.commit()
    assert leases.expire(s.factory)==1 and turn(s)==0
    assert tick(ctx)["state"]=="stop_unknown" and facts(s)["active"]==1 and facts(s)["attempts"]==1
    assert "stop_opc_step" not in ctx[1].calls


def test_database_connections_reopened_after_ack_and_claim_replay(linked,monkeypatch):
    from task_center.core import database
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    s=linked
    ctx,g=at_step(s,1)
    job,rid=disconnect(ctx,"claim_opc_step","after")
    assert job["state"]=="claiming" and job["claim_id"]==rid
    assert tick(ctx)["state"]=="stopped" and facts(s)["attempts"]==1
    assert turn(s)==1
    saved,_=disconnect(ctx,"report_opc_step","after")
    s.factory.kw["bind"].dispose()
    engine=create_engine(f"sqlite:///{s.root}/api.sqlite3")
    try:
        monkeypatch.setattr(database,"SessionLocal",sessionmaker(engine,expire_on_commit=False))
        result=tick(ctx)
        assert result["code"]=="S2" and result["state"]=="stopped"
        assert result["session"]==saved["session"] and ctx[1].calls.count("report_opc_step")==2
    finally:
        engine.dispose()


def test_cut_between_local_result_and_last_state_save_is_recoverable(linked,monkeypatch):
    from task_center.agent_runner import opc_steps
    s=linked
    ctx,g=at_step(s,1)
    save=opc_steps.atomic_json
    def cut(path,data):
        save(path,data)
        if path.name=="result.json":
            raise ConnectionError("power failure after result atomic rename")
    monkeypatch.setattr(opc_steps,"atomic_json",cut)
    with pytest.raises(ConnectionError):
        tick(ctx)
    old=Runner(*ctx).state["opc"]
    assert tick(ctx)["state"]=="stopped"
    assert Runner(*ctx).state["opc"]["process"]==old["process"]
    assert facts(s)["attempts"]==1 and ctx[1].calls.count("report_opc_step")==1



def test_original_permission_lost_after_report_only_reconciles_stop(linked):
    from task_center.opc import leases
    s=linked
    ctx,g=at_step(s,3)
    job,_=disconnect(ctx,"report_opc_step","after")
    with s.factory() as db:
        db.execute(text("UPDATE task_leases SET expires_at='2002-01-01T00:00:00Z' WHERE active=1"))
        db.commit()
    assert leases.expire(s.factory)==1
    proof=receipt(ctx,job)
    assert proof["status"]=="stop_unknown" and not proof["writable"]
    ctx[1].calls.clear()
    held=tick(ctx)
    assert held["state"]=="held_result" and held["receipt_id"]==proof["receipt"]["id"]
    assert ctx[1].calls==["opc_device_heartbeat","get_opc_step_receipt","stop_opc_step"]
    assert facts(s)["attempts"]==3 and facts(s)["deliveries"]==turn(s)==0


def test_saved_checkpoint_fixes_file_digests_even_when_client_disagrees(linked):
    from test_opc_reports import upload
    from test_opc_leases import change
    s=linked
    ctx,g=at_step(s,3)
    job,_=disconnect(ctx,"put_opc_output","before")
    c=ctx[1].c
    proof=receipt(ctx,job)["checkpoint"]
    data={k:v for k,v in proof.items() if k not in ("id","observed_at")}
    assert change(c,"record_opc_checkpoint",job,**data)["checkpoint"]==proof
    data["local_digest"]="0"*64
    deny("CHECKPOINT_CONFLICT",change,c,"record_opc_checkpoint",job,**data)
    deny("CHECKPOINT_CONFLICT",upload,c,job,"rollback")
    assert not receipt(ctx,job)["files"]
    assert tick(ctx)["state"]=="stopped" and facts(s)["attempts"]==3
