"""同一真人、同一来源只建一张草稿。使用实际登录、任务服务和事务。"""
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from test_api import api_ctx  # noqa: F401
from task_center.models import Task
from task_center.services import TaskService

API = "/api/v1/opc"


def ok(response):
    assert response.is_success, response.text[:800]
    return response.json()


def setup_space(web, login, user="alice"):
    login("admin")
    ok(web.put(API+"/pilots/"+user, json=dict(enabled=True, expected_version=0)))
    login(user)
    space = ok(web.post(API+"/spaces", json=dict(name="工作室", timezone="Asia/Shanghai", request_id="space")))
    client = ok(web.post(API+"/spaces/"+space["id"]+"/customers", json=dict(name="客户甲", request_id="one")))
    return space, client


@pytest.fixture
def solo(api_ctx, monkeypatch):
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
    web, login, factory, root = api_ctx
    space, customer = setup_space(web, login)
    body = dict(space_id=space["id"], customer_id=customer["id"], title="客户甲升级检查表和回退说明",
                due_at="2037-01-09T17:00:00+08:00", channel="inbox", source_id="G17", request_id="first")
    def post(path, **data):
        return ok(web.post(API+path, json=data))
    def goal(**overrides):
        return post("/goals", **{**body, **overrides})
    def material(**overrides):
        return post("/materials", **{**dict(space_id=space["id"], customer_id=customer["id"],
                     name="登记表.txt", content="第1页 版本 2.1", request_id="m1"), **overrides})
    return SimpleNamespace(**locals())


def test_task_service_draft_belongs_to_current_owner_and_is_hidden_from_team(solo, monkeypatch):
    s = solo
    ref = s.material()
    calls = []
    original = TaskService.create_task
    def counted(self, data):
        calls.append(data["title"])
        return original(self, data)
    monkeypatch.setattr(TaskService, "create_task", counted)
    payload = dict(materials=[dict(id=ref["id"], version=1, location="第1页")])
    g = s.goal(**payload)
    assert g["owner_id"] == "alice" and g["customer"] == s.customer
    assert g["due_at"] == s.body["due_at"] and g["version"] == 1 and g["allowed_actions"]
    assert g["materials"][0]["sha256"] == ref["sha256"] and g["materials"][0]["version"] == 1
    assert len(g["criteria"]) == 3 and g["materials"][0]["location"] == "第1页"
    task = g["task"]
    assert task["type"] == "document" and task["status"] == "draft" and task["require_file"]
    assert task["assignee_id"] == task["acceptor_id"] == "alice" and not task["ai_execution_confirmed"]
    for entry in ("web","assistant","plugin"):
        assert s.goal(**payload, entry=entry, request_id=entry)["id"] == g["id"]
    assert s.goal(**payload)["task"]["id"] == task["id"]
    assert calls == [s.body["title"]]
    assert ok(s.web.get(API+"/goals/"+g["id"]))["id"] == g["id"]
    assert s.web.get("/api/v1/tasks/"+task["id"]).status_code == 404
    with s.factory() as db:
        assert db.get(Task, task["id"]) is None
        assert db.scalar(text("SELECT count(*) FROM tasks WHERE project_id=:p"), {"p":s.space["project_id"]}) == 1
        for table in ("task_leases","agent_run_requests","notification_outbox","deliveries"):
            assert not db.scalar(text(f"SELECT count(*) FROM {table}"))
    setup_space(s.web, s.login, "bob")
    assert s.web.get(API+"/goals/"+g["id"]).status_code == 404
    assert s.web.post(API+"/goals", json=s.body).status_code == 404
    assert s.web.get("/api/v1/tasks/"+task["id"]).status_code == 404


def test_collision_never_merges_or_reuses_wrong_input(solo):
    s = solo
    second = s.post("/spaces/"+s.space["id"]+"/customers", name="客户甲", request_id="two")
    def error(code, **data):
        r = s.web.post(API+"/goals",json={**s.body, **data})
        assert r.status_code in (404,409) and r.json()["code"] == code, r.text
    error("CUSTOMER_AMBIGUOUS", customer_id=None, customer_name="客户甲")
    f = s.material()
    ref = dict(id=f["id"], version=1, location="页首")
    error("NOT_FOUND", customer_id=second["id"], materials=[ref])
    error("NOT_FOUND", customer_id="team-customer")
    error("NOT_FOUND", materials=[dict(ref, id="foreign")])
    error("VERSION_CONFLICT", materials=[dict(ref, version=2)])
    first = s.goal()
    error("IDEMPOTENCY_KEY_REUSED", title="变更内容")
    error("GOAL_SIMILAR", source_id="G18", request_id="g18", title=s.body["title"]+"。")
    another = s.goal(source_id="G18", request_id="g18", confirm_new=True)
    assert first["id"] != another["id"]
    error("SOURCE_CONFLICT", request_id="other", customer_id=second["id"])
    assert len(ok(s.web.get(API+"/goals"))["items"]) == 2


