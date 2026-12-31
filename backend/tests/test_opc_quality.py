"""A06。受控录入错误的回退版本行，再让真实独立复核与执行进程办理。"""
from base64 import b64decode
from copy import deepcopy
from io import BytesIO

from docx import Document
import pytest

from task_center.agent_runner.opc_document import work
from test_api import api_ctx  # noqa: F401
from test_opc_goals import solo  # noqa: F401
from test_opc_autonomy import adjustable
from test_opc_budget import budget,policy
from test_opc_decisions import inbox,team_mail
from test_opc_delivery import review
from test_opc_grants import approval,authorize
from test_opc_leases import stop
from test_opc_manual import current,operate
from test_opc_plans import reload_goal
from test_opc_protocol import linked,deny  # noqa: F401
from test_opc_reports import following,send,upload
from test_opc_resolutions import resolved
from test_opc_runner import tick
from test_opc_schedule import turn,reservations


def sequence(s,ctx,*codes):
    for code in codes:
        assert turn(s)==1
        result=tick(ctx)
        assert result["state"]=="stopped" and result["code"]==code


def wrong_rollback(s,ctx):
    c=ctx[1].c
    a=following(s,c)
    assert a["step"]["code"]=="S3"
    output=work(a["step"])
    content={k:b64decode(v) for k,v in output["files"].items()}
    doc=Document(BytesIO(content["rollback"]))
    line=next(p for p in doc.paragraphs if "计划版本" in p.text)
    line.text="计划版本 2.1 → 2.0 · 已过期的预案"
    stream=BytesIO()
    doc.save(stream)
    content["rollback"]=stream.getvalue()
    files=[upload(c,a,k,raw)["file"] for k,raw in content.items()]
    ack=send(c,a,files,result=output["result"])
    stop(c,a,outcome="completed",receipt_id=ack["receipt"]["id"],files=files,inventory="registered")
    return a


def start_bad(s,monkeypatch,*,approved=True,strict=False,max_attempts=12):
    ctx,d,g=adjustable(s,monkeypatch)
    if strict:
        g=approval(s,policy(s,g,max_micros=1650000))
    g=authorize(s,g,devices=[d],level="bounded",quality_rework=approved,max_attempts=max_attempts)
    sequence(s,ctx,"S1","S2")
    old=wrong_rollback(s,ctx)
    sequence(s,ctx,"S4")
    return ctx,d,g,old


def generations(g):
    return {r["id"]:r["attempt"]["generation"] for r in g["execution"]["steps"] if r["attempt"]}


def test_a06_first_repair_only_s3_then_owner_rejects_source_new_authorization_required(linked,monkeypatch):
    s=linked
    before=team_mail(s)
    ctx,d,g,old=start_bad(s,monkeypatch)
    sequence(s,ctx,"S5")
    g=reload_goal(s,g)
    h,=g["quality"]["history"]
    assert h["mode"]=="auto" and h["affected"]==["S3","S5","S6"] and h["kept"]==["S1","S2","S4"]
    assert h["issue"]["target"]=="S3" and h["issue"]["criterion"]=="B"
    assert h["issue"]["location"]=="版本行" and h["issue"]["expected"]=="计划版本 2.1 → 2.2"
    assert h["issue"]["filename"]=="rollback.docx"
    assert h["issue"]["sha256"] in [f["sha256"] for f in current(g,"S3")["attempt"]["files"]]
    assert not g["decisions"] and not g["submissions"] and g["quality"]["used"]==1
    assert current(g,"S3")["state"]=="returned" and current(g,"S5")["state"]!="passed"
    sequence(s,ctx,"S3","S5","S6")
    first=reload_goal(s,g)
    assert generations(first)==dict(S1=1,S2=1,S3=2,S4=1,S5=2,S6=1)
    assert first["task"]["status"]=="pending_review" and len(first["submissions"])==1
    h=first["quality"]["history"][0]
    assert h["before"]["S3"]["generation"]==1 and h["after"]["S3"]["generation"]==2
    assert h["before"]["S3"]["files"]!=h["after"]["S3"]["files"]
    assert h["before"]["S3"]["call_id"]!=h["after"]["S3"]["call_id"]
    assert h["before"]["S3"]["call_id"] in {x["id"] for x in budget(s,g)["calls"]}
    assert not set(f["id"] for f in h["before"]["S3"]["files"]) & set(f["id"] for f in first["submissions"][0]["manifest"]["files"])
    assert not turn(s)
    g=review(s,first,"reject",["A"])
    assert not turn(s) and g["task"]["id"]==first["task"]["id"]
    event=g["quality"]["history"][0]
    assert event["mode"]=="owner_return" and event["kept"]==["S2"]
    assert event["affected"]==["S1","S3","S4","S5","S6"] and not g["execution"]["manifest"]
    assert not g["authorization"]["permitted"] and not g["task"]["ai_execution_confirmed"]
    assert tick(ctx)["state"]=="idle"
    # 8 次已用，只剩 4 次。禁止以重批的方式重置已用次数。
    g=authorize(s,approval(s,g),devices=[d])
    sequence(s,ctx,"S1","S3","S4","S5")
    assert turn(s)==0 and budget(s,g)["attempts"]==12 and not reload_goal(s,g)["execution"]["manifest"]
    assert len(reload_goal(s,g)["submissions"])==1 and team_mail(s)==before
    from test_opc_grants import revoke
    from test_opc_manual import complete
    from test_opc_delivery import submit
    g=revoke(s,reload_goal(s,g))
    g=complete(s,g,"S6")
    second=submit(s,g)
    assert second["submissions"][0]["round"]==2 and second["submissions"][1]==g["submissions"][0]
    assert len(budget(s,g)["calls"])==12 and len(review(s,second)["submissions"])==2
    assert team_mail(s)==before


