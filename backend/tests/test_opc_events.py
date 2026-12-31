"""独立数据库中的事务、乱序、重复投递、心跳与进程重启回放。"""
from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import text

from opc_samples import OWNER
from test_api import api_ctx  # noqa: F401
from test_opc_goals import API,ok,solo  # noqa: F401
from test_opc_grants import authorized,approval,authorize,configure,device,fields,offer,revoke
from test_opc_manual import endpoint,operate,publish
from test_opc_plans import prepared,reload_goal
from test_opc_planning import decision,inspect,path,server


def service_on(mp):
    mp.setenv("TASK_CENTER_OPC_AUTOMATION","1")
    mp.delenv("TASK_CENTER_DISABLE_SCHEDULER", raising=False)


def feed(s,g):
    return ok(s.web.get(endpoint(g,"events")))


def test_scheduler_off_pending_readable_then_triple_delivery_only_once(solo,monkeypatch):
    from task_center.opc import events
    from task_center.opc.models import Goal
    from task_center.integrations import providers
    s=solo
    g=authorized(s)
    data=feed(s,g)
    assert data["disabled"] and data["pending"]>=1
    assert events.consume(s.factory)==0
    assert feed(s,g)==data
    monkeypatch.setattr(providers,"stream_provider",lambda *a,**kw:pytest.fail("心跳不能规划"))
    service_on(monkeypatch)
    with s.factory() as db:
        goal=db.get(Goal,g["id"])
        facts=[events.enqueue(db,goal,"retry_due","test-1") for _ in range(3)]
        assert len({f.id for f in facts})==1
        db.commit()
    assert events.consume(s.factory)==1
    before=feed(s,g)
    assert before["pending"]==0 and before["cursor"]["state"]=="ready"
    assert before["cursor"]["ready"]==["S1","S2"]
    assert sum(i["result"]=="applied" for i in before["events"])==1
    assert len({i["sequence"] for i in before["events"]})==len(before["events"])
    for _ in range(3):
        assert events.consume(s.factory)==0
    assert feed(s,g)==before
    s.login("bob")
    assert s.web.get(endpoint(g,"events")).status_code==403


def test_event_insert_failure_rolls_back_both_grants_and_receipt(solo):
    s=solo
    device(s)
    configure(s)
    g=approval(s,publish(s))
    args=fields(offer(s,g))
    with s.factory() as db:
        db.execute(text("CREATE TRIGGER stop_event BEFORE INSERT ON opc_events WHEN NEW.kind='authorize' "
                        "BEGIN SELECT RAISE(ABORT,'event'); END"))
        db.commit()
    operate(s,g,"authorize",**args,fail="OPC_BINDING_CONFLICT")
    assert reload_goal(s,g)==g
    with s.factory() as db:
        db.execute(text("DROP TRIGGER stop_event"))
        db.commit()
    assert operate(s,g,"authorize",**args)["authorization"]["permitted"]


def test_future_and_out_of_order_cannot_resurrect_revoked_plan(solo,monkeypatch):
    from task_center.opc import events
    from task_center.opc.models import Goal
    s=solo
    g=authorized(s)
    service_on(monkeypatch)
    at=datetime.now(timezone.utc)+timedelta(seconds=5)
    with s.factory() as db:
        events.enqueue(db,db.get(Goal,g["id"]),"retry_due","tomorrow",due=at+timedelta(seconds=30))
        db.commit()
    events.consume(s.factory,at=at)
    assert feed(s,g)["pending"]==1
    g=revoke(s,g)
    events.consume(s.factory,at=at+timedelta(seconds=1))
    stopped=feed(s,g)["cursor"]
    assert stopped["state"]=="held" and stopped["reason"]=="revoked"
    assert events.consume(s.factory,at=at+timedelta(seconds=31))==0
    assert feed(s,g)["cursor"]==stopped and feed(s,g)["pending"]==0


def test_restart_verifies_active_lease_and_records_proof_even_if_expired(solo,monkeypatch):
    from task_center.opc import events
    from task_center.entrypoints.mcp.models import TaskLease
    s=solo
    g=authorized(s)
    service_on(monkeypatch)
    events.consume(s.factory)
    with s.factory() as db:
        db.execute(TaskLease.__table__.insert().values(id="existing",task_id=g["task"]["id"],
            assignee_id="alice",credential_id="opc-cred-mac",version=7,active=True,expires_at="2001-01-01T00:00:00Z"))
        db.commit()
    events.reconcile(s.factory)
    assert events.consume(s.factory)==1
    a=feed(s,g)
    assert a["cursor"]["state"]=="held" and a["cursor"]["reason"]=="stop_unknown"
    assert a["cursor"]["proof"]["lease_version"]==7 and not a["cursor"]["ready"]
    assert "opc-cred-mac" not in str(a)
    events.reconcile(s.factory)
    assert events.consume(s.factory)==0
    assert feed(s,g)==a


