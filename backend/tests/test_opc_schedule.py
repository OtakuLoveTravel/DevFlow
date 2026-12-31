"""设备容量用真实 SQLite 唯一约束，两次扫描和重试时钟均可重放。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
import pytest
from sqlalchemy import select

from opc_samples import OWNER,leased_task
from task_center.core.errors import AppError
from task_center.devices import Device
from task_center.entrypoints.mcp.models import TaskLease
from task_center.models import now
from test_api import api_ctx  # noqa: F401
from test_opc_goals import ok,solo  # noqa: F401
from test_opc_plans import save_plan,reload_goal
from test_opc_manual import operate,endpoint,envelope
from test_opc_events import service_on
from test_opc_grants import authorize,approval,authorized,configure,device,revoke


def stamp():
    return datetime.now(timezone.utc)+timedelta(seconds=5)


def turn(s,at=None):
    from task_center.opc import events,schedule
    at=at or stamp()
    events.consume(s.factory,at=at)
    return schedule.dispatch(s.factory,at=at)


def reservations(s):
    from task_center.opc.models import Reservation
    with s.factory() as db:
        return list(db.scalars(select(Reservation).order_by(Reservation.created_at,Reservation.id)))


def status(s,g):
    return ok(s.web.get(endpoint(g,"queue")))


def fail(s,r,reason,at,*,stopped=True):
    from task_center.opc import schedule
    from task_center.opc.models import Reservation
    with s.factory() as db:
        record=db.get(Reservation,r.id)
        schedule.failure(db,record,reason,at=at,stopped=stopped)
        db.commit()


def test_same_event_concurrent_scanners_take_one_slot_and_revoke_before_claim(solo,monkeypatch):
    from task_center.opc import events,schedule
    s=solo
    g=authorized(s)
    assert turn(s)==0 and not reservations(s)
    service_on(monkeypatch)
    events.consume(s.factory)
    at=stamp()
    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sum(workers.map(lambda _:schedule.dispatch(s.factory,at=at),[1,2]))==1
    r,=reservations(s)
    assert r.code=="S1" and r.status=="reserved" and r.slot_goal==g["id"]
    assert status(s,g)["code"]=="S1" and status(s,g)["attempts"]==0
    assert turn(s)==0 and len(reservations(s))==1
    assert reload_goal(s,g)["task"]["status"]=="todo"
    revoke(s,g)
    assert turn(s)==0 and reservations(s)[0].slot_goal is None
    assert status(s,g)["reason"]=="revoked"


def test_retry_delays_and_attempt_ceiling(solo,monkeypatch):
    s=solo
    g=authorized(s)
    service_on(monkeypatch)
    t=stamp()
    for index,delay in enumerate((30,120,0)):
        assert turn(s,t)==1
        r=reservations(s)[-1]
        assert r.retry_index==index and r.code=="S1"
        fail(s,r,"transient",t)
        assert status(s,g)["attempts"]==index+1
        assert turn(s,t)==0
        if delay:
            assert turn(s,t+timedelta(seconds=delay-1))==0
            t+=timedelta(seconds=delay)
    assert status(s,g)["reason"]=="retry_exhausted"
    assert turn(s,t+timedelta(minutes=3))==0
    assert len(reservations(s))==3


@pytest.mark.parametrize("reason,stop,held", [("permission",True,"permission"),("transient",False,"stop_unknown")])
def test_no_retry_when_stop_uncertain_or_authority_lost(solo,monkeypatch,reason,stop,held):
    s=solo;g=authorized(s);service_on(monkeypatch)
    at=stamp()
    assert turn(s,at)==1
    fail(s,reservations(s)[0],reason,at,stopped=stop)
    assert turn(s,at+timedelta(seconds=150))==0
    assert len(reservations(s))==1 and status(s,g)["reason"]==held
    assert bool(reservations(s)[0].slot_device)==(not stop)


@pytest.mark.parametrize("obstacle,reason", [
    ("offline","offline"),("readonly","workspace"),("limited","budget"),
    ("attempts","attempt_limit"),("team","capacity"),
])
def test_capability_budget_and_same_hardware_team_lease(solo,monkeypatch,obstacle,reason):
    s=solo
    g=authorized(s,**({"max_minutes":1} if obstacle=="limited" else {}))
    service_on(monkeypatch)
    if obstacle=="team":
        from task_center.core import database
        monkeypatch.setattr(database,"SessionLocal",s.factory)
        team,lease,_=leased_task(s.factory,title="禁止披露的团队标题")
    with s.factory() as db:
        d=db.get(Device,"mac")
        if obstacle=="offline":d.last_seen_at="2001-01-01T00:00:00Z"
        if obstacle=="readonly":d.capabilities=["execute","opc_step_v1"]
        if obstacle=="team":
            l=db.get(TaskLease,lease["lease_id"])
            db.add(Device(id="team-device",key_hash=d.key_hash,credential_id=l.credential_id,name="团队设备",
                client="codex",version="old",capabilities=["execute"],enabled=True,last_seen_at=now()))
            original=(l.id,l.version,l.active,l.credential_id)
        if obstacle=="attempts":
            from task_center.opc.models import Attempt
            for i in range(12):
                db.add(Attempt(id="old"+str(i),goal_id=g["id"],plan_id=g["plan"]["id"],code="S3",generation=i+1,
                    mode="auto",state="failed",inputs={},input_digest="past",started_at=now(),updated_at=now()))
        db.commit()
    assert turn(s)==0 and not reservations(s)
    info=status(s,g)
    assert info["reason"]==reason and "禁止披露" not in str(info)
    if obstacle=="team":
        assert team["id"] not in str(info) and lease["lease_id"] not in str(info)
        with s.factory() as db:
            l=db.get(TaskLease,lease["lease_id"])
            assert (l.id,l.version,l.active,l.credential_id)==original


def another(s,ident,*,sources=True,devices=None,**opts):
    # 同一经营者与设备，多笔独立客户。每一笔仍通过实际的计划批准和双重确认。
    c=s.post("/spaces/"+s.space["id"]+"/customers",name="客户"+ident,request_id="customer-"+ident)
    refs=[]
    if sources:
        m=s.material(customer_id=c["id"],request_id="m-"+ident)
        refs=[dict(id=m["id"],version=1,location="第一页")]
    g=s.goal(customer_id=c["id"],materials=refs,request_id="g-"+ident,source_id=ident,
             **{"title":"客户"+ident+"资料",**opts})
    save_plan(s,g,request_id="plan-"+ident)
    def perform(goal,op,**kw):
        return s.post("/goals/"+goal["id"]+"/"+op,**envelope(goal,op+"-"+ident),**kw)
    g=perform(reload_goal(s,g),"publish")
    g=perform(g,"approve-plan",confirmed=True,plan_digest=g["plan"]["fingerprint"])
    from test_opc_grants import offer,fields
    return perform(g,"authorize",**fields(offer(s,g,devices=devices or ["mac"])))


def test_pinning_never_preempts_and_waiting_goal_frees_slot(solo,monkeypatch):
    s=solo;device(s);configure(s)
    base=stamp()
    a=another(s,"甲",sources=False,due_at=(base+timedelta(days=2)).isoformat())
    b=another(s,"乙",due_at=(base+timedelta(days=3)).isoformat())
    c=another(s,"丙",due_at=(base+timedelta(days=7)).isoformat())
    service_on(monkeypatch)
    # 只用同一基准比较截止日。每次在写入事件之后取扫描时间，避免置顶时间晚于扫描。
    assert turn(s)==1
    r=reservations(s)[0]
    assert (r.goal_id,r.code)==(a["id"],"S2")
    assert status(s,b)["reason"]=="capacity"
    c=operate(s,c,"pin",pinned=True)
    assert turn(s)==0 and reservations(s)[0].slot_goal==a["id"]
    assert status(s,c)["pinned"] and status(s,c)["reason"]=="capacity"
    fail(s,r,"permission",stamp())
    assert turn(s)==1
    picked,=(row for row in reservations(s) if row.slot_goal)
    assert picked.goal_id==c["id"]
    fail(s,picked,"permission",stamp())
    assert turn(s)==1
    assert [row.slot_goal for row in reservations(s) if row.slot_goal]==[b["id"]]
    assert all("客户甲" not in str(status(s,x)) for x in (b,c))


@pytest.mark.parametrize("unblock",["withdraw","automation_off","lost_permission"])
def test_team_claim_and_renew_when_machine_becomes_free(solo,monkeypatch,unblock):
    from opc_samples import ADMIN
    from task_center.core import database
    from task_center.devices import key_hash
    from task_center.entrypoints.mcp.service import issue_credential
    from test_devices import register,call,KEY
    from test_mcp import published_task
    s=solo
    monkeypatch.setattr(database,"SessionLocal",s.factory)
    with s.factory() as db:
        token=issue_credential(db,ADMIN,dict(name="团队订阅",user_id="alice",project_ids=["project"],
            scopes=["tasks:read","tasks:create","tasks:write","tasks:claim","results:submit"]))["token"]
    register(token)
    task=published_task(dict(factory=s.factory,token=token,admin=ADMIN,alice=OWNER),title="团队排队样本",
                        project_id="project",owner_team_id="team")
    device(s,key_hash=key_hash(KEY))
    configure(s)
    g=another(s,"工作室")
    service_on(monkeypatch)
    assert turn(s)==1
    params=dict(device_key=KEY,task_id=task["id"],expected_version=task["version"])
    with pytest.raises(AppError) as error:
        call(token,"claim_task",**params)
    assert error.value.code=="DEVICE_BUSY" and "工作室" not in str(error.value)
    if unblock=="withdraw":
        revoke(s,g)
    elif unblock=="automation_off":
        monkeypatch.setenv("TASK_CENTER_OPC_AUTOMATION","0")
    else:
        from task_center.opc import events
        from task_center.opc.models import Goal
        with s.factory() as db:
            db.get(Device,"mac").paused=True
            events.enqueue(db,db.get(Goal,g["id"]),"reconcile","lost")
            db.commit()
        assert turn(s)==0 and not reservations(s)[0].slot_goal
    lease=call(token,"claim_task",**params)
    renewed=call(token,"renew_claim",task_id=task["id"],lease_id=lease["lease_id"],
                 lease_version=lease["lease_version"],lease_seconds=900)
    assert renewed["active"] and renewed["lease_version"]==lease["lease_version"]+1
    service_on(monkeypatch)
    assert turn(s)==0
    assert len(reservations(s))==1 and not reservations(s)[0].slot_goal


def test_appendix_b_owner_supplies_source_while_second_goal_holds_slot(solo,monkeypatch):
    """调度层回放。用已核验的合成 S2 回执隔离执行端，补证走真实换版和授权。"""
    from task_center.integrations import providers
    from task_center.opc import events,schedule
    from task_center.opc.execution import Execution,Run
    from task_center.opc.models import Goal
    from task_center.opc.plans import latest
    s=solo
    monkeypatch.setattr(providers,"stream_provider",lambda *a,**kw:pytest.fail("排队不能请求模型"))
    device(s)
    configure(s)
    service_on(monkeypatch)
    t=stamp()+timedelta(seconds=15)
    a=another(s,"甲",sources=False,due_at=(t+timedelta(days=2)).isoformat())
    b=another(s,"乙",due_at=(t+timedelta(days=3)).isoformat())
    c=another(s,"介绍",sources=False,title="服务介绍",criteria=["说明服务内容"],due_at=(t+timedelta(days=7)).isoformat())
    assert turn(s,t)==1
    with s.factory() as db:
        svc=Execution(db,OWNER)
        with svc._transaction():
            goal=db.get(Goal,a["id"])
            first=schedule.active(db,goal)
            assert first.code=="S2"
            space=svc.require(goal.space_id)
            run=Run(svc,space,goal,svc.task(space,goal),latest(db,goal))
            result=svc.allocate(run,"S2","auto")
            result.result=svc.validate_result(run,"S2",result,dict(summary="通用检查骨架"))
            result.state="passed"
            db.flush()
            first.attempt_id=result.id
            first.started_at=t.isoformat()
            schedule.close(first,"done",t+timedelta(seconds=1))
            events.enqueue(db,goal,"verified",result.id)
    assert turn(s,t+timedelta(seconds=2))==1
    assert status(s,a)["reason"]=="waiting_inputs"
    assert status(s,b)["code"]=="S1" and status(s,c)["reason"]=="capacity"
    a=revoke(s,reload_goal(s,a))
    f=s.material(customer_id=a["customer"]["id"],request_id="supplement")
    a=operate(s,a,"sources",materials=[dict(id=f["id"],version=1,location="第一页")])
    a=authorize(s,approval(s,a))
    assert turn(s,t+timedelta(seconds=3))==0 and status(s,b)["code"]=="S1"
    assert status(s,a)["reason"]=="capacity"
    fail(s,reservations(s)[-1],"permission",t+timedelta(seconds=4))
    assert turn(s,t+timedelta(seconds=5))==1 and status(s,a)["code"]=="S1"
    assert status(s,a)["attempts"]==1 and status(s,c)["reason"]=="capacity"


def test_ties_prioritize_most_dependents_and_enforce_hours_and_step_limit(solo,monkeypatch):
    from task_center.opc import schedule
    from task_center.opc.execution import Execution,Run
    from task_center.opc.models import Goal
    from task_center.opc.plans import latest
    from task_center.opc.grants import current_grant
    from zoneinfo import ZoneInfo
    s=solo
    device(s)
    configure(s)
    service_on(monkeypatch)
    t=stamp()+timedelta(seconds=10)
    due=(t+timedelta(days=3)).isoformat()
    a=another(s,"甲",sources=False,due_at=due)
    b=another(s,"乙",due_at=due)
    assert turn(s,t)==1
    assert status(s,b)["code"]=="S1" and status(s,a)["reason"]=="capacity"
    with s.factory() as db:
        svc=Execution(db,OWNER)
        goal=db.get(Goal,b["id"])
        space=svc.require(goal.space_id)
        grant=current_grant(db,goal)
        run=Run(svc,space,goal,svc.task(space,goal),latest(db,goal))
        # 用独立内存中的计划副本验证边界，不改库内批准版本。
        run.spec={**run.spec,"policy":{**run.spec["policy"],"work_start":"09:00","work_end":"17:00"}}
        local=t.astimezone(ZoneInfo(space.timezone))
        def check(at):
            return schedule.limits(db,space,goal,run,grant,"S1",at)
        assert check(local.replace(hour=8,minute=59))=="outside_hours"
        assert check(local.replace(hour=9,minute=0))==""
        run.nodes={**run.nodes,**{str(n):{} for n in range(3)}}
        assert check(t)=="step_scope"
