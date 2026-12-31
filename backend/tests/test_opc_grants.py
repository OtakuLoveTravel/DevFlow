"""批准、主任务个人 AI 确认和本轮范围缺一不可。"""
from datetime import datetime,timedelta,timezone

import pytest
from sqlalchemy import select, text

from opc_samples import OWNER
from task_center.core.errors import AppError
from task_center.core.security import Principal
from task_center.devices import Device
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.models import now, uid
from test_api import api_ctx  # noqa: F401
from test_opc_goals import API,ok,solo  # noqa: F401
from test_opc_manual import current,endpoint,envelope,operate,publish
from test_opc_plans import reload_goal,save_plan,prepared
from test_opc_roles import change


def device(s, key="mac", user="alice", **kw):
    with s.factory() as db:
        credential=AgentCredential(id="opc-cred-"+key,name="合成订阅",user_id=user,created_by=user,token_hash=uid(),
            scopes=["opc:read","opc:execute"],project_ids=[s.space["project_id"]],task_types=["document"])
        db.add(credential)
        db.flush()
        values=dict(id=key,name="试点机 "+key,client="codex",version="1.0.0",key_hash=uid(),
                    credential_id=credential.id,enabled=True,paused=False,mode="automatic",last_seen_at=now(),
                    capabilities=["execute","opc_step_v1","opc_workspace_ready"])
        db.add(Device(**{**values,**kw}))
        db.commit()
    return key


def configure(s,**kw):
    for key in ("checker","writer","reviewer"):
        change(s,key,profile="codex")
    change(s,"manager",profile="codex",work_start="00:00",work_end="23:59",**{"ceiling":"fixed",**kw})


def approval(s,g):
    return operate(s,g,"approve-plan",confirmed=True,plan_digest=g["plan"]["fingerprint"])


def choices(**kw):
    return {**dict(devices=["mac"],level="fixed",max_minutes=120,max_attempts=12,
                   expires_at=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()),**kw}


def offer(s,g,**kw):
    opts=choices(**kw)
    return ok(s.web.post(endpoint(g,"authorization-preview"),
                        json={**envelope(g,"preview"),**opts}))


def fields(preview):
    return dict(**preview["choice"],grant_version=preview["grant_version"],
                fingerprint=preview["fingerprint"],confirm_task=True,confirm_scope=True)


def authorize(s,g,**kw):
    preview=offer(s,g,**kw)
    return operate(s,g,"authorize",**fields(preview))


def authorized(s, **kw):
    device(s)
    configure(s)
    return authorize(s,approval(s,publish(s)),**kw)


def revoke(s,g):
    return operate(s,g,"revoke",grant_version=g["authorization"]["version"],reason="本人收回授权")


def test_publish_approve_authorize_revoke_separate_and_idempotent(solo):
    s=solo
    device(s)
    device(s,"bob","bob")
    device(s,"legacy",capabilities=["execute"])
    configure(s)
    g=prepared(s)
    save_plan(s,g)
    g=reload_goal(s,g)
    assert not g["authorization"]["permitted"]
    operate(s,g,"approve-plan",confirmed=True,plan_digest=g["plan"]["fingerprint"],fail="APPROVAL_STATE")
    g=operate(s,g,"publish")
    assert not g["authorization"]["permitted"] and not g["task"]["ai_execution_confirmed"]
    assert s.web.post(endpoint(g,"authorization-preview"),json={**envelope(g,"preview"),**choices()}).status_code==409
    g=approval(s,g)
    assert g["authorization"]["status"]=="approved" and not g["authorization"]["permitted"]
    assert not g["task"]["ai_execution_confirmed"]
    assert [x["id"] for x in g["authorization"]["devices"]]==["mac"]
    for wrong in (["bob"],["legacy"],["mac","mac"]):
        assert s.web.post(endpoint(g,"authorization-preview"),json={**envelope(g,"bad"),**choices(devices=wrong)}).status_code in (403,404,409,422)
    p=offer(s,g)
    assert len(p["scope"]["materials"])==2 and p["scope"]["tools"]["writer"]==["read_input","write_output"]
    assert p["scope"]["directory"].endswith("outputs") and "send" in p["scope"]["forbidden"]
    assert "cred-mac" not in str(p)
    for field in ("confirm_task","confirm_scope"):
        operate(s,g,"authorize",**{**fields(p),field:False},fail="OWNER_CONFIRMATION")
    pre=g
    g=operate(s,g,"authorize",**fields(p))
    assert g["authorization"]["permitted"] and g["task"]["ai_execution_confirmed"]
    assert not g["execution"]["steps"][0]["actions"]
    altered={**envelope(pre,"authorize"+str(pre["version"])),**fields(p),"max_attempts":7}
    assert s.web.post(endpoint(pre,"authorize"),json=altered).json()["code"]=="IDEMPOTENCY_KEY_REUSED"
    old={**altered,"request_id":"stale"}
    assert s.web.post(endpoint(pre,"authorize"),json=old).json()["code"]=="VERSION_CONFLICT"
    g=revoke(s,g)
    assert not g["task"]["ai_execution_confirmed"] and g["authorization"]["status"]=="revoked"
    assert not g["authorization"]["permitted"] and "start" in current(g,"S1")["actions"]
    with s.factory() as db:
        assert [r[0] for r in db.execute(text("SELECT action FROM opc_grants ORDER BY version"))]==["approved","authorized","revoked"]
        assert db.scalar(text("SELECT count(*) FROM task_leases"))==0