def twice(s,monkeypatch):
    ctx,d,g,old=start_bad(s,monkeypatch)
    sequence(s,ctx,"S5")
    wrong_rollback(s,ctx)
    sequence(s,ctx,"S5")
    return ctx,d,reload_goal(s,g)


def test_second_defect_pauses_until_owner_takes_over_and_never_loops(linked,monkeypatch):
    s=linked
    ctx,d,g=twice(s,monkeypatch)
    assert g["quality"]["used"]==1 and g["quality"]["history"][0]["mode"]=="owner"
    assert g["quality"]["history"][0]["reason"]=="quality_limit"
    assert not g["submissions"]
    for _ in range(3):
        assert turn(s)==0 and tick(ctx)["state"]=="idle"
    assert len(reservations(s))==7 and inbox(s)["unread"]==1
    card,=g["decisions"]
    assert card["kind"]=="quality" and card["options"]==["manual","pause"]
    assert card["direct"]==["S3"] and card["indirect"]==["S5","S6"] and not card["ready"]
    g=resolved(s,g,"manual")
    assert not g["task"]["ai_execution_confirmed"] and "start" in current(g,"S3")["actions"]
    assert not inbox(s)["items"] and len(g["quality"]["history"])==2 and not turn(s)


@pytest.mark.parametrize("opts,reason",[({"approved":False},"approval_required"),({"strict":True},"money_limit"),
                                          ({"max_attempts":6},"attempt_limit")])
def test_no_implicit_or_unfunded_quality_retry(linked,monkeypatch,opts,reason):
    s=linked
    ctx,d,g,old=start_bad(s,monkeypatch,**opts)
    sequence(s,ctx,"S5")
    g=reload_goal(s,g)
    assert g["quality"]["history"][0]["reason"]==reason and g["quality"]["used"]==0
    assert not turn(s) and tick(ctx)["state"]=="idle" and len(inbox(s)["items"])==1
    assert len(budget(s,g)["calls"])==5


def test_review_cannot_select_unverified_file_location_or_expected_value(linked,monkeypatch):
    s=linked
    ctx,d,g,old=start_bad(s,monkeypatch)
    c=ctx[1].c
    a=following(s,c)
    result=work(a["step"])["result"]
    for key,value in (("sha256","0"*64),("location","随便一行"),("expected","新增权限"),("kind","reply_draft")):
        fake=deepcopy(result)
        fake["verdicts"]["B"]["issue"][key]=value
        deny("REVIEW_INCOMPLETE",send,c,a,result=fake)
    fake=deepcopy(result)
    fake["verdicts"]["B"]=dict(passed=True,evidence="直接通过")
    deny("REVIEW_INCOMPLETE",send,c,a,result=fake)
    assert not reload_goal(s,g)["quality"]["history"]
    ack=send(c,a,result=result)
    assert ack==send(c,a,result=result)
    assert not reload_goal(s,g)["quality"]["history"] and not turn(s)
    stop(c,a,outcome="completed",receipt_id=ack["receipt"]["id"])
    assert len(reload_goal(s,g)["quality"]["history"])==1
    assert turn(s)==1
    deny("LEASE_CONFLICT",send,c,a,result=result)
    assert len(reload_goal(s,g)["quality"]["history"])==1


def test_new_source_revision_preserves_only_independent_s2(linked,monkeypatch):
    from test_opc_grants import revoke
    s=linked
    ctx,d,g=adjustable(s,monkeypatch)
    g=authorize(s,g,devices=[d])
    sequence(s,ctx,"S1","S2","S3","S4","S5")
    before=reload_goal(s,g)
    g=revoke(s,before)
    new=s.material(name="现场记录.txt",content="第1页 版本 2.0",request_id="new-source")
    g=operate(s,g,"sources",materials=[dict(id=new["id"],version=1,location="第1页")])
    event=g["quality"]["history"][0]
    assert event["affected"]==["S1","S3","S4","S5","S6"] and event["kept"]==["S2"]
    assert current(g,"S2")["state"]=="passed" and current(g,"S1")["state"]=="invalid" and not turn(s)
    g=authorize(s,approval(s,g),devices=[d])
    sequence(s,ctx,"S1","S3","S4","S5","S6")
    g=reload_goal(s,g)
    assert generations(g)==dict(S1=2,S2=1,S3=2,S4=2,S5=2,S6=1)
    assert g["submissions"][0]["manifest"]["versions"]["version_from"]=="2.0"
    assert len(g["submissions"])==1 and g["quality"]["used"]==0


