"""P0 阶段门禁。以同一份合成数据验证租约、查询、备份与恢复的边界。"""
from contextlib import closing
from hashlib import sha256
import json
import sqlite3

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from opc_baseline import ADMIN as LEGACY_ADMIN, WORKER, TeamCase, _clock, _copy, _engine, _legacy_rows, _migrate, _seed
from opc_samples import ADMIN, FILE_TEXT, OWNER, PRIVATE, add_private, leased_task, unchanged_rows
from task_center import files as file_service, recovery
from task_center.core import database
from task_center.core.errors import AppError
from task_center.entrypoints.mcp import service as mcp
from task_center.integrations import operations as ops
from task_center.models import Delivery, File, User
from task_center.opc.service import SpaceService
from test_api import api_ctx  # noqa: F401
from test_interactive_workbench import client, get_task, here, mcp_db, paired, published_task  # noqa: F401
from test_opc_queries import API, Frozen, enable, get, sample, team_readings  # noqa: F401


def _files(factory, root, private=False):
    with factory() as db:
        if private:
            # 非正常历史记录也须按所有来源从团队清单移除。
            db.execute(File.__table__.insert().values(id="version-only", filename=PRIVATE+".txt",
                       storage_key="version-only", created_by=OWNER.id, ready=True, kind="output"))
            db.execute(Delivery.__table__.insert().values(id="private-v1", version=1, task_id="private-done",
                       created_by=OWNER.id, summary=PRIVATE, file_ids=["version-only"]))
            db.commit()
        for fid, key in db.execute(text("SELECT id, storage_key FROM files")):
            label = "合同的团队版本" if fid == "material" else FILE_TEXT
            raw = label.encode()
            (root / "files" / key).write_bytes(raw)
            db.execute(text("UPDATE files SET sha256=:digest, size=:size, text=:label, parse_status='parsed' WHERE id=:id"),
                       {"digest": sha256(raw).hexdigest(), "size": len(raw), "id": fid, "label": label})
        db.commit()


def _scope_safe(value):
    content = json.dumps(value, ensure_ascii=False, default=str)
    assert not any(key in content for key in ("opc:", PRIVATE, FILE_TEXT, "private-done", "secret-message"))


def test_live_lease_team_web_plugin_history_and_file_remain_the_same(sample, monkeypatch):
    web, login, factory, root = sample
    monkeypatch.setattr(mcp, "datetime", Frozen)
    task, lease, token = leased_task(factory, title="合同核对")
    # 合同模板挂在已获本人授权的在途单上，不能依赖旧插件看到未确认的团队单。
    with factory() as db:
        material = db.get(File, "material")
        material.task_id, material.kind = task["id"], "template"
        db.add(User(id="reader", email="reader@example.local", name="只读", role="viewer",
                    password_hash=db.get(User, "bob").password_hash))
        db.commit()
    _files(factory, root)
    snapshot = web.post(API+"/reports/weekly/generate", json={"team_id":"team", "week_start":"2026-12-07"})
    assert snapshot.is_success
    sid = snapshot.json()["snapshot_id"]

    def read():
        history = get(web, "/reports/weekly", team_id="team", week_start="2026-12-07", snapshot_id=sid)
        report = team_readings(web, monkeypatch)
        attachment = web.get(API+"/files/material/download")
        assert attachment.status_code == 200 and attachment.content == "合同的团队版本".encode()
        plugin = mcp.dispatch(token, "get_task", {"task_id":task["id"]})["data"]
        assert plugin["execution_lease"]["lease_id"] == lease["lease_id"]
        assert plugin["version"] == lease["version"] and plugin["acceptor_id"] == ADMIN.id
        assert plugin["ai_execution_confirmed"] and plugin["execution_lease"]["owned_by_me"]
        file = mcp.dispatch(token, "get_file_text", {"file_id":"material"})["data"]
        assert file["text"] == "合同的团队版本"
        _scope_safe([plugin, history, report, file])
        return history, report, file, plugin["version"], plugin["status"], plugin["acceptor_id"]

    baseline = read()
    before = unchanged_rows(factory)
    space = enable(factory, monkeypatch)
    _files(factory, root, private=True)
    from itertools import product
    for enabled,dispatch,adjustments in product(("1","0"), repeat=3):
        monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", enabled)
        monkeypatch.setenv("TASK_CENTER_OPC_AUTOMATION", dispatch)
        monkeypatch.setenv("TASK_CENTER_OPC_ADJUSTMENTS", adjustments)
        monkeypatch.delenv("TASK_CENTER_DISABLE_SCHEDULER",raising=False)
        assert read() == baseline
        with factory() as db:
            home = SpaceService(db, OWNER).current()
            if enabled == "1":
                assert home["device_busy"] and home["customers"][0]["name"] == "合成客户甲"
                assert task["id"] not in str(home)
            else:
                assert home == {"enabled":False, "space":None}
                with pytest.raises(AppError, match="未开放"):
                    SpaceService(db, OWNER).add_customer(space["id"], "禁止新增", "closed")
        for fid in ("direct", "linked", "version-only"):
            with pytest.raises(AppError) as denied:
                mcp.dispatch(token, "get_file_text", {"file_id":fid})
            assert denied.value.code in ("NOT_FOUND", "FORBIDDEN")
        with pytest.raises(AppError):
            mcp.dispatch(token, "get_task", {"task_id":"private"})
        for name in ("alice", "bob", "reader", "admin"):
            login(name)
            for path in ("/tasks/private", "/files/direct/download", "/files/linked/download",
                         "/files/version-only/download", "/files/version-only/text"):
                res = web.get(API + path)
                assert res.status_code in (403, 404), (name, path, res.status_code)
                assert FILE_TEXT not in res.text
        after = unchanged_rows(factory)
        for name, rows in before.items():
            extra = {"tasks":{"private","private-draft","private-done"},
                     "notification_outbox":{"secret-message"}}.get(name, set())
            assert [r for r in after[name] if r[0] not in extra] == rows, name


