"""单人真任务、真附件、无模型的 G17 执行。"""
from io import BytesIO
import json

from docx import Document
from sqlalchemy import text

from test_api import api_ctx  # noqa: F401
from test_opc_goals import API, ok, solo  # noqa: F401
from test_opc_plans import prepared, reload_goal, save_plan


def docx(content):
    doc=Document()
    doc.add_heading("客户升级资料", 0)
    doc.add_paragraph(content)
    stream=BytesIO()
    doc.save(stream)
    return stream.getvalue()


def envelope(g, rid):
    return dict(expected_version=g["version"], task_version=g["task"]["version"],
                plan_version=g["plan"]["version"], request_id=rid)


def endpoint(g, action):
    return API+"/goals/"+g["id"]+"/"+action


def current(g,code):
    return next(n for n in g["execution"]["steps"] if n["id"]==code)


def operate(s,g,op,*,fail=None,**data):
    payload={**envelope(g,op.replace("/","-")+str(g["version"])),**data}
    path=endpoint(g,op)
    res=s.web.post(path,json=payload)
    if fail:
        assert res.status_code in (400,403,404,409,422) and res.json()["code"]==fail,res.text[:400]
        return g
    row=ok(res)
    again=ok(s.web.post(path,json=payload))
    assert row==again
    assert row["version"]==g["version"]+1
    return row


def publish(s, sources=True, **kw):
    g=prepared(s,sources,**kw)
    save_plan(s,g)
    g=reload_goal(s,g)
    assert g["task"]["status"]=="draft" and "publish" in g["allowed_actions"]
    return operate(s,g,"publish")


def start(s,g,code,**kw):
    return operate(s,g,"steps/"+code+"/start",**kw)


def attach(s,g,code,kind,body,*,fail=None,**changes):
    node=current(g,code)
    payload={**envelope(g,"file"+str(g["version"])), "attempt_id":node["attempt"]["id"],
             "customer_id":g["customer"]["id"], "kind":kind, **changes}
    def put():
        return s.web.post(endpoint(g,"steps/"+code+"/files"), data={"meta":json.dumps(payload)},
                          files={"file":(kind+".docx",body)})
    result=put()
    if fail:
        assert result.status_code in (400,403,404,409,422) and result.json()["code"]==fail,result.text[:300]
        return g
    row=ok(result)
    assert ok(put())==row
    return row


def step_action(s,g,code,op,*,fail=None,**changes):
    a=current(g,code)["attempt"]
    return operate(s,g,"steps/"+code+"/"+op,fail=fail,
                   **{**dict(attempt_id=a["id"],input_digest=a["input_digest"]),**changes})


def report(s,g,code,*,note=None,**kw):
    results={
        "S1":dict(summary="登记表第1页与实施记录一致",version_from="2.1",version_to="2.2"),
        "S2":dict(summary="先检查环境、核对备份，再检查升级结果，异常时恢复备份。"),
        "S3":dict(summary="升级表与回退说明配套"),
        "S4":dict(summary="只保留草稿"),
        "S5":dict(summary="已按三个条目核对",verdicts={key:dict(passed=True,evidence="对应文件第1段") for key in g["criteria_map"]})
    }
    payload=results[code]
    if note:payload["summary"]=note
    return step_action(s,g,code,"report",**{**payload,**kw})


def approve(s,g,code,**kw):
    return step_action(s,g,code,"verify",decision="pass",opinion="本人已核对本次材料和输出",**kw)


def complete(s,g,code,mark=""):
    g=start(s,g,code)
    if code=="S6":
        return g
    if code=="S3":
        g=attach(s,g,code,"checklist",docx("从 2.1 升级到 2.2，先备份并验证。"+mark))
        g=attach(s,g,code,"rollback",docx("异常时从 2.2 恢复到 2.1，核对备份。"+mark))
    if code=="S4":
        g=attach(s,g,code,"reply_draft",docx("回复草稿，尚未实施。计划将 2.1 升级到 2.2，不对外发送。"+mark))
    g=report(s,g,code)
    assert current(g,code)["state"]=="reported"
    return approve(s,g,code)


def manifest(s):
    g=publish(s)
    for code in ("S1","S2","S3","S4","S5","S6"):
        g=complete(s,g,code)
    return g


def test_document_run_without_devices_roundtrip_and_no_team_effects(solo):
    s=solo
    g=publish(s)
    assert g["task"]["status"]=="todo" and g["execution"]["state"]=="published"
    g=start(s,g,"S1")
    assert g["task"]["status"]=="in_progress" and current(g,"S1")["attempt"]["generation"]==1
    start(s,g,"S2",fail="STEP_BUSY")
    g=report(s,g,"S1")
    g=approve(s,g,"S1")
    for code in ("S2","S3","S4","S5","S6"):
        g=complete(s,g,code)
    g=reload_goal(s,g)
    assert g["execution"]["state"]=="ready_to_submit"
    pack=g["execution"]["manifest"]
    assert len(pack["files"])==3 and len(pack["steps"])==5 and pack["criteria"]["A"]["passed"]
    assert g["task"]["status"]=="in_progress" and not g["task"]["ai_execution_confirmed"]
    output=pack["files"][0]
    assert s.web.get(endpoint(g,"files/"+output["id"])).content.startswith(b"PK")
    assert s.web.get("/api/v1/files/"+output["id"]+"/download").status_code==404
    with s.factory() as db:
        for table in ("task_leases","agent_run_requests","deliveries","notification_outbox"):
            assert not db.scalar(text(f"SELECT count(*) FROM {table}"))
        for table,size in (("tasks",1),("files",3),("opc_attempts",6),("opc_outputs",3)):
            assert db.scalar(text(f"SELECT count(*) FROM {table}"))==size
    s.login("admin")
    assert s.web.get(endpoint(g,"files/"+output["id"])).status_code==403


