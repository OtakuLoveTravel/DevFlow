"""P0-04 同一时点对比团队报表、导出、工位、搜索和通知。"""
from copy import deepcopy
from datetime import datetime, timezone
from io import BytesIO
import json

import pytest
from openpyxl import load_workbook
from sqlalchemy import event, func, select, text

from opc_samples import FILE_TEXT, PRIVATE, add_private
from test_api import api_ctx  # noqa: F401
from task_center import dashboard_analysis, extended, models, services, task_closure, team_flow
from task_center.core import database
from task_center.integrations import daily_reporting, mail, records, reporting, stage_reporting
from task_center.integrations.records import ExportJob, Notification, ReportSnapshot
from task_center.models import Customer, File, ProjectCustomer, ProjectMember, Task, WorkLog


API = "/api/v1"
DAY = "2026-12-09"
AT = DAY+"T02:00:00+00:00"
STAGE = {"team_id": "team", "date": DAY, "report_type": "team"}


class Frozen(datetime):
    @classmethod
    def now(cls, tz=None):
        stamp = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
        return stamp.astimezone(tz) if tz else stamp.replace(tzinfo=None)


@pytest.fixture
def sample(api_ctx, monkeypatch):
    web, login, factory, root = api_ctx
    monkeypatch.delenv("TASK_CENTER_OPC_ENABLED", raising=False)
    for module in (models, services, records, task_closure, team_flow, reporting, daily_reporting, extended,
                   stage_reporting, dashboard_analysis):
        if getattr(module, "datetime", None) is datetime:
            monkeypatch.setattr(module, "datetime", Frozen)
    monkeypatch.setattr(database, "SessionLocal", factory)
    monkeypatch.setattr(extended, "SessionLocal", factory)
    monkeypatch.setattr(extended, "DATA_DIR", root)
    (root/"snapshots").mkdir()
    with factory() as db:
        db.add(Customer(id="client", name="合成客户甲"))
        db.flush()
        db.add(ProjectCustomer(project_id="project", customer_id="client"))
        for key, status in (("public", "todo"), ("completed", "accepted")):
            db.add(Task(id=key, number="TEAM-"+key, title="合同核对", project_id="project",
                        customer_id="client", owner_team_id="team", assignee_id="alice", acceptor_id="admin",
                        status=status, created_at=AT, created_by="admin", updated_at=AT, start_date=DAY,
                        accepted_at=AT if status=="accepted" else None))
        db.flush()
        db.add(File(id="material", task_id="public", created_by="alice", filename="合同.txt",
                    storage_key="team", kind="source", ready=True, shared=True, size=12))
        db.add(WorkLog(id="minutes", task_id="public", user_id="alice", work_date=DAY, minutes=37))
        db.commit()
    login("admin")
    return web, login, factory, root


def enable(factory, monkeypatch):
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
    space = add_private(factory, title="合同核对")
    with factory() as db:
        db.execute(text("UPDATE tasks SET accepted_at=:at WHERE id='private-done'"), {"at": AT})
        db.execute(WorkLog.__table__.insert().values(id="machine", task_id="private-done",
                   work_date=DAY, minutes=888, user_id="alice", note=PRIVATE))
        db.execute(Notification.__table__.insert().values(id="secret-message", dedupe_key="task:private:publish:v1:alice",
                   task_id="private", recipient="alice@example.local", recipient_user_id="alice",
                   subject=PRIVATE, body=FILE_TEXT, status="failed"))
        db.commit()
    return space


def get(web, path, **params):
    response = web.get(API+path, params=params)
    assert response.status_code == 200, (path, response.text[:200])
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def cells(web):
    response = web.get(API+"/exports", params={"format": "xlsx"})
    assert response.is_success, response.text[:200]
    book = load_workbook(BytesIO(response.content), read_only=True)
    try:
        return {sheet.title: list(sheet.values) for sheet in book}
    finally:
        book.close()


def dashboard(web, monkeypatch):
    captured = []
    def local_reply(config, provider, model, messages, **kwargs):
        captured.append(json.loads(messages[-1]["content"]))
        yield {"type": "text_delta", "text": "团队样本"}
    monkeypatch.setattr(dashboard_analysis, "resolve_provider", lambda _: ({"name":"local"}, "local"))
    monkeypatch.setattr(dashboard_analysis, "stream_provider", local_reply)
    result = web.post(API+"/dashboard/analysis", json={})
    assert result.is_success, result.text[:200]
    return captured[0]


def team_readings(web, monkeypatch):
    similar = web.post(API+"/feature-06/search_similar_tasks",
                       json=dict(project_id="project", customer_id="client", query="合同"))
    assert similar.is_success, similar.text
    output = {path:get(web, "/"+path) for path in (
        "tasks", "documents", "customers", "projects", "teams", "users", "reports/summary",
        "feature-03/notifications", "team-flow", "dashboard/organization-signals", "notifications")}
    output["similar"] = similar.json()
    output["dashboard"] = dashboard(web, monkeypatch)
    output["daily"] = get(web, "/reports/daily", **STAGE)
    for cadence in ("weekly", "monthly"):
        output[cadence] = get(web, "/reports/stage", **STAGE, cadence=cadence)
    output["xlsx"] = cells(web)
    return output


