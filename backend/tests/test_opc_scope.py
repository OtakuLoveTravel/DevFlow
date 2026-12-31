"""P0-03 原网页、MCP 和后台服务不得借组织权限访问个人对象。"""
import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import aliased

from opc_samples import ADMIN, FILE_TEXT, OWNER, PRIVATE, add_private
from test_api import api_ctx, make_task  # noqa: F401
from test_delegated_delivery import delegated, delivery  # noqa: F401
from test_mcp import mcp_db, published_task  # noqa: F401
from test_plugin_pairing import client  # noqa: F401
from task_center import knowledge
from task_center.content06 import Revision
from task_center.core.errors import AppError
from task_center.core.security import Principal
from task_center.entrypoints.mcp import service as mcp
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
from task_center.models import (
    Customer, File, Project, ProjectCustomer, ProjectMember, ProjectTeam, Task, TaskDependency,
    TaskFile, TaskLink, Team, TeamMember, User,
)
from task_center.opc.service import SpaceService
from task_center.services import TaskService


@pytest.fixture
def mixed(api_ctx, monkeypatch):
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
    web, login, factory, _ = api_ctx
    with factory() as db:
        db.add(User(id="reader", email="reader@example.local", name="只读", role="viewer",
                    password_hash=db.get(User, "bob").password_hash))
        db.commit()
    return web, login, factory, add_private(factory)


@pytest.mark.parametrize("name", ["alice", "bob", "reader", "admin"])
def test_legacy_web_by_real_id_does_not_inherit_space(mixed, name):
    web, login, factory, space = mixed
    login(name)
    web.headers["X-Space-Id"] = space["id"]
    for endpoint in ["bootstrap", "teams", "projects", "customers", "tasks", "documents", "files"]:
        response = web.get("/api/v1/"+endpoint)
        assert response.status_code == 200, (endpoint, response.text[:150])
        assert all(s not in response.text for s in (PRIVATE, "opc:", "合同.txt", FILE_TEXT)), endpoint
    for endpoint in ("tasks/private", "tasks/private/events", "tasks/private/deliveries",
                     "files/direct/text", "files/linked/download", "files/linked/text",
                     "projects/"+space["project_id"]+"/progress"):
        response = web.get("/api/v1/"+endpoint)
        assert response.status_code in (403, 404), (endpoint, response.status_code)
        assert PRIVATE not in response.text and FILE_TEXT not in response.text
    for path, patch in [("tasks/private", dict(expected_version=1, description="修改")),
                        ("files/direct", dict(shared=False)), ("teams/"+space["team_id"], dict(name="修改")),
                        ("projects/"+space["project_id"], dict(status="paused")),
                        ("customers/"+space["customer_id"], dict(name="修改"))]:
        response = web.patch("/api/v1/"+path, json=patch)
        assert response.status_code in (403, 404), (path, response.status_code)
    with factory() as db:
        assert db.scalar(text("select version from tasks where id='private'")) == 1
        assert db.scalar(text("select shared from files where id='direct'")) == 1
        assert SpaceService(db, OWNER).current()["space"]["id"] == space["id"]


def test_mixed_web_writes_are_atomic_and_normal_team_links_still_work(mixed):
    web, login, factory, space = mixed
    login("admin")
    normal = make_task(web)
    ident = normal["id"]
    draft = dict(title="同团队", project_id="project", owner_team_id="team")
    for bad in (dict(project_id=space["project_id"], owner_team_id=space["team_id"]),
                dict(owner_team_id=space["team_id"]), dict(customer_id=space["customer_id"]),
                dict(related_task_id="private"), dict(dependency_ids=["private"]),
                dict(source_file_ids=["linked"]), dict(source_file_ids=["direct"])):
        assert web.post("/api/v1/tasks", json={**draft, **bad}).status_code in (400, 403, 404, 422)
    for bad in ({"project_id": space["project_id"], "owner_team_id": space["team_id"]},
                {"dependency_ids": ["private"]}, {"source_file_ids": ["linked"]}):
        response = web.patch("/api/v1/tasks/"+ident, json=dict(**bad, expected_version=1))
        assert response.status_code in (400, 403, 404, 409, 422)
    items = [dict(id=x, expected_version=1) for x in (ident, "private-draft")]
    for action, body in (("batch-drafts", {"action":"discard"}), ("batch-publish", {})):
        assert web.post("/api/v1/tasks/"+action, json=dict(tasks=items, **body)).status_code == 404
    with factory() as db:
        assert db.execute(text("select status, version from tasks where id=:i"), {"i": ident}).one() == ("draft", 1)
        assert db.scalar(text("select count(*) from tasks")) == 4
        assert db.scalar(text("select count(*) from task_files")) == 1
    assert web.post("/api/v1/tasks", json=dict(**draft, dependency_ids=[ident])).is_success
    assert web.post("/api/v1/tasks", json=dict(**draft, related_task_id=ident)).is_success


