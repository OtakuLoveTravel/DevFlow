"""个人决策、控制和审计。用本人网页访问独立合成库。"""
from test_api import api_ctx  # noqa: F401
from test_opc_browser import ORIGIN, browser_ui, check_size, click, pytestmark  # noqa: F401
from test_opc_business_browser import desk_page
from test_opc_decisions import conflict, inbox, team_mail
from test_opc_goals import solo  # noqa: F401
from test_opc_plans import reload_goal
from test_opc_protocol import linked  # noqa: F401


def test_owner_decision_on_desk_inbox_and_mobile_link(browser_ui,solo):
    from playwright.sync_api import expect
    s=solo
    before=team_mail(s)
    g=conflict(s)
    page=desk_page(browser_ui)
    expect(page.locator(".goal-row")).to_contain_text("影响步骤 · 5")
    box=page.locator(".decision-inbox")
    expect(box.locator("summary")).to_contain_text("未读 1")
    box.locator("summary").click()
    row,=inbox(s)["items"]
    expect(box.locator("a")).to_have_attribute("href",row["href"])
    assert "客户甲" not in box.inner_text() and "2.1" not in box.inner_text()
    box.locator("a").click()
    panel=page.locator(".decision-panel").first
    expect(panel).to_contain_text("登记表.txt")
    expect(panel).to_contain_text("实施记录.txt")
    expect(panel).to_contain_text("S1、S3、S4")
    expect(panel).to_contain_text("S5、S6")
    expect(panel).to_contain_text("费用未知")
    for w,h in ((1366,850),(390,844)):
        page.set_viewport_size({"width":w,"height":h})
        panel.evaluate("n=>n.scrollIntoView({block:'start'})")
        check_size(page,"p3-decision-"+str(w))
    click(page,"标为已读")
    expect(panel).to_contain_text("已读，仍待决定")
    click(page,"← 今日经营")
    expect(box.locator("summary")).to_contain_text("未读 0")
    fallback=browser_ui[0].new_page()
    fallback.goto(ORIGIN+row["href"])
    expect(fallback.locator(".decision-panel")).to_contain_text("建议补充现场证据")
    assert reload_goal(s,g)["version"]==g["version"] and team_mail(s)==before
    missing=browser_ui[0].new_page()
    missing.goto(ORIGIN+"/opc#decision="+"0"*32)
    expect(missing.locator(".decision-fallback")).to_contain_text("请回到待决列表")
    expect(missing.locator(".goal-row")).to_have_count(1)
    assert not inbox(s)["unread"]


def answer_panel(page,option):
    page.locator(".goal-row").first.click()
    panel=page.locator(".answer-options")
    panel.locator("summary").click()
    panel.locator(f'input[value="{option}"]').check()
    return panel


def test_material_scope_review_offline_recheck_and_origin(browser_ui,solo):
    from playwright.sync_api import expect
    s=solo
    g=conflict(s)
    page=desk_page(browser_ui)
    panel=answer_panel(page,"evidence")
    page.get_by_label("证据名称",exact=True).fill("现场记录")
    page.get_by_label("现场证据正文").fill("现场版本 2.1")
    click(page,"存入个人资料并选中")
    expect(panel.get_by_text("现场记录 · v1",exact=True)).to_be_visible()
    click(page,"核对本次影响")
    expect(panel.locator(".answer-compare")).to_contain_text("新版须重新批准")
    expect(panel.locator(".answer-compare button")).to_be_disabled()
    for w,h in ((1366,850),(390,844)):
        page.set_viewport_size({"width":w,"height":h})
        panel.locator(".answer-compare").evaluate("n=>n.scrollIntoView({block:'start'})")
        check_size(page,"p3-compare-"+str(w))
    panel.locator(".answer-compare input").check()
    page.evaluate("window.dispatchEvent(new Event('offline'))")
    expect(page.locator(".answer-compare")).to_have_count(0)
    page.evaluate("window.dispatchEvent(new Event('online'))")
    expect(page.get_by_role("button",name="刷新",exact=True)).to_be_enabled()
    expect(page.locator(".answer-compare")).to_have_count(0)
    assert inbox(s)["unread"]==1
    page.reload()
    panel=answer_panel(page,"evidence")
    panel.get_by_label("现场记录 · v1").check()
    click(page,"核对本次影响")
    panel.locator(".answer-compare input").check()
    click(page,"确认本次答复")
    expect(page.locator(".decision-panel summary").first).to_contain_text("历史问题")
    page.locator(".decision-panel summary").first.click()
    expect(page.locator(".answer-receipt")).to_contain_text("重新批准计划 v2")
    assert reload_goal(s,g)["plan"]["version"]==2
    assert not inbox(s)["items"]


