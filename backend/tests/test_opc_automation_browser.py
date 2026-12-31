"""受控试点页面。合成岗位和模型，所有请求进入隔离测试服务。"""
from test_api import api_ctx  # noqa: F401
from test_opc_browser import browser_ui, check_size, click, pytestmark  # noqa: F401
from test_opc_business_browser import desk_page
from test_opc_goals import API, ok, solo  # noqa: F401
from test_opc_plans import prepared, reload_goal
from test_opc_planning import server


def test_planning_recipient_summary_and_template_fallback(browser_ui,solo,monkeypatch):
    from playwright.sync_api import expect
    calls, cfg = server(solo,monkeypatch)
    page=desk_page(browser_ui)
    click(page,"AI 总经理")
    role=page.locator(".roles-panel")
    expect(role.locator("#planner")).to_have_value("server")
    expect(role.locator("#recipient")).to_contain_text("opc.example.invalid")
    role.locator("#planner-limit").fill("20000")
    click(page,"保存新版本")
    expect(role.get_by_role("status")).to_contain_text("新版已保存")
    click(page,"收起配置")
    g=prepared(solo)
    page.reload()
    page.locator(".goal-row").first.click()
    click(page,"核对规划材料")
    panel=page.locator(".planning")
    expect(panel).to_contain_text("opc.example.invalid")
    expect(panel).to_contain_text("20000")
    expect(panel.get_by_role("button",name="请求规划建议")).to_be_disabled()
    assert "TEST_OPC" not in panel.inner_text() and not calls
    for w,h in ((1366,850),(390,844)):
        page.set_viewport_size({"width":w,"height":h})
        panel.scroll_into_view_if_needed()
        check_size(page,"p2-consent-"+str(w))
    click(page,"不发送，使用模板")
    expect(page.locator(".plan-panel .node")).to_have_count(6)
    expect(panel.get_by_role("status")).to_contain_text("本次调用 0")
    assert not calls and not reload_goal(solo,g)["plan"]
    panel.get_by_role("checkbox").check()
    click(page,"请求规划建议")
    expect(panel.get_by_role("status")).to_contain_text("本次调用 1")
    assert len(calls) == 1 and not reload_goal(solo,g)["task"]["ai_execution_confirmed"]
    expect(page.locator(".scope-diff")).to_contain_text("总经理建议")
    click(page,"撤回建议，使用模板")
    expect(page.locator(".scope-diff")).to_contain_text("模板规划")
    assert not reload_goal(solo,g)["plan"]


def test_model_plan_preview_repair_and_save(browser_ui,solo,monkeypatch):
    from playwright.sync_api import expect
    from test_opc_proposals import respondent
    first=[True]
    def adjust(item):
        if first:
            first.clear()
            item["intent"]="deploy"
        else:
            item["nodes"][3]["requires"].append("S2")
    calls,_=server(solo,monkeypatch,respondent(adjust))
    g=prepared(solo)
    page=desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    click(page,"核对规划材料")
    panel=page.locator(".planning")
    panel.get_by_role("checkbox").check()
    click(page,"请求规划建议")
    expect(panel.get_by_role("status")).to_contain_text("本次调用 2")
    expect(page.locator(".scope-diff")).to_contain_text("总经理建议")
    expect(page.locator(".plan-panel .node").nth(3)).to_contain_text("S1 + S2")
    assert len(calls)==2 and not reload_goal(solo,g)["plan"]
    page.get_by_text("验收项与输入版本",exact=True).click()
    expect(page.locator(".plan-panel")).to_contain_text("比对两个文件版本")
    for w,h in ((1366,850),(390,844)):
        page.set_viewport_size({"width":w,"height":h})
        page.locator(".scope-diff").evaluate("e=>e.scrollIntoView({block:'start'})")
        check_size(page,"p2-proposal-"+str(w))
    click(page,"保存计划版本")
    expect(page.locator(".plan-panel h3")).to_contain_text("v1")
    assert reload_goal(solo,g)["plan"]["proposal_id"]
    click(page,"预演六步计划")
    expect(page.locator(".scope-diff")).to_contain_text("变更 S4")
    assert len(calls)==2