def test_team_queries_are_identical_before_during_and_after_trial(sample, monkeypatch):
    web, login, factory, _ = sample
    before = team_readings(web, monkeypatch)
    assert before["dashboard"]["task_count"] == 2
    assert before["dashboard"]["status_counts"]["accepted"] == 1
    assert len(before["xlsx"]["任务明细"]) == 3
    assert "worklogs" not in before["reports/summary"]
    with factory() as db:
        assert db.scalar(select(func.sum(WorkLog.minutes))) == 37
    assert len(before["users"]) == 3 and len(before["customers"]) == 1
    assert len(before["documents"]["documents"]) == 1 and before["similar"]["items"]
    assert before["team-flow"]["desks"]
    assert before["daily"]["tasks"] and before["monthly"]["stage"]["totals"]["completed"] == 1
    assert before["weekly"]["stage"]["totals"]["completed"] == 1
    space = enable(factory, monkeypatch)
    for switch in ("1", "0"):
        monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", switch)
        after = team_readings(web, monkeypatch)
        with factory() as db:
            assert db.scalar(select(func.sum(WorkLog.minutes))) == 37
            assert db.scalar(text("SELECT sum(minutes) FROM work_logs")) == 925
        for view, expected in before.items():
            assert after[view] == expected, view
        data = json.dumps(after, ensure_ascii=False, default=str)
        assert all(value not in data for value in ("opc:", PRIVATE, FILE_TEXT, "private-done", "secret-message"))
        assert web.get(API+"/team-flow", params={"task_id":"private"}).status_code in (403, 404)
        assert web.get(API+"/exports", params={"task_ids":"public,private"}).status_code in (403, 404)
        assert web.get(API+"/reports/summary", params={"project_id":space["project_id"]}).status_code in (403, 404)
    login("alice")
    assert not any("private" in str(get(web,p)) for p in ("/team-flow","/feature-03/notifications","/documents"))


def test_user_permission_and_team_scope_key_and_legacy_download(sample, monkeypatch):
    web, login, factory, _ = sample
    admin = get(web,"/bootstrap")["user"]
    login("alice")
    with factory() as db:
        member = db.scalar(select(ProjectMember).filter_by(user_id="alice"))
        member.role = "manager"
        db.commit()
    account = get(web,"/bootstrap")["user"]
    assert account["team_scope_version"] != admin["team_scope_version"]
    assert get(web,"/bootstrap")["user"]["team_scope_version"] == account["team_scope_version"]
    created = web.post(API+"/exports/jobs", json={"format":"xlsx"})
    assert created.is_success
    job = created.json()["id"]
    path = API+"/exports/jobs/"+job+"/download"
    extended._process_export_jobs()
    assert web.get(path).status_code == 200
    with factory() as db:
        row = db.get(ExportJob, job)
        assert row.report_data["_scope"]["user_id"] == "alice"
        assert row.report_data["_scope"]["space"] == "team" and row.report_data["_scope"]["version"]
        clean = dict(row.report_data)
        clean.pop("_scope")
        row.report_data = dict(clean, _scope=dict(row.report_data["_scope"], user_id="admin"))
        db.commit()
    assert web.get(path).status_code == 403
    assert get(web,"/exports/jobs") == []
    with factory() as db:
        row = db.get(ExportJob, job)
        row.report_data = clean  # 旧版本正常报表仍可按原权限复核
        db.commit()
    enable(factory, monkeypatch)
    assert get(web,"/bootstrap")["user"]["team_scope_version"] == account["team_scope_version"]
    assert web.get(path).status_code == 200
    login("admin")
    assert web.get(path).status_code == 404 and get(web,"/exports/jobs") == []
    login("alice")
    with factory() as db:
        member = db.scalar(select(ProjectMember).filter_by(user_id="alice"))
        member.role = "member"
        db.commit()
    assert get(web,"/bootstrap")["user"]["team_scope_version"] != account["team_scope_version"]
    assert web.get(path).status_code == 403
    assert all(i["id"] != job for i in get(web, "/exports/jobs"))


