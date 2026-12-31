"""Run on a disposable DevFlow demo only; approving v2 mutates the demo database."""

import ipaddress
import os
import re
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

BASE = os.environ["DEVFLOW_DEMO_URL"].rstrip("/")
url = urlsplit(BASE)
assert url.scheme in {"http", "https"} and url.hostname and (
    url.hostname == "localhost" or ipaddress.ip_address(url.hostname).is_loopback
), "Use a loopback demo instance only"

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(
        executable_path=os.getenv("DEVFLOW_DEMO_CHROME"),
        args=["--disable-background-networking"],
    )
    page = browser.new_page(locale="en-US", viewport={"width": 1440, "height": 1020})
    page.set_default_timeout(12000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(BASE + "/") else route.abort())
    availability = page.request.get(BASE + "/api/v1/demo/availability")
    assert availability.ok and availability.json() == {"enabled": True}, "Disposable tour required"
    page.goto(BASE, wait_until="domcontentloaded")
    page.get_by_role("button", name="Try the sample review", exact=True).click()
    page.get_by_role("link", name="1. Read the v1 return").click()
    expect(page).to_have_url(re.compile(r"/tasks/demo-task-2\?delivery=demo-delivery-filter-v1$"))
    history = page.get_by_role("tabpanel", name="Delivery history 2", exact=True)
    selected = history.locator(".selected-delivery")
    expect(selected.get_by_text("Delivery v1", exact=True)).to_be_visible()
    expect(selected.get_by_text("Cross-month filtering failed. Fix it and also verify clearing the filter.", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Review v2", exact=True)).to_have_count(0)
    print("Browser: v1 rejection visible", flush=True)
    page.get_by_role("link", name="2. Check the v2 evidence").click()
    expect(page).to_have_url(re.compile(r"/tasks/demo-task-2\?delivery=demo-delivery-filter-v2$"))
    expect(selected.get_by_text("Selected delivery", exact=True)).to_be_visible()
    expect(selected.get_by_text("Delivery v2", exact=True)).to_be_visible()
    # Identical summary and evidence appear once. Check the comparison label and visible body separately.
    evidence = "Retested single-day and cross-month filters plus clearing the filter."
    expect(selected.locator("p:visible").filter(has_text=evidence)).to_be_visible()
    selected.get_by_text("Compare with previous version", exact=True).click()
    comparison = selected.locator(".versions > div").filter(has=page.get_by_text("v2", exact=True))
    expect(comparison.get_by_text("Verification evidence " + evidence, exact=True)).to_be_visible()
    page.get_by_role("button", name="Review v2", exact=True).click()
    dialog = page.get_by_role("dialog", name="Approve", exact=True)
    expect(dialog.get_by_text("Verify the delivery first", exact=True)).to_be_visible()
    expect(dialog.get_by_text("Delivery v2", exact=True)).to_be_visible()
    dialog.get_by_role("button", name="Approve", exact=True).click()
    expect(dialog).not_to_be_visible()
    summary = page.request.get(BASE + "/api/v1/tasks/demo-task-2")
    assert summary.ok
    body = summary.json()
    assert (body.get("data") or body)["status"] == "accepted", body
    print("Browser: v2 approved by demo human reviewer", flush=True)
    page.get_by_role("link", name="3. Open team weekly report").click()
    expect(page).to_have_url(re.compile(r"/reports\?.*tab=team"))
    page.get_by_role("button", name="View weekly details", exact=True).click()
    section = page.locator(".weekly-complete:visible .report-section").filter(
        has=page.get_by_role("heading", name="Tasks and completion", exact=True))
    expect(section).to_be_visible()
    search = section.get_by_role("textbox", name="Search weekly tasks")
    if search.is_visible():
        search.fill("TC-DEMO-002")
    row = section.locator("tr.el-table__row").filter(has=page.get_by_text("TC-DEMO-002", exact=True))
    expect(row).to_contain_text("Fix date filters in the task list")
    row.locator('a[href="/tasks/demo-task-2"]').click()
    expect(page).to_have_url(re.compile(r"/tasks/demo-task-2$"))
    expect(page.locator(".task-drawer").get_by_role("tab", name="Delivery history 2", exact=True)).to_be_visible()
    assert not errors, errors
    browser.close()
    print("Browser: accepted task and team weekly report backlink verified", flush=True)
