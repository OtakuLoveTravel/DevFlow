"""P1 门禁。同库同账号，团队旧订阅保有写租约时，只靠人工走完一单、两版。"""
from hashlib import sha256
import json
import os
from pathlib import Path

import pytest
from sqlalchemy import text

from opc_samples import ADMIN, OWNER, leased_task
from task_center.core.errors import AppError
from task_center.entrypoints.mcp import service as mcp
from task_center.integrations import providers
from task_center.models import User
from task_center.opc.service import SpaceService
from test_api import api_ctx  # noqa: F401
from test_opc_browser import ORIGIN, browser_ui, check_size, click, pytestmark, shot  # noqa: F401
from test_opc_business_browser import run_manual, submit_and_decide
from test_opc_goals import API, ok
from test_opc_queries import Frozen, get, sample, team_readings  # noqa: F401


def test_p1_two_rounds_and_active_team_lease(sample,browser_ui,monkeypatch):
    from playwright.sync_api import expect
    web,login,factory,_=sample
    context,calls=browser_ui
    monkeypatch.setattr(mcp,"datetime",Frozen)
    monkeypatch.setattr(providers,"stream_provider",lambda *a,**kw:pytest.fail("手动验收不可调用模型"))
    team,lease,agent=leased_task(factory,title="原团队执行样本")
    with factory() as db:
        db.add(User(id="viewer",email="viewer@example.local",name="只读",role="viewer",
                    password_hash=db.get(User,"bob").password_hash))
        db.commit()
        SpaceService(db,ADMIN).set_pilot("alice",True,0)
        SpaceService(db,OWNER).create("青竹工作室","Asia/Shanghai","setup")
    snapshot=ok(web.post("/api/v1/reports/weekly/generate",json={"team_id":"team","week_start":"2026-12-07"}))
    def read_team():
        plugin=mcp.dispatch(agent,"get_task",dict(task_id=team["id"]))["data"]
        assert plugin["execution_lease"]["lease_id"]==lease["lease_id"]
        assert plugin["execution_lease"]["owned_by_me"] and plugin["acceptor_id"]=="admin"
        assert plugin["version"]==lease["version"] and plugin["status"]=="in_progress"
        history=get(web,"/reports/weekly",team_id="team",week_start="2026-12-07",snapshot_id=snapshot["snapshot_id"])
        reports=team_readings(web,monkeypatch)
        with factory() as db:
            rows={k:db.execute(text(f"SELECT * FROM {k} ORDER BY id")).all() for k in
                  ("task_leases","execution_handoffs","notification_outbox","agent_run_requests")}
            rows["tasks"]=db.execute(text("SELECT * FROM tasks WHERE project_id='project' ORDER BY id")).all()
            rows["events"]=db.execute(text("SELECT * FROM task_events WHERE task_id IN "
                                           "(SELECT id FROM tasks WHERE project_id='project') ORDER BY id")).all()
        return reports,history,rows

    initial=read_team()
    login("alice")
    page=context.new_page()
    page.set_default_timeout(9000)
    link=ORIGIN+"/tasks/"+team["id"]
    page.goto(link)
    expect(page.locator(".detail-heading").first).to_have_text(team["title"])
    page.locator(".detail-top").get_by_role("button",name="关闭",exact=False).click()
    expect(page.locator(".task-drawer")).to_have_count(0)
    page.locator(".opc-entry").click()
    expect(page.locator(".device .busy")).to_be_visible()
    page.get_by_label("客户名称").fill("客户甲")
    click(page,"添加客户")
    expect(page.locator(".customers li")).to_contain_text("客户甲")
    click(page,"编辑示例")
    expect(page.locator("#goal-customer")).not_to_have_value("")
    for source in ("登记表.txt","实施记录.txt"):
        page.locator(".editor summary").click()
        page.locator("#source-name").fill(source)
        page.get_by_label("材料正文").fill("合成案例，已核实起始版本 2.1。")
        click(page,"保存并引用此版本")
        expect(page.locator("#source-name")).to_have_value("")
    click(page,"保存目标")
    click(page,"预演六步计划")
    expect(page.locator(".node")).to_have_count(6)
    click(page,"保存计划版本")
    page.get_by_label("我已核对客户、材料与计划").check()
    click(page,"发布主单")
    run_manual(page)
    submit_and_decide(page,False,"B 项补充回退要求")
    run_manual(page,("S3","S5","S6"),mark="补充核实备份")
    page.set_viewport_size({"width":390,"height":844})
    submit_and_decide(page,True,"已核实三份文件和版本。")
    page.locator(".delivery").scroll_into_view_if_needed()
    check_size(page,"p1-owner-accepted")
    page.locator(".toolbar .link").first.click()
    expect(page.locator(".business")).to_contain_text("已验收主单 1 / 1")
    expect(page.locator(".business")).to_contain_text("交付版本 2")
    page.locator(".back").click()
    expect(page.locator(".topbar")).to_be_visible()
    page.goto(link)
    expect(page.locator(".detail-heading").first).to_have_text(team["title"])
    assert not any("客户甲升级" in row for row in page.locator(".detail-heading").all_text_contents())
    page.close()
    stats=ok(web.get(API+"/business"))
    assert (stats["goals"],stats["deliveries"],stats["accepted"])==(1,2,1)
    goal=ok(web.get(API+"/goals/"+stats["items"][0]["goal_id"]))
    versions=goal["submissions"]
    assert [v["decision"] for v in versions]==["accept","reject"]
    assert versions[0]["changed_files"]==["checklist","rollback"] and versions[1]["criteria"]==["B"]
    assert all(v=="not_recorded" for v in goal["external"].values())
    assert not goal["transfers"] and not goal["task"]["ai_execution_confirmed"]
    assert not any(method!="GET" and any(key in path for key in ("/agent/","/leases","authorize","/transfers"))
                   for method,path,_ in calls)
    proof=[]
    for version in reversed(versions):
        files=[]
        for item in version["manifest"]["files"]:
            body=web.get(API+"/goals/"+goal["id"]+"/files/"+item["id"])
            assert body.status_code==200 and sha256(body.content).hexdigest()==item["sha256"]
            files.append(dict(kind=item["kind"],digest=item["sha256"][:12]))
            with pytest.raises(AppError):
                mcp.dispatch(agent,"get_file_text",{"file_id":item["id"]})
        proof.append(dict(version=version["delivery_version"],decision=version["decision"],
                          digest=version["fingerprint"][:12],files=files))
    for user in ("alice","bob","viewer","admin"):
        login(user)
        assert web.get("/api/v1/tasks/"+goal["task"]["id"]).status_code in (403,404)
        for v in versions:
            for item in v["manifest"]["files"]:
                assert web.get("/api/v1/files/"+item["id"]+"/download").status_code in (403,404)
        if user!="alice":
            assert web.get(API+"/goals/"+goal["id"]).status_code in (403,404)
    assert read_team()==initial
    with factory() as db:
        assert db.scalar(text("SELECT count(*) FROM tasks WHERE project_id LIKE 'opc:p:%'"))==1
        assert db.scalar(text("SELECT count(*) FROM opc_attempts"))==9
        assert db.scalar(text("SELECT count(*) FROM opc_outputs"))==5
        assert db.execute(text("PRAGMA foreign_key_check")).all()==[]
        assert db.scalar(text("PRAGMA integrity_check"))=="ok"
    if os.getenv("DEVFLOW_OPC_SHOTS"):
        result=dict(versions=proof,accepted=stats["accepted"],attempts=9,outputs=5,team_unchanged=True,
                    team_tasks=len(initial[2]["tasks"]),checked_reports=sorted(initial[0]))
        (Path(os.environ["DEVFLOW_OPC_SHOTS"])/"p1-proof.json").write_text(
            json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")


@pytest.mark.parametrize("width,height",[(390,844),(1366,850)])
def test_english_create_preview_and_confirm_second_delivery_at_both_sizes(browser_ui,api_ctx,monkeypatch,width,height):
    from playwright.sync_api import expect
    from test_opc_goals import setup_space
    from test_opc_manual import manifest
    from test_opc_delivery import review,submit
    from test_opc_manual import complete
    from types import SimpleNamespace
    web,login,factory,root=api_ctx
    space,customer=setup_space(web,login)
    monkeypatch.setattr(providers,"stream_provider",lambda *a,**kw:pytest.fail("English manual path called provider"))
    page=browser_ui[0].new_page()
    page.set_default_timeout(7500)
    page.set_viewport_size({"width":width,"height":height})
    page.goto(ORIGIN+"/opc")
    click(page,"English")
    click(page,"Try an example")
    expect(page.locator("#goal-title")).to_have_value("Prepare an upgrade checklist and rollback notes for 客户甲 by Friday. Do not send them.")
    click(page,"Save goal")
    click(page,"Preview six steps")
    expect(page.locator(".node")).to_have_count(6)
    check_size(page,"p1-plan-en-"+str(width))
    click(page,"Save plan revision")
    page.get_by_label("I checked the customer, sources and plan").check()
    click(page,"Publish task")
    click(page,"Start S2")
    page.locator("#summary-S2").fill("Check backups before proceeding.")
    click(page,"Save step result")
    page.locator("#opinion-S2").fill("Verified generic outline.")
    click(page,"Verify")
    expect(page.locator('[data-step="S2"] .tag')).to_have_text("Verified")
    page.close()
    # 另建完整的合成双版数据，只通过英文界面做最终决定。
    def post(path,**kw):
        return ok(web.post(API+path,json=kw))
    def material(**kw):
        return post("/materials",space_id=space["id"],customer_id=customer["id"],**kw)
    def goal(**kw):
        return post("/goals",space_id=space["id"],customer_id=customer["id"],title="Second edition proof",
                    channel="en",source_id="demo",request_id="en",due_at="2037-01-09T17:00:00+08:00",**kw)
    s=SimpleNamespace(web=web,material=material,post=post,goal=goal)
    g=review(s,submit(s,manifest(s)),"reject",["B"])
    for code in ("S3","S5","S6"):
        g=complete(s,g,code,"updated backup")
    g=submit(s,g)
    page=browser_ui[0].new_page()
    page.set_default_timeout(7500)
    page.set_viewport_size({"width":width,"height":height})
    page.goto(ORIGIN+"/opc")
    page.locator(".goal-row").filter(has_text="Second edition proof").click()
    panel=page.locator(".delivery")
    panel.get_by_label("Accept this version").check()
    for key in "ABC":
        panel.get_by_role("checkbox",name=key+" ·",exact=False).first.check()
    panel.locator("#final-opinion").fill("Reviewed the current evidence.")
    panel.get_by_label("I checked this manifest",exact=False).check()
    click(page,"Confirm acceptance")
    expect(panel.locator(".release").first.locator("summary")).to_contain_text("Accepted")
    page.locator(".solo").evaluate("n=>n.scrollTo(0,n.querySelector('.delivery').getBoundingClientRect().top+n.scrollTop-15)")
    check_size(page,"p1-review-en-"+str(width))
    assert ok(web.get(API+"/business"))["accepted"]==1