def test_two_confirmations_and_withdraw_restore_manual(browser_ui,solo):
    from playwright.sync_api import expect
    from test_opc_grants import configure,device,publish
    device(solo)
    configure(solo)
    g=publish(solo)
    page=desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    panel=page.locator(".grant-panel")
    btn=panel.get_by_role("button",name="批准本版计划")
    expect(btn).to_be_disabled()
    panel.get_by_role("checkbox",name="已核对计划、输入和验收项").check()
    btn.click()
    expect(panel).to_contain_text("尚未授权")
    assert not reload_goal(solo,g)["task"]["ai_execution_confirmed"]
    panel.get_by_role("checkbox",name="试点机 mac").check()
    click(page,"核对授权范围")
    expect(panel.locator(".grant-summary")).to_contain_text("登记表.txt")
    grant=panel.get_by_role("button",name="确认本轮执行授权")
    expect(grant).to_be_disabled()
    panel.get_by_role("checkbox",name="确认原主单由 AI 执行").check()
    expect(grant).to_be_disabled()
    for w,h in ((1366,850),(390,844)):
        page.set_viewport_size({"width":w,"height":h})
        panel.locator(".grant-summary").evaluate("e=>e.scrollIntoView({block:'start'})")
        check_size(page,"p2-access-"+str(w))
    panel.get_by_role("checkbox",name="仅授权本轮计划、设备和材料").check()
    grant.click()
    expect(panel.get_by_role("status")).to_contain_text("双层授权有效")
    assert reload_goal(solo,g)["authorization"]["permitted"]
    page.get_by_text("撤回批准或执行授权",exact=True).click()
    page.locator("#withdraw-note").fill("本轮由本人办理")
    click(page,"确认撤回")
    expect(panel).to_contain_text("已撤回")
    expect(page.get_by_role("button",name="本人办理 S1")).to_be_enabled()
    assert not reload_goal(solo,g)["task"]["ai_execution_confirmed"]


def test_stopped_scheduler_shows_pending_and_recovers_without_dispatch(browser_ui,solo,monkeypatch):
    from playwright.sync_api import expect
    from test_opc_grants import authorized
    from test_opc_events import service_on
    from task_center.opc.events import consume
    g=authorized(solo)
    page=desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    panel=page.locator(".schedule")
    expect(panel).to_contain_text("服务调度已停用")
    panel.locator("summary").click()
    expect(panel).to_contain_text("待处理事件 3")
    assert consume(solo.factory)==0
    service_on(monkeypatch)
    assert consume(solo.factory)==1
    click(page,"刷新进度")
    expect(panel).to_contain_text("待处理事件 0")
    expect(panel).to_contain_text("S1 · S2")
    expect(panel.locator(".warn")).to_have_count(0)
    assert reload_goal(solo,g)["task"]["status"]=="todo"


def test_queue_pin_and_offline_reason(browser_ui,solo,monkeypatch):
    from playwright.sync_api import expect
    from test_opc_schedule import authorized,service_on,status,turn,Device
    g=authorized(solo)
    with solo.factory() as db:
        db.get(Device,"mac").last_seen_at="2001-01-01T00:00:00Z"
        db.commit()
    service_on(monkeypatch)
    assert turn(solo)==0
    page=desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    queue=page.locator(".queue-panel")
    expect(queue).to_contain_text("设备离线")
    click(page,"在个人队列置顶")
    expect(queue).to_contain_text("取消置顶")
    assert status(solo,g)["pinned"]
    for w,h in ((1366,850),(390,844)):
        page.set_viewport_size({"width":w,"height":h})
        queue.evaluate("e=>e.scrollIntoView({block:'center'})")
        check_size(page,"p2-queue-"+str(w))
    click(page,"取消置顶")
    expect(queue).to_contain_text("在个人队列置顶")
    assert not status(solo,g)["pinned"]


