"""真实 MCP 服务分发与网页登录，凭证仅在独立 SQLite 里签发。"""
import pytest
from sqlalchemy import select,text

from opc_samples import ADMIN,OWNER
from task_center.core import database
from task_center.core.errors import AppError
from task_center.devices import Device
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.entrypoints.mcp.service import dispatch,issue_credential,tool_visible
from task_center.entrypoints.mcp.tools import TOOL_SCHEMAS
from task_center.models import uid
from test_api import api_ctx  # noqa: F401
from test_opc_goals import API,ok,solo  # noqa: F401
from test_opc_grants import approval,authorize,configure,publish
from test_opc_schedule import service_on,turn

KEY="synthetic-machine-id-only-for-qa-1111"


@pytest.fixture
def linked(solo,monkeypatch):
    monkeypatch.setattr(database,"SessionLocal",solo.factory)
    service_on(monkeypatch)
    return solo


def connection(s,mode="execute",**changes):
    data=dict(request_id=uid(),name="试点专用",mode=mode,confirmed=True,expires_in_days=1,expected_version=s.space["version"])
    return s.post("/spaces/"+s.space["id"]+"/connections",**{**data,**changes})


def invoke(key,tool,**params):
    from task_center.entrypoints.mcp.service import WRITE_TOOLS
    if tool in WRITE_TOOLS:
        params.setdefault("request_id",uid())
    return dispatch(key["token"],tool,params)["data"]


def beat(key,**opts):
    return invoke(key,"opc_device_heartbeat",**{**dict(client="codex",version="1.0.0",protocol="opc_step_v1",
                  device_key=KEY,enabled=True,workspace_ready=True),**opts})


def visible(s,key):
    with s.factory() as db:
        c=db.get(AgentCredential,key["id"])
        return {name for name in TOOL_SCHEMAS if tool_visible(name,c)}


def reserved(s,*,extra=None):
    key=connection(s)
    machine=beat(key)
    configure(s)
    g=authorize(s,approval(s,publish(s)),devices=[machine["id"],*(extra or [])])
    from datetime import datetime,timezone
    assert turn(s,datetime.now(timezone.utc))==1
    found=invoke(key,"list_opc_steps",device_key=KEY)["items"]
    if not extra:
        assert len(found)==1
    return key,g,found[0] if found else None


def deny(code,fn,*args,**kw):
    with pytest.raises(AppError) as ex:
        fn(*args,**kw)
    assert ex.value.code==code,(str(ex.value),ex.value.code)
    return ex.value


def test_grades_cannot_be_combined_or_use_ordinary_team_capabilities(linked):
    s=linked
    read,draft,execute=[connection(s,k) for k in ("read","draft","execute")]
    assert visible(s,read)=={"get_opc_goal"}
    assert visible(s,draft)=={"get_opc_goal","draft_opc_goal"}
    tools=visible(s,execute)
    assert {"get_opc_goal","list_opc_steps","report_opc_step","opc_device_heartbeat"}<=tools
    assert all("opc" in name for name in tools) and "draft_opc_goal" not in tools
    data=dict(source_id="source-one",title="乙方内部合同",customer_id=s.customer["id"],
              due_at="2037-01-01T09:00:00+08:00",request_id="draft-request")
    for key in (read,execute):
        deny("FORBIDDEN",invoke,key,"draft_opc_goal",**data)
    g=invoke(draft,"draft_opc_goal",**data)
    assert invoke(draft,"draft_opc_goal",**data)==g
    deny("IDEMPOTENCY_KEY_REUSED",invoke,draft,"draft_opc_goal",**{**data,"title":"另一单"})
    summary=invoke(read,"get_opc_goal",goal_id=g["goal_id"])
    assert summary["status"]=="draft" and "乙方" not in str(summary) and "materials" not in summary
    deny("FORBIDDEN",beat,draft)
    deny("FORBIDDEN",invoke,execute,"get_task",task_id=g["task_id"])
    deny("FORBIDDEN",invoke,execute,"apply_task_decision",task_id=g["task_id"],action="accept",expected_version=1)
    with s.factory() as db:
        assert db.scalar(text("SELECT count(*) FROM tasks"))==1
        assert not db.scalar(text("SELECT count(*) FROM task_leases"))
        assert not db.scalar(text("SELECT count(*) FROM opc_grants"))
        deny("VALIDATION_ERROR",issue_credential,db,OWNER,dict(name="不能混用",user_id="alice",
             project_ids=["project"],scopes=["tasks:read","opc:read"]))