def test_real_heartbeat_only_recovery_causes_single_event(solo,monkeypatch):
    from task_center.opc import events
    from task_center.devices import Device,heartbeat,key_hash,EXECUTE
    from task_center.entrypoints.mcp.models import AgentCredential
    s=solo
    g=authorized(s)
    service_on(monkeypatch)
    with s.factory() as db:
        d=db.get(Device,"mac")
        c=db.get(AgentCredential,d.credential_id)
        c.scopes=[*c.scopes,*sorted(EXECUTE)]
        d.last_seen_at="2001-01-01T00:00:00Z"
        d.key_hash=key_hash("local-sample")
        db.commit()
        for _ in range(3):
            heartbeat(db,OWNER,c,dict(device_key="local-sample",enabled=True,client=d.client,
                                       name=d.name,capabilities=d.capabilities,version=d.version))
            db.commit()
    assert len([e for e in feed(s,g)["events"] if e["kind"]=="device_returned"])==1


def test_team_tick_isolated_from_consumer_failure(monkeypatch):
    from task_center import extended,material_policy
    from task_center.opc import events
    calls=[]
    for name in ("_process_subscriptions","_process_export_jobs","process_outbox"):
        monkeypatch.setattr(extended,name,lambda *args,name=name:calls.append(name))
    monkeypatch.setattr(material_policy,"expire_due",lambda db:calls.append("expire"))
    monkeypatch.setattr(extended.retention,"run_due",lambda db:calls.append("retain"))
    def fail(*args,**kw):
        calls.append("opc")
        raise RuntimeError("injected")
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED","1")
    service_on(monkeypatch)
    monkeypatch.setattr(events,"cycle",fail)
    for _ in range(2):
        extended.scheduler_tick()
    assert calls==["_process_subscriptions","_process_export_jobs","process_outbox","expire","retain","opc"]*2


def test_team_action_completes_during_slow_model_io(solo,monkeypatch):
    from task_center.services import TaskService
    from test_opc_proposals import respondent
    s=solo
    observed=[]
    def handle(item):
        with s.factory() as db:
            task=TaskService(db,OWNER).create_task(dict(title="团队演练",type="document",project_id="project",
                owner_team_id="team",assignee_id="alice",acceptor_id="admin"))
            observed.append(task["status"])
    calls,_=server(s,monkeypatch,respondent(handle))
    g=prepared(s)
    r=s.post(path(g),**decision(inspect(s,g)))
    assert observed==["draft"] and r["mode"]=="server" and len(calls)==1


def test_interrupted_consumption_retains_pending_and_restarts_once(solo,monkeypatch):
    from task_center.opc import events
    s=solo
    g=authorized(s)
    service_on(monkeypatch)
    original=feed(s,g)
    with s.factory() as db:
        db.execute(text("CREATE TRIGGER crash_cursor BEFORE INSERT ON opc_cursors "
                        "BEGIN SELECT RAISE(ABORT,'step'); END"))
        db.commit()
    assert events.consume(s.factory)==0
    assert feed(s,g)==original
    with s.factory() as db:
        db.execute(text("DROP TRIGGER crash_cursor"))
        db.commit()
    events.reconcile(s.factory)
    assert events.consume(s.factory)==1
    assert events.consume(s.factory)==0 and feed(s,g)["cursor"]["sequence"]==3


def test_step_source_revision_review_and_receipt_events_share_order(solo,monkeypatch):
    from test_opc_delivery import manifest,submit,review
    from task_center.opc import events
    s=solo
    first=submit(s,manifest(s))
    service_on(monkeypatch)
    assert events.consume(s.factory)==1
    before=feed(s,first)
    assert before["cursor"]["reason"]=="pending_review"
    assert before["cursor"]["proof"]["delivery_version"]==1
    assert before["cursor"]["proof"]["outputs"]==3
    g=review(s,first,"reject",["A"])
    m=s.material(request_id="revision",content="第 1 页 版本 2.0")
    g=operate(s,g,"sources",materials=[dict(id=m["id"],version=2,location="第1页")])
    assert g["plan"]["version"]==2
    assert events.consume(s.factory)==1
    data=feed(s,g)
    assert [e["kind"] for e in data["events"][:3]]==["sources","review","submit"]
    assert any(e["kind"]=="report:S3" for e in data["events"])
    assert data["cursor"]["reason"]=="approval_required"
    assert data["cursor"]["proof"]["decision"]=="reject"
