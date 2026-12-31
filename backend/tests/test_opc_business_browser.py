"""真实个人流程页面。每个用例使用独立数据库和登录会话。"""
from test_api import api_ctx  # noqa: F401
from test_opc_browser import ORIGIN, browser_ui, check_size, click, pytestmark, shot  # noqa: F401
from test_opc_goals import API, ok, setup_space, solo  # noqa: F401


def desk_page(browser_ui):
    page = browser_ui[0].new_page()
    page.set_default_timeout(6500)
    page.goto(ORIGIN+"/opc")
    page.locator(".opc-desk").wait_for()
    return page


def test_friday_goal_ambiguity_read_evidence_and_dedup(browser_ui, solo):
    from playwright.sync_api import expect
    s = solo
    s.post("/spaces/"+s.space["id"]+"/customers",name="客户甲",request_id="more")
    page = desk_page(browser_ui)
    click(page,"编辑示例")
    expect(page.locator("#goal-customer")).to_have_value("")
    expect(page.get_by_role("button",name="保存目标")).to_be_disabled()
    due = page.locator("#goal-due").input_value()
    from datetime import date
    assert date.fromisoformat(due[:10]).weekday() == 4 and due[11:] == "17:00"
    page.locator("#goal-customer").select_option(s.customer["id"])
    page.locator(".editor summary").click()
    page.locator("#source-name").fill("登记表.txt")
    page.get_by_label("材料正文").fill("登记表第一项 2.1")
    click(page,"保存并引用此版本")
    page.locator(".editor summary").click()
    expect(page.locator(".evidence input[type=checkbox]")).to_be_checked()
    page.get_by_label("引用位置").fill("第一项")
    page.locator(".editor summary").click()
    page.locator(".solo").evaluate("n=>n.scrollTo(0,0)")
    check_size(page,"p1-goal-1366")
    page.set_viewport_size({"width":390,"height":844})
    page.locator(".solo").evaluate("n=>n.scrollTo(0,0)")
    check_size(page,"p1-goal-390")
    click(page,"保存目标")
    expect(page.locator(".detail .tag")).to_have_text("草稿")
    page.locator(".sources button").click()
    expect(page.locator(".sources pre")).to_have_text("登记表第一项 2.1")
    click(page,"手动办理")
    expect(page.locator(".manual")).to_be_visible()
    page.locator(".solo").evaluate("n=>n.scrollTo(0, n.querySelector('.detail').offsetTop-90)")
    check_size(page,"p1-manual-390")
    page.set_viewport_size({"width":1366,"height":850})
    check_size(page,"p1-manual-1366")
    page.locator(".toolbar .link").first.click()
    click(page,"新建目标")
    click(page,"填入示例")
    page.locator("#goal-customer").select_option(s.customer["id"])
    click(page,"保存目标")
    page.get_by_text("打开原单",exact=False).click()
    expect(page.locator(".sources button")).to_be_visible()
    page.locator(".toolbar .link").first.click()
    click(page,"继续编辑")
    click(page,"保存目标")
    click(page,"另存为新目标")
    expect(page.locator(".detail .tag")).to_have_text("草稿")
    expect(page.locator(".detail")).to_contain_text("相似未结单")
    assert len(ok(s.web.get(API+"/goals"))["items"]) == 2
    click(page,"English")
    expect(page.locator(".detail .tag")).to_have_text("Draft")
    check_size(page,"p1-detail-en")