@pytest.mark.parametrize("damage", ["off", "orphan", "wrong-roster", "archived"])
def test_default_scope_on_orm_alias_join_aggregate_and_bulk_dml(mixed, monkeypatch, damage):
    _, _, factory, space = mixed
    with factory() as db:
        if damage == "off":
            monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "0")
        elif damage == "orphan":
            db.execute(text("delete from opc_receipts"))
            db.execute(text("delete from opc_customers"))
            db.execute(text("delete from opc_spaces"))
        elif damage == "wrong-roster":
            db.execute(TeamMember.__table__.insert().values(team_id=space["team_id"], user_id="bob"))
        else:
            SpaceService(db, OWNER).archive(space["id"], 1, "archive")
        db.commit()
        if damage in ("orphan", "wrong-roster"):
            with pytest.raises(AppError, match="归属异常"):
                SpaceService(db, OWNER).current()
        for model, key in ((Project, space["project_id"]), (Team, space["team_id"]),
                           (Customer, space["customer_id"]), (Task, "private"),
                           (File, "direct"), (File, "linked"), (Revision, "private-knowledge")):
            assert db.get(model, key) is None, model
        joined = aliased(Task)
        assert not db.scalar(select(func.count()).select_from(joined).join(Project))
        assert not db.scalar(select(Task.id).where(Task.id=="private"))
        assert not db.scalar(select(func.count(Task.id)))
        assert not db.scalar(select(ProjectTeam.id).filter_by(team_id=space["team_id"]))
        assert not db.scalar(select(ProjectCustomer.id).filter_by(customer_id=space["customer_id"]))
        assert db.execute(update(Task).where(Task.id=="private").values(title="覆盖")).rowcount == 0
        assert db.execute(delete(ProjectMember).where(ProjectMember.project_id==space["project_id"])).rowcount == 0
        assert db.execute(delete(TaskFile).where(TaskFile.file_id=="linked")).rowcount == 0
        assert db.scalar(text("select title from tasks where id='private'")) == PRIVATE


def test_scope_precedes_admin_permission_and_member_editor(mixed):
    _, _, factory, space = mixed
    with factory() as db:
        for actor in (ADMIN, OWNER, Principal("reader","viewer","只读"), Principal("bob","member","成员")):
            service = TaskService(db, actor)
            assert not service.project_access(space["project_id"])
            args = knowledge.Prepare(project_id=space["project_id"], source_id="private-done", source_version=1)
            with pytest.raises(AppError):
                knowledge.prepare_knowledge(db, actor, args)
            assert not knowledge.manager(db, actor, space["project_id"])
        for row in (ProjectMember(project_id=space["project_id"], user_id="bob"),
                    ProjectTeam(project_id="project", team_id=space["team_id"]),
                    ProjectCustomer(project_id="project", customer_id=space["customer_id"])):
            db.add(row)
            with pytest.raises(AppError):
                db.flush()
            db.rollback()
        assert SpaceService(db, OWNER).current()["enabled"]


def test_direct_associations_cannot_bypass_team_scope(mixed):
    web, login, factory, _ = mixed
    login("admin")
    task_id = make_task(web)["id"]
    with factory() as db:
        for row in (TaskLink(task_id=task_id, source_task_id="private"),
                    TaskDependency(task_id=task_id, depends_on_id="private"),
                    TaskFile(task_id=task_id, file_id="linked"),
                    TaskFile(task_id="private", file_id="direct"),
                    File(task_id="private", filename="材料.txt", created_by="alice")):
            db.add(row)
            with pytest.raises(AppError, match="无权访问"):
                db.flush()
            db.rollback()
        assert db.scalar(text("select count(*) from task_files")) == 1