@pytest.mark.parametrize("changed,reason",[
    ("only_task","approval_required"),("only_scope","task_confirmation"),("project","project_paused"),
    ("role","role_disabled"),("expiry","expired"),("time","due"),("device","device_unavailable"),
    ("ceiling","ceiling"),("changed_file","source_changed"),("credential","device_unavailable")
])
def test_effective_grant_rechecked_each_time(solo,changed,reason,monkeypatch):
    from task_center.opc import grants
    s=solo
    g=authorized(s)
    if changed=="role":
        change(s,"writer",v=2,enabled=False)
    elif changed=="ceiling":
        change(s,"manager",v=2,ceiling="suggest")
    elif changed=="expiry":
        monkeypatch.setattr(grants,"utcnow",lambda:datetime.now(timezone.utc)+timedelta(days=3))
    else:
        sql={
            "only_scope":"UPDATE tasks SET ai_confirmations='{}' WHERE project_id LIKE 'opc:p:%'",
            "only_task":"DELETE FROM opc_grants",
            "project":"UPDATE projects SET status='paused' WHERE id LIKE 'opc:p:%'",
            "time":"UPDATE opc_goals SET due_at='2020-01-01T09:00:00+08:00'",
            "device":"UPDATE agent_devices SET enabled=0",
            "changed_file":"UPDATE opc_materials SET content='更改'",
            "credential":"UPDATE agent_credentials SET active=0",
        }
        with s.factory() as db:
            db.execute(text(sql[changed]))
            db.commit()
    data=reload_goal(s,g)["authorization"]
    assert not data["permitted"] and data["reason"]==reason


def test_grant_rollback_prevents_partial_authority_and_rejects_automation(solo,monkeypatch):
    from task_center.opc.grants import Grants
    s=solo
    device(s)
    configure(s)
    g=approval(s,publish(s))
    args=fields(offer(s,g))
    with s.factory() as db:
        for actor in (Principal("alice","member","成员甲",agent_id="cred-mac"),
                      Principal("alice","member","成员甲",delegated_by="cred-mac")):
            with pytest.raises(AppError,match="本人"):
                Grants(db,actor).home()
        db.execute(text("CREATE TRIGGER stop_grant BEFORE INSERT ON opc_grants WHEN NEW.action='authorized' "
                        "BEGIN SELECT RAISE(ABORT,'grant'); END"))
        db.commit()
    operate(s,g,"authorize",**args,fail="OPC_BINDING_CONFLICT")
    after=reload_goal(s,g)
    assert after==g and not after["task"]["ai_execution_confirmed"]


def test_identity_scope_time_and_tampered_options(solo):
    s=solo
    device(s)
    configure(s)
    g=approval(s,publish(s))
    p=offer(s,g)
    operate(s,g,"authorize",**{**fields(p),"fingerprint":"0"*64},fail="PREVIEW_CHANGED")
    operate(s,g,"authorize",**{**fields(p),"max_attempts":11},fail="PREVIEW_CHANGED")
    assert s.web.post(endpoint(g,"authorization-preview"),json={**envelope(g,"past"),**choices(expires_at="2001-01-01T01:00:00Z")}).status_code==409
    s.login("bob")
    assert s.web.post(endpoint(g,"authorize"),json={**envelope(g,"foreign"),**fields(p)}).status_code==403


def test_post_confirmation_failure_rolls_back_task_event_and_grant(solo,monkeypatch):
    from task_center.opc import grants
    s=solo
    device(s)
    configure(s)
    g=approval(s,publish(s))
    args=fields(offer(s,g))
    observed=[]
    def fail(svc,space,goal,task,plan,grant,**kw):
        observed.append(task["ai_execution_confirmed"])
        return "refused"
    with monkeypatch.context() as mp:
        mp.setattr(grants,"permission",fail)
        operate(s,g,"authorize",**args,fail="GRANT_CHANGED")
    assert observed==[True]
    assert reload_goal(s,g)==g
    assert authorize(s,g)["authorization"]["permitted"]


def test_later_ceiling_increase_does_not_upgrade_manual_goal(solo):
    s=solo
    device(s)
    g=publish(s)
    configure(s)
    g=reload_goal(s,g)
    assert g["plan"]["policy"]["ceiling"]=="suggest" and not g["authorization"]["permitted"]
    assert "approve_plan" not in g["allowed_actions"]
    assert not s.web.post(endpoint(g,"authorization-preview"),json={**envelope(g,"x"),**choices()}).is_success


def test_concurrent_clicks_only_one_authority_and_ai_confirmation(solo):
    from concurrent.futures import ThreadPoolExecutor
    from task_center.opc.api import Authorize
    from task_center.opc.grants import Grants
    s=solo
    device(s)
    configure(s)
    g=approval(s,publish(s))
    args=fields(offer(s,g))
    def attempt(i):
        with s.factory() as db:
            try:
                Grants(db,OWNER).authorize(g["id"], Authorize(**envelope(g,"x"+str(i)),**args))
                return "ok"
            except AppError as e:
                return e.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, (1,2)))==["VERSION_CONFLICT","ok"]
    after=reload_goal(s,g)
    assert len(after["authorization"]["history"])==2
    assert len([x for x in after["history"] if x["action"]=="set_ai_execution"])==1
