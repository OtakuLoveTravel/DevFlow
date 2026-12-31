"""P0-02 用临时 SQLite 验证真实迁移、账号归属与事务边界。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
from threading import Barrier

import pytest
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from opc_baseline import ADMIN, VIEWER, WORKER, _copy, _engine, _legacy_rows, _migrate, _seed
from test_api import api_ctx  # noqa: F401
from task_center.core.errors import AppError
from task_center.core.security import Principal


@pytest.fixture
def space_db(tmp_path, monkeypatch):
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
    engine = _engine(tmp_path / "spaces.sqlite")
    from task_center.core.database import Base
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    try:
        with factory() as db:
            _seed(db)
        yield factory
    finally:
        engine.dispose()


def pilot(factory, person=WORKER, *, enabled=True, version=0, actor=ADMIN):
    from task_center.opc.service import SpaceService
    with factory() as db:
        return SpaceService(db, actor).set_pilot(person.id, enabled, version)


def create(factory, person=WORKER, *, key="initial-request", name="我的资料室", zone="Asia/Shanghai"):
    from task_center.opc.service import SpaceService
    with factory() as db:
        return SpaceService(db, person).create(name, zone, key)


def _counts(factory):
    with factory() as db:
        return {table: db.scalar(text(f"SELECT count(*) FROM {table}"))
                for table in ("users", "projects", "teams", "project_teams", "project_members",
                              "team_members", "opc_spaces")}


def test_only_the_real_approved_member_can_open_a_space(space_db, monkeypatch):
    from task_center.opc.service import SpaceService
    with pytest.raises(AppError) as error:
        create(space_db)
    assert error.value.code == "OPC_DISABLED"
    with pytest.raises(AppError) as error:
        pilot(space_db, actor=WORKER)
    assert error.value.code == "FORBIDDEN"
    assert pilot(space_db)["version"] == 1
    for person in (ADMIN, VIEWER, Principal("worker", "member", "代理", agent_id="agent"),
                   Principal("worker", "member", "代理", delegated_by="plugin")):
        with pytest.raises(AppError) as error:
            create(space_db, person)
        assert error.value.status == 403
    monkeypatch.delenv("TASK_CENTER_OPC_ENABLED")
    with pytest.raises(AppError) as error:
        create(space_db)
    assert error.value.code == "OPC_DISABLED"
    with space_db() as db:
        assert SpaceService(db, WORKER).current() == {"enabled": False, "space": None}
    assert _counts(space_db)["opc_spaces"] == 0


def test_competing_requests_create_one_binding_without_virtual_users(space_db):
    pilot(space_db)
    before = _counts(space_db)
    start = Barrier(2, timeout=5)

    def attempt(key):
        start.wait()
        return create(space_db, key=key)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(attempt, ("same-owner-one", "same-owner-two"))
    assert first == second == create(space_db, key="same-owner-two")
    assert first["owner_id"] == WORKER.id and first["status"] == "active"
    assert first["timezone"] == "Asia/Shanghai" and first["version"] == 1
    after = _counts(space_db)
    assert after["users"] == before["users"] == 3
    assert all(after[k] == before[k] + 1 for k in after if k != "users")
    with pytest.raises(AppError) as error:
        create(space_db, key="same-owner-one", name="另一个名称")
    assert error.value.status == 409
    assert _counts(space_db) == after


def test_failed_mapping_rolls_back_the_whole_creation(space_db):
    pilot(space_db)
    before = _counts(space_db)
    with space_db() as db:
        db.execute(text("CREATE TRIGGER fail_mapping BEFORE INSERT ON opc_spaces "
                        "BEGIN SELECT RAISE(ABORT, 'simulated interruption'); END"))
        db.commit()
    with pytest.raises(AppError) as error:
        create(space_db)
    assert error.value.code == "OPC_BINDING_CONFLICT"
    assert _counts(space_db) == before
    with space_db() as db:
        db.execute(text("DROP TRIGGER fail_mapping"))
        db.commit()
    assert create(space_db)["status"] == "active"


def test_explicit_scope_is_required_and_archiving_preserves_all_bindings(space_db):
    from task_center.opc.service import SpaceService
    pilot(space_db)
    pilot(space_db, ADMIN)
    first = create(space_db)
    other = create(space_db, ADMIN)
    assert first["team_id"] != other["team_id"] and first["project_id"] != other["project_id"]
    with space_db() as db:
        owner = SpaceService(db, WORKER)
        admin = SpaceService(db, ADMIN)
        with pytest.raises(AppError) as error:
            admin.require(first["id"])
        assert error.value.code == "NOT_FOUND"
        alpha = owner.add_customer(first["id"], "合成客户甲", "customer-alpha")
        beta = admin.add_customer(other["id"], "合成客户甲", "customer-alpha")
        assert alpha["id"] != beta["id"] and "a" not in (alpha["id"], beta["id"])
        assert owner.add_customer(first["id"], "合成客户甲", "customer-alpha") == alpha
        assert owner.customers(first["id"]) == [alpha]
        assert admin.customers(other["id"]) == [beta]
        with pytest.raises(AppError) as error:
            owner.archive(first["id"], 9, "stale-archive")
        assert error.value.code == "VERSION_CONFLICT"
        archived = owner.archive(first["id"], 1, "archive-once")
        assert archived["status"] == "archived" and archived["version"] == 2
        assert owner.archive(first["id"], 1, "archive-once") == archived
        assert owner.current()["space"] == archived
        with pytest.raises(AppError) as error:
            owner.add_customer(first["id"], "不可写入", "after-archive")
        assert error.value.code == "OPC_ARCHIVED"
        with pytest.raises(AppError) as error:
            owner.create("我的资料室", "Asia/Shanghai", "new-space")
        assert error.value.code == "OPC_ARCHIVED"
    before = _counts(space_db)
    assert pilot(space_db, enabled=False, version=1)["version"] == 2
    with space_db() as db:
        assert SpaceService(db, WORKER).current()["space"] is None
    assert _counts(space_db) == before


def test_damaged_mapping_fails_closed_even_for_original_owner(space_db):
    from task_center.opc.service import SpaceService
    pilot(space_db)
    row = create(space_db)
    with space_db() as db:
        db.execute(text("DELETE FROM project_teams WHERE project_id=:p"), {"p": row["project_id"]})
        db.commit()
        for read in (lambda: SpaceService(db, WORKER).current(), lambda: create(space_db)):
            with pytest.raises(AppError) as error:
                read()
            assert error.value.code == "OPC_MAPPING_INVALID"
    assert _counts(space_db)["opc_spaces"] == 1


def test_disabling_pilot_also_blocks_receipt_replay_and_archiving(space_db):
    from task_center.opc.service import SpaceService
    pilot(space_db)
    created = create(space_db)
    with space_db() as db:
        service = SpaceService(db, WORKER)
        customer = service.add_customer(created["id"], "客户", "first-customer")
        pilot(space_db, enabled=False, version=1)
        for operation in (lambda: create(space_db),
                          lambda: service.add_customer(created["id"], "客户", "first-customer"),
                          lambda: service.archive(created["id"], 1, "try-archive")):
            with pytest.raises(AppError) as error:
                operation()
            assert error.value.code == "OPC_DISABLED"
        pilot(space_db, enabled=True, version=2)
        assert service.current()["space"] == created
        assert service.customers(created["id"]) == [customer]


@pytest.mark.parametrize("name,zone", [("  ", "UTC"), ("a"*81, "UTC"), ("名称", "Invalid/Timezone")])
def test_bad_name_or_timezone_cannot_create_a_partial_mapping(space_db, name, zone):
    pilot(space_db)
    with pytest.raises(AppError) as error:
        create(space_db, name=name, zone=zone)
    assert error.value.code == "VALIDATION_ERROR"
    assert _counts(space_db)["opc_spaces"] == 0


def test_0047_upgrade_preserves_team_and_restores_from_original_backup(tmp_path, monkeypatch):
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
    source, upgraded, restored = (tmp_path / name for name in ("original.db", "upgraded.db", "restored.db"))
    _migrate(source, "0046")
    engine = _engine(source)
    with sessionmaker(engine)() as db:
        _seed(db)
        _legacy_rows(db)
        db.execute(text("INSERT INTO tasks(id,number,title,project_id,owner_team_id,created_by,status) "
                        "VALUES ('next','TC-NEXT','下一项','team','team','owner','todo')"))
        db.execute(text("INSERT INTO task_dependencies(id,task_id,depends_on_id) VALUES ('dep','next','old')"))
        db.commit()
    engine.dispose()
    tables = ("users", "projects", "teams", "project_teams", "team_members", "project_members",
              "customers", "tasks", "task_dependencies", "task_owners", "deliveries", "task_reviews",
              "agent_credentials")

    def facts(path):
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as conn:
            assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
            assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            return {name: conn.execute(f"SELECT * FROM {name} ORDER BY id").fetchall() for name in tables}

    before = facts(source)
    _copy(source, upgraded)
    _migrate(upgraded, "head")
    assert facts(upgraded) == before
    engine = _engine(upgraded)
    factory = sessionmaker(engine, expire_on_commit=False)
    try:
        assert _counts(factory)["opc_spaces"] == 0
        pilot(factory)
        assert create(factory)["owner_id"] == WORKER.id
    finally:
        engine.dispose()
    _copy(source, restored)
    assert facts(restored) == before
    with closing(sqlite3.connect(restored)) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("0046",)


def test_empty_upgrade_and_guarded_downgrade(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from opc_baseline import BACKEND
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
    path = tmp_path / "empty.sqlite"
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, "0047")
    command.downgrade(cfg, "0046")
    with closing(sqlite3.connect(path)) as db:
        assert not db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'opc_%'").fetchall()
    command.upgrade(cfg, "0047")
    engine = _engine(path)
    factory = sessionmaker(engine, expire_on_commit=False)
    try:
        with factory() as db:
            _seed(db)
        pilot(factory)
        first = create(factory)
        with pytest.raises(RuntimeError, match="备份"):
            command.downgrade(cfg, "0046")
        assert create(factory) == first
    finally:
        engine.dispose()


def test_legacy_project_using_reserved_id_blocks_upgrade_without_reassigning_it(tmp_path):
    path = tmp_path / "collision.sqlite"
    _migrate(path, "0046")
    with closing(sqlite3.connect(path)) as db:
        db.execute("INSERT INTO projects(id, name) VALUES ('opc:p:existing','历史项目')")
        db.commit()
    with pytest.raises(RuntimeError, match="冲突"):
        _migrate(path, "head")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT id, name FROM projects").fetchall() == [("opc:p:existing", "历史项目")]
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("0046",)


def test_owner_cannot_archive_unfinished_execution(space_db):
    from task_center.opc.service import SpaceService
    pilot(space_db)
    space = create(space_db)
    with space_db() as db:
        db.execute(text("INSERT INTO tasks(id, number, title, project_id, owner_team_id, created_by, status, execution_mode) "
                        "VALUES ('active','ACTIVE','正在处理',:project,:team,'worker','in_progress','standard')"),
                   dict(project=space["project_id"], team=space["team_id"]))
        db.commit()
        with pytest.raises(AppError) as error:
            SpaceService(db, WORKER).archive(space["id"], 1, "archive-busy")
        assert error.value.code == "OPC_BUSY"
        assert SpaceService(db, WORKER).current()["space"] == space


def test_api_requires_admin_pilot_but_creation_and_archive_belong_to_owner(api_ctx, monkeypatch):
    client, login, factory, _ = api_ctx
    url = "/api/v1/opc"
    monkeypatch.delenv("TASK_CENTER_OPC_ENABLED", raising=False)
    login("alice")
    assert client.get(url+"/space").json() == {"enabled": False, "space": None}
    request = dict(request_id="setup", name="个人工作室", timezone="Asia/Shanghai")
    assert client.post(url+"/spaces", json=request).status_code == 403
    pilot_url = url+"/pilots/alice"
    args = dict(expected_version=0, enabled=True)
    assert client.put(pilot_url, json=args).status_code == 403
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
    login("admin")
    assert client.get(pilot_url).json()["version"] == 0
    assert client.put(pilot_url, json=args).json()["version"] == 1
    assert client.put(pilot_url, json=args).status_code == 409
    login("alice")
    for field in ("owner_id", "team_id", "project_id"):
        assert client.post(url+"/spaces", json={**request, field:"bob"}).status_code == 422
    space = client.post(url+"/spaces", json=request).json()
    assert space["owner_id"] == "alice"
    assert client.get(url+"/space").json()["space"] == space
    assert client.post(url+"/spaces", json=request).json() == space
    operation = url+"/spaces/"+space["id"]+"/archive"
    body = dict(request_id="archive", expected_version=1)
    login("admin")
    assert client.get(pilot_url).json() == dict(user_id="alice", enabled=True, version=1, server_enabled=True)
    assert client.post(operation, json=body).status_code == 403
    login("alice")
    result = client.post(operation, json=body)
    assert result.json()["status"] == "archived"
    assert client.post(operation, json=body).json() == result.json()
