"""本人控制只收回当前目标的写入，终态不再唤醒。"""
from datetime import timedelta
import pytest
from sqlalchemy import select, text

from task_center.devices import Device
from task_center.models import User

from test_api import api_ctx  # noqa: F401
from test_opc_goals import solo, ok  # noqa: F401
from test_opc_protocol import linked, reserved, deny  # noqa: F401
from test_opc_leases import facts, change, stop, claim
from test_opc_manual import endpoint, operate, current, start
from test_opc_plans import reload_goal
from test_opc_final import to_step
from test_opc_reports import send
from test_opc_decisions import conflict, inbox, team_mail
from test_opc_delivery import review
from test_opc_schedule import turn, reservations, stamp
from test_opc_recovery import at_step, disconnect, receipt
from test_opc_runner import tick


def control(s,g,action,**kw):
    return operate(s,g,"control",**{"action":action,"confirmed":True,"reason":"本人核对范围",**kw})


def state(s,g):
    return ok(s.web.get(endpoint(g,"control")))


@pytest.mark.parametrize("action,status",[("pause","paused"),("takeover","in_progress"),("cancel","cancelled")])
def test_control_waits_for_same_endpoint_after_disconnect_and_quarantines_old_generation(linked,action,status):
    from task_center.opc import leases
    s=linked
    before=team_mail(s)
    c,g,step=to_step(s,1)
    old=g
    g=control(s,g,action)
    assert g["task"]["status"]=="in_progress" and g["task"]["ai_execution_confirmed"]
    panel=state(s,g)
    assert panel==g["control"] and panel["waiting"] and panel["budget"]["reserved_seconds"]>0
    assert panel["latest"]["state"]=="waiting_stop" and not panel["latest"]["stopped_at"]
    assert all(not n["actions"] for n in g["execution"]["steps"])
    control(s,old,"pause",request_id="other-old",fail="VERSION_CONFLICT")
    control(s,g,"resume",fail="CONTROL_STATE")
    leases.expire(s.factory,at=stamp()+timedelta(days=1))
    assert not turn(s) and facts(s)["active"]==1 and reservations(s)[0].slot_goal==g["id"]
    deny("STOP_REQUIRED",send,c,step)
    deny("STOP_REQUIRED",change,c,"renew_opc_step",step)
    deny("LEASE_CONFLICT",stop,c,step,generation=2)
    deny("STOP_REQUIRED",stop,c,step,stopped=False)
    assert reload_goal(s,g)["version"]==g["version"] and facts(s)["denied"]==4
    proof=stop(c,step,outcome="interrupted",request_id="same-stop")
    assert proof==stop(c,step,outcome="interrupted",request_id="same-stop")
    g=reload_goal(s,g)
    panel=state(s,g)
    assert g["task"]["status"]==status and not g["task"]["ai_execution_confirmed"]
    assert not panel["waiting"] and panel["latest"]["state"]=="applied"
    assert panel["latest"]["stopped_at"]==proof["at"]
    assert panel["latest"]["proof"]["epoch"]==step["epoch"]
    assert not panel["budget"]["reserved_seconds"] and panel["budget"]["pending"]==1
    assert not facts(s)["active"] and not turn(s)
    deny("LEASE_CONFLICT",send,c,step)
    assert reload_goal(s,g)["version"]==g["version"]
    if action=="pause":
        g=control(s,g,"resume")
        assert g["control"]["latest"]["checks"]["plan_version"]==g["plan"]["version"]
        assert not g["task"]["ai_execution_confirmed"] and g["task"]["status"]=="in_progress"
        assert not turn(s)
    if action!="cancel":
        g=start(s,g,"S1")
        deny("LEASE_CONFLICT",send,c,step)
        assert current(reload_goal(s,g),"S1")["attempt"]["generation"]==2
    assert before==team_mail(s)


