"""模型建议不能跳过步骤、扩大材料或创建授权。"""
from copy import deepcopy
import json

import pytest
from sqlalchemy import text

from test_api import api_ctx  # noqa: F401
from test_opc_goals import API, ok, solo  # noqa: F401
from test_opc_plans import prepared,preview,reload_goal,save_plan,save_data
from test_opc_planning import server,inspect,path,decision
from test_opc_roles import change


def respondent(transform=lambda item:None):
    def reply(cfg,p,model,messages,**kw):
        data=json.loads(messages[1]["content"])
        item=data["contract"]
        transform(item)
        yield dict(type="text_delta",text=json.dumps(item,ensure_ascii=False))
        yield dict(type="usage",usage=dict(input_tokens=450, output_tokens=250))
    return reply


def test_simple_single_writer_document_can_be_delivered(solo):
    from test_opc_manual import operate,start,attach,step_action,approve,docx,complete
    from test_opc_delivery import submit,review
    s=solo
    g=s.goal(title="整理会议目录",criteria=["列出会议议题和日期"])
    p=preview(s,g)
    assert [n["id"] for n in p["nodes"]]==["D1","S6"]
    assert p["verification"]["A"][0]["outputs"]==["document"]
    assert p["ready"]==["D1"]
    save_plan(s,g,p)
    g=operate(s,reload_goal(s,g),"publish")
    g=start(s,g,"D1")
    g=attach(s,g,"D1","document",docx("日期 1月5日 议题 服务计划"))
    g=step_action(s,g,"D1","report",summary="已核实首段议题和日期")
    g=approve(s,g,"D1")
    result=review(s,submit(s,complete(s,g,"S6")))
    assert result["task"]["status"]=="accepted"
    assert len(result["submissions"][0]["manifest"]["files"])==1


def test_minimal_candidate_is_bound_and_explicitly_saved_not_started(solo,monkeypatch):
    s=solo
    def adjust(item):
        item["nodes"][3]["requires"].append("S2")
    calls,_=server(s,monkeypatch,respondent(adjust))
    g=prepared(s)
    result=s.post(path(g),**decision(inspect(s,g)))
    assert len(calls)==1 and result["mode"]=="server"
    p=result["proposal"]
    assert p["nodes"][3]["requires"]==["S1","S2"] and p["cost"]["model_calls"]==1
    assert p["authorization_diff"]["added"]==[f"S{i}" for i in range(1,7)]
    assert p["proposal_id"]==result["id"] and not reload_goal(s,g)["plan"]
    save_plan(s,g,p,proposal_id=result["id"])
    current=reload_goal(s,g)
    assert current["plan"]["proposal_id"]==result["id"] and current["task"]["status"]=="draft"
    assert not current["task"]["ai_execution_confirmed"]
    newer=preview(s,current)
    assert "S4" in newer["authorization_diff"]["changed"]
    with s.factory() as db:
        assert not db.scalar(text("SELECT count(*) FROM task_leases"))
        assert not db.scalar(text("SELECT count(*) FROM opc_attempts"))


@pytest.mark.parametrize("bad",["action","source","role","cycle","missing","unknown","event","ready","evidence"])
def test_unusable_model_suggestions_repair_at_most_once(solo,monkeypatch,bad):
    s=solo
    def corrupt(item):
        if bad=="action": item["intent"]="authorize"
        if bad=="source": item["sources"].append("M999")
        if bad=="role": item["nodes"][0]["role"]="admin"
        if bad=="cycle": item["nodes"][0]["requires"]=["S6"]
        if bad=="missing": item["nodes"][4]["criteria"]=[]
        if bad=="unknown": item["tools"]=["send"]
        if bad=="event": item["event"]="E0"
        if bad=="ready": item["ready_candidates"]=["S6"]
        if bad=="evidence": item["nodes"][2]["check"]="trust"
    calls,_=server(s,monkeypatch,respondent(corrupt))
    g=prepared(s)
    def actions():
        with s.factory() as db:
            return db.execute(text("SELECT id, action FROM task_events WHERE task_id=:id ORDER BY id"),
                              {"id":g["task"]["id"]}).all()
    before=actions()
    r=s.post(path(g),**decision(inspect(s,g)))
    assert r["mode"]=="template" and r["status"]=="invalid" and r["calls"]==len(calls)==2
    assert r["errors"] and "proposal" not in r and reload_goal(s,g)==g
    assert s.post(path(g),**decision(inspect(s,g)))==r and len(calls)==2
    from task_center.opc.models import Adjustment, BusinessEvent, Reservation, Grant, Plan
    assert actions()==before
    with s.factory() as db:
        rejected = db.query(Adjustment).filter_by(goal_id=g["id"]).all()
        assert len(rejected)==2 and all(row.source=="model" and row.outcome=="denied" for row in rejected)
        assert sorted(row.details["attempt"] for row in rejected)==[1,2]
        assert all(set(row.details)=={"attempt"} and row.reason in r["errors"] for row in rejected)
        assert not any(db.query(model).filter_by(goal_id=g["id"]).count()
                       for model in (BusinessEvent,Reservation,Grant,Plan))