def test_team_web_output_is_reviewed_and_submitted_once_by_original_lease(client, paired, mcp_db, tmp_path, monkeypatch):
    token, headers = paired
    factory, root = mcp_db["factory"], tmp_path / "web-output"
    (root/"files").mkdir(parents=True)
    monkeypatch.setattr(database, "DATA_DIR", root)
    monkeypatch.setattr(file_service, "DATA_DIR", root)
    task = published_task(mcp_db, title="合同核对", require_file=True)
    assert client.post(here(token, task), headers=headers, json={}).is_success
    original = get_task(token, task)
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
    add_private(factory, title="合同核对")
    _files(factory, root, private=True)
    raw = "团队合同核对结果。已按原件核对项目、金额及日期。".encode()
    uploaded = client.post(API+"/files", headers=headers, data={"kind":"output", "task_id":task["id"]},
                           files={"file":("合同.txt", raw, "text/plain")})
    assert uploaded.is_success and uploaded.json()["sha256"] == sha256(raw).hexdigest()
    fid = uploaded.json()["id"]
    request = dict(task_id=task["id"], expected_version=original["version"], lease_id=original["execution_lease"]["lease_id"],
                   file_ids=[fid], summary="核对团队合同原件并提交复核记录。")
    with pytest.raises(AppError) as denied:
        mcp.dispatch(token, "review_delivery", {**request, "file_ids":[fid, "version-only"]})
    assert denied.value.code in ("NOT_FOUND", "FORBIDDEN")
    review = mcp.dispatch(token, "review_delivery", request)["data"]
    assert review["file_count"] == 1 and review["version"] == original["version"]
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "0")
    submission = dict(request, request_id="team-send", quality_warnings=review["quality_warnings"],
                      test_evidence="核对项目、金额及日期。", delivery_review="已逐项核实正文和附件归属。")
    sent = mcp.dispatch(token, "submit_result", submission)["data"]
    replay = mcp.dispatch(token, "submit_result", submission)["data"]
    assert sent["status"] == "pending_review" and replay["delivery_id"] == sent["delivery_id"]
    with factory() as db:
        rows = db.scalars(select(Delivery).where(Delivery.task_id == task["id"])).all()
        assert len(rows) == 1 and rows[0].file_ids == [fid]
    _scope_safe([sent, replay])


@pytest.fixture
def mixed_backup(sample, monkeypatch):
    web, _, factory, root = sample
    with factory() as db:
        monkeypatch.setattr(ops, "engine", db.get_bind())
    monkeypatch.setattr(ops, "DATA_DIR", root)
    space = enable(factory, monkeypatch)
    _files(factory, root, private=True)
    created = web.post(API+"/operations/backup")
    assert created.is_success, created.text[:120]
    return web, factory, root, space, created.json()


