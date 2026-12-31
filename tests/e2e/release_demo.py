"""Browse the shipped reviewer tour on a disposable, loopback-only demo."""
import os
import re
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

base = os.getenv("TASK_CENTER_TEST_URL", "http://127.0.0.1:8000").rstrip("/")
assert urlsplit(base).hostname in {"localhost", "127.0.0.1", "::1"}, "Disposable local demo only"
task = "/tasks/demo-task-2"

with sync_playwright() as pw:
    browser = pw.chromium.launch(channel=os.getenv("DEVFLOW_BROWSER_CHANNEL") or None)
    context = browser.new_context(locale="zh-CN", timezone_id="Asia/Shanghai")
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(
        (base + "/", "blob:", "data:")) else route.abort())
    page = context.new_page()
    page.set_default_timeout(20_000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(base)
    page.get_by_role("button", name="直接体验示例验收", exact=True).click()
    page.get_by_role("link", name="1. 查看 v1 退回", exact=True).click()
    expect(page).to_have_url(re.compile(r"/tasks/demo-task-2\?delivery=demo-delivery-filter-v1$"))
    expect(page.get_by_text("跨月筛选未通过，请修复并补充清空筛选的复测。", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="验收 v2", exact=True)).to_have_count(0)
    page.get_by_role("link", name="2. 核对 v2 证据", exact=True).click()
    expect(page).to_have_url(re.compile(r"/tasks/demo-task-2\?delivery=demo-delivery-filter-v2$"))
    expect(page.get_by_text("当前查看的交付", exact=True)).to_be_visible()
    page.get_by_role("button", name="验收 v2", exact=True).click()
    dialog = page.get_by_role("dialog", name="验收通过", exact=True)
    expect(dialog.get_by_text("请先核对本次交付", exact=True)).to_be_visible()
    dialog.get_by_role("button", name="验收通过", exact=True).click()
    expect(dialog).to_be_hidden()
    page.get_by_role("link", name="3. 查看团队周报", exact=True).click()
    expect(page).to_have_url(re.compile(r"/reports\?tab=team"))
    page.get_by_role("button", name="查看周报明细", exact=True).click()
    weekly = page.locator(".weekly-complete:visible")
    details = weekly.locator(".report-section").filter(
        has=page.get_by_role("heading", name="任务与完成明细", exact=True))
    expect(details).to_be_visible()
    total = weekly.locator(":scope > .report-stats > div").filter(
        has=page.get_by_text("任务总计", exact=True)).get_by_role("button")
    expect(total).to_have_text(re.compile(r"^[1-9]\d*$"))
    count = int(total.inner_text())
    field = details.get_by_role("textbox", name="搜索周报任务明细")
    if count > 10:
        field.fill("TC-DEMO-002")
    else:
        expect(field).to_have_count(0)
        expect(details.locator("tr.el-table__row")).to_have_count(count)
    row = details.locator("tr.el-table__row").filter(has=page.get_by_text("TC-DEMO-002", exact=True))
    link = row.locator(f'a[href="{task}"]')
    expect(link).to_be_visible()
    print(f"Weekly detail: {count} tasks, search={count > 10}", flush=True)
    link.click()
    expect(page).to_have_url(re.compile(task + r"$"))
    expect(page.locator(".task-drawer").get_by_role("tab", name="交付历史 2", exact=True)).to_be_visible()
    assert not errors, errors
    browser.close()
    print("Demo reviewer: v1 return, v2 evidence and review, weekly report backlink passed.")