def test_takeover_preserves_received_evidence_without_passing_it(linked):
    s=linked
    c,g,step=to_step(s,1)
    ack=send(c,step)["receipt"]
    g=control(s,reload_goal(s,g),"takeover")
    deny("STOP_REQUIRED",stop,c,step,outcome="completed",receipt_id=ack["id"])
    assert facts(s)["active"]==1
    stop(c,step,outcome="interrupted",receipt_id=ack["id"])
    g=reload_goal(s,g)
    assert g["control"]["latest"]["proof"]["receipt_id"]==ack["id"]
    assert current(g,"S1")["state"]=="returned" and current(g,"S3")["state"]=="waiting"
    rerun=current(start(s,g,"S1"),"S1")
    assert rerun["history"][0]["result"] and rerun["attempt"]["generation"]==2


@pytest.mark.parametrize("tool,side,received",[("record_opc_checkpoint","before",0),("put_opc_output","after",1)])
def test_only_position_and_stop_after_takeover_no_further_upload(linked,tool,side,received):
    s=linked
    ctx,g=at_step(s,3)
    job,_=disconnect(ctx,tool,side)
    g=control(s,reload_goal(s,g),"takeover")
    assert not receipt(ctx,job)["writable"]
    result=tick(ctx)
    assert result["stopped"] and not facts(s)["active"]
    info=state(s,g)["latest"]["proof"]
    assert info["directory"]==job["directory"]+"/outputs"
    assert len(info["local_files"])==2 and len(info["registered"])==received
    assert len(receipt(ctx,job)["files"])==received
    assert not turn(s) and not facts(s)["deliveries"]
    assert current(reload_goal(s,g),"S3")["actions"]==["start"]


def test_unclaimed_reservation_safe_pause_resume_preserves_due_and_rechecks_roles(linked):
    s=linked
    c,g,m=reserved(s)
    control(s,g,"pause",confirmed=False,fail="OWNER_CONFIRMATION")
    g=control(s,g,"pause")
    assert not g["control"]["waiting"] and not g["control"]["latest"]["stopped_at"]
    assert g["control"]["latest"]["proof"]["source"]=="no_writer"
    assert not reservations(s)[0].slot_goal and not g["control"]["budget"]["reserved_seconds"]
    deny("LEASE_CONFLICT",claim,c,m)
    with s.factory() as db:
        db.execute(text("UPDATE opc_goals SET due_at='2020-01-01T00:00:00+00:00'"))
        db.commit()
    control(s,g,"resume",fail="RESUME_BLOCKED")
    assert reload_goal(s,g)["task"]["status"]=="paused"
    assert not turn(s)


def test_cancel_closes_pending_decisions_delayed_work_and_personal_reminders_only(linked):
    from task_center.opc import events
    from task_center.opc.models import Goal
    s=linked
    before=team_mail(s)
    g=conflict(s)
    assert inbox(s)["unread"]==1
    with s.factory() as db:
        events.enqueue(db,db.get(Goal,g["id"]),"request_decision","late",due=stamp()+timedelta(days=1))
        db.commit()
    g=control(s,g,"cancel")
    assert not inbox(s)["items"] and g["decisions"][0]["state"]=="cancelled"
    events.reconcile(s.factory)
    assert not turn(s,stamp()+timedelta(days=2))
    feed=ok(s.web.get(endpoint(g,"events")))
    assert not feed["pending"] and feed["cursor"]["reason"]=="cancelled" and not feed["cursor"]["ready"]
    assert not state(s,g)["actions"] and before==team_mail(s)
    control(s,g,"resume",fail="CONTROL_STATE")


def test_terminal_review_closes_scheduled_work_even_on_old_heartbeat(linked):
    from task_center.opc import events
    from task_center.opc.models import Goal
    s=linked
    ctx,g=at_step(s,6)
    assert tick(ctx)["delivery"]
    g=review(s,reload_goal(s,g))
    with s.factory() as db:
        goal=db.get(Goal,g["id"])
        device=db.scalar(select(Device).where(Device.credential_id==ctx[1].c["id"]))
        events.device_returned(db,db.get(User,goal.owner_id),device)
        db.commit()
    feed=ok(s.web.get(endpoint(g,"events")))
    assert not feed["pending"] and feed["cursor"]["reason"]=="accepted"
    assert not state(s,g)["actions"] and not turn(s)