def test_old_preview_shows_changed_cost_before_reading_latest(browser_ui,solo):
    from playwright.sync_api import expect
    from test_opc_roles import change
    g=conflict(solo)
    page=desk_page(browser_ui)
    panel=answer_panel(page,"change")
    click(page,"核对本次影响")
    expect(panel.locator(".answer-columns")).to_contain_text("编制通用手册")
    panel.locator(".answer-compare input").check()
    change(solo,"manager",max_minutes=90)
    click(page,"确认本次答复")
    expect(panel.get_by_role("alert")).to_contain_text("费用或额度")
    expect(panel.locator(".answer-compare")).to_have_count(0)
    click(page,"读取新版")
    expect(page.locator(".decision-panel")).to_contain_text("90 分钟")
    assert reload_goal(solo,g)["plan"]["version"]==1
    assert inbox(solo)["unread"]==1


def test_preapproved_options_show_real_adjustments_and_new_approval_on_change(browser_ui,linked,monkeypatch):
    from playwright.sync_api import expect
    from test_opc_autonomy import adjustable
    from test_opc_schedule import turn
    s=linked
    before=team_mail(s)
    _,_,g=adjustable(s,monkeypatch)
    page=desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    panel=page.locator(".grant-panel")
    panel.locator(".limits summary").focus()
    page.keyboard.press("Enter")
    expect(panel.locator(".adjustments")).to_have_count(0)
    expect(panel.locator(".limits dt")).to_have_count(3)
    expect(panel.locator("#goal-level")).to_have_value("fixed")
    panel.locator("#goal-level").select_option("bounded")
    panel.locator("form").get_by_role("checkbox",name="增加一次只读核对").check()
    panel.locator("form").get_by_role("checkbox",name="允许一次文件质量返工").check()
    panel.locator("form").get_by_role("checkbox",name="允许先准备通用骨架").check()
    panel.locator("#writer-alt").select_option("3")
    panel.locator('form input[type="checkbox"]').last.check()
    panel.locator("#grant-tries").fill("6")
    click(page,"核对授权范围")
    expect(panel.get_by_role("alert")).to_contain_text("一次尝试")
    panel.locator("#grant-tries").fill("12")
    click(page,"核对授权范围")
    expect(panel.locator(".rule-summary")).to_contain_text("v4 → v3")
    expect(panel.locator(".rule-summary")).to_contain_text("计入原额度")
    expect(panel.locator(".rule-summary")).to_contain_text("再未通过转本人")
    panel.get_by_role("checkbox",name="确认原主单由 AI 执行").check()
    panel.locator("#grant-tries").fill("10")
    expect(panel.locator(".grant-summary")).to_have_count(0)
    click(page,"核对授权范围")
    expect(panel.get_by_role("checkbox",name="确认原主单由 AI 执行")).not_to_be_checked()
    panel.get_by_role("checkbox",name="确认原主单由 AI 执行").check()
    panel.get_by_role("checkbox",name="仅授权本轮计划、设备和材料").check()
    click(page,"确认本轮执行授权")
    expect(panel.get_by_role("status")).to_contain_text("双层授权有效")
    assert turn(s)==1
    click(page,"刷新")
    log=panel.locator(".adjustments")
    log.locator("summary").click()
    expect(log).to_contain_text("计划 v1 → v2")
    expect(log).to_contain_text("新增只读核对 Q1")
    expect(log).to_contain_text("先写通用骨架")
    expect(log).to_contain_text("费用变化未知")
    for w,h in ((1366,850),(390,844)):
        page.set_viewport_size({"width":w,"height":h})
        panel.evaluate("n=>n.scrollIntoView({block:'start'})")
        check_size(page,"p3-autonomy-"+str(w))
    panel.locator(".reconsider summary").click()
    panel.locator("#scope-reason").select_option("criteria")
    expect(panel.locator(".reconsider button")).to_be_disabled()
    panel.locator(".reconsider input").check()
    click(page,"撤权并重新审批")
    expect(panel.locator(".line b").first).to_have_text("已撤回")
    assert not reload_goal(s,g)["task"]["ai_execution_confirmed"] and team_mail(s)==before


