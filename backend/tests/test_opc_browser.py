"""P0-05 真实浏览器验收。仅访问测试库和指定构建，拒绝外部请求。"""
import mimetypes
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from sqlalchemy import text

from opc_samples import ADMIN, OWNER, leased_task, unchanged_rows
from task_center.core import database
from task_center.opc.service import SpaceService
from test_api import api_ctx  # noqa: F401
from test_first_use import empty_workspace


ORIGIN = "https://opc.test"
SITE = Path(os.environ.get("DEVFLOW_OPC_DIST", Path(__file__).resolve().parents[2] / "frontend/dist")).resolve()
pytestmark = pytest.mark.skipif(os.environ.get("DEVFLOW_OPC_BROWSER") != "1",
                                reason="requires a frontend build, Playwright and Chrome")


@pytest.fixture
def browser_ui(api_ctx, monkeypatch, request):
    from playwright.sync_api import sync_playwright

    assert (SITE / "index.html").is_file()
    web, _, factory, _ = api_ctx
    monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
    monkeypatch.setattr(database, "SessionLocal", factory)
    calls, errors = [], []

    def respond(route):
        req = route.request
        url = urlsplit(req.url)
        if url.scheme != "https" or url.netloc != "opc.test":
            return route.abort()
        if url.path.startswith(("/api/", "/health/")):
            headers = {k: v for k, v in req.headers.items()
                       if k in ("content-type", "x-csrf-token", "accept-language", "x-devflow-account")}
            path = url.path + ("?" + url.query if url.query else "")
            if req.method != "GET" and url.path != "/api/v1/auth/login" and not headers.get("x-csrf-token"):
                errors.append(f"{req.method} {url.path} missing CSRF")
            res = web.request(req.method, path, headers=headers, content=req.post_data_buffer)
            calls.append((req.method, url.path, res.status_code))
            returned = {k: v for k, v in res.headers.items() if k in ("content-type", "content-disposition")}
            return route.fulfill(status=res.status_code, headers=returned, body=res.content)
        target = (SITE / url.path.lstrip("/")).resolve()
        if not target.is_relative_to(SITE) or not target.is_file():
            target = SITE / "index.html"
        route.fulfill(path=str(target), content_type=mimetypes.guess_type(target)[0] or "application/octet-stream")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True,
                                     args=["--disable-background-networking", "--disable-sync"])
        try:
            options = {"user_agent": "DevFlowDesktop/1 DevFlowLocale/zh-CN"} if getattr(request, "param", "") == "desktop" else {}
            context = browser.new_context(**options, locale="zh-CN", timezone_id="Asia/Shanghai", service_workers="block",
                                          viewport={"width": 1366, "height": 850})
            context.set_default_timeout(8500)
            context.route("**/*", respond)
            context.on("page", lambda p: p.on("pageerror", lambda e: errors.append(str(e))))
            yield context, calls
            assert errors == []
        finally:
            browser.close()


def shot(page, name):
    if os.environ.get("DEVFLOW_OPC_SHOTS"):
        page.screenshot(path=Path(os.environ["DEVFLOW_OPC_SHOTS"]) / (name + ".png"), animations="disabled")


def check_size(page, name):
    page.locator(".solo .action, .solo .archived").first.wait_for()
    page.evaluate("document.fonts.ready")
    shot(page, name)
    assert page.locator(".solo, .solo header, .solo main, .solo .card").evaluate_all(
        "nodes => nodes.filter(n => n.scrollWidth > n.clientWidth + 1).map(n => n.className)") == []
    assert page.locator(".solo-bar > *").evaluate_all(
        "nodes => nodes.every((n,i) => !i || n.getBoundingClientRect().left >= nodes[i-1].getBoundingClientRect().right)")


def click(page, name):
    page.get_by_role("button", name=name, exact=True).first.click()


