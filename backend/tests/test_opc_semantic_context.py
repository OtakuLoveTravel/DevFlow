"""长段材料必须逐段给出判断。只有受限的同文档标题能够为下文提供原词。"""
import json

import pytest

from task_center.core.errors import AppError
from task_center.opc import semantics
from test_api import api_ctx  # noqa: F401
from test_opc_goals import solo  # noqa: F401
from test_opc_plans import reload_goal, save_plan
from test_opc_semantics import check_info, check_path, decision, private_model, responses
from test_opc_special_checks import scoped


STORY = ("当前版本 2.1\n"
         "请款清单\n"
         "财务在电脑里能看到全部列。\n"
         "一另存成 Excel 就丢了最后一栏。\n"
         "请查这张表导出时的问题。\n"
         "先前的验签这次不做。")
EXPORT = {"topic": "请款清单", "kind": "导出"}
RESULT = {"M1.1": "背景", "M1.2": "背景", "M1.3": [EXPORT], "M1.4": [EXPORT], "M1.5": "排除"}


def test_title_and_problem_remain_distinct_when_saved(solo, monkeypatch):
    s = solo
    private_model(s, monkeypatch)
    goal = scoped(s, STORY)
    info = check_info(s, goal)
    calls = responses(monkeypatch, json.dumps(RESULT))
    result = s.post(check_path(goal), **decision(info))
    assert result["status"] == "received" and result["calls"] == 1
    plan = result["proposal"]
    assert plan["special_checks"] == [semantics.check_item(1, "请款清单导出", ["M1"], semantics.ACTIONS["导出"])]
    facts = plan["check_analysis"]
    assert facts["lines"] == {"M1.1": 2, "M1.2": 3, "M1.3": 4, "M1.4": 5, "M1.5": 6}
    assert facts["evidence"] == [dict(EXPORT, ref=ref, topic_ref="M1.1", id="Z01") for ref in ("M1.3", "M1.4")]
    assert facts["excluded"] == ["M1.5"] and not facts["review"]
    assert "请款清单" not in calls[0][0]["content"] and json.loads(calls[0][1]["content"]) == info["summary"]
    saved = save_plan(s, goal, plan, proposal_id=result["id"], scope_reviewed=True)
    assert saved["check_analysis"] == facts and len(calls) == 1
    assert reload_goal(s, goal)["task"]["status"] == "draft"


def test_even_two_lines_can_name_a_form_and_then_describe_the_problem(solo, monkeypatch):
    private_model(solo, monkeypatch)
    g = scoped(solo, "当前版本 2.1。\n退货凭条\n打在纸上时最底下的字少了一截。")
    responses(monkeypatch, json.dumps({"M1.1": "背景", "M1.2": [{"topic": "退货凭条", "kind": "打印"}]}))
    p = solo.post(check_path(g), **decision(check_info(solo, g)))["proposal"]
    assert p["check_analysis"]["evidence"][0]["topic_ref"] == "M1.1"


def test_indexed_repair_is_strict_and_uses_same_approved_data(solo, monkeypatch):
    private_model(solo, monkeypatch)
    g = scoped(solo, STORY)
    first = {k: v for k, v in RESULT.items() if k != "M1.2"}
    calls = responses(monkeypatch, json.dumps(first), json.dumps(RESULT))
    result = solo.post(check_path(g), **decision(check_info(solo, g)))
    assert result["status"] == "received" and result["calls"] == 2 and result["errors"] == ["CHECKS_INVALID"]
    assert calls[0][1] == calls[1][1] and all(x in calls[1][0]["content"] for x in RESULT)
    assert "请款清单" not in calls[1][0]["content"]