def test_personal_ledger_unknown_quote_partial_and_final_invoice(browser_ui,linked):
    from playwright.sync_api import expect
    from test_opc_budget import budget
    from test_opc_runner import ready,tick,order
    from test_opc_schedule import turn
    s=linked
    before=team_mail(s)
    ctx,d=ready(s)
    g=order(s,d)
    page=desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    panel=page.locator(".budget-panel")
    panel.locator(":scope > summary").focus()
    page.keyboard.press("Enter")
    expect(panel).to_contain_text("暂无自动调用")
    assert turn(s)==1 and tick(ctx)["state"]=="stopped"
    click(page,"刷新额度")
    expect(panel).to_contain_text("主单已更新")
    click(page,"刷新")
    expect(page.locator(".budget-panel .overview")).to_have_count(0)
    panel.locator(":scope > summary").click()
    expect(panel.locator(".overview")).to_contain_text("实际账单 未知")
    panel.locator(".calls summary").click()
    click(page,"登记或冲正账单")
    form=panel.locator(".bill")
    form.get_by_label("本条账单编号").fill("bill-local-1")
    form.get_by_label("实际金额").fill("-2")
    form.get_by_label("已核对原调用和账单凭据").check()
    click(page,"登记本条记录")
    expect(panel.get_by_role("alert")).to_contain_text("非负金额")
    form.get_by_label("实际金额").fill("0.123456")
    expect(form.locator("button")).to_be_disabled()
    form.get_by_label("该币种费用已结清").check()
    form.get_by_label("已核对原调用和账单凭据").check()
    click(page,"登记本条记录")
    expect(panel.locator(".overview")).to_contain_text("实际账单 CNY 0.123456")
    expect(panel).to_contain_text("待对账 0")
    assert budget(s,g)["actual"]=={"CNY":123456}
    for w,h in ((1366,850),(390,844)):
        page.set_viewport_size({"width":w,"height":h})
        panel.evaluate("n=>n.scrollIntoView({block:'start'})")
        check_size(page,"p3-budget-"+str(w))
    click(page,"登记或冲正账单")
    form.get_by_label("计量方式").select_option("reverse")
    form.get_by_label("本条账单编号").fill("correction-1")
    form.get_by_label("被冲正的账单编号").fill("bill-local-1")
    form.get_by_label("该币种费用已结清").check()
    form.get_by_label("已核对原调用和账单凭据").check()
    click(page,"登记本条记录")
    expect(panel.locator(".overview")).to_contain_text("实际账单 CNY 0")
    panel.locator(".edit-budget summary").click()
    panel.locator("#budget-mode").select_option("strict")
    panel.get_by_label("本单金额上限").fill("3.5")
    panel.locator("#rate-execution").fill("0.24")
    panel.get_by_label("已核对单价依据").check()
    click(page,"保存本单额度")
    expect(page.locator(".grant-panel .line b").first).to_have_text("已撤回")
    assert budget(s,g)["policy"]["max_micros"]==3500000
    assert not turn(s) and not reload_goal(s,g)["task"]["ai_execution_confirmed"]
    assert team_mail(s)==before


