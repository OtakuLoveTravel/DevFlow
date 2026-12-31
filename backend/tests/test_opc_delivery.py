"""主单只在 S6 之后送验，准入按交付历史冻结，使用真实旧任务评审。"""
from sqlalchemy import text

from test_api import api_ctx  # noqa: F401
from test_opc_goals import API, ok, solo  # noqa: F401
from test_opc_manual import complete, current, endpoint, envelope, manifest, operate, publish
from test_opc_plans import reload_goal


def submit(s,g,**options):
    body=dict(manifest_id=current(g,"S6")["attempt"]["id"],summary="按登记表核对升级资料，回复只保存为草稿。")
    return operate(s,g,"submit",**{**body,**options})


def decision(g,action,criteria=None):
    d=g["submissions"][0]
    return dict(delivery_id=d["delivery_id"],delivery_version=d["delivery_version"],round=d["round"],
                fingerprint=d["fingerprint"],confirmed=True,decision=action,
                criteria=criteria or list(g["criteria_map"]),opinion="已核对全部证据" if action=="accept" else "请补充备份核验与回退条件")


def review(s,g,action="accept",criteria=None,**kw):
    return operate(s,g,"review",**{**decision(g,action,criteria),**kw})


def test_two_versions_one_real_task_no_business_side_effects(solo):
    s=solo
    from test_opc_decisions import team_mail
    before_mail=team_mail(s)
    initial=manifest(s)
    assert initial["submissions"]==[] and "submit" in initial["allowed_actions"]
    first=submit(s,initial)
    assert team_mail(s)==before_mail
    assert first["task"]["status"]=="pending_review" and "review" in first["allowed_actions"]
    assert len(first["submissions"])==1 and first["submissions"][0]["round"]==1
    old=decision(first,"accept")
    review(s,first,confirmed=False,fail="OWNER_CONFIRMATION")
    review(s,first,criteria=["B"],fail="REVIEW_INCOMPLETE")
    review(s,first,fingerprint="0"*64,fail="VERSION_CONFLICT")
    operate(s,first,"sources",materials=[dict(id=first["materials"][0]["id"],version=1,location="第2页")],fail="INPUT_LOCKED")
    operate(s,first,"submit",manifest_id=current(first,"S6")["attempt"]["id"],summary="重复",fail="SUBMISSION_STATE")
    g=review(s,first,"reject",["B"])
    assert g["task"]["status"]=="in_progress" and g["submissions"][0]["decision"]=="reject"
    assert current(g,"S3")["state"]=="returned" and current(g,"S4")["state"]=="passed"
    assert not g["execution"]["manifest"]
    for code in ("S3","S5","S6"):
        g=complete(s,g,code,"补充核验")
    second=submit(s,g)
    assert len(second["submissions"])==2
    latest=second["submissions"][0]
    assert latest["delivery_version"]==latest["round"]==2
    assert latest["changed_files"]==["checklist","rollback"]
    assert second["submissions"][1]["criteria"]==["B"]
    operate(s,second,"review",**old,fail="VERSION_CONFLICT")
    approved=review(s,second)
    assert team_mail(s)==before_mail
    assert approved["task"]["status"]=="accepted" and approved["submissions"][0]["decision"]=="accept"
    assert set(approved["external"].values())=={"not_recorded"}
    assert "review" not in approved["allowed_actions"] and "submit" not in approved["allowed_actions"]
    res=ok(s.web.get(API+"/business"))
    assert res["accepted"]==1 and res["goals"]==1 and res["deliveries"]==2
    assert len(res["items"])==1 and res["items"][0]["round"]==2
    with s.factory() as db:
        for table,count in (("tasks",1),("deliveries",2),("task_reviews",2),("notification_outbox",0)):
            assert db.scalar(text(f"SELECT count(*) FROM {table}"))==count
        assert db.execute(text("SELECT result,reviewer_id FROM task_reviews ORDER BY created_at")).all()==[("reject","alice"),("accept","alice")]
    s.login("admin")
    assert s.web.get(API+"/business").status_code==403
    assert s.web.post(endpoint(second,"review"),json={**envelope(second,"old"),**old}).status_code==403


def test_s6_is_required_and_file_changes_block_submit_and_accept(solo):
    s=solo
    g=publish(s)
    operate(s,g,"submit",manifest_id="missing",summary="未开工",fail="SUBMISSION_STATE")
    g=complete(s,g,"S1")
    operate(s,g,"submit",manifest_id="missing",summary="不完整",fail="EVIDENCE_INCOMPLETE")
    for k in ("S2","S3","S4","S5","S6"):
        g=complete(s,g,k)
    with s.factory() as db:
        path=s.root/"files"/db.scalar(text("SELECT storage_key FROM files WHERE filename='reply_draft.docx'"))
    original=path.read_bytes()
    path.write_bytes(b"fixture damage")
    submit(s,g,fail="FILE_CHANGED")
    path.write_bytes(original)
    pending=submit(s,g)
    path.write_bytes(b"changed after submission")
    review(s,pending,fail="FILE_CHANGED")
    assert reload_goal(s,g)["task"]["status"]=="pending_review"
    rejected=review(s,pending,"reject",["C"])
    assert current(rejected,"S4")["state"]=="returned"
    assert ok(s.web.get(API+"/business"))["accepted"]==0


def test_source_bytes_changed_after_delivery_block_final_signoff(solo):
    s=solo
    pending=submit(s,manifest(s))
    with s.factory() as db:
        db.execute(text("UPDATE opc_materials SET content='新内容'"))
        db.commit()
    review(s,pending,fail="PLAN_MATERIAL")
    with s.factory() as db:
        assert not db.scalar(text("SELECT count(*) FROM task_reviews"))
        assert db.scalar(text("SELECT status FROM tasks"))=="pending_review"


from test_opc_queries import sample, team_readings  # noqa: E402,F401


def test_actual_accepted_goal_does_not_shift_any_team_reading(sample,solo,monkeypatch):
    s=solo
    s.login("admin")
    before=team_readings(s.web,monkeypatch)
    s.login("alice")
    final=review(s,submit(s,manifest(s)))
    assert final["task"]["status"]=="accepted"
    s.login("admin")
    after=team_readings(s.web,monkeypatch)
    assert after["daily"]==before["daily"]
    assert after["weekly"]==before["weekly"]
    assert after["dashboard"]["status_counts"]["accepted"]==1
    assert after==before
