"""本人按白名单向合成团队复制草稿，团队侧不能反查。"""
from sqlalchemy import select, text

from test_api import api_ctx  # noqa: F401
from test_opc_goals import API, ok, solo  # noqa: F401
from test_opc_plans import prepared, reload_goal
from test_opc_manual import endpoint
from task_center.models import Task,ProjectMember


def preview(s,g,rid="preview",**overrides):
    return ok(s.web.post(endpoint(g,"transfers/preview"),json={
        **dict(project_id="project",team_id="team",fields=["title","due_date"],request_id=rid,
               expected_version=g["version"]),**overrides}))


def decide(s,g,p,action="confirm",rid="confirm",**kw):
    return s.web.post(endpoint(g,"transfers/"+p["id"]+"/"+action),json={
        **dict(expected_version=p["version"],request_id=rid,confirmed=action=="confirm",
               fingerprint=p["fingerprint"]),**kw})


def assert_empty(s):
    with s.factory() as db:
        assert not db.scalar(select(Task.id))
        assert db.scalar(text("SELECT count(*) FROM tasks"))==1


def test_preview_cancel_and_target_access_rechecked_before_confirm(solo):
    s=solo;g=prepared(s)
    targets=ok(s.web.get(endpoint(g,"transfer-targets")))["items"]
    assert len(targets)==1 and targets[0]["project_id"]=="project"
    p=preview(s,g)
    assert p==preview(s,g) and set(p["copy"])=={"title","due_date"}
    assert p["scope"] and p["status"]=="preview"
    assert_empty(s)
    assert decide(s,g,p,confirmed=False).status_code==409
    assert decide(s,g,p,fingerprint="a"*64).status_code==409
    cancelled=ok(decide(s,g,p,"cancel","cancel"))
    assert cancelled["status"]=="cancelled"
    assert decide(s,g,p).status_code==409
    p2=preview(s,g,"new")
    with s.factory() as db:
        db.query(ProjectMember).filter_by(project_id="project",user_id="alice").delete()
        db.commit()
    assert decide(s,g,p2,rid="again").status_code==403
    assert_empty(s)


def test_only_selected_fields_on_ordinary_unassigned_draft_once(solo):
    s=solo;g=prepared(s)
    p=preview(s,g,fields=["title","due_date"])
    r=ok(decide(s,g,p))
    assert r==ok(decide(s,g,p))==ok(decide(s,g,p,rid="second-click"))
    assert r["status"]=="confirmed" and r["draft_number"]
    after=reload_goal(s,g)
    assert (after["task"],after["version"],after["materials"])==(g["task"],g["version"],g["materials"])
    assert after["transfers"][0]==r
    with s.factory() as db:
        row,=db.scalars(select(Task)).all()
        assert row.id!=g["task"]["id"] and row.created_by=="alice" and row.number==r["draft_number"]
        assert row.project_id=="project" and row.owner_team_id=="team" and row.status=="draft"
        assert row.title==g["title"] and row.type=="document" and row.due_date==g["due_at"][:10]
        assert not row.description and not row.acceptance_criteria and not row.customer_id
        assert not row.ai_execution_confirmed and not row.assignee_id and not row.acceptor_id
        assert not row.ai_confirmations and not row.fields
        for table in ("task_links","task_dependencies","files","task_files","notification_outbox",
                      "agent_run_requests","task_leases","deliveries"):
            assert db.scalar(text(f"SELECT count(*) FROM {table}"))==0
    s.login("admin")
    draft=ok(s.web.get("/api/v1/tasks/"+row.id))
    for private in (g["id"],g["task"]["number"],g["customer"]["id"],g["materials"][0]["id"],p["id"]):
        assert private not in str(draft)
    assert s.web.get(API+"/goals/"+g["id"]).status_code==403


def test_bad_target_internal_identifier_and_fields_rejected(solo):
    s=solo;g=prepared(s,title="请核对 "+s.customer["id"])
    base=dict(project_id="project",team_id="team",fields=["title"],request_id="p",expected_version=1)
    for changes in (dict(project_id="secret"),dict(team_id="foreign"),dict(project_id=s.space["project_id"]),
                    dict(fields=["materials"]),dict(fields=["customer_id"]),dict(fields=[]),dict()):
        res=s.web.post(endpoint(g,"transfers/preview"),json={**base,**changes})
        assert res.status_code in (400,403,404,422),res.text[:200]
    assert_empty(s)


def test_changed_audience_and_create_failure_are_atomic(solo,monkeypatch):
    from task_center.services import TaskService
    from task_center.core.errors import AppError
    s=solo;g=prepared(s)
    p=preview(s,g)
    with s.factory() as db:
        db.query(ProjectMember).filter_by(project_id="project",user_id="bob").update({"role":"manager"})
        db.commit()
    assert decide(s,g,p).json()["code"]=="TRANSFER_CHANGED"
    assert_empty(s)
    p2=preview(s,g,"preview-new",fields=["due_date"])
    original=TaskService.create_task
    def fail(self,body):
        original(self,body)
        raise AppError("INJECTED","模拟审计写入失败",409)
    with monkeypatch.context() as scope:
        scope.setattr(TaskService,"create_task",fail)
        assert decide(s,g,p2).json()["code"]=="INJECTED"
    assert_empty(s)
    ok(decide(s,g,p2))
    with s.factory() as db:
        draft=db.scalar(select(Task))
        assert draft.title=="待补充的文档任务" and not draft.acceptance_criteria