def test_lost_claim_response_then_control_stops_without_materials_or_process(linked,monkeypatch):
    from task_center.agent_runner import opc_steps
    from task_center.agent_runner.runner import Runner
    s=linked
    ctx,g=at_step(s,1)
    job,_=disconnect(ctx,"claim_opc_step","after")
    assert job["state"]=="claiming"
    g=control(s,reload_goal(s,g),"pause")
    monkeypatch.setattr(opc_steps,"run_process",lambda *a:pytest.fail("不得启动已经冻结的任务"))
    stopped,_=disconnect(ctx,"stop_opc_step","after")
    assert stopped["state"]=="confirming_empty"
    result=tick(ctx)
    assert result["stopped"] and result["never_started"] and facts(s)["attempts"]==1
    assert not list(Runner(*ctx).root.rglob("input.json"))
    assert reload_goal(s,g)["task"]["status"]=="paused" and not facts(s)["active"] and not turn(s)


def test_control_request_does_not_release_same_hardware_team_job(linked):
    from opc_samples import leased_task
    from task_center.entrypoints.mcp.models import TaskLease
    from task_center.models import now
    s=linked
    c,g,a=to_step(s,1)
    team,lease,_=leased_task(s.factory)
    def evidence():
        with s.factory() as db:
            return [db.execute(text(sql),dict(task=team["id"])).all() for sql in (
                "SELECT * FROM task_leases WHERE task_id=:task","SELECT * FROM tasks WHERE id=:task",
                "SELECT * FROM task_events WHERE task_id=:task ORDER BY id",
                "SELECT * FROM agent_devices WHERE id='team-untouched'")]
    with s.factory() as db:
        d=db.scalar(select(Device).filter_by(credential_id=c["id"]))
        l=db.get(TaskLease,lease["lease_id"])
        db.add(Device(id="team-untouched",key_hash=d.key_hash,credential_id=l.credential_id,name="同机团队",
            client="codex",version="old",capabilities=["execute"],enabled=True,last_seen_at=now()))
        db.commit()
    before=evidence()
    g=control(s,g,"pause")
    g=control(s,g,"cancel")
    assert g["control"]["history"][1]["state"]=="superseded" and facts(s)["active"]==2
    stop(c,a,outcome="interrupted")
    assert reload_goal(s,g)["task"]["status"]=="cancelled"
    assert evidence()==before and facts(s)["active"]==1 and not turn(s)


def test_disabled_role_stops_resume_and_manual_in_progress_keeps_original_attempt(solo):
    from test_opc_manual import publish
    from test_opc_roles import change as revise
    s=solo
    g=start(s,publish(s),"S1")
    original=current(g,"S1")["attempt"]
    g=control(s,g,"pause")
    assert current(g,"S1")["actions"]==[]
    revise(s,"checker",enabled=False)
    control(s,g,"resume",fail="RESUME_BLOCKED")
    assert len(state(s,g)["history"])==1
    revise(s,"checker",enabled=True,v=2)
    g=control(s,g,"resume")
    assert g["task"]["status"]=="in_progress" and current(g,"S1")["attempt"]==original
    assert current(g,"S1")["actions"]==["report","return"] and not g["task"]["ai_execution_confirmed"]


@pytest.mark.parametrize("identity",[{"agent_id":"opc-device"},{"delegated_by":"admin"}])
def test_machine_and_delegate_cannot_issue_control_or_access_proof(solo,identity):
    from task_center.core.errors import AppError
    from task_center.core.security import Principal
    from task_center.opc.api import ControlRequest
    from task_center.opc.controls import Controls
    from test_opc_manual import envelope,publish
    s=solo
    g=publish(s)
    data=ControlRequest(**envelope(g,"restricted"),confirmed=True,action="cancel",reason="越权测试")
    with s.factory() as db:
        svc=Controls(db,Principal("alice","member","经营者",**identity))
        for method,args in ((svc.control,(g["id"],data)),(svc.status,(g["id"],))):
            with pytest.raises(AppError) as error:
                method(*args)
            assert error.value.status in (403,404)
        assert not db.scalar(text("SELECT count(*) FROM opc_controls"))
    assert reload_goal(s,g)==g