def test_maintenance_identity_merge_must_not_transfer_personal_space(mixed):
    from task_center.admin_identity import merge_maintenance_admin
    _, _, factory, _ = mixed
    with factory() as db:
        original = db.get(User, "admin")
        original.username = "admin"
        target = db.get(User, "bob")
        target.role, target.username, target.name = "admin", "罗章成", "罗章成"
        db.commit()
        owner = SpaceService(db, ADMIN)
        owner.set_pilot(ADMIN.id, True, 0)
        owned = owner.create("管理员的个人项目", "Asia/Shanghai", "create")
        with pytest.raises(AppError, match="个人空间"):
            merge_maintenance_admin(db, Principal("bob", "admin", target.name), "admin")
        db.rollback()
        assert owner.current()["space"] == owned


def test_old_fixed_and_dynamic_grants_recheck_current_space(mcp_db, monkeypatch):
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
    factory = mcp_db["factory"]
    with factory() as db:
        dynamic = mcp.issue_credential(db, ADMIN, dict(name="旧全项目", user_id="admin",
                                       scopes=["tasks:read", "files:read"], project_ids=[]))["token"]
    space = add_private(factory)
    with factory() as db:
        row = db.get(AgentCredential, mcp_db["credential_id"])
        row.project_ids = ["p1", space["project_id"]]
        row.source_file_ids = ["linked", "direct"]
        db.commit()
        public = mcp.credential_public(row)
        assert public["source_file_ids"] == [] and public["project_ids"] == ["p1"]
    for token in (mcp_db["token"], dynamic):
        with factory() as db:
            cred, actor = mcp.authenticate(db, token, mcp=True)
            assert space["project_id"] not in actor.project_ids
            for ident in ("direct", "linked"):
                with pytest.raises(AppError):
                    mcp.authorized_file(db, cred, actor, ident)
            with pytest.raises(AppError):
                mcp._check_replay_access(db, cred, actor, dict(task_id="private"))
        with pytest.raises(AppError):
            mcp.dispatch(token, "get_task", dict(task_id="private"))


@pytest.mark.parametrize("mixed_field", ["task", "file"])
def test_plugin_rejects_private_item_before_first_direct_submission(mcp_db, delegated, monkeypatch, mixed_field):
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
    factory = mcp_db["factory"]
    normal = published_task(mcp_db)
    other = published_task(mcp_db, title="团队第二单")
    add_private(factory)
    with pytest.raises(AppError) as caught:
        mcp.dispatch(delegated, "claim_task_direct", dict(task_id="private", request_id="denied", expected_version=1))
    assert caught.value.status in (403, 404)
    second = delivery(other, file_ids=["linked"]) if mixed_field == "file" else delivery(
        dict(id="private", version=1, title="样本"))
    with pytest.raises(AppError) as caught:
        mcp.dispatch(delegated, "submit_results_batch", dict(request_id="mixed", items=[delivery(normal), second]))
    assert caught.value.status in (403, 404)
    with factory() as db:
        assert db.get(Task, normal["id"]).version == normal["version"]
        assert db.get(Task, normal["id"]).status == "todo"
        assert not db.scalar(select(TaskLease.id))
        assert not db.scalar(text("select count(*) from deliveries"))


def test_credential_replay_checks_current_binding_before_cached_result(mcp_db, delegated, monkeypatch):
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
    factory = mcp_db["factory"]
    normal = published_task(mcp_db)
    args = dict(task_id=normal["id"], expected_version=normal["version"], request_id="retry")
    first = mcp.dispatch(delegated, "claim_task_direct", args)
    assert mcp.dispatch(delegated, "claim_task_direct", args) == first
    space = add_private(factory)
    with factory() as db:
        # 模拟修复前异常数据。正常业务服务不允许这种改挂。
        tasks = Task.__table__
        db.execute(tasks.update().where(tasks.c.id==normal["id"]).values(project_id=space["project_id"]))
        db.commit()
    with pytest.raises(AppError) as caught:
        mcp.dispatch(delegated, "claim_task_direct", args)
    assert caught.value.status in (403, 404)
    with factory() as db:
        assert db.scalar(text("select count(*) from task_leases")) == 1
