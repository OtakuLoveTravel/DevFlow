"""G17 六个步骤，预演不产生执行与授权，保存时重建并固定快照。"""
from copy import deepcopy
import pytest
from sqlalchemy import text

from test_api import api_ctx  # noqa: F401
from test_opc_goals import API, ok, solo  # noqa: F401
from test_opc_roles import change

EDGES={"S1":[],"S2":[],"S3":["S1","S2"],"S4":["S1"],"S5":["S3","S4"],"S6":["S5"]}


def prepared(s, sources=True, **kw):
    refs=[]
    if sources:
        for i,name in enumerate(("登记表.txt","实施记录.txt")):
            f=s.material(request_id="source"+str(i), name=name, content=name+" 第1页 版本2.1")
            refs.append(dict(id=f["id"],version=1,location="第1页"))
    return s.goal(materials=refs,**kw)


def preview(s,g,**kw):
    return s.post("/goals/"+g["id"]+"/preview",expected_version=g["version"],**kw)


def save_data(p,**kw):
    return {**dict(expected_version=p["goal_version"],previous_version=p["previous_version"],
                   fingerprint=p["fingerprint"],nodes=p["nodes"],reason="本人确认流程",request_id="plan-"+str(p["goal_version"])),**kw}


def save_plan(s,g,p=None,**kw):
    return s.post("/goals/"+g["id"]+"/plans",**save_data(p or preview(s,g),**kw))


def reload_goal(s,g):
    return ok(s.web.get(API+"/goals/"+g["id"]))


def test_repeat_preview_is_readonly_plan_pins_source_roles_and_history(solo,monkeypatch):
    from task_center.integrations import providers
    monkeypatch.setattr(providers,"stream_provider",lambda *a,**kw:pytest.fail("规则预演不能调用模型"))
    s=solo
    g=prepared(s)
    def census():
        with s.factory() as db:
            tables=db.scalars(text("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"))
            return {name:db.scalar(text(f'SELECT count(*) FROM "{name}"')) for name in tables}
    before=census()
    p=preview(s,g)
    assert p==preview(s,g) and census()==before
    assert {n["id"]:n["requires"] for n in p["nodes"]}==EDGES
    assert {i for n in p["nodes"] for i in n["criteria"]}=={"A","B","C"}
    assert all(n["type"]=="document" and n["outputs"] and n["on_failure"] for n in p["nodes"])
    assert len(p["materials"])==2 and p["roles"]["reviewer"]["fresh_session"]
    assert p["forbidden"] and not p["gaps"] and p["cost"]["model_calls"]==0
    plan=save_plan(s,g,p)
    assert plan["version"]==1 and plan["role_versions"]["writer"]==1
    after=census()
    assert {k for k,v in after.items() if before[k]!=v}=={"opc_plans","opc_steps","opc_receipts"}
    assert (after["opc_plans"],after["opc_steps"])==(1,6)
    # 0068 只在重放已验证的写请求时计数。首次保存和任意次预演不得增加此记录。
    assert after["opc_replay_counts"]==0
    assert plan==save_plan(s,g,p)
    assert census()=={**after,"opc_replay_counts":1}
    with s.factory() as db:
        assert db.execute(text("SELECT goal_id,operation,count FROM opc_replay_counts")).all()==[(g["id"],"plan",1)]
    g2=reload_goal(s,g)
    assert g2["version"]==2 and g2["task"]["status"]=="draft" and g2["plan"]["id"]==plan["id"]
    change(s,"writer",skill_version=2)
    s.material(request_id="again",name="登记表.txt",content="2.3")
    p2=preview(s,g2)
    assert p2["materials"]==p["materials"]
    assert "writer" in str(p2["changes"])
    updated=save_plan(s,g2,p2)
    assert updated["version"]==2 and updated["previous_id"]==plan["id"]
    history=ok(s.web.get(API+"/goals/"+g["id"]+"/plans"))["items"]
    assert history==[updated,plan] and history[1]["roles"]["writer"]["skill_version"]==1
    assert all(word not in str(plan) for word in ("git push","部署","提交代码","开发任务"))
    s.login("bob")
    assert s.web.get(API+"/goals/"+g["id"]+"/plans").status_code==403


@pytest.mark.parametrize("ident,changes,code",[
    ("S1",{"requires":["S6"]},"PLAN_CYCLE"),
    ("S3",{"requires":["S1","S9"]},"PLAN_DEPENDENCY"),
    ("S3",{"requires":["S1"]},"PLAN_DEPENDENCY"),
    ("S6",{"requires":[]},"PLAN_UNREACHABLE"),
    ("S3",{"outputs":["checklist"]},"PLAN_OUTPUT"),
    ("S4",{"criteria":[]},"PLAN_CRITERIA"),
    ("S1",{"materials":["other-customer"]},"PLAN_MATERIAL"),
    ("S4",{"condition":"unknown"},"PLAN_CONDITION"),
    ("S5",{"role":"writer"},"PLAN_ROLE"),
    ("S1",{"type":"development"},"PLAN_TYPE"),
    ("S2",{"tools":["publish"]},"PLAN_FIELD"),
])
def test_invalid_graph_explains_blocker(solo,ident,changes,code):
    s=solo
    g=prepared(s)
    nodes=deepcopy(preview(s,g)["nodes"])
    next(n for n in nodes if n["id"]==ident).update(changes)
    result=s.web.post(API+"/goals/"+g["id"]+"/preview",json=dict(expected_version=1,nodes=nodes))
    assert result.status_code in (400,403,409,422) and result.json()["code"]==code, result.text
    assert result.json()["message"] and not reload_goal(s,g)["plan"]


def test_stale_or_modified_graph_never_saved_and_one_independent_branch(solo):
    s=solo;g=prepared(s,sources=False)
    p=preview(s,g)
    assert p["gaps"][0]["step"]=="S1" and p["ready"]==["S2"]
    path=API+"/goals/"+g["id"]+"/plans"
    assert s.web.post(path,json=save_data(p,fingerprint="0"*64)).json()["code"]=="PREVIEW_CHANGED"
    change(s,"checker",limit_minutes=16)
    assert s.web.post(path,json=save_data(p)).json()["code"]=="PREVIEW_CHANGED"
    change(s,"checker",v=2,limit_minutes=10)
    assert s.web.post(path,json=save_data(p)).json()["code"]=="PLAN_LIMIT"
    save_plan(s,g)
    assert s.web.post(path,json=save_data(p,request_id="new")).json()["code"]=="VERSION_CONFLICT"
    change(s,"checker",v=3,enabled=False)
    result=s.web.post(path[:-5]+"preview",json=dict(expected_version=2))
    assert result.json()["code"]=="ROLE_DISABLED"