def test_connection_secret_once_owner_only_revoke_and_no_ordinary_admin_rotation(linked):
    s=linked
    path="/spaces/"+s.space["id"]+"/connections"
    key=connection(s,request_id="same")
    again=connection(s,request_id="same")
    assert "token" not in again and again["id"]==key["id"]
    assert key["token"] not in str(ok(s.web.get(API+path)))
    d=beat(key)
    assert KEY not in str(d)
    assert key["id"] not in str(ok(s.web.get("/api/v1/agent-credentials")))
    s.login("admin")
    assert key["id"] not in str(ok(s.web.get("/api/v1/agent-credentials")))
    assert s.web.get(API+path).status_code==403
    for method,suffix in (("delete",""),("post","/rotate"),("patch","/scopes")):
        options=dict(json=dict(expected_scopes=key["scopes"],scopes=["tasks:read"])) if method=="patch" else {}
        assert getattr(s.web,method)("/api/v1/agent-credentials/"+key["id"]+suffix,**options).status_code in (403,404)
    s.login("alice")
    result=s.post(path+"/"+key["id"]+"/revoke",request_id="end",expected_version=s.space["version"])
    assert not result["active"]
    deny("UNAUTHENTICATED",beat,key)
    with s.factory() as db:
        assert not db.get(Device,d["id"]).enabled


def test_old_unapproved_mismatched_clients_cannot_poll_or_downgrade(linked):
    s=linked
    key,g,meta=reserved(s)
    assert meta["code"]=="S1" and meta["goal_id"]==g["id"]
    assert not any(v in str(meta) for v in ("客户甲","登记表","materials",KEY,"credential"))
    assert "token" not in str(meta)
    other=connection(s)
    beat(other,device_key="z"*36)
    assert not invoke(other,"list_opc_steps",device_key="z"*36)["items"]
    deny("DEVICE_CONFLICT",invoke,key,"list_opc_steps",device_key="z"*36)
    for fields in (dict(client="cursor"),dict(version="0.1"),dict(protocol="old")):
        deny("OPC_CLIENT",beat,key,**fields)
    with s.factory() as db:
        team=issue_credential(db,ADMIN,dict(name="旧插件",user_id="alice",project_ids=["project"],
              scopes=["tasks:read","tasks:write","tasks:claim","results:submit"]))
    assert not any("opc" in t for t in visible(s,team))
    deny("FORBIDDEN",invoke,team,"list_opc_steps",device_key=KEY)
    deny("NOT_FOUND",invoke,team,"claim_task",task_id=g["task"]["id"],expected_version=g["task"]["version"])
    from task_center.devices import list_devices
    with s.factory() as db:
        assert not list_devices(db,OWNER)["devices"]