def test_private_connection_is_explicit_ephemeral_and_revocable(browser_ui,solo):
    from playwright.sync_api import expect
    page=desk_page(browser_ui)
    panel=page.locator(".personal-links")
    panel.locator("summary").click()
    expect(panel.locator("#opc-level")).to_have_value("read")
    panel.locator("#opc-name").fill("本人试点机")
    panel.locator("#opc-level").select_option("execute")
    confirm=panel.get_by_role("button",name="签发个人连接")
    expect(confirm).to_be_disabled()
    for w,h in ((1366,850),(390,844)):
        page.set_viewport_size({"width":w,"height":h})
        panel.evaluate("e=>e.scrollIntoView({block:'center'})")
        check_size(page,"p2-links-"+str(w))
    panel.get_by_role("checkbox").check()
    confirm.click()
    expect(panel.locator("#opc-once")).to_have_attribute("type","password")
    assert not page.evaluate("()=>[localStorage,sessionStorage].some(s=>Object.values(s).some(v=>v.includes('tc_agent_')))")
    click(page,"已保存，清除")
    expect(panel.locator("#opc-once")).to_have_count(0)
    panel.get_by_text("配置所需编号",exact=True).click()
    expect(panel).to_contain_text(s_link(solo)["items"][0]["id"])
    expect(panel).to_contain_text("user_id　alice")
    check_size(page,"p2-runner-390")
    click(page,"撤销连接")
    click(page,"确认撤销连接")
    expect(panel).to_contain_text("已失效")
    assert not s_link(solo)["items"][0]["active"]


def s_link(s):
    return ok(s.web.get(API+"/spaces/"+s.space["id"]+"/connections"))


def test_owner_sees_rejected_generation_and_confirmed_stop(browser_ui,solo,monkeypatch):
    from playwright.sync_api import expect
    from test_opc_leases import claim,change,deny,reserved,stop
    from test_opc_events import service_on
    service_on(monkeypatch)
    c,g,m=reserved(solo)
    a=claim(c,m)
    b=change(c,"renew_opc_step",a)
    deny("LEASE_CONFLICT",stop,c,a)
    page=desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    panel=page.locator(".schedule")
    panel.locator("summary").click()
    expect(panel).to_contain_text("领取与停机记录")
    expect(panel).to_contain_text("租约或尝试已变更")
    assert a["binding"]["lease_id"] not in panel.inner_text()
    stop(c,b,outcome="permission")
    click(page,"刷新进度")
    expect(panel).to_contain_text("已停机")
    expect(page.locator(".queue-panel")).to_contain_text("执行权限不足")
    expect(page.locator(".queue-panel .button")).to_have_count(0)
    expect(panel).to_contain_text("上次调度核对")
    expect(page.locator(".grant-summary")).to_contain_text("试点专用")
    page.set_viewport_size({"width":390,"height":844})
    panel.locator(".inset").evaluate("e=>e.scrollIntoView({block:'center'})")
    check_size(page,"p2-lease-390")



def test_manager_index_and_recovery_block_only_accept(browser_ui,solo,monkeypatch):
    from playwright.sync_api import expect
    from task_center.core import database
    from test_opc_events import service_on
    from test_opc_final import to_step,seal,path_for,SUMMARY,send
    s=solo
    monkeypatch.setattr(database,"SessionLocal",s.factory)
    service_on(monkeypatch)
    c,g,a=to_step(s)
    delivery=seal(c,a,send(c,a,result=SUMMARY))["delivery"]
    page=desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    panel=page.locator(".delivery")
    expect(panel).to_contain_text(delivery["id"])
    expect(panel.locator(".round-proof")).to_contain_text("由总经理汇总送验")
    expect(panel.locator(".evidence-route")).to_have_count(3)
    expect(panel.locator(".evidence-route").nth(1)).to_contain_text("S2 → S3 → S5")
    expect(panel.locator(".evidence-route").nth(2)).to_contain_text("回复草稿")
    expect(panel.locator("[value=accept]")).to_be_enabled()
    for w,h in ((1366,850),(390,844)):
        page.set_viewport_size({"width":w,"height":h})
        panel.locator(".release").evaluate("n=>n.scrollIntoView({block:'start'})")
        check_size(page,"p2-release-"+str(w))
    path_for(s).write_bytes(b"fixture document changed")
    page.reload()
    page.locator(".goal-row").first.click()
    expect(panel.locator(".gap-list")).to_contain_text("S3 checklist.docx")
    expect(panel.locator("[value=accept]")).to_be_disabled()
    expect(panel.locator("[value=reject]")).to_be_enabled()
    panel.locator(".gap-list").evaluate("n=>n.scrollIntoView({block:'center'})")
    check_size(page,"p2-gap-390")
    assert reload_goal(s,g)["task"]["status"]=="pending_review"