def test_quality_diff_and_transfer_to_owner(browser_ui,linked,monkeypatch):
    from playwright.sync_api import expect
    from test_opc_quality import twice
    from test_opc_schedule import turn
    s=linked
    ctx,d,g=twice(s,monkeypatch)
    page=desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    card=page.locator(".decision-panel").first
    expect(card).to_contain_text("已用完一次自动返工")
    expect(card).to_contain_text("计划版本 2.1 → 2.2")
    panel=page.locator(".quality-panel")
    panel.locator("summary").focus()
    page.keyboard.press("Enter")
    expect(panel.locator(".review-diff")).to_have_count(2)
    original=panel.locator(".review-diff").last
    expect(original).to_contain_text("可复用 S1、S2、S4")
    expect(original).to_contain_text("版本行")
    expect(original.locator(".step-diff").first.locator("button")).to_have_count(4)
    for w,h in ((1366,850),(390,844)):
        page.set_viewport_size({"width":w,"height":h})
        original.evaluate("n=>n.scrollIntoView({block:'start'})")
        check_size(page,"p3-rework-"+str(w))
    card.locator(".answer-options summary").click()
    card.locator('input[value="manual"]').check()
    click(page,"核对本次影响")
    expect(card.locator(".answer-compare")).to_contain_text("保留有效成果")
    card.locator(".answer-compare input").check()
    click(page,"确认本次答复")
    expect(card.locator("summary").first).to_contain_text("历史问题")
    expect(page.get_by_role("button",name="本人办理 S3")).to_be_enabled()
    assert not reload_goal(s,g)["task"]["ai_execution_confirmed"] and not turn(s)


def test_owner_sees_request_before_stop_and_manual_resume(browser_ui,linked):
    from playwright.sync_api import expect
    from test_opc_final import to_step
    from test_opc_leases import stop
    from test_opc_schedule import turn
    s=linked
    before=team_mail(s)
    c,g,a=to_step(s,1)
    page=desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    panel=page.locator(".goal-control")
    click(page,"暂停目标")
    expect(panel.get_by_role("button",name="确认暂停目标")).to_be_disabled()
    panel.locator("textarea").fill("先核对设备和已收资料")
    click(page,"确认暂停目标")
    expect(panel).to_contain_text("请求已收")
    expect(panel).to_contain_text("等待原端停机")
    expect(panel).not_to_contain_text("原端已停止")
    expect(page.get_by_role("button",name="本人办理 S1")).to_have_count(0)
    assert not turn(s)
    for w,h in ((1366,850),(390,844)):
        page.set_viewport_size({"width":w,"height":h})
        panel.evaluate("n=>n.scrollIntoView({block:'start'})")
        check_size(page,"p3-control-"+str(w))
    stop(c,a,outcome="interrupted")
    click(page,"核对停机状态")
    expect(panel).to_contain_text("原端已停止")
    expect(panel).to_contain_text("尚未办理完")
    panel.evaluate("n=>n.scrollIntoView({block:'start'})")
    check_size(page,"p3-stopped-390")
    click(page,"恢复办理")
    panel.locator("textarea").fill("由本人核实并继续")
    click(page,"确认恢复办理")
    expect(panel).to_contain_text("已恢复本人办理")
    expect(page.get_by_role("button",name="本人办理 S1")).to_have_count(1)
    assert not reload_goal(s,g)["task"]["ai_execution_confirmed"] and before==team_mail(s)


def test_partial_file_can_be_verified_and_downloaded_both_sides_of_takeover(browser_ui,linked):
    from hashlib import sha256
    from playwright.sync_api import expect
    from test_opc_recovery import at_step,disconnect
    from test_opc_runner import tick
    s=linked
    ctx,g=at_step(s,3)
    job,_=disconnect(ctx,"put_opc_output","after")
    page=desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    panel=page.locator(".goal-control")
    click(page,"本人接管")
    panel.locator("textarea").fill("核对本机文件并手工完成")
    click(page,"确认本人接管")
    expect(panel).to_contain_text("等待原端停机")
    expect(panel).to_contain_text("本地已登记 2")
    expect(panel).to_contain_text("平台已收 1")
    for stage in ("waiting_stop","applied"):
        if stage=="applied":
            assert tick(ctx)["stopped"]
            click(page,"核对停机状态")
            expect(panel).to_contain_text("原端已停止")
            expect(page.get_by_role("button",name="本人办理 S3")).to_have_count(1)
        with page.expect_download() as event:
            panel.locator(".row").click()
        downloaded=event.value
        assert sha256(downloaded.path().read_bytes()).hexdigest()==job["local_files"][0]["sha256"]
    panel.locator("summary").click()
    expect(panel).to_contain_text("仅保留在原端")
    expect(panel).to_contain_text(job["directory"]+"/outputs")
    page.set_viewport_size({"width":390,"height":844})
    panel.evaluate("n=>n.scrollIntoView({block:'start'})")
    check_size(page,"p3-partial-390")
    assert len(reload_goal(s,g)["control"]["latest"]["proof"]["registered"])==1


