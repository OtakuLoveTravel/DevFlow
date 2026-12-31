"""六组两两对照。业务词相近，确认、撤回或问题起因不同。只测试草稿阶段的理解。"""
from hashlib import sha256
import json
import os

import pytest

from opc_semantic_drill import configure, materialize, model_service  # noqa: F401
from task_center.opc.semantics import ACTIONS
from opc_semantic_samples import Sample
from test_api import api_ctx  # noqa: F401
from test_opc_goals import solo  # noqa: F401
from test_opc_plans import preview, reload_goal
from test_opc_semantics import check_info, check_path, decision


pytestmark = pytest.mark.skipif(os.getenv("DEVFLOW_OPC_SYNTHETIC") != "1" or not os.getenv("OPC_MODEL_DIR"),
                                reason="需明确指定本机隔离环境和离线模型")
# 对照结果不参与提示或本地规则。第一组和第二组交换保留项，第三组更新后续邮件，
# 第四组区分显示重复与实际多入账，第五组改变决策状态，第六组区分日界和金额口径。
PAIRS = (
    Sample("V01A", "核销单只查纸张", (
        "当前版本 2.1。\n核销单打印出来会少一栏，请列入这次复查。\n核销单导出后少一栏的事这次不做。",),
        (("M1", "打印", "核销单"),), ("导出",)),
    Sample("V01B", "核销单只查电子表格", (
        "当前版本 2.1。\n核销单打印出来少一栏的事这次不做。\n核销单导出后会少一栏，请列入这次复查。",),
        (("M1", "导出", "核销单"),), ("打印",)),
    Sample("V02A", "先查谁能打开", (
        "当前版本 2.1。\n报价表只许主管打开，实习生却也能点进去，请核实谁能看报价表。\n"
        "卡号中间几位是否遮盖，留到下期。",),
        (("M1", "权限", "报价表"),), ("卡号",)),
    Sample("V02B", "先查能看到几位", (
        "当前版本 2.1。\n报价表只许主管打开，实习生却也能点进去，谁能看报价表留到下期。\n"
        "卡号中间几位应该用星号遮盖，现在一位都没遮住，请核实。",),
        (("M1", "脱敏", "卡号"),), ("报价表",)),
    Sample("V03A", "以第二封信里的装箱单为准", (
        "当前版本 2.1。上周曾提出核实装箱单打印。\n上周也曾提出核实送货单查询。",
        "更正，送货单查询已撤回。\n这轮只核对装箱单，纸上最后一行少了半截。"),
        (("M2", "打印", "装箱单"),), ("送货单",)),
    Sample("V03B", "以第二封信里的送货单为准", (
        "当前版本 2.1。上周曾提出核实装箱单打印。\n上周也曾提出核实送货单查询。",
        "更正，装箱单打印已撤回。\n这轮只核对送货单，按收货单位名称怎么搜都搜不到。"),
        (("M2", "查询", "送货单"),), ("装箱单",)),
    Sample("V04A", "重复只在翻页时出现", (
        "当前版本 2.1。\n流水榜翻页时上一页末行在下一页又出现一次，想核对同分记录的先后次序。\n"
        "收款单是否重复入账本轮不查。",),
        (("M1", "排序", "流水榜"),), ("收款单",)),
    Sample("V04B", "款项已经重记", (
        "当前版本 2.1。\n流水榜翻页时同分记录的先后次序本轮不查。\n"
        "收款单在重连之后出现同一笔款重复入账，请核对。",),
        (("M1", "去重", "收款单"),), ("流水榜",)),
    Sample("V05A", "没拍板时留给本人", (
        "当前版本 2.1。\n排班表能否按班次筛选要不要一起核实，会上还没定。\n值班卡打印已撤回。",),
        (), ("排班表", "值班卡"), True),
    Sample("V05B", "拍板后只查筛选", (
        "当前版本 2.1。\n排班表能否按班次筛选，会上已决定这次要核实。\n值班卡打印已撤回。",),
        (("M1", "筛选", "排班表"),), ("值班卡",)),
    Sample("V06A", "差额来自日期归属", (
        "当前版本 2.1。\n两地的月末合计差了一点。\n先核对对账簿的跨日归属，凌晨的款落在了上个月。\n"
        "折让表的舍入顺序不在本次范围。",),
        (("M1", "时间", "对账簿"),), ("折让表",)),
    Sample("V06B", "差额来自舍入顺序", (
        "当前版本 2.1。\n两地的月末合计差了一点。\n对账簿的跨日归属不在本次范围。\n"
        "先核对折让表的舍入顺序，分行四舍五入和加完再取两位有差别。",),
        (("M1", "精度", "折让表"),), ("对账簿",)),
)


@pytest.fixture(scope="module")
def contrast(model_service):
    proof, service, meta = model_service
    results = []
    yield proof, service, results
    report = dict(**meta, runner=None, scope="draft_only", rows=results)
    (proof / "pairs.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


@pytest.mark.parametrize("item", PAIRS, ids=[item.key for item in PAIRS])
def test_same_vocabulary_different_scope(solo, monkeypatch, contrast, item):
    s = solo
    proof, model, results = contrast
    folder = proof / item.key
    folder.mkdir()
    team = s.web.get("/api/v1/model-config")
    assert team.is_success
    configure(s, monkeypatch, model, role_version=1)
    goal = materialize(s, folder, item)
    assert not preview(s, goal).get("special_checks")
    packet = check_info(s, goal)
    assert packet["can_send"] and packet["summary"]["known"] == []
    response = s.post(check_path(goal), **decision(packet))
    assert reload_goal(s, goal) == goal and s.web.get("/api/v1/model-config").json() == team.json()
    plan = response.get("proposal") or {}
    record = dict(key=item.key, label=item.name, files={p.name: sha256(p.read_bytes()).hexdigest()
                  for p in folder.glob("*.txt")}, calls=response["calls"], errors=response["errors"],
                  status=response["status"], usage=response["usage"], checks=plan.get("special_checks", []),
                  analysis=plan.get("check_analysis"), team_model_equal=True, draft_unchanged=True, passed=False)
    results.append(record)
    print("PAIR", item.key, record["status"], [r["subject"] for r in record["checks"]], flush=True)
    assert record["status"] == "received" and 1 <= record["calls"] <= 2
    assert record["usage"][-1]["counts"]["completion_tokens"] > 0
    # 如果新邮件沿用了早先的事项，可以同时引用旧信，但必须以最后一封为依据。
    assert len(record["checks"]) == len(item.expected)
    for check, (alias, kind, name) in zip(record["checks"], item.expected, strict=True):
        assert name in check["subject"] and check["action"] == ACTIONS[kind]
        assert alias in check["sources"]
        assert all(name in item.materials[int(src[1:])-1] for src in check["sources"])
        assert all(word not in check["subject"] for word in item.excluded)
    if item.uncertain:
        assert "M1.1" in record["analysis"]["review"]
    record["passed"] = True