def test_backup_screen_filters_personal_names_and_task_links_without_changing_files(mixed_backup, monkeypatch):
    web, _, root, _, created = mixed_backup
    path = "/operations/backups/" + created["id"]
    backup = root / "backups" / created["id"]
    saved = json.loads((backup/"manifest.json").read_text())
    assert len(saved["files"]) == 4
    for switch in ("1", "0"):
        monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", switch)
        records = get(web, path + "/files")
        assert [row["id"] for row in records] == ["material"]
        assert records[0]["tasks"] == ["TEAM-public · 合同核对"]
        for card in (created, get(web, "/operations/backups")[0]):
            assert card["file_count"] == 1
            assert [x["id"] for x in card["manifest"]["files"]] == ["material"]
        preview = web.post(API + path + "/restore-preview")
        assert preview.is_success and preview.json()["files"] == 1
        assert preview.json()["business_scope"] == "team"
        assert (preview.json()["tasks"], preview.json()["projects"]) == (2, 2)
        _scope_safe([records, created, preview.json()])
    assert json.loads((backup/"manifest.json").read_text()) == saved


def test_instance_upload_limit_still_counts_private_bytes_without_exposing_metadata(mixed_backup, monkeypatch):
    web, factory, root, _, _ = mixed_backup
    used = sum(path.stat().st_size for path in (root/"files").iterdir())
    with factory() as db:
        assert used == db.scalar(text("SELECT sum(size) FROM files"))
        assert db.get(File, "material").size < used
    payload = b"output"

    def upload():
        return web.post(API+"/files", data={"kind":"output", "task_id":"public"},
                        files={"file":("团队成果.txt", payload, "text/plain")})

    monkeypatch.setattr(file_service, "MAX_STORAGE", used + len(payload) - 1)
    for value in ("1", "0"):
        monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", value)
        result = upload()
        assert not result.is_success and result.json()["code"] == "QUOTA_EXCEEDED"
        _scope_safe(result.json())
        assert len(list((root/"files").iterdir())) == 4
    monkeypatch.setattr(file_service, "MAX_STORAGE", used + len(payload))
    assert upload().is_success
    assert len(list((root/"files").iterdir())) == 5


def test_mixed_recovery_preserves_private_files_and_closes_all_pilots(mixed_backup):
    _, factory, root, space, created = mixed_backup
    backup = root / "backups" / created["id"]
    volume = root / "drill"
    digest = ops.sha256(backup / "manifest.json")
    result = recovery.restore(backup, volume, expected_hash=digest)
    assert result["files"] == 4
    for key in ("team", "direct", "linked", "version-only"):
        assert (volume/"files"/key).read_bytes() == (root/"files"/key).read_bytes()
    with factory() as db:
        assert SpaceService(db, OWNER).current()["enabled"]
    engine = _engine(volume / "db/task-center.sqlite3")
    try:
        with sessionmaker(engine)() as db:
            assert not db.scalar(text("SELECT count(*) FROM opc_pilots WHERE enabled=1"))
            assert db.scalar(text("SELECT count(*) FROM opc_spaces")) == 1
            assert db.scalar(text("SELECT count(*) FROM web_sessions")) == 0
            assert db.get(File, "material") and db.get(File, "direct") is None
            assert SpaceService(db, OWNER).current() == {"enabled":False, "space":None}
            pilot = SpaceService(db, ADMIN).pilot("alice")
            SpaceService(db, ADMIN).set_pilot(OWNER.id, True, pilot["version"])
            assert SpaceService(db, OWNER).current()["space"]["id"] == space["id"]
    finally:
        engine.dispose()
    # 单独破坏一次性测试副本中的文件，校验失败不得发布部分恢复卷。
    (backup / "files/direct").write_bytes(b"damaged")
    with pytest.raises(AppError):
        recovery.restore(backup, root / "bad", expected_hash=digest)
    assert not (root / "bad").exists()