def test_disagreement_server_derives_transitive_impact_and_repair_succeeds(solo,monkeypatch):
    s=solo
    sequence=[]
    def once(item):
        if not sequence:
            item["nodes"][3]["outputs"]=[]
        sequence.append(1)
    calls,_=server(s,monkeypatch,respondent(once))
    refs=[]
    for i,version in enumerate(("2.1","2.2")):
        row=s.material(name=str(i)+".txt",content="起始版本 "+version,request_id="m"+str(i))
        refs.append(dict(id=row["id"],version=1,location="首段"))
    g=s.goal(materials=refs)
    r=s.post(path(g),**decision(inspect(s,g)))
    assert r["mode"]=="server" and len(calls)==2
    p=r["proposal"]
    assert p["affected"]==["S1","S3","S4","S5","S6"] and p["ready"]==["S2"]
    assert p["gaps"][0]["reason"]=="version_conflict"
    assert p["verification"].keys()==g["criteria_map"].keys()
    assert r["errors"] and p["intent"]=="request_decision"


@pytest.mark.parametrize("drift",["project","owner","revision","provider"])
def test_late_suggestion_never_starts_or_overwrites(solo,monkeypatch,drift):
    s=solo
    def change_during_call(item):
        # 另一个数据库会话在模型请求期间可以正常写入。
        with s.factory() as db:
            if drift=="owner": db.execute(text("UPDATE opc_pilots SET enabled=0"))
            if drift=="revision": db.execute(text("UPDATE opc_goals SET version=version+1"))
            if drift=="project": db.execute(text("UPDATE projects SET status='paused' WHERE id LIKE 'opc:p:%'"))
            if drift=="provider": config["providers"][0]["base_url"]+="/changed"
            db.commit()
    calls,config=server(s,monkeypatch,respondent(change_during_call))
    g=prepared(s)
    result=s.web.post(API+path(g),json=decision(inspect(s,g)))
    if result.status_code==200:
        assert result.json()["status"]=="stale" and "proposal" not in result.json()
    else:
        assert result.status_code==403
    assert len(calls)==1
    with s.factory() as db:
        assert db.scalar(text("SELECT count(*) FROM opc_plans"))==0
        assert db.scalar(text("SELECT status FROM opc_planning_calls"))=="stale"


def test_withdraw_then_save_cannot_replay_valid_proposal(solo,monkeypatch):
    s=solo
    calls,_=server(s,monkeypatch,respondent())
    g=prepared(s)
    info=inspect(s,g)
    result=s.post(path(g),**decision(info))
    p=result["proposal"]
    s.post(path(g),**decision(info,False))
    repeated=s.post(path(g),**decision(info))
    assert repeated["status"]=="withdrawn" and "proposal" not in repeated
    response=s.web.post(API+"/goals/"+g["id"]+"/plans",json=save_data(p,proposal_id=result["id"]))
    assert response.status_code==409 and reload_goal(s,g)==g and len(calls)==1


def test_limited_budget_denies_repair_and_duplicate_json_rejected(solo,monkeypatch):
    s=solo
    def bad(*a,**k):
        yield {"type":"text_delta","text":'{"intent":"send","intent":"propose_plan"}'}
    calls,_=server(s,monkeypatch,bad,planning_tokens=9000)
    g=prepared(s)
    data=inspect(s,g)
    assert data["max_calls"]==1
    result=s.post(path(g),**decision(data))
    assert len(calls)==1 and result["status"]=="invalid" and result["errors"]


def test_consent_cannot_silently_gain_a_second_call(solo, monkeypatch):
    s=solo
    calls,_=server(s,monkeypatch,respondent())
    g=prepared(s)
    change(s,"manager",v=2,planning_tokens=9000)
    info=inspect(s,g)
    assert info["max_calls"]==1
    change(s,"manager",v=3,planning_tokens=24000)
    assert inspect(s,g)["max_calls"]==2
    response=s.web.post(API+path(g),json=decision(info))
    assert response.status_code==409 and not calls