def test_offline_recovers_notes_without_writing_or_reusing_other_owner(browser_ui, solo):
    from playwright.sync_api import expect
    g = solo.goal()
    page = desk_page(browser_ui)
    page.locator(".goal-row").click()
    click(page,"手动办理")
    page.evaluate("window.dispatchEvent(new Event('offline'))")
    expect(page.locator(".opc-desk .warn")).to_contain_text("网络已断开")
    page.locator("#working-notes").fill("本页的未提交意见")
    calls = browser_ui[1]
    count = len(calls)
    page.evaluate("window.dispatchEvent(new Event('online'))")
    expect(page.locator("#working-notes")).to_have_value("本页的未提交意见")
    expect(page.locator(".opc-desk .warn")).to_have_count(0)
    assert ("GET", API+"/goals/"+g["id"],200) in calls[count:]
    assert all(m=="GET" for m,_,_ in calls[count:])
    # 模拟账号由另一个标签页切走，旧页重读身份后必须失效。
    setup_space(solo.web,solo.login,"bob")
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page).to_have_url(ORIGIN+"/")
    expect(page.locator(".opc-desk")).to_have_count(0)
    page.locator(".opc-entry").click()
    expect(page.locator(".welcome")).to_be_visible()
    assert "本页的未提交意见" not in page.content() and g["title"] not in page.content()
    assert page.evaluate("JSON.stringify([sessionStorage,localStorage]).includes('本页的未提交意见')") is False


def test_roles_wizard_and_immutable_settings(browser_ui,solo):
    from playwright.sync_api import expect
    s = solo
    page = desk_page(browser_ui)
    click(page,"AI 总经理")
    click(page,"用示例预演")
    panel = page.locator(".roles-panel")
    expect(panel.locator(".sample")).to_contain_text("外部调用 0")
    assert "客户甲" not in panel.inner_text()
    page.locator("#work-start").fill("08:30")
    page.locator("#minutes-total").fill("90")
    click(page,"保存新版本")
    expect(panel.get_by_role("status")).to_contain_text("新版已保存")
    click(page,"查看岗位历史")
    expect(panel.locator(".revision")).to_have_count(2)
    assert "08:30" in panel.locator(".revision").first.inner_text()
    assert "09:00" in panel.locator(".revision").last.inner_text()
    for name in ("文档员","复核员"):
        panel.get_by_role("button",name=name+" · v1").click()
        panel.locator("#role-profile").select_option("codex")
        panel.locator("#role-version").select_option("2")
        click(page,"保存新版本")
        expect(panel.get_by_role("status")).to_contain_text("新版已保存")
    expect(panel.locator(".warn")).to_contain_text("相同模型配置")
    assert "subscription:owner" not in panel.inner_text()
    for width,height in ((1366,850),(390,844)):
        page.set_viewport_size({"width":width,"height":height})
        page.locator(".solo").evaluate("n=>n.scrollTo(0,n.querySelector('.roles-panel').offsetTop-20)")
        check_size(page,"p1-roles-"+str(width))
    assert all(url.startswith(API) or method=="GET" for method,url,_ in browser_ui[1])
    assert ok(s.web.get(API+"/roles"))["policy"]["ceiling"]=="suggest"


def test_plan_preview_adjust_save_and_compare(browser_ui,solo):
    from playwright.sync_api import expect
    from test_opc_plans import prepared
    g = prepared(solo)
    page=desk_page(browser_ui)
    page.locator(".goal-row").click()
    click(page,"预演六步计划")
    panel=page.locator(".plan-panel")
    expect(panel.locator(".node")).to_have_count(6)
    expect(panel.locator(".node").nth(2)).to_contain_text("S1 + S2")
    assert not ok(solo.web.get(API+"/goals/"+g["id"]))["plan"]
    click(page,"保存计划版本")
    expect(panel.locator("h3")).to_contain_text("v1")
    click(page,"预演六步计划")
    panel.locator(".node").nth(3).locator("summary").click()
    panel.get_by_label("也等 S2").check()
    click(page,"核对调整")
    expect(panel.locator(".diff")).to_contain_text("S4.requires")
    page.locator("#plan-reason").fill("等待通用骨架")
    click(page,"保存计划版本")
    expect(panel.locator("h3")).to_contain_text("v2")
    click(page,"历史版本")
    panel.get_by_role("button",name="v1 · 首次确认 G17 步骤").click()
    expect(panel.locator(".node").nth(3)).not_to_contain_text("S2")
    click(page,"返回当前")
    expect(panel.locator(".node").nth(3)).to_contain_text("S2")
    for width,height in ((1366,850),(390,844)):
        page.set_viewport_size({"width":width,"height":height})
        page.locator(".solo").evaluate("n=>n.scrollTo(0,n.querySelector('.plan-panel').getBoundingClientRect().top+n.scrollTop-15)")
        check_size(page,"p1-plan-"+str(width))
    assert ok(solo.web.get(API+"/goals/"+g["id"]))["task"]["status"]=="draft"