def test_switches_alert_lookup_and_manual_limits(browser_ui,linked,monkeypatch):
    from playwright.sync_api import expect
    from test_opc_oversight import overview
    from test_opc_runner import ready
    from test_opc_schedule import turn
    s=linked
    monkeypatch.setenv("TASK_CENTER_OPC_ADJUSTMENTS","1")
    _,d=ready(s)
    g=conflict(s,device=d)
    assert turn(s)==1
    page=desk_page(browser_ui)
    click(page,"开关与审计")
    panel=page.locator(".opc-operations")
    expect(panel.locator(".opc-alerts")).to_contain_text(g["task"]["number"])
    assert not any(v in panel.inner_text() for v in ("客户甲","登记表.txt","实施记录.txt"))
    for w,h in ((1366,850),(390,844)):
        page.set_viewport_size({"width":w,"height":h})
        panel.evaluate("e=>e.scrollIntoView({block:'start'})")
        check_size(page,"p3-operations-"+str(w))
    panel.locator(".opc-alerts button").first.click()
    history=panel.locator(".opc-trace")
    expect(history).to_contain_text(g["task"]["number"])
    expect(history).to_contain_text("待决问题")
    expect(history).to_contain_text("执行预约")
    history.evaluate("e=>e.scrollIntoView({block:'start'})")
    check_size(page,"p3-history-390")
    panel.locator("#opc-audit-number").fill("TC-FFFFFFFFFF")
    click(page,"查询记录")
    expect(history).to_have_count(0)
    expect(panel.locator("[role=alert]")).to_be_visible()
    click(page,"暂停自主调整")
    expect(panel).to_contain_text("影响 0 个目标")
    click(page,"确认暂停自主调整")
    expect(panel.get_by_role("button",name="恢复自主调整")).to_be_visible()
    click(page,"暂停自动派发")
    expect(panel).to_contain_text("影响 1 个目标")
    click(page,"确认暂停自动派发")
    expect(panel.get_by_role("button",name="恢复自动派发")).to_be_visible()
    assert not overview(s)["switches"]["effective"]["dispatch"] and not turn(s)
    assert not reload_goal(s,g)["task"]["ai_execution_confirmed"]
    click(page,"关闭审计")
    expect(panel).to_have_count(0)


def test_special_checks_freeze_old_issue_and_show_new_word_on_desktop_and_mobile(browser_ui, linked, monkeypatch):
    from playwright.sync_api import expect
    from test_opc_quality import sequence
    from test_opc_special_checks import start_scope, omit_items

    s = linked
    ctx, g = start_scope(s, monkeypatch)
    omit_items(s, ctx)
    sequence(s, ctx, "S4", "S5", "S3", "S5", "S6")
    g = reload_goal(s, g)
    before = g["quality"]["history"][0]["issue"]["sha256"]
    after = g["submissions"][0]["manifest"]["special_review"][0]["sha256"]
    assert before != after and g["task"]["status"] == "pending_review"
    page = desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    delivery = page.locator(".release .special-checks").first
    expect(delivery).to_contain_text("2 / 2")
    expect(delivery).to_contain_text("批量归档")
    expect(delivery).to_contain_text("附件预览")
    expect(delivery).to_contain_text("段落")
    expect(delivery).to_contain_text(after[:12])
    expect(delivery).not_to_contain_text(before[:12])
    page.locator(".quality-panel > summary").click()
    returned = page.locator(".quality-panel .special-checks")
    expect(returned).to_contain_text("1 / 2")
    expect(returned).to_contain_text("检查表缺少 Z02")
    expect(returned).to_contain_text(before[:12])
    expect(returned).not_to_contain_text(after[:12])
    for w, h in ((1366, 850), (390, 844)):
        page.set_viewport_size({"width": w, "height": h})
        for label, component in (("delivery", delivery), ("return", returned)):
            component.evaluate("node=>node.scrollIntoView({block:'center'})")
            check_size(page, "p3-special-" + label + "-" + str(w))
    assert reload_goal(s, g)["task"]["status"] == "pending_review"