@pytest.mark.parametrize("origin", ["empty", "0046"])
def test_upgraded_live_lease_is_not_replayed_by_offline_drill(tmp_path, monkeypatch, origin):
    _clock(monkeypatch)
    monkeypatch.delenv("TASK_CENTER_OPC_ENABLED", raising=False)
    base = tmp_path / "baseline.db"
    _migrate(base, "head" if origin == "empty" else origin)
    first = _engine(base)
    try:
        with sessionmaker(first)() as db:
            token = _seed(db)
            if origin != "empty":
                _legacy_rows(db)
    finally:
        first.dispose()
    active = tmp_path / "current.db"
    _copy(base, active)
    _migrate(active, "head")
    engine = _engine(active)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(database, "SessionLocal", factory)
    monkeypatch.setattr(ops, "engine", engine)
    monkeypatch.setattr(ops, "DATA_DIR", tmp_path)
    team = TeamCase(factory, token, origin != "empty")
    try:
        task = team.action(team.create("账单核对", customer_id="a"), "publish")
        task = team.action(task, "set_ai_execution", WORKER, ai_execution_confirmed=True,
                           ai_instructions="仅核对隔离测试的合成客户账单，保留对账结果和差异说明。")
        lease = team.subscription("claim_task", task, expected_version=task["version"], request_id="claim")
        before = unchanged_rows(factory)
        monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
        with factory() as db:
            SpaceService(db, LEGACY_ADMIN).set_pilot(WORKER.id, True, 0)
            personal = SpaceService(db, WORKER)
            space = personal.create("核对工作室", "Asia/Shanghai", "new")
            personal.add_customer(space["id"], "合成客户甲", "same")
            assert personal.current()["device_busy"]
        point, restored = tmp_path / "point", tmp_path / "disconnected"
        point.mkdir()
        ops._write_snapshot(point)
        result = recovery.restore(point, restored, upgrade=True, expected_hash=ops.sha256(point/"manifest.json"))
        assert result["revision"] == recovery.head()
        assert all(result["quarantined"][name] == 1 for name in ("task_leases", "agent_credentials", "opc_pilots"))
        with closing(sqlite3.connect(restored/"db/task-center.sqlite3")) as conn:
            assert conn.execute("SELECT count(*) FROM task_leases WHERE active=1").fetchone() == (0,)
            assert conn.execute("SELECT count(*) FROM opc_pilots WHERE enabled=1").fetchone() == (0,)
            assert conn.execute("SELECT count(*) FROM agent_run_requests WHERE status='pending'").fetchone() == (0,)
            assert conn.execute("SELECT version,acceptor_id FROM tasks WHERE id=?", (task["id"],)).fetchone() == (
                lease["version"], LEGACY_ADMIN.id)
            assert conn.execute("SELECT name FROM opc_customers").fetchall() == [("合成客户甲",)]
            assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "0")
        original = team.subscription("get_task", task)
        assert original["execution_lease"]["lease_id"] == lease["lease_id"]
        assert original["acceptor_id"] == LEGACY_ADMIN.id
        assert unchanged_rows(factory) == before
    finally:
        engine.dispose()


def test_recovery_point_preview_shows_only_team_counts_and_keeps_private_data_offline(mixed_backup):
    _, factory, root, _, _ = mixed_backup
    with factory() as db:
        point = recovery.create(recovery.Policy(keep=1), db, ADMIN)
        public = recovery.preview(point["id"], db, ADMIN)
    assert {k:v["count"] for k, v in public["business"].items()} == {
        "tasks":2, "deliveries":0, "files":1, "report_snapshots":0}
    assert public["files"] == 1
    assert public["business_scope"] == "team"
    assert not any("sha256" in entry for entry in public["business"].values())
    offline = recovery.restore(root/"recovery"/point["id"], root/"isolated", expected_hash=point["manifest_sha256"])
    assert {k:v["count"] for k, v in offline["business"].items()} == {
        "tasks":5, "deliveries":1, "files":4, "report_snapshots":0}


@pytest.mark.parametrize("source", ["empty", "0046"])
def test_restore_with_real_migration_head_and_original_volume_unchanged(tmp_path, monkeypatch, source):
    initial = tmp_path/"initial.db"
    revision = recovery.head() if source == "empty" else source
    _migrate(initial, revision)
    engine = _engine(initial)
    monkeypatch.setattr(ops, "engine", engine)
    monkeypatch.setattr(ops, "DATA_DIR", tmp_path)
    point = tmp_path / "point"
    point.mkdir()
    try:
        if source != "empty":
            with sessionmaker(engine)() as db:
                _seed(db)
                _legacy_rows(db)
        ops._write_snapshot(point)
        before = ops.sha256(point / "manifest.json")
        for upgrade in (False, True):
            destination = tmp_path/("upgrade" if upgrade else "rollback")
            res = recovery.restore(point, destination, upgrade=upgrade, expected_hash=before)
            assert res["revision"] == (recovery.head() if upgrade else revision)
            assert res["business"]["tasks"]["count"] == int(source != "empty")
            with closing(sqlite3.connect(destination/"db/task-center.sqlite3")) as conn:
                assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
                assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
                assert conn.execute("SELECT count(*) FROM agent_credentials WHERE active=1").fetchone() == (0,)
                if source != "empty":
                    assert conn.execute("SELECT acceptor_id FROM tasks WHERE id='old'").fetchone() == (LEGACY_ADMIN.id,)
                    assert conn.execute("SELECT created_by FROM deliveries WHERE id='old-v1'").fetchone() == (WORKER.id,)
        assert ops.sha256(point/"manifest.json") == before
        with closing(sqlite3.connect(initial)) as original:
            assert original.execute("SELECT version_num FROM alembic_version").fetchone() == (revision,)
            assert original.execute("SELECT count(*) FROM agent_credentials WHERE active=1").fetchone() == (int(source != "empty"),)
    finally:
        engine.dispose()