def test_checkpoint_reconcile_only_authorized_missing_files_and_refresh(browser_ui,solo,monkeypatch):
    from playwright.sync_api import expect
    from test_opc_events import service_on
    from test_opc_recovery import at_step,disconnect
    from test_opc_runner import tick
    from test_opc_schedule import turn
    from test_opc_delivery import review
    service_on(monkeypatch)
    s=solo
    ctx,g=at_step(s,3)
    job,_=disconnect(ctx,"put_opc_output","after")
    page=desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    panel=page.locator(".schedule")
    summary=panel.locator("summary")
    summary.focus()
    summary.press("Enter")
    detail=panel.locator(".recovery").first
    expect(detail).to_contain_text("执行端已登记本机保存")
    expect(detail).to_contain_text("平台已有文件 · 升级检查表")
    expect(detail).to_contain_text("待补文件 · 回退说明")
    expect(detail).to_contain_text("尚无步骤回执")
    expect(detail).to_contain_text(job["result_digest"][:12])
    for private in (job["binding"]["lease_id"],ctx[1].c["token"],job["directory"]):
        assert private not in panel.inner_text()
    for w,h in ((1366,850),(390,844)):
        page.set_viewport_size({"width":w,"height":h})
        detail.evaluate("e=>e.scrollIntoView({block:'center'})")
        check_size(page,"p2-recover-"+str(w))
    page.route("**/api/v1/opc/goals/*/events",lambda route:route.abort(),times=1)
    click(page,"刷新进度")
    expect(panel.get_by_role("alert")).to_be_visible()
    expect(detail).to_have_count(0)
    done=tick(ctx)
    assert done["state"]=="stopped"
    panel.get_by_role("button",name="刷新进度").press("Enter")
    expect(panel).to_contain_text(done["receipt_id"])
    expect(panel.get_by_role("alert")).to_have_count(0)
    expect(detail).to_contain_text("平台已收步骤结果")
    for code in ("S4","S5"):
        assert turn(s)==1 and tick(ctx)["code"]==code
    assert turn(s)==1
    disconnect(ctx,"stop_opc_step","after")
    click(page,"刷新进度")
    expect(detail).to_contain_text("已送验，不再派发，等待本人")
    result=tick(ctx)
    expect(detail).to_contain_text(result["delivery"]["id"])
    review(s,reload_goal(s,g))
    click(page,"刷新进度")
    expect(detail).to_contain_text("本人已验收")
    detail.evaluate("e=>e.scrollIntoView({block:'center'})")
    check_size(page,"p2-recovered-390")


def test_checkpoint_before_first_claim_has_no_fabricated_receipt(browser_ui,solo,monkeypatch):
    from playwright.sync_api import expect
    from test_opc_events import service_on
    from test_opc_recovery import at_step
    service_on(monkeypatch)
    at_step(solo,1)
    page=desk_page(browser_ui)
    page.locator(".goal-row").first.click()
    panel=page.locator(".schedule")
    panel.locator("summary").press("Space")
    expect(panel).to_contain_text("还没有设备领取记录")
    expect(panel.locator(".recovery")).to_have_count(0)
