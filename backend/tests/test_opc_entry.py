"""P0-05 团队只返回入口权限。本人进入个人工作台时只看到设备占用状态。"""
import pytest
from sqlalchemy import select, text

from opc_samples import ADMIN, OWNER
from test_api import api_ctx  # noqa: F401
from test_mcp import mcp_db, published_task  # noqa: F401
from task_center.entrypoints.mcp.service import dispatch
from task_center.entrypoints.mcp.models import TaskLease
from task_center.models import Task
from task_center.opc.service import SpaceService

API = "/api/v1"


def test_navigation_and_customer_access_are_live_and_owner_only(api_ctx, monkeypatch):
    web, login, _, _ = api_ctx
    monkeypatch.delenv("TASK_CENTER_OPC_ENABLED", raising=False)
    login("admin")
    assert "opc_admin" not in web.get(API+"/bootstrap").json()["user"]
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
    admin = web.get(API+"/bootstrap").json()["user"]
    assert admin["opc_admin"] and not admin.get("opc_available")
    pilot = API+"/opc/pilots/alice"
    assert web.put(pilot, json=dict(enabled=True, expected_version=0)).is_success
    login("alice")
    user = web.get(API+"/bootstrap").json()["user"]
    assert user["opc_available"] and not user.get("opc_admin")
    assert web.get(API+"/auth/me").json()["opc_available"]
    first = web.get(API+"/opc/space").json()
    assert first["owner_id"] == "alice" and not first["device_busy"] and not first["customers"]
    space = web.post(API+"/opc/spaces", json=dict(name="个人工作室", timezone="Asia/Shanghai",request_id="setup")).json()
    path = API+"/opc/spaces/"+space["id"]+"/customers"
    params = dict(name="同名客户", request_id="local")
    assert web.post(path, json=dict(**params, owner_id="bob")).status_code == 422
    assert web.post(path, json=params).is_success
    assert web.post(path, json=params).is_success
    personal = web.get(API+"/opc/space").json()
    assert len(personal["customers"]) == 1 and personal["customers"][0]["name"] == "同名客户"
    for path_in_team in ("/auth/me", "/bootstrap", "/customers"):
        body = web.get(API+path_in_team).text
        assert "个人工作室" not in body and "同名客户" not in body and space["project_id"] not in body
    login("admin")
    assert web.post(path, json=params).status_code == 403
    assert web.put(pilot, json=dict(enabled=False, expected_version=1)).is_success
    login("alice")
    assert not web.get(API+"/bootstrap").json()["user"].get("opc_available")
    assert web.get(API+"/opc/space").json() == dict(enabled=False, space=None)
    assert web.post(path, json=params).status_code == 403


def test_two_tabs_cannot_reuse_a_different_signed_in_user(api_ctx, monkeypatch):
    web, login, _, _ = api_ctx
    login("alice")
    header = {"X-DevFlow-Account":"alice"}
    assert web.get(API+"/bootstrap", headers=header).is_success
    login("bob")
    for path in ("/bootstrap", "/opc/space", "/tasks"):
        result = web.get(API+path, headers=header)
        assert result.status_code == 401 and result.json()["code"] == "SESSION_CHANGED"
    assert web.get(API+"/bootstrap").json()["user"]["id"] == "bob"


def test_real_team_lease_survives_personal_entry_creation_archive_and_pilot_revocation(mcp_db, monkeypatch):
    factory = mcp_db["factory"]
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
    task = published_task(mcp_db, title="团队私有上下文")
    claim = dispatch(mcp_db["token"], "claim_task",
                     dict(task_id=task["id"], expected_version=task["version"], request_id="once"))["data"]
    with factory() as db:
        def rows():
            return [[tuple(r) for r in db.execute(text(f"SELECT * FROM {name} ORDER BY id"))]
                    for name in ("tasks","task_leases","task_events","notification_outbox","agent_run_requests")]
        initial = rows()
        admin, owner = SpaceService(db, ADMIN), SpaceService(db, OWNER)
        admin.set_pilot(OWNER.id, True, 0)
        space = owner.create("个人工作室","Asia/Shanghai","mine")
        home = owner.current()
        assert home["device_busy"] is True
        assert all(value not in str(home) for value in (
            task["id"],task["number"],task["title"],claim["lease_id"],mcp_db["credential_id"]))
        owner.archive(space["id"],1,"only-personal")
        assert owner.current()["space"]["status"] == "archived"
        admin.set_pilot(OWNER.id, False, 1)
        assert owner.current() == {"enabled":False,"space":None}
        assert rows() == initial
        assert db.get(Task,task["id"]).version == claim["version"]
        assert db.scalar(select(TaskLease.active))