def test_special_checks_visible_in_plan_and_copyable_in_manual_s3(browser_ui, solo):
    from playwright.sync_api import expect
    from test_opc_manual import complete, operate, start
    from test_opc_plans import save_plan
    from test_opc_special_checks import scoped

    s = solo
    g = scoped(s)
    page = desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    click(page, "预演六步计划")
    plan = page.locator(".plan-panel .special-checks")
    expect(plan).to_contain_text("批量归档")
    expect(plan).to_contain_text("附件预览")
    expect(plan).to_contain_text("记录0.txt")
    expect(plan).to_contain_text("M2")
    expect(plan).not_to_contain_text("内部备注")
    plan.evaluate("node=>node.scrollIntoView({block:'center'})")
    check_size(page, "p3-special-plan")
    page.close()
    save_plan(s, g)
    g = operate(s, reload_goal(s, g), "publish")
    for code in ("S1", "S2"):
        g = complete(s, g, code)
    g = start(s, g, "S3")
    page = desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    field = page.locator('[data-step="S3"] .special-checks textarea')
    expect(field).to_have_value("\n".join("□    " + row["line"] for row in g["plan"]["special_checks"]))
    field.focus()
    assert field.evaluate("node=>node.readOnly && node.selectionStart===0 && node.selectionEnd===node.value.length")
    page.set_viewport_size({"width": 390, "height": 844})
    field.evaluate("node=>node.scrollIntoView({block:'center'})")
    check_size(page, "p3-special-manual-390")


def test_semantic_preview_scope_receipt_save_and_reload(browser_ui, solo, monkeypatch):
    from playwright.sync_api import expect
    from test_opc_semantics import MORE, TEXT, VALID, private_model, responses, scoped

    s = solo
    private_model(s, monkeypatch)
    g = scoped(s, TEXT, MORE)
    calls = responses(monkeypatch, VALID)
    page = desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    planning = page.locator(".planning")
    click(page, "核对规划材料")
    expect(planning).not_to_contain_text("回执")
    planning.get_by_role("checkbox").check()
    click(page, "预览专项分析片段")
    expect(planning.locator(".passages")).to_contain_text("落到纸上")
    expect(planning).to_contain_text("个人空间专用")
    expect(planning).not_to_contain_text("TASK_CENTER_OPC_LOCAL")
    expect(planning).not_to_contain_text("13800138000")
    expect(planning).not_to_contain_text("example.invalid")
    expect(planning).to_contain_text("本地略过 2 段")
    expect(planning.get_by_role("checkbox")).not_to_be_checked()
    expect(planning.get_by_role("button", name="生成专项建议")).to_be_disabled()
    assert not calls
    for w, h in ((1366, 850), (390, 844)):
        page.set_viewport_size({"width": w, "height": h})
        planning.evaluate("n=>n.scrollIntoView({block:'start'})")
        check_size(page, "semantic-input-" + str(w))
    planning.get_by_role("checkbox").check()
    click(page, "生成专项建议")
    plan = page.locator(".plan-panel .special-checks")
    expect(plan).to_contain_text("回执打印")
    expect(plan).to_contain_text("M2.1")
    expect(plan).to_contain_text("待本人判断")
    expect(plan).to_contain_text("本地规则 1 · 语义补充 1")
    passages = planning.locator(".passages")
    expect(passages).to_contain_text("Z02 · 打印")
    expect(passages).to_contain_text("第2行")
    expect(passages).to_contain_text("已排除")
    click(page, "只看待判断")
    expect(passages).to_contain_text("还没定")
    expect(passages).not_to_contain_text("落到纸上")
    click(page, "显示全部片段")
    expect(passages).to_contain_text("落到纸上")
    save = page.get_by_role("button", name="保存计划版本", exact=True)
    expect(save).to_be_disabled()
    for w, h in ((1366, 850), (390, 844)):
        page.set_viewport_size({"width": w, "height": h})
        plan.evaluate("n=>n.scrollIntoView({block:'start'})")
        check_size(page, "semantic-checks-" + str(w))
        assert plan.evaluate("n=>n.scrollWidth<=n.clientWidth+1")
    assert len(calls) == 1 and not reload_goal(s, g)["plan"]
    page.locator(".review-scope input").check()
    step = page.locator(".plan-panel .node").nth(3)
    step.locator("summary").click()
    step.get_by_label("也等 S2").check()
    click(page, "核对调整")
    expect(save).to_be_disabled()
    expect(plan).to_contain_text("回执打印")
    page.locator(".review-scope input").check()
    save.click()
    expect(page.locator(".plan-panel h3")).to_contain_text("v1")
    expect(planning.locator(".passages")).to_have_count(0)
    assert reload_goal(s, g)["plan"]["nodes"][3]["requires"] == ["S1", "S2"]
    assert len(calls) == 1 and not reload_goal(s, g)["task"]["ai_execution_confirmed"]
    page.reload()
    page.locator(".goal-row").first.click()
    expect(plan).to_contain_text("M2.1")
    assert len(calls) == 1