@pytest.mark.parametrize("problem",["project","role","material","relay","version","pilot","session"])
def test_poll_rechecks_membership_materials_relay_and_server_identity(linked,problem):
    s=linked
    key,g,meta=reserved(s)
    with s.factory() as db:
        c=db.get(AgentCredential,key["id"])
        if problem=="material":
            c.source_file_ids=["other"]
        elif problem=="project":
            c.project_ids=["project"]
        elif problem=="role":
            db.execute(text("UPDATE users SET active=0 WHERE id='alice'"))
        elif problem=="version":
            db.scalar(select(Device).filter_by(credential_id=c.id)).version="other"
        elif problem=="pilot":
            db.execute(text("UPDATE opc_pilots SET enabled=0"))
        elif problem=="session":
            c.created_by="admin"
        else:
            db.execute(text("INSERT INTO codex_relays "
                "(id,intent_digest,task_id,user_id,project_id,credential_id,device_id,version,branch,revision,"
                "sessions,state,max_handoffs,created_at,expires_at) VALUES "
                "('r','test',:t,'alice',:p,:c,'test',1,'master','r','[]','running',0,'2026','2038')"),
                dict(t=g["task"]["id"],p=s.space["project_id"],c=c.id))
        db.commit()
    try:
        assert invoke(key,"list_opc_steps",device_key=KEY)["items"]==[]
    except AppError as exc:
        assert exc.code in ("FORBIDDEN","NOT_FOUND","UNAUTHENTICATED","OPC_DISABLED")
        assert "客户甲" not in str(exc) and g["id"] not in str(exc)
    assert turn(s)==0


@pytest.mark.parametrize("sources,code",[(True,"S1"),(False,"S2")])
def test_input_only_contains_current_step_approved_sources_not_other_orders(linked,sources,code):
    from task_center.opc import protocol
    from task_center.opc.execution import Execution,Run
    from task_center.opc.models import Goal
    from task_center.opc.plans import latest
    from task_center.opc.grants import current_grant
    s=linked
    key=connection(s)
    device=beat(key)
    configure(s)
    unrelated=s.material(name="其他私有原件",content="隔离检查不可见",request_id="other")
    g=authorize(s,approval(s,publish(s,sources=sources)),devices=[device["id"]])
    with s.factory() as db:
        svc=Execution(db,OWNER)
        sp=svc.home()
        goal=db.get(Goal,g["id"])
        grant=current_grant(db,goal)
        d=db.get(Device,device["id"])
        plan=latest(db,goal)
        task=svc.task(sp,goal)
        a=svc.allocate(Run(svc,sp,goal,task,plan),code,"auto")
        db.flush()
        run=Run(svc,sp,goal,task,plan)
        packet=protocol.package(run,grant,a,d)
        assert packet["fresh_session"] and packet["role"]==("checker" if sources else "writer")
        assert packet["code"]==code and packet["attempt_id"]==a.id and packet["directory"].endswith(a.id+"/outputs")
        assert {m["id"] for m in packet["materials"]}=={m["id"] for m in g["materials"]}
        assert "send" in packet["forbidden"] and "final_accept" in packet["forbidden"]
        assert all(x not in str(packet) for x in (unrelated["id"],"隔离检查不可见",KEY,"credential","ai_instructions"))
        if not sources:
            assert not packet["title"] and not packet["materials"] and "客户甲" not in str(packet)
        a.input_digest="0"*64
        deny("ATTEMPT_CHANGED",protocol.package,run,grant,a,d)


