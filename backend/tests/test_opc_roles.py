"""岗位只有受限的版本档案，不成为组织成员。"""
import pytest
from sqlalchemy import text

from test_api import api_ctx  # noqa: F401
from test_opc_goals import API, ok, solo  # noqa: F401


def profiles(s):
    return ok(s.web.get(API+"/roles"))


def change(s, key, *, v=1, rid=None, **updates):
    return ok(s.web.put(API+"/roles/"+key, json=dict(expected_version=v, request_id=rid or key+str(v), **updates)))


def test_offline_sample_and_four_scopes_do_not_touch_organization_or_models(solo, monkeypatch):
    from task_center.integrations import providers
    s = solo
    monkeypatch.setattr(providers,"stream_provider",lambda *args,**kw:pytest.fail("外部模型被调用"))
    s.material(content="绝不能进入向导的私有资料")
    s.goal(title="仅本人可见的真实目标")
    def snapshot():
        with s.factory() as db:
            names = db.scalars(text("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"))
            return {name:db.scalar(text(f'SELECT count(*) FROM "{name}"')) for name in names}
    before = snapshot()
    roles = profiles(s)
    rows = {r["key"]:r for r in roles["items"]}
    assert set(rows) == {"manager","checker","writer","reviewer"}
    assert roles["policy"]["ceiling"] == "suggest" and roles["policy"]["planner"] == "template"
    assert rows["manager"]["write"] == [] and rows["checker"]["read"] == ["sources"]
    assert rows["writer"]["write"] == ["attempt_outputs"]
    assert rows["reviewer"]["fresh_session"] and not rows["reviewer"]["write"]
    for r in rows.values():
        assert r["version"] == 1 and r["credential_ref"] is None
        assert not set(r["tools"]).intersection({"approve","accept","publish","send","edit_source"})
        assert r["task_types"] == ["document"] and r["skill_version"] and r["output"] and r["fallback"]
    demo = s.post("/roles/sample",template="G17")
    assert demo["external_calls"] == 0 and demo["recipient"] == "local" and demo["denied"] and demo["report"]
    assert all(v not in str(demo) for v in ("私有资料","真实目标",s.customer["id"]))
    assert snapshot() == before


def test_versions_are_immutable_replay_safe_and_disabled_role_blocks_operations(solo):
    from task_center.opc.roles import Roles
    from task_center.core.errors import AppError
    from opc_samples import OWNER
    s = solo
    args = dict(skill_version=2, limit_minutes=12, profile="codex")
    current = change(s,"writer",**args)
    assert current["version"]==2 and current["credential_ref"]=="subscription:owner"
    assert current["evidence_index"] is True
    assert change(s,"writer",**args)==current
    change(s,"reviewer",profile="codex")
    assert profiles(s)["review_disclosure"]=="same_model_profile"
    change(s,"writer",v=2,enabled=False)
    history = ok(s.web.get(API+"/roles/writer/history"))["items"]
    assert history[1] == current and history[-1]["skill_version"]==1
    r = s.web.put(API+"/roles/writer",json=dict(request_id="again",expected_version=2,enabled=True))
    assert r.status_code==409
    with s.factory() as db:
        roles = Roles(db,OWNER)
        with pytest.raises(AppError,match="停用"):
            roles.resolve(roles.home(),"writer",2)
    r = change(s,"manager",work_start="08:30",work_end="17:40",max_minutes=70)
    assert r["policy"]["max_minutes"]==70
    assert profiles(s)["policy"]["work_start"]=="08:30"
    s.login("bob")
    assert s.web.get(API+"/roles/writer/history").status_code==403


@pytest.mark.parametrize("values", [
    {"write":["team"]},{"tools":["accept"]},{"credential_ref":"fake-secret-value"},
    {"profile":"fake-secret-value"},{"work_start":"09:00"},{"limit_minutes":-1},
    {"fresh_session":False},{"skill_version":70},{"ceiling":"autonomous"}
])
def test_configuration_cannot_grant_business_authority_or_store_credentials(solo,values,caplog):
    r = solo.web.put(API+"/roles/reviewer",json=dict(request_id="edit",expected_version=1,**values))
    assert r.status_code in (400,422)
    result = ok(solo.web.get(API+"/roles/reviewer/history"))
    assert len(result["items"])==1 and "fake-secret-value" not in (str(result)+caplog.text+r.text)


def test_immutable_caps_deny_operations_even_if_input_claims_extra_tools():
    from task_center.opc.roles import initial, enforce
    from task_center.core.errors import AppError
    for key, attempt in (("manager", dict(write=["business"])),
                         ("checker",dict(read=["team_sources"])), ("writer",dict(write=["sources"])),
                         ("reviewer",dict(fresh_session=False)), ("reviewer",dict(tools=["accept"]))):
        role = initial(key)
        role["tools"].append("accept")
        with pytest.raises(AppError, match="超出"):
            enforce(role,**attempt)
    enforce(initial("writer"),write=["attempt_outputs"],tools=["write_output"])
    enforce(initial("checker"),read=["sources"])


def test_switch_does_not_change_users_members_or_task_assignment(solo):
    s = solo
    g = s.goal()
    def team():
        with s.factory() as db:
            return {table:db.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()
                    for table in ("users","teams","projects","team_members","project_members","tasks","task_owners")}
    old = team()
    change(s,"manager",work_start="10:00",work_end="19:00")
    change(s,"checker",enabled=False)
    assert old == team()
    assert not ok(s.web.get(API+"/goals/"+g["id"]))["task"]["ai_execution_confirmed"]
    bad = s.web.put(API+"/roles/manager",json=dict(expected_version=2,request_id="bad",work_start="20:00"))
    assert bad.status_code==400 and profiles(s)["policy"]["work_start"]=="10:00"