def run_manual(page, codes=("S1","S2","S3","S4","S5","S6"), mark="",refresh=False):
    from playwright.sync_api import expect
    from test_opc_manual import docx
    for code in codes:
        box=page.locator('[data-step="'+code+'"]')
        if code=="S6":
            click(page,"生成交付清单")
            expect(page.locator(".manifest button")).to_have_count(3)
            continue
        click(page,"本人办理 "+code)
        expect(box.locator(".tag")).to_have_text("办理中")
        if code=="S1":
            if refresh:
                page.reload()
                page.locator(".goal-row").click()
                expect(box.locator(".tag")).to_have_text("办理中")
                expect(box).to_contain_text("尝试 1")
            box.get_by_label("起始版本").fill("2.1")
            box.get_by_label("目标版本").fill("2.2")
        if code in ("S3","S4"):
            labels=["升级检查表","回退说明"] if code=="S3" else ["回复草稿"]
            for i,title in enumerate(labels):
                body=title+"，尚未实施。2.1 到 2.2，核查备份。"+mark
                box.get_by_label("上传"+title).set_input_files(dict(name=title+".docx",
                    mimeType="application/vnd.openxmlformats-officedocument.wordprocessingml.document",buffer=docx(body)))
                expect(box.locator(":scope > .row")).to_have_count(i+1)
                if mark:
                    expect(box.locator("details .row")).to_have_count(len(labels))
        if code=="S5":
            for key in "ABC":
                box.get_by_role("checkbox",name=key+" ·",exact=False).first.check()
                box.get_by_label("复核依据 "+key).fill("对应正文第一段")
        box.get_by_label("步骤结果").fill("已检查来源和必交内容"+mark)
        click(page,"保存步骤结果")
        expect(box.locator(".tag")).to_have_text("待核验")
        box.get_by_label("核验意见或退回原因").fill("本人已核实版本、正文和证据")
        click(page,"核验通过")
        expect(box.locator(".tag")).to_have_text("核验通过")


def test_manual_all_steps_after_page_reload_without_ai(browser_ui,solo):
    from playwright.sync_api import expect
    from test_opc_plans import prepared,save_plan,reload_goal
    g=prepared(solo)
    save_plan(solo,g)
    page=desk_page(browser_ui)
    page.locator(".goal-row").click()
    expect(page.get_by_role("button",name="发布主单")).to_be_disabled()
    page.get_by_label("我已核对客户、材料与计划").check()
    click(page,"发布主单")
    expect(page.locator(".detail>.line .tag").first).to_have_text("未开始")
    run_manual(page,refresh=True)
    for width,height in ((1366,850),(390,844)):
        page.set_viewport_size({"width":width,"height":height})
        page.locator(".solo").evaluate("n=>n.scrollTo(0,n.querySelector('.execution').getBoundingClientRect().top+n.scrollTop-15)")
        check_size(page,"p1-files-"+str(width))
    current=reload_goal(solo,g)
    assert current["execution"]["manifest"] and current["task"]["status"]=="in_progress"
    assert not current["task"]["ai_execution_confirmed"]