def test_selected_materials_must_match_grant_and_heartbeat_is_idempotent(linked):
    from test_opc_grants import offer
    s=linked
    configure(s)
    g=approval(s,publish(s))
    ids=[m["id"] for m in g["materials"]]
    limited=connection(s,material_ids=ids[:1])
    one=beat(limited,request_id="one-beat")
    assert beat(limited,request_id="one-beat")==one
    deny("IDEMPOTENCY_KEY_REUSED",beat,limited,request_id="one-beat",enabled=False)
    key=connection(s,material_ids=ids)
    d=beat(key)
    assert offer(s,g,devices=[d["id"]])["scope"]["devices"]==[d["id"]]
    from test_opc_grants import choices
    from test_opc_manual import endpoint,envelope
    body={**envelope(g,"bad-device"),**choices(devices=[one["id"]])}
    assert s.web.post(endpoint(g,"authorization-preview"),json=body).json()["code"]=="DEVICE_SCOPE"
    g=authorize(s,g,devices=[d["id"]])
    assert turn(s)==1
    assert not invoke(limited,"list_opc_steps",device_key=KEY)["items"]
    assert len(invoke(key,"list_opc_steps",device_key=KEY)["items"])==1
    deny("VALIDATION_ERROR",invoke,key,"report_opc_step",request_id="bad",device_key=KEY,
         goal_id=g["id"],action="accept")
    deny("VALIDATION_ERROR",invoke,key,"get_opc_goal",goal_id=g["id"],space_id="x")
    assert not s.post("/spaces/"+s.space["id"]+"/connections/"+key["id"]+"/revoke",
                      request_id="off",expected_version=1)["active"]
    deny("UNAUTHENTICATED",invoke,key,"list_opc_steps",device_key=KEY)
    assert turn(s)==0


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol",["2025-11-25","2026-07-28"])
async def test_transport_tool_discovery_and_true_scope_rejection(linked,protocol):
    from test_office_plugin_contract import session_for
    s=linked
    key,g,meta=reserved(s)
    async with session_for(key["token"],protocol) as client:
        exported={t.name:t for t in (await client.list_tools()).tools}
        assert set(exported)==visible(s,key)
        ready=await client.call_tool("list_opc_steps",{"device_key":KEY})
        assert ready.structured_content["data"]["items"]==[meta]
        denied=await client.call_tool("get_opc_goal",{"goal_id":"other"})
        assert denied.is_error and denied.structured_content["code"]=="NOT_FOUND"
        assert "客户" not in str(denied)
        bad=await client.call_tool("report_opc_step",{"device_key":KEY,"action":"approve"})
        assert bad.is_error and KEY not in str(bad)
    read=connection(s,"read")
    async with session_for(read["token"],protocol) as client:
        assert [t.name for t in (await client.list_tools()).tools]==["get_opc_goal"]


def test_codex_ordinary_direct_and_relay_do_not_take_personal_goal(linked):
    from task_center.devices import EXECUTE
    from uuid import uuid4
    s=linked
    personal,g,_=reserved(s)
    with s.factory() as db:
        c=issue_credential(db,OWNER,dict(name="DevFlow · codex",user_id="alice",
            scopes=sorted(EXECUTE|{"workbench:execute","workbench:read","workbench:claim"})),
            paired=True,interactive=True,all_projects=True)
    invoke(c,"device_heartbeat",client="codex",name="DevFlow · codex",version="2.1.0",enabled=False,
           capabilities=["workbench"])
    assert "claim_task_direct" in visible(s,c) and "list_opc_steps" not in visible(s,c)
    target=dict(task_id=g["task"]["id"],expected_version=g["task"]["version"])
    deny("NOT_FOUND",invoke,c,"claim_task_direct",**target)
    with pytest.raises(AppError) as exc:
        invoke(c,"create_task_intent",**target,action="authorize_relay",workspace=dict(
            workspace_project_id="project",clean=True,branch="master",commit="a"*40,session_id=str(uuid4())))
    assert exc.value.code in ("NOT_FOUND","FORBIDDEN")
    assert invoke(personal,"list_opc_steps",device_key=KEY)["items"]
    with s.factory() as db:
        assert db.scalar(text("SELECT count(*) FROM codex_relays"))==0
        assert db.scalar(text("SELECT count(*) FROM task_leases"))==0


def test_contract_valid_report_without_a_claim_cannot_mutate_business(linked):
    s=linked
    c,g,meta=reserved(s)
    fields={k:v for k,v in meta.items() if k not in ("code","goal_id")}
    with pytest.raises(AppError) as error:
        invoke(c,"report_opc_step",**fields,device_key=KEY,generation=1,lease_id="missing",
               lease_version=1,attempt_id="missing",result=dict(summary="无运行记录"),files=[])
    assert error.value.code in ("OPC_LEASE_REQUIRED","LEASE_CONFLICT","ATTEMPT_CHANGED","NOT_FOUND")
    with s.factory() as db:
        for table in ("task_leases","opc_attempts","deliveries","opc_outputs"):
            assert db.scalar(text(f"SELECT count(*) FROM {table}"))==0
    assert invoke(c,"list_opc_steps",device_key=KEY)["items"]==[meta]
