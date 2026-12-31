"""与实机演练用同一份原始输入，在无 MLX 的普通回归中模拟本机模型超时。"""
import httpx
import pytest

from opc_semantic_drill import SAMPLES, materialize
from test_api import api_ctx  # noqa: F401
from test_opc_goals import solo  # noqa: F401
from test_opc_plans import preview, reload_goal, save_plan
from test_opc_semantics import check_info, check_path, decision, private_model, responses


# 只列出有明确声明的复杂样本。其余仅有口语描述，断线后不能借用语义答案。
EXPLICIT = {
    "C06": ["批量归档"],
    "C17": ["订单导入", "配送查询"],
    "C20": ["历史版本", "文档批注"],
    "C26": ["材料归档"],
    "C27": ["对账查询"],
}


@pytest.mark.parametrize("key", SAMPLES)
def test_local_timeout_preserves_exact_template_through_save(solo, monkeypatch, tmp_path, key):
    s = solo
    team = s.web.get("/api/v1/model-config")
    assert team.is_success
    private_model(s, monkeypatch)
    folder = tmp_path / key
    folder.mkdir()
    # 原十单的材料摘要、编号、动作和依据在 materialize 中与上一版逐项对照。
    g = materialize(s, folder, SAMPLES[key])
    before = preview(s, g)
    rules = before.get("special_checks", [])
    if key.startswith("C"):
        assert [r["subject"] for r in rules] == EXPLICIT.get(key, [])
    else:
        assert len(rules) == 2
    info = check_info(s, g)
    assert info["can_send"] and info["recipient"]["provider"] == "opc_local"
    with monkeypatch.context() as mp:
        calls = responses(mp, httpx.ReadTimeout("offline"))
        failed = s.post(check_path(g), **decision(info))
        replay = s.post(check_path(g), **decision(info, request_id="retry-read"))
        assert replay == failed and len(calls) == 1
    assert failed["status"] == "unavailable" and failed["mode"] == "template"
    assert not failed.get("proposal") and preview(s, g) == before
    save_plan(s, g, before)
    saved = reload_goal(s, g)["plan"]
    assert saved.get("special_checks", []) == rules
    assert saved.get("context_refs", []) == before.get("context_refs", [])
    assert not saved.get("check_analysis") and not saved.get("proposal_id")
    assert s.web.get("/api/v1/model-config").json() == team.json()