def test_independent_s2_survives_missing_inputs_and_material_revision(solo):
    s=solo
    g=publish(s,sources=False)
    for code in ("S1","S3","S4","S6"):
        start(s,g,code,fail="STEP_NOT_READY")
    g=complete(s,g,"S2")
    skeleton=current(g,"S2")["attempt"]["id"]
    f=s.material()
    g=operate(s,g,"sources",materials=[dict(id=f["id"],version=1,location="第1页")])
    assert g["plan"]["version"]==2 and current(g,"S2")["attempt"]["id"]==skeleton
    g=complete(s,g,"S1")
    assert current(g,"S3")["state"]=="ready" and current(g,"S4")["state"]=="ready"
    f=s.material(request_id="new",content="登记记录第1页 2.1")
    g=operate(s,g,"sources",materials=[dict(id=f["id"],version=2,location="第1页")])
    assert current(g,"S2")["state"]=="passed"
    assert current(g,"S1")["state"]=="invalid" and current(g,"S3")["state"]=="waiting"
    assert current(start(s,g,"S1"),"S1")["attempt"]["generation"]==2


def test_incomplete_or_wrong_file_attempt_and_return_history(solo):
    s=solo
    g=complete(s,complete(s,publish(s),"S1"),"S2")
    g=start(s,g,"S3")
    report(s,g,"S3",fail="STEP_FILE_MISSING")
    report(s,g,"S3",attempt_id="stale",fail="ATTEMPT_CHANGED")
    report(s,g,"S3",input_digest="0"*64,fail="ATTEMPT_CHANGED")
    attach(s,g,"S3","checklist",docx("2.1 → 2.2"),customer_id="foreign",fail="NOT_FOUND")
    attach(s,g,"S3","rollback",b"invalid-docx",fail="FILE_REJECTED")
    g=attach(s,g,"S3","checklist",docx("旧表 2.1 → 2.2"))
    g=attach(s,g,"S3","rollback",docx("回退至 2.1"))
    report(s,g,"S3",fail="VERSION_EVIDENCE")
    first=current(g,"S3")["attempt"]
    g=step_action(s,g,"S3","verify",decision="return",opinion="回退缺少目标版本")
    g=complete(s,g,"S3","修改后的证据")
    step=current(g,"S3")
    assert step["attempt"]["generation"]==2 and step["attempt"]["id"]!=first["id"]
    assert step["history"][0]["opinion"]=="回退缺少目标版本" and len(step["history"][0]["files"])==2
    assert s.web.get(endpoint(g,"files/"+first["files"][0]["id"])).content.startswith(b"PK")
    assert current(g,"S5")["state"]=="waiting"


def test_bad_review_missing_proof_and_tampered_artifact_do_not_progress(solo):
    s=solo
    g=start(s,publish(s),"S1")
    report(s,g,"S1",version_from="9.99",fail="VERSION_EVIDENCE")
    g=approve(s,report(s,g,"S1"),"S1")
    g=start(s,g,"S2")
    report(s,g,"S2",note="错误版本 2.1",fail="SKELETON_VERSION")
    g=complete(s,approve(s,report(s,g,"S2"),"S2"),"S3")
    g=start(s,g,"S4")
    g=attach(s,g,"S4","reply_draft",docx("已发送升级说明"))
    report(s,g,"S4",fail="DRAFT_ONLY")
    g=step_action(s,g,"S4","verify",decision="return",opinion="不能对外发送")
    g=start(s,complete(s,g,"S4"),"S5")
    report(s,g,"S5",verdicts={},fail="REVIEW_INCOMPLETE")
    checks={k:dict(passed=k!="B",evidence="第1段") for k in "ABC"}
    g=report(s,g,"S5",verdicts=checks)
    approve(s,g,"S5",fail="REVIEW_INCOMPLETE")
    g=step_action(s,g,"S5","verify",decision="return",opinion="退回复核")
    g=complete(s,g,"S5")
    with s.factory() as db:
        key=db.scalar(text("SELECT storage_key FROM files WHERE filename='rollback.docx'"))
    (s.root/"files"/key).write_bytes(b"fixture changed")
    start(s,g,"S6",fail="FILE_CHANGED")
    assert not reload_goal(s,g)["execution"]["manifest"]


def test_quota_and_same_key_different_upload_roll_back(solo,monkeypatch):
    from task_center import files
    s=solo
    g=start(s,complete(s,complete(s,publish(s),"S1"),"S2"),"S3")
    with monkeypatch.context() as scope:
        scope.setattr(files,"MAX_STORAGE",32)
        attach(s,g,"S3","checklist",docx("2.1 到 2.2"),fail="QUOTA_EXCEEDED")
    assert not list((s.root/"files").iterdir())
    g2=attach(s,g,"S3","checklist",docx("2.1 到 2.2"))
    attach(s,g,"S3","checklist",docx("换内容"),fail="IDEMPOTENCY_KEY_REUSED")
    assert len(list((s.root/"files").iterdir()))==1
    assert reload_goal(s,g)["version"]==g2["version"]