def submit_and_decide(page, accept, note):
    from playwright.sync_api import expect
    panel=page.locator(".delivery")
    panel.locator("#delivery-summary").fill("请核对本轮资料，客户回复只存草稿。")
    click(page,"提交本轮验收")
    expect(panel.locator(".release").first.locator("summary")).to_contain_text("待本人确认")
    panel.get_by_label("通过本版" if accept else "退回本版").check()
    for key in ("ABC" if accept else "B"):
        panel.get_by_role("checkbox",name=key+" ·",exact=False).first.check()
    panel.locator("#final-opinion").fill(note)
    button="确认验收通过" if accept else "确认退回"
    expect(panel.get_by_role("button",name=button)).to_be_disabled()
    panel.get_by_label("我已核对本轮清单和文件",exact=False).check()
    click(page,button)
    expect(panel.locator(".release").first.locator("summary")).to_contain_text("本人已验收" if accept else "已退回")


def test_two_rounds_compare_and_owner_signoff(browser_ui,solo):
    from playwright.sync_api import expect
    from test_opc_manual import manifest
    manifest(solo)
    page=desk_page(browser_ui)
    page.locator(".goal-row").click()
    submit_and_decide(page,False,"补充回退要求")
    expect(page.locator('[data-step="S3"] .tag')).to_have_text("已退回")
    run_manual(page,("S3","S5","S6"),mark="补充核实备份")
    submit_and_decide(page,True,"已核对三份文件和当前证据")
    panel=page.locator(".delivery")
    expect(panel.locator(".release")).to_have_count(2)
    expect(panel.locator(".release").first).to_contain_text("沿用")
    expect(panel.locator(".release").first).to_contain_text("本版新增或变更")
    expect(panel.locator(".external")).to_contain_text("外发 · 无记录")
    for width,height in ((1366,850),(390,844)):
        page.set_viewport_size({"width":width,"height":height})
        page.locator(".solo").evaluate("n=>n.scrollTo(0,n.querySelector('.delivery').getBoundingClientRect().top+n.scrollTop-15)")
        check_size(page,"p1-review-"+str(width))
    page.locator(".toolbar .link").first.click()
    expect(page.locator(".business")).to_contain_text("已验收主单 1 / 1")
    expect(page.locator(".business")).to_contain_text("交付版本 2")


def test_personal_handoff_is_explicit_and_cancel_does_not_write_draft(browser_ui,solo):
    from playwright.sync_api import expect
    from test_opc_plans import prepared
    from test_opc_transfer import assert_empty
    from sqlalchemy import select
    from task_center.models import Task
    g=prepared(solo)
    page=desk_page(browser_ui)
    page.locator(".goal-row").click()
    panel=page.locator(".transfer")
    panel.locator("summary").click()
    for confirm in (False,True):
        click(page,"选择分享内容")
        panel.locator("select").select_option(index=1)
        expect(panel.get_by_role("button",name="预览移交内容")).to_be_disabled()
        panel.get_by_label("标题",exact=True).check()
        click(page,"预览移交内容")
        expect(panel.locator(".inset .value")).to_have_text(g["title"])
        expect(panel.get_by_role("button",name="确认创建团队草稿")).to_be_disabled()
        assert_empty(solo)
        if not confirm:
            click(page,"取消移交")
            expect(panel.locator(".entry")).to_contain_text("已取消")
            assert_empty(solo)
            continue
        page.set_viewport_size({"width":390,"height":844})
        panel.locator(".inset").scroll_into_view_if_needed()
        check_size(page,"p1-share-390")
        panel.get_by_label("我已核对接收范围",exact=False).check()
        click(page,"确认创建团队草稿")
        expect(panel.get_by_role("status")).to_contain_text("团队草稿已保存")
        expect(panel.locator(".entry")).to_have_count(2)
    with solo.factory() as db:
        draft,=list(db.scalars(select(Task)))
        assert draft.status=="draft" and draft.title==g["title"] and not draft.due_date
        assert not draft.assignee_id and not draft.customer_id and not draft.ai_execution_confirmed