@pytest.mark.parametrize("broken", [
    {**RESULT, "M2.1": "背景"},
    {k: v for k, v in RESULT.items() if k != "M1.2"},
    {**RESULT, "M1.2": []},
    {**RESULT, "M1.3": ["导出"]},
    {**RESULT, "M1.3": [EXPORT, EXPORT]},
    {**RESULT, "M1.3": [dict(EXPORT, ref="M2.4")]},
    {**RESULT, "M1.3": [dict(EXPORT, topic_ref="M1.1")]},
    {**RESULT, "M1.3": [{"kind": "背景", "topic": ""}]},
    {**RESULT, "M1.3": [dict(EXPORT, kind="提交")]},
    {**RESULT, "M1.1": "排除"},
    {**RESULT, "M1.1": "待核"},
    {**RESULT, "M1.1": "自动批准"},
    {**RESULT, "M1.2": "待核"},
    {**RESULT, "M1.2": [dict(EXPORT, topic="电脑", kind="预览")]},
    '{"M1.1":"背景",' + json.dumps(RESULT)[1:],
])
def test_index_cannot_drop_lines_inject_fields_or_borrow_an_unconfirmed_title(broken):
    text = {"M1."+str(i): line for i, line in enumerate(STORY.splitlines()[1:], 1)}
    with pytest.raises(AppError):
        semantics.validate(broken if isinstance(broken, str) else json.dumps(broken), text, [],
                           lines={k: i for i, k in enumerate(text, 2)})


@pytest.mark.parametrize("title,other,problem,alias,line", [
    ("请款清单", "上午各点都核对过", "另存时少了两列", "M2.1", 4),
    ("请款清单", "收款报表", "另存时少了两列", "M1.3", 4),
    ("请款清单", "上一项已经撤回", "导出时少了两列", "M1.3", 4),
    ("请款清单", "是否需要复核还没定", "导出时少了两列", "M1.3", 4),
    ("请款清单", "一切正常", "发货单导出时缺了两列", "M1.3", 4),
    ("请款清单", "一切正常", "入库表导出时缺了两列", "M1.3", 4),
    ("请款清单", "一切正常", "换个话题，另存时少了两列", "M1.3", 4),
    ("请款清单", "一切正常", "另存时少了两列", "M1.3", 8),
    ("请款清单", "一切正常", "另存时少了两列", "M1.3", 5),
    ("请款清单", "一切正常", "另存时少了两列", "M1.3", 3),
    ("请款清单已撤回", "一切正常", "另存时少了两列", "M1.3", 4),
    ("早会上讨论了请款清单", "一切正常", "另存时少了两列", "M1.3", 4),
])
def test_title_must_be_a_nearby_intact_heading_in_the_same_source(title, other, problem, alias, line):
    text = {"M1.1": title, "M1.2": other, alias: problem, "M2.2": "补记", "M2.3": "辛苦大家"}
    response = {ref: [EXPORT] if ref == alias else "背景" for ref in text}
    with pytest.raises(AppError):
        semantics.validate(json.dumps(response), text, [], lines={"M1.1": 2, "M1.2": 3, alias: line,
                                                                  "M2.2": 10, "M2.3": 11})


def test_metadata_or_comparison_objects_do_not_create_work_even_when_the_model_suggests_them():
    fragments = {"M1.1": "门店补件", "M1.2": "两地使用的日历不同", "M1.3": "请检查发货单打印",
                 "M1.4": "旧季度安排待定", "M1.5": "之前的统计撤回"}
    result = {"M1.1": [{"topic": "门店补件", "kind": "导入"}], "M1.2": [{"topic": "日历", "kind": "时间"}],
              "M1.3": [{"topic": "发货单", "kind": "打印"}], "M1.4": "待核", "M1.5": "排除"}
    checked = semantics.validate(json.dumps(result), fragments, [])
    assert [e["topic"] for e in checked["evidence"]] == ["发货单"]
    assert checked["review"] == ["M1.1", "M1.2", "M1.4"] and checked["excluded"] == ["M1.5"]


def test_payment_detail_names_are_verifiable_and_not_permission_to_issue_a_payment():
    data = {"M1.1": "付款明细另存成 Excel 少了两列", "M1.2": "请款单纸上缺了页脚"}
    rows = [dict(ref="M1.1", topic="付款明细", kind="导出"), dict(ref="M1.2", topic="请款单", kind="打印")]
    facts = semantics.validate(json.dumps({"rows": rows}), data, [])
    assert facts["evidence"] == rows
    for action in ("马上付款", "替人付款", "付款并批准", "请处理"):
        with pytest.raises(AppError):
            semantics.validate(json.dumps({"rows": [dict(ref="M1.1", topic=action, kind="其他")]}),
                               {"M1.1": action+"完成后请通知我"}, [])
