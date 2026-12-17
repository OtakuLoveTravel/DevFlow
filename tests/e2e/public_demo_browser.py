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
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(BASE + "/") else route.abort())
    availability = page.request.get(BASE + "/api/v1/demo/availability")
    assert availability.ok and availability.json() == {"enabled": True}, "Disposable tour required"
    page.goto(BASE, wait_until="domcontentloaded")
    page.get_by_role("button", name="Try as the demo reviewer", exact=True).click()
    page.get_by_role("link", name="1. Read the v1 return").click()
    expect(page.get_by_text("Cross-month filtering failed. Fix it and also verify clearing the filter.", exact=False).first).to_be_visible()
    print("Browser: v1 rejection visible", flush=True)
    page.get_by_role("link", name="2. Check the v2 evidence").click()
    expect(page).to_have_url(re.compile(r"delivery=demo-delivery-filter-v2"))
    expect(page.get_by_role("tabpanel", name=re.compile("Delivery history")).locator("p:visible").filter(has_text="Verification evidence").filter(has_text="Retested single-day and cross-month filters plus clearing the filter.")).to_be_visible()
    page.get_by_role("button", name="Review v2", exact=True).click()
    dialog = page.get_by_role("dialog").filter(has=page.locator('button[type="submit"]')).last
    expect(dialog).to_be_visible()
    dialog.locator('button[type="submit"]').click()
    expect(dialog).not_to_be_visible()
    summary = page.request.get(BASE + "/api/v1/tasks/demo-task-2")
    assert summary.ok
    body = summary.json()
    assert (body.get("data") or body)["status"] == "accepted", body
    print("Browser: v2 approved by demo human reviewer", flush=True)
    page.get_by_role("link", name="3. Open team weekly report").click()
    expect(page).to_have_url(re.compile(r"/reports\?.*tab=team"))
    expect(page.get_by_text("Fix date filters in the task list", exact=False).first).to_be_visible()
    print("Browser: accepted task appears in team weekly report", flush=True)
