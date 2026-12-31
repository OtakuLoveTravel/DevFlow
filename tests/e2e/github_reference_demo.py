"""Check the user-facing GitHub issue draft path against a fresh loopback demo.

GitHub preview is mocked; draft saving uses the real local API and database.
"""
import os
import re
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

base=os.getenv('TASK_CENTER_TEST_URL','http://127.0.0.1:8000').rstrip('/')
assert urlsplit(base).hostname in {'localhost','127.0.0.1','::1'},'Disposable demo only'
issue='https://github.com/devflow-example/example/issues/73'
typed='保留我写的标题'
criteria='- 旧文件与新文件均可打开'

with sync_playwright() as pw:
    browser=pw.chromium.launch(channel=os.getenv('DEVFLOW_BROWSER_CHANNEL') or None)
    context=browser.new_context(locale='zh-CN',timezone_id='Asia/Shanghai')
    context.route('**/*',lambda route:route.continue_() if route.request.url.startswith(
        (base+'/', 'blob:', 'data:')) else route.abort())
    def preview(route):
        data=route.request.post_data_json
        assert data['url']==issue and data['project_id']
        route.fulfill(json={'kind':'issue','url':issue,'title':'导入不能覆盖已有标题',
                            'criteria':criteria,'description':'这是可编辑的来源说明。'})
    context.route('**/api/v1/github-references/preview',preview)
    page=context.new_page()
    page.set_default_timeout(16000)
    # 先让匿名会话恢复结束，再返回本机演示开关。慢响应也应显示团队演示入口。
    availability = base + '/api/v1/demo/availability'
    pending = []
    page.route(availability, lambda route: pending.append(route), times=1)
    with page.expect_request(availability):
        page.goto(base, wait_until='domcontentloaded')
    expect(page.locator('.login-form')).to_be_visible()
    assert len(pending) == 1
    expect(page.get_by_role('button',name='直接体验示例验收',exact=True)).to_have_count(0)
    with page.expect_response(availability) as availability_response:
        pending[0].continue_()
    assert availability_response.value.ok and availability_response.value.json() == {'enabled':True}
    page.get_by_role('button',name='直接体验示例验收',exact=True).click()
    expect(page).to_have_url(re.compile('/tasks/demo-task-2'))
    # Hold the lazy task workspace until after the shell button is clicked.
    # This reproduces the cold-start race without relying on machine speed.
    held = []
    task_chunk = re.compile(r'/assets/TasksPanel-[^/]+\.js$')
    page.route(task_chunk, lambda route: held.append(route))
    page.goto(base+'/tasks', wait_until='domcontentloaded')
    page.get_by_role('button',name='新建任务',exact=True).click()
    assert held, 'Expected the production TasksPanel chunk to be held'
    for route in held:
        route.continue_()
    dialog=page.get_by_role('dialog',name='新建任务')
    title=dialog.locator('.task-title-input input')
    title.fill(typed)
    # Only delay the initial workspace load, not the saved draft detail.
    page.unroute(task_chunk)
    dialog.get_by_text('引用 GitHub Issue（可选）',exact=True).click()
    dialog.get_by_role('textbox',name='GitHub 链接').fill(issue+'?utm_source=fixture')
    dialog.get_by_role('button',name='读取公开信息',exact=True).click()
    expect(dialog.get_by_text(criteria,exact=True)).to_be_visible()
    dialog.get_by_role('button',name='填入草稿',exact=True).click()
    expect(title).to_have_value(typed)
    expect(dialog.get_by_label('完成要求',exact=True)).to_have_value(criteria)
    # Public GitHub-linked internal work must not require creating a customer.
    with page.expect_response(lambda resp:resp.url==base+'/api/v1/tasks' and resp.request.method=='POST') as request:
        dialog.get_by_role('button',name='保存草稿',exact=True).click()
    assert request.value.ok,request.value.text()
    new=request.value.json()
    assert new['status']=='draft' and new['title']==typed
    assert new['fields']['github_issue_url']==issue and new.get('customer_id') is None
    assert new['acceptance_criteria']==criteria
    page.goto(base+'/tasks/'+new['id'])
    source=page.get_by_role('link',name='查看 GitHub Issue 来源')
    expect(source).to_have_attribute('href',issue)
    expect(page.get_by_role('dialog',name='新建任务')).to_have_count(0)
    browser.close()
    print('GitHub issue browser: preserves the original title, saves canonical source and criteria in a draft.')