def test_wrong_local_inventory_cannot_freeze_out_old_writer_or_fake_stop(linked):
    s=linked
    ctx,g=at_step(s,3)
    job,_=disconnect(ctx,"put_opc_output","after")
    g=control(s,reload_goal(s,g),"cancel")
    saved=receipt(ctx,job)
    ref,=state(s,g)["latest"]["proof"]["registered"]
    assert ref==saved["files"][0]
    from hashlib import sha256
    download=s.web.get(endpoint(g,"files/"+ref["id"]))
    assert download.is_success and sha256(download.content).hexdigest()==ref["sha256"]
    for fields in ({},{"checkpoint_id":"old"}):
        deny("INVENTORY_REQUIRED",stop,ctx[1].c,job,outcome="interrupted",
             inventory="registered",files=saved["files"],**fields)
    assert state(s,g)["waiting"] and facts(s)["active"]==1 and not turn(s)
    assert tick(ctx)["stopped"] and not facts(s)["active"]
    assert reload_goal(s,g)["task"]["status"]=="cancelled"
    assert sha256(s.web.get(endpoint(g,"files/"+ref["id"])).content).hexdigest()==ref["sha256"]


def test_cancelled_submission_cannot_be_reviewed_by_replay(linked):
    s=linked
    ctx,g=at_step(s,6)
    assert tick(ctx)["delivery"]
    g=control(s,reload_goal(s,g),"cancel")
    assert g["task"]["status"]=="cancelled" and g["submissions"][0]["decision"] is None
    assert not set(g["allowed_actions"]) & {"review","submit","authorize"}
    review(s,g,fail="SUBMISSION_STATE")
    assert not reload_goal(s,g)["submissions"][0]["decision"]
    assert state(s,g)["latest"]["action"]=="cancel" and not turn(s)


def test_no_process_proof_keeps_target_locked_even_if_owner_asks_to_end(linked,monkeypatch):
    from task_center.agent_runner import opc_steps
    from task_center.opc import leases
    s=linked
    ctx,g=at_step(s,1)
    def lost(*args):
        raise ConnectionError("未能观察到进程退出")
    monkeypatch.setattr(opc_steps,"run_process",lost)
    with pytest.raises(ConnectionError):
        tick(ctx)
    g=control(s,reload_goal(s,g),"cancel")
    leases.expire(s.factory,at=stamp()+timedelta(days=1))
    assert tick(ctx)["state"]=="stop_unknown" and facts(s)["active"]==1
    assert not state(s,g)["actions"] and state(s,g)["waiting"] and not turn(s)
    assert "stop_opc_step" not in ctx[1].calls
    start(s,g,"S2",fail="STOP_REQUIRED")
    assert reservations(s)[0].slot_goal==g["id"] and state(s,g)["budget"]["reserved_seconds"]>0


def test_two_owner_controls_on_one_version_never_apply_both(linked):
    from concurrent.futures import ThreadPoolExecutor
    from opc_samples import OWNER
    from task_center.core.errors import AppError
    from task_center.opc.api import ControlRequest
    from task_center.opc.controls import Controls
    from test_opc_manual import envelope
    s=linked
    c,g,a=to_step(s,1)
    def issue(action):
        with s.factory() as db:
            try:
                cmd=ControlRequest(**envelope(g,action),confirmed=True,action=action,reason="核对同版本")
                return Controls(db,OWNER).control(g["id"],cmd)["control"]["latest"]["action"]
            except AppError as exc:
                return exc.code
    with ThreadPoolExecutor(2) as workers:
        applied=list(workers.map(issue,["pause","takeover"]))
    assert applied.count("VERSION_CONFLICT")==1 and len(state(s,g)["history"])==1
    stop(c,a,outcome="interrupted")
    after=reload_goal(s,g)
    assert after["task"]["status"]==("paused" if "pause" in applied else "in_progress")
    assert not facts(s)["active"] and not turn(s)