def test_semantic_shows_separate_heading_and_issue_on_mobile_and_desktop(browser_ui, solo, monkeypatch):
    import json
    from playwright.sync_api import expect
    from test_opc_semantic_context import RESULT, STORY
    from test_opc_semantics import private_model, responses, scoped

    private_model(solo, monkeypatch)
    g = scoped(solo, STORY)
    calls = responses(monkeypatch, json.dumps(RESULT))
    page = desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    click(page, "预览专项分析片段")
    planning = page.locator(".planning")
    planning.get_by_role("checkbox").check()
    click(page, "生成专项建议")
    expect(planning.get_by_text("Z01 · 业务名称", exact=True)).to_have_count(1)
    expect(planning.get_by_text("Z01 · 导出", exact=True)).to_have_count(2)
    plan = page.locator(".plan-panel .special-checks")
    expect(plan.locator("li")).to_have_count(1)
    for phrase in ("请款清单导出", "名称 M1.1 第2行", "问题 M1.3 第4行", "问题 M1.4 第5行"):
        expect(plan).to_contain_text(phrase)
    for width in (390, 1366):
        page.set_viewport_size({"width": width, "height": 844})
        plan.evaluate("n=>n.scrollIntoView({block:'start'})")
        check_size(page, "semantic-heading-" + str(width))
        assert plan.evaluate("n=>n.scrollWidth<=n.clientWidth+1")
    assert len(calls) == 1 and reload_goal(solo, g)["task"]["status"] == "draft"


def test_semantic_unavailable_falls_back_and_preserves_explicit_rules(browser_ui, solo, monkeypatch):
    import httpx
    from playwright.sync_api import expect
    from test_opc_semantics import MORE, TEXT, configure_model, responses, scoped

    configure_model(solo, monkeypatch)
    g = scoped(solo, TEXT, MORE)
    calls = responses(monkeypatch, httpx.ReadTimeout("private error"))
    page = desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    click(page, "预览专项分析片段")
    planning = page.locator(".planning")
    planning.get_by_role("checkbox").check()
    click(page, "生成专项建议")
    expect(planning).to_contain_text("使用本地规则")
    expect(planning).not_to_contain_text("private error")
    plan = page.locator(".plan-panel .special-checks")
    expect(plan).to_contain_text("批量归档")
    expect(plan).not_to_contain_text("语义补充")
    assert len(calls) == 1 and not reload_goal(solo, g)["plan"]