def test_empty_install_explicit_access_and_old_team_start(browser_ui, api_ctx, monkeypatch):
    from playwright.sync_api import expect

    context, calls = browser_ui
    _, login, factory, _ = api_ctx
    empty_workspace(factory)
    login("admin")
    page = context.new_page()
    page.goto(ORIGIN + "/opc")
    page.wait_for_url(ORIGIN + "/")
    expect(page.locator(".first-project")).to_be_visible()
    expect(page.locator('[href="/opc"]')).to_have_count(0)
    page.goto(ORIGIN + "/settings")
    page.locator(".opc-access summary").click()
    click(page, "开放入口")
    expect(page.locator(".opc-access [role=status]")).to_have_text("已开放入口")
    page.goto(ORIGIN + "/")
    page.locator('.first-project [href="/opc"]').click()
    expect(page.locator("#workspace-name")).to_be_visible()
    page.locator("#workspace-name").fill("首个工作空间")
    click(page, "创建并进入")
    expect(page.locator(".home h1")).to_have_text("首个工作空间")
    page.locator(".back").click()
    expect(page.locator(".first-project")).to_be_visible()
    assert not any("/projects/first" in path for _, path, _ in calls)
    monkeypatch.delenv("TASK_CENTER_OPC_ENABLED")
    page.goto(ORIGIN + "/opc")
    page.wait_for_url(ORIGIN + "/")
    expect(page.locator(".first-project")).to_be_visible()
    expect(page.locator('[href="/opc"]')).to_have_count(0)
    expect(page.locator("body")).not_to_contain_text("首个工作空间")


def test_two_tabs_and_original_task_keep_lease_across_modes(browser_ui, api_ctx):
    from playwright.sync_api import expect

    context, calls = browser_ui
    _, login, factory, _ = api_ctx
    task, lease, _ = leased_task(factory)
    with factory() as db:
        SpaceService(db, ADMIN).set_pilot("alice", True, 0)
    login("alice")
    before = unchanged_rows(factory)
    team, solo = context.new_page(), context.new_page()
    deep_link = ORIGIN + "/tasks/" + task["id"]
    team.goto(deep_link)
    expect(team.locator(".detail-heading").first).to_have_text(task["title"])
    solo.goto(ORIGIN + "/")
    expect(solo.locator(".opc-entry")).to_be_visible()
    shot(solo, "team-zh-wide")
    solo.set_viewport_size({"width": 390, "height": 844})
    shot(solo, "team-zh-390")
    entry = solo.locator(".opc-entry")
    assert entry.bounding_box()["x"] + entry.bounding_box()["width"] <= 390
    entry.click()
    expect(solo.locator("#workspace-name")).to_be_visible()
    for width, height in ((390, 844), (1366, 850)):
        solo.set_viewport_size({"width": width, "height": height})
        check_size(solo, f"setup-zh-{width}")
        click(solo, "English")
        expect(solo.locator(".setup h1")).to_have_text("Create my workspace")
        check_size(solo, f"setup-en-{width}")
        click(solo, "简体中文")
        expect(solo.locator(".setup h1")).to_have_text("创建我的工作空间")
    solo.locator("#workspace-name").fill("青竹工作室")
    click(solo, "创建并进入")
    expect(solo.locator(".device .busy")).to_have_text("设备占用中")
    solo.get_by_label("客户名称").fill("工作室专属客户")
    click(solo, "添加客户")
    expect(solo.locator(".customers li")).to_contain_text("工作室专属客户")
    for word in (task["id"], task["number"], task["title"], lease["lease_id"]):
        assert word not in solo.content()
    for width, height in ((1366, 850), (390, 844)):
        solo.set_viewport_size({"width": width, "height": height})
        check_size(solo, f"home-zh-{width}")
        click(solo, "English")
        expect(solo.locator(".device .busy")).to_have_text("Device busy")
        check_size(solo, f"home-en-{width}")
        click(solo, "简体中文")
        expect(solo.locator(".device .busy")).to_have_text("设备占用中")
    team.bring_to_front()
    expect(team.locator(".detail-heading").first).to_have_text(task["title"])
    assert "工作室专属客户" not in team.content()
    team.goto(ORIGIN + "/opc")
    expect(team.locator(".customers li")).to_contain_text("工作室专属客户")
    team.locator(".customers input").fill("未发送的个人资料")
    solo.bring_to_front()
    click(solo, "归档空间")
    click(solo, "确认归档")
    expect(solo.locator(".archived")).to_have_text("已归档")
    expect(team.locator(".archived")).to_have_text("已归档")
    expect(team.locator(".customers input")).to_have_count(0)
    check_size(solo, "archived-zh-390")
    team.goto(deep_link)
    expect(team.locator(".detail-heading").first).to_have_text(task["title"])
    assert "未发送的个人资料" not in team.content()
    with factory() as db:
        SpaceService(db, ADMIN).set_pilot("alice", False, 1)
    solo.evaluate("window.dispatchEvent(new Event('focus'))")
    solo.wait_for_url(ORIGIN + "/")
    expect(solo.locator(".topbar")).to_be_visible()
    expect(solo.locator(".opc-entry")).to_have_count(0)
    for word in ("青竹工作室", "工作室专属客户"):
        assert word not in solo.content()
    writes = [(m, p) for m, p, _ in calls if m != "GET" and p != "/api/v1/auth/locale"]
    assert len(writes) == 3 and all(m == "POST" and p.startswith("/api/v1/opc/spaces") for m, p in writes), writes
    assert unchanged_rows(factory) == before