def test_personal_scope_in_legacy_snapshot_and_download_never_returns_body(sample, monkeypatch):
    web, _, factory, root = sample
    space = enable(factory, monkeypatch)
    snapshot = web.post(API+"/reports/weekly/generate", json={"team_id":"team","week_start":"2026-12-07"})
    assert snapshot.is_success, snapshot.text
    sid = snapshot.json()["snapshot_id"]
    job = web.post(API+"/exports/jobs", json={}).json()["id"]
    extended._process_export_jobs()
    with factory() as db:
        row = db.get(ReportSnapshot, sid)
        data = deepcopy(row.data)
        data["_team_project_ids"] = [*data["_team_project_ids"], space["project_id"]]
        data["by_project"].append({"project_id":space["project_id"], "project_name": PRIVATE})
        row.data = data
        export = db.get(ExportJob, job)
        assert export.status == "complete"
        export.filters = {"project_id":space["project_id"], "q":PRIVATE}
        export.task_ids = ["public", "private"]
        (root/"snapshots"/export.storage_key).write_bytes(PRIVATE.encode())
        db.commit()
    for path in ("/reports/weekly", "/reports/weekly/export"):
        response = web.get(API+path, params=dict(team_id="team", snapshot_id=sid, week_start="2026-12-07"))
        assert response.status_code in (403,404), path
        assert PRIVATE not in response.text
    assert sid not in str(get(web,"/reports/weekly/history",team_id="team"))
    assert PRIVATE not in str(get(web,"/exports/jobs"))
    assert web.get(API+f"/exports/jobs/{job}/download").status_code in (403, 404)
    assert not web.post(API+"/exports/jobs",json={"filters":{"team_id":space["team_id"]}}).is_success


def test_notification_preview_never_routes_a_personal_task(sample, monkeypatch):
    web, _, factory, _ = sample
    space = enable(factory, monkeypatch)
    calls = []
    monkeypatch.setattr(mail, "send_message", lambda *a, **kw:calls.append(True))
    with factory() as db:
        ghost = Task(id="private", title=PRIVATE, project_id=space["project_id"], owner_team_id=space["team_id"],
                     assignee_id="alice", created_by="alice", status="todo", version=2)
        mail.enqueue_notification(db, ghost, "publish")
        db.commit()
        assert db.scalar(text("select count(*) from notification_outbox")) == 1
        assert not db.scalar(select(Notification.id))
        mail.enqueue_notification(db, db.get(Task, "public"), "publish")
        db.commit()
    notices = get(web,"/notifications")
    assert len(notices) == 1 and notices[0]["status"] == "preview"
    assert notices[0]["task_id"] == "public" and "合同核对" in notices[0]["body"]
    assert all(value not in str(notices) for value in (PRIVATE, FILE_TEXT, "opc:", "secret-message"))
    assert get(web,"/dashboard/organization-signals")["mail_attention"] == 0
    mail.process_outbox()
    assert not calls


def test_checking_one_file_uses_the_file_index_even_with_private_links(sample, monkeypatch):
    _, _, factory, _ = sample
    enable(factory, monkeypatch)
    with factory() as db:
        conn = db.connection()
        queries = []
        event.listen(conn, "before_cursor_execute", lambda c, cur, stmt, params, *_:queries.append((stmt, params)))
        assert db.get(File, "material").filename == "合同.txt"
        statement, params = queries[-1]
        plan = [r[3] for r in conn.exec_driver_sql("EXPLAIN QUERY PLAN "+statement, params)]
        assert any("SEARCH" in row and "ix_task_files_file_task" in row for row in plan), plan
        assert not any("SCAN task_files" in row for row in plan)
        assert any("ix_opc_private_task_ids" in row for row in plan), plan
        assert not any(row.startswith("SCAN deliveries") for row in plan), plan
        assert db.get(File, "linked") is None
        assert db.get(File, "direct") is None


def test_file_scope_index_upgrades_and_downgrades_without_changing_links(tmp_path):
    from contextlib import closing
    import sqlite3
    from alembic import command
    from alembic.config import Config
    from sqlalchemy.orm import Session
    from opc_baseline import BACKEND, _engine, _legacy_rows, _seed
    from task_center.models import TaskFile
    path = tmp_path/"team.db"
    cfg = Config(str(BACKEND/"alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND/"migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, "0047")
    engine = _engine(path)
    with Session(engine) as db:
        _seed(db)
        _legacy_rows(db)
        db.add(File(id="f", created_by="owner", filename="材料.txt"))
        db.flush()
        db.add(TaskFile(id="l", task_id="old", file_id="f", shared=True))
        db.commit()
    engine.dispose()
    for change, version in ((command.upgrade, "0048"), (command.upgrade, "0049"),
                            (command.downgrade, "0048"), (command.downgrade, "0047")):
        change(cfg, version)
        with closing(sqlite3.connect(path)) as db:
            indexes = {row[1] for row in db.execute("PRAGMA index_list(task_files)")}
            assert ("ix_task_files_file_task" in indexes) == (version>="0048")
            tasks = {row[1] for row in db.execute("PRAGMA index_list(tasks)")}
            assert ("ix_opc_private_task_ids" in tasks) == (version=="0049")
            assert db.execute("SELECT * FROM task_files").fetchall() == [("l","old","f",1)]
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