def test_draft_and_receipt_roll_back_together(solo, monkeypatch):
    from task_center.core.errors import AppError
    s = solo
    create = TaskService.create_task
    def fail(self,data):
        create(self,data)
        raise AppError("INJECTED","写入中断",409)
    with monkeypatch.context() as m:
        m.setattr(TaskService,"create_task",fail)
        assert s.web.post(API+"/goals",json=s.body).json()["code"] == "INJECTED"
    with s.factory() as db:
        for table in ("tasks","task_events","task_owners","opc_goals"):
            assert not db.scalar(text(f"SELECT count(*) FROM {table}"))
        assert not db.scalar(text("SELECT count(*) FROM opc_receipts WHERE request_id='first'"))
    assert s.goal()["task"]["version"] == 1


@pytest.mark.parametrize("change", [dict(title=" "),dict(owner_id="admin"),dict(due_at="周五"),
    dict(due_at="2037-01-01T17:00:00"),dict(source_id=""),dict(criteria=[]),dict(publish=True)])
def test_invalid_goal_input(solo, change):
    assert solo.web.post(API+"/goals",json={**solo.body,**change}).status_code in (400,422)


def test_service_replay_uses_same_business_key_and_distinct_identity_map(solo):
    from task_center.opc.api import CreateGoal
    from task_center.opc.goals import Goals
    from opc_samples import OWNER
    with solo.factory() as db:
        svc = Goals(db, OWNER)
        g = svc.create_goal(CreateGoal(**solo.body))
        assert db.get(Task, g["task"]["id"]) is None
        assert svc.create_goal(CreateGoal(**solo.body)) == g


def test_multiple_customers_and_owners_never_share_loader_cache(solo):
    from sqlalchemy import select
    from opc_samples import OWNER
    from task_center.opc.goals import Goals
    s = solo
    first = s.goal()
    other = s.post("/spaces/"+s.space["id"]+"/customers", name="客户甲", request_id="two")
    next_goal = s.goal(customer_id=other["id"], request_id="two", source_id="order2")
    space_b, customer_b = setup_space(s.web, s.login, "bob")
    bob = s.goal(space_id=space_b["id"], customer_id=customer_b["id"])
    assert len({i["task"]["id"] for i in (first, next_goal, bob)}) == 3
    assert [i["id"] for i in ok(s.web.get(API+"/goals"))["items"]] == [bob["id"]]
    with s.factory() as db:
        svc = Goals(db, OWNER)
        space = svc.home()
        with svc._transaction():
            for goal in (next_goal, first, next_goal):
                with svc.ledger(space, goal["customer"]["id"]) as ledger:
                    assert list(ledger.db.scalars(select(Task.id))) == [goal["task"]["id"]]
                    assert ledger.db.get(Task,bob["task"]["id"]) is None
                    assert not ledger.project_access("project")
        assert not list(db.scalars(select(Task.id)))


def test_material_versions_immutable_and_owner_only(solo):
    f = solo.material()
    assert solo.material() == f
    b = solo.material(content="修正 2.2", request_id="m2")
    assert b["version"] == 2
    path = API+"/materials/"+f["id"]
    assert ok(solo.web.get(path, params={"customer_id":f["customer_id"]}))["content"] == "第1页 版本 2.1"
    setup_space(solo.web,solo.login,"bob")
    assert solo.web.get(path,params={"customer_id":f["customer_id"]}).status_code == 404


def test_upgrade_existing_team_and_guard_nonempty_downgrade(tmp_path):
    from contextlib import closing
    import sqlite3
    from alembic import command
    from alembic.config import Config
    from sqlalchemy.orm import Session
    from opc_baseline import BACKEND, _engine, _legacy_rows, _seed
    path = tmp_path/"upgrade.sqlite"
    cfg = Config(str(BACKEND/"alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND/"migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg,"0049")
    engine = _engine(path)
    with Session(engine) as db:
        _seed(db)
        _legacy_rows(db)
        db.commit()
    engine.dispose()
    with closing(sqlite3.connect(path)) as db:
        old = db.execute("SELECT * FROM tasks ORDER BY id").fetchall()
    for change, rev in ((command.upgrade,"0050"),(command.downgrade,"0049"),(command.upgrade,"0050")):
        change(cfg,rev)
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("SELECT * FROM tasks ORDER BY id").fetchall() == old
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            assert bool(db.execute("PRAGMA table_info(opc_goals)").fetchall()) == (rev == "0050")
    with closing(sqlite3.connect(path)) as db:
        # 即使遇到历史孤立材料也要先停止，不能直接删表。
        db.execute("INSERT INTO opc_materials VALUES('a','s','c','f',1,'h','v','now')")
        db.commit()
    with pytest.raises(RuntimeError, match="归档"):
        command.downgrade(cfg,"0049")


def test_agenda_active_draft_is_actionable_without_model(solo):
    g = solo.goal()
    result = ok(solo.web.get(API+"/goals"))
    assert result["allowed_actions"] == ["create_goal", "add_material"]
    row, = result["items"]
    assert row["id"] == g["id"] and row["next"] == "prepare_manual" and row["group"] == "active"
    assert row["impact"] == 0 and "materials" not in row
    solo.post("/spaces/"+solo.space["id"]+"/archive", expected_version=1,request_id="arch")
    assert ok(solo.web.get(API+"/goals"))["allowed_actions"] == []
    assert ok(solo.web.get(API+"/goals/"+g["id"]))["allowed_actions"] == ["read"]