@pytest.mark.parametrize("browser_ui", ["desktop"], indirect=True)
def test_desktop_late_response_and_saved_team_note(browser_ui, api_ctx):
    from playwright.sync_api import expect

    context, _ = browser_ui
    web, login, factory, _ = api_ctx
    with factory() as db:
        SpaceService(db, ADMIN).set_pilot("alice", True, 0)
        workspace = SpaceService(db, OWNER)
        workspace.create("青竹工作室", "Asia/Shanghai", "test-desktop")
    login("alice")
    page, second = context.new_page(), context.new_page()
    page.goto(ORIGIN + "/settings")
    expect(page.locator(".opc-entry")).to_be_visible()
    # 个人工作台不装载、覆盖或删除本人已选择保存在当前会话的团队便笺密文。
    page.evaluate("sessionStorage.setItem('devflow.local-note.v1','opaque-saved-team-draft')")
    page.locator(".opc-entry").click()
    expect(page.locator(".customers input")).to_be_visible()
    assert "opaque-saved-team-draft" not in page.content()
    assert page.evaluate("sessionStorage.getItem('devflow.local-note.v1')") == "opaque-saved-team-draft"
    second.goto(ORIGIN + "/opc")
    expect(second.locator(".customers input")).to_be_visible()
    held = []
    old = web.get("/api/v1/opc/space")
    assert old.json()["space"]["status"] == "active"
    page.route("**/api/v1/opc/space", lambda route: held.append(route), times=1)
    with page.expect_request("**/api/v1/opc/space"):
        page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator(".state")).to_be_visible()
    click(second, "归档空间")
    click(second, "确认归档")
    expect(page.locator(".archived")).to_have_text("已归档")
    with page.expect_event("requestfinished", predicate=lambda req: req == held[0].request):
        held[0].fulfill(status=200, body=old.content, content_type="application/json")
    page.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    expect(page.locator(".archived")).to_have_text("已归档")
    expect(page.locator(".customers input")).to_have_count(0)
    shot(page, "desktop-zh-late")
    login("bob")
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_url(ORIGIN + "/")
    expect(page.locator(".topbar")).to_be_visible()
    assert "青竹工作室" not in page.content()


def test_team_login_and_keyboard_recovery_without_creating_another_space(browser_ui, api_ctx):
    from playwright.sync_api import expect

    context, calls = browser_ui
    _, _, factory, _ = api_ctx
    with factory() as db:
        SpaceService(db, ADMIN).set_pilot("alice", True, 0)
    page = context.new_page()
    page.goto(ORIGIN + "/")
    page.locator("input[autocomplete=username]").fill("alice@example.local")
    password = page.locator("input[autocomplete=current-password]")
    password.fill("Test123!")
    password.press("Enter")
    expect(page.locator(".topbar")).to_be_visible()
    page.route("**/api/v1/opc/space", lambda r: r.abort(), times=1)
    page.locator(".opc-entry").press("Enter")
    expect(page.locator(".state[role=alert] h1")).to_have_text("暂时无法打开工作空间")
    page.locator(".state .action").press("Enter")
    name = page.locator("#workspace-name")
    name.fill("同一账号的空间")
    name.press("Tab")
    expect(page.locator("#workspace-timezone")).to_be_focused()
    page.keyboard.press("Tab")
    expect(page.locator(".setup button")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator(".home h1")).to_have_text("同一账号的空间")
    expect(page.locator(".empty")).to_be_visible()
    page.locator(".customers input").fill("不应重复写入")
    page.locator(".customers input").press("Enter")
    expect(page.locator(".customers li")).to_have_count(1)
    with factory() as db:
        space = SpaceService(db, OWNER).current()["space"]
        db.execute(text("UPDATE teams SET manager_id = 'bob' WHERE id = :team"), {"team": space["team_id"]})
        db.commit()
    page.reload()
    expect(page.locator(".state[role=alert] h1")).to_have_text("空间归属需要核对")
    assert "不应重复写入" not in page.content()
    shot(page, "mapping-invalid")
    with factory() as db:
        db.execute(text("UPDATE teams SET manager_id = 'alice' WHERE id = :team"), {"team": space["team_id"]})
        db.commit()
    page.locator(".state .action").press("Enter")
    expect(page.locator(".customers li")).to_have_count(1)
    assert sum(m == "POST" and p == "/api/v1/opc/spaces" for m, p, _ in calls) == 1