def test_review_invalid_when_a_dependency_digest_changes_without_replacing_attempt(linked,monkeypatch):
    from task_center.opc.models import Attempt
    s=linked
    ctx,d,g=adjustable(s,monkeypatch)
    g=authorize(s,g,devices=[d])
    sequence(s,ctx,"S1","S2","S3","S4","S5")
    prev=reload_goal(s,g)
    assert current(prev,"S5")["state"]=="passed"
    with s.factory() as db:
        a=db.get(Attempt,current(prev,"S3")["attempt"]["id"])
        a.result=dict(a.result,summary="内容与冻结的回执不符")
        db.commit()
    g=reload_goal(s,g)
    assert current(g,"S5")["state"]=="invalid" and current(g,"S6")["state"]=="waiting"
    assert not g["execution"]["manifest"]
    assert not turn(s) and tick(ctx)["state"]=="idle"
    assert not reload_goal(s,g)["submissions"]


def test_approval_does_not_reopen_an_exhausted_quality_round(linked,monkeypatch):
    from test_opc_autonomy import preview
    s=linked
    ctx,d,g=twice(s,monkeypatch)
    g=resolved(s,g,"manual")
    g=approval(s,g)
    r=preview(s,g,devices=[d],level="bounded",quality_rework=True)
    assert r.status_code==409 and r.json()["code"]=="QUALITY_LIMIT"
    assert not turn(s) and tick(ctx)["state"]=="idle"


def test_revoking_a_grant_is_not_an_answer_to_the_quality_question(linked,monkeypatch):
    from test_opc_grants import revoke
    from test_opc_manual import start
    s=linked
    ctx,d,g=twice(s,monkeypatch)
    g=revoke(s,g)
    assert g["decisions"][0]["state"]=="open" and "approve_plan" not in g["allowed_actions"]
    assert not current(g,"S3")["actions"] and not turn(s)
    start(s,g,"S3",fail="STEP_NOT_READY")
    operate(s,g,"approve-plan",confirmed=True,plan_digest=g["plan"]["fingerprint"],fail="APPROVAL_STATE")
    g=resolved(s,g,"manual")
    assert "start" in current(g,"S3")["actions"] and not inbox(s)["items"]


def test_receipt_check_keeps_unrelated_ready_work_but_not_an_invalid_successor(linked,monkeypatch):
    from task_center.opc.models import Attempt
    s=linked
    ctx,d,g=adjustable(s,monkeypatch)
    g=authorize(s,g,devices=[d])
    sequence(s,ctx,"S1","S2")
    previous=reload_goal(s,g)
    with s.factory() as db:
        sketch=db.get(Attempt,current(previous,"S2")["attempt"]["id"])
        sketch.result=dict(sketch.result,summary="不对应原始回执")
        db.commit()
    assert turn(s)==1 and reservations(s)[-1].code=="S4"
    assert tick(ctx)["code"]=="S4"
    assert not turn(s) and not reload_goal(s,g)["submissions"]


def test_c_only_rebuilds_draft_review_and_manifest(linked,monkeypatch):
    from test_opc_manual import docx
    s=linked
    ctx,d,g=adjustable(s,monkeypatch)
    g=authorize(s,g,devices=[d],level="bounded",quality_rework=True)
    sequence(s,ctx,"S1","S2","S3")
    c=ctx[1].c
    draft=following(s,c)
    assert draft["step"]["code"]=="S4"
    wrong=docx("回复草稿。现场尚未实施。拟从 2.1 升级到 2.0，待核对。")
    files=[upload(c,draft,"reply_draft",wrong)["file"]]
    ack=send(c,draft,files)
    stop(c,draft,outcome="completed",receipt_id=ack["receipt"]["id"],files=files,inventory="registered")
    sequence(s,ctx,"S5","S4","S5","S6")
    g=reload_goal(s,g)
    event,=g["quality"]["history"]
    assert event["issue"]["criterion"]=="C" and event["affected"]==["S4","S5","S6"]
    assert event["kept"]==["S1","S2","S3"] and generations(g)==dict(S1=1,S2=1,S3=1,S4=2,S5=2,S6=1)
    assert files[0]["id"] not in {f["id"] for f in g["submissions"][0]["manifest"]["files"]}
    assert len(g["submissions"])==1 and g["task"]["status"]=="pending_review"


def test_fixed_and_disabled_plans_never_opt_into_rework(linked,monkeypatch):
    from test_opc_autonomy import preview
    s=linked
    ctx,d,g=adjustable(s,monkeypatch)
    assert preview(s,g,devices=[d],level="fixed",quality_rework=True).status_code==409
    monkeypatch.delenv("TASK_CENTER_OPC_ADJUSTMENTS")
    assert preview(s,g,devices=[d],level="bounded",quality_rework=True).status_code==409
    assert not turn(s) and not budget(s,g)["calls"]
