"""按需运行真实办公室页面，浏览器只访问测试库及本地构建。"""
import mimetypes
import os
from pathlib import Path
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import pytest

from task_center.devices import timestamp
from task_center.main import app
from task_center.services import TaskService
from test_devices import call, client, register
from test_handoff import read_tool, stop_args
from test_mcp import mcp_db, published_task


ROOT = Path(__file__).resolve().parents[2]
SITE = Path(os.environ.get('DEVFLOW_OFFICE_DIST', ROOT / 'frontend/dist')).resolve()
ORIGIN = 'https://office.test'
pytestmark = pytest.mark.skipif(os.environ.get('DEVFLOW_OFFICE_BROWSER') != '1',
                                reason='需要本地前端构建、Playwright 和 Chrome')


def sample(ctx):
    task = published_task(ctx, title='修复导出金额的小数位')
    token = ctx['token']
    claim = call(token, 'claim_task', task_id=task['id'], expected_version=task['version'])
    register(token)
    active = dict(task_id=task['id'], expected_version=claim['version'], lease_id=claim['lease_id'])
    binding = read_tool(token, 'get_execution_status', task_id=task['id'])['binding']
    call(token, 'report_step_event', **active, **binding, kind='succeeded', step_id='test',
         summary='已核对单笔导出', occurred_at=timestamp())
    args = stop_args(token, active)
    call(token, 'confirm_handoff_stop', **args)
    other = client(ctx)
    new = call(other, 'receive_handoff', workspace_project_id='p1',
               **{k:args[k] for k in ('task_id','expected_version','handoff_id','clean','commit')})
    register(other, client='claude')
    binding = read_tool(other, 'get_execution_status', task_id=task['id'])['binding']
    call(other, 'report_step_event', task_id=task['id'], expected_version=new['version'],
         lease_id=new['lease_id'], **binding, kind='running', step_id='test',
         summary='正在核对批量导出', occurred_at=timestamp())

    def scenario(title, actions):
        data = published_task(ctx, title=title)
        with ctx['factory']() as db:
            for action in actions:
                actor = ctx['admin' if action == 'accept' else 'alice']
                values = dict(expected_version=data['version'])
                if action == 'progress':
                    values.update(blocked_reason='等待批量样表')
                if action == 'submit':
                    values.update(summary='交付公开结果', test_evidence='验证通过')
                data = TaskService(db, actor).action(data['id'], action, values)

    scenario('核对客户反馈的列顺序', ['start', 'progress'])
    scenario('复核销售汇总', ['start', 'submit'])
    scenario('归档上周反馈', ['start', 'submit', 'accept'])
    scenario('补充报表回归用例', [])
    return task


@pytest.fixture
def office_page(mcp_db, monkeypatch):
    from playwright.sync_api import sync_playwright

    monkeypatch.setenv('TASK_CENTER_OFFICE_CITY', '')
    assert (SITE / 'index.html').is_file()
    task = sample(mcp_db)
    api = TestClient(app)
    api.post('/api/v1/auth/login',json={'email':'admin@test.local','password':'Admin123!'}).raise_for_status()
    errors = []

    def respond(route):
        request = route.request
        url = urlsplit(request.url)
        if url.scheme != 'https' or url.netloc != 'office.test':
            route.abort()
        elif url.path.startswith(('/api/', '/health/')):
            path = url.path + ('?' + url.query if url.query else '')
            headers = {k:v for k,v in request.headers.items() if k in ('content-type','accept-language')}
            response = api.request(request.method, path, headers=headers, content=request.post_data_buffer)
            route.fulfill(status=response.status_code, content_type=response.headers.get('content-type'),
                          body=response.content)
        else:
            path = (SITE / url.path.lstrip('/')).resolve()
            if not path.is_relative_to(SITE) or not path.is_file():
                path = SITE / 'index.html'
            route.fulfill(path=str(path), content_type=mimetypes.guess_type(path)[0] or 'application/octet-stream')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True,
                                             args=['--disable-background-networking', '--disable-sync'])
        try:
            page = browser.new_page(locale='zh-CN', timezone_id='Asia/Shanghai',
                                    viewport={'width':1366, 'height':820}, service_workers='block')
            page.set_default_timeout(6000)
            page.route('**/*', respond)
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(ORIGIN + '/office')
            yield page, task
            assert not errors
        finally:
            browser.close()
            api.close()


def test_office_task_lookup_agent_and_timeline(office_page):
    from playwright.sync_api import expect
    page, task = office_page
    counts = page.locator('.office .counts')
    panel = page.get_by_role('dialog')
    member = page.locator('.office .station[data-id="alice"]')

    def click(scope, name):
        scope.get_by_role('button', name=name, exact=True).click()

    def capture(name):
        if os.environ.get('DEVFLOW_OFFICE_SHOTS'):
            page.screenshot(path=Path(os.environ['DEVFLOW_OFFICE_SHOTS'])/(name+'.png'), animations='disabled')

    def fits(scope):
        assert scope.evaluate('(el)=>el.scrollWidth <= el.clientWidth+1')
        assert page.evaluate('document.body.scrollWidth <= innerWidth+1')

    expect(member).to_be_visible()
    expect(member.locator('.plate')).to_contain_text('进行中 1 · 阻塞 1')
    expect(counts).not_to_contain_text('待验收')
    capture('scene')
    member.click()
    expect(panel).to_contain_text('参与执行的 Agent · 2')
    expect(panel).to_contain_text('核对客户反馈的列顺序')
    page.keyboard.press('Escape')
    expect(panel).to_be_hidden()
    click(page.locator('.office'), '查找与记录')
    panel.get_by_role('searchbox', name='员工、岗位、工具、任务或会话').fill('成员乙')
    page.keyboard.press('Escape')
    expect(panel).to_be_hidden()
    click(counts, '进行中 0')
    expect(panel).to_contain_text('此状态下暂无任务')
    expect(panel).to_contain_text('已结束 0')
    page.keyboard.press('Escape')
    expect(panel).to_be_hidden()
    click(page.locator('.office'), '查找与记录')
    click(panel, '清除筛选')
    page.keyboard.press('Escape')
    expect(panel).to_be_hidden()
    click(counts, '阻塞 1')
    expect(panel.locator('article')).to_have_count(1)
    expect(panel).to_contain_text('核对客户反馈的列顺序')
    click(panel, '已结束 1')
    expect(panel.locator('article')).to_have_count(1)
    expect(panel).to_contain_text('归档上周反馈')
    click(panel, '在办任务 4')
    expect(panel.locator('article')).to_have_count(4)
    capture('lookup')
    search = panel.get_by_role('searchbox')
    search.fill('管理员 Codex')
    expect(panel.locator('article')).to_have_count(1)
    search.fill('金额 成员甲 coDEX')
    expect(panel.locator('article')).to_have_count(1)
    click(panel, '查看流转 →')
    expect(panel.locator('.trail')).to_contain_text('正在核对批量导出')
    capture('task')
    panel.get_by_role('checkbox', name='只看交接').check()
    expect(panel.get_by_role('listitem')).to_have_count(3)
    expect(panel.locator('.trail')).to_contain_text('接力领取')
    expect(panel.locator('.trail')).not_to_contain_text('正在核对批量导出')
    capture('handoffs')
    click(panel, '← 返回任务列表')
    expect(search).to_have_value('金额 成员甲 coDEX')
    search.fill('不存在的任务')
    expect(panel).to_contain_text('没有匹配的任务')
    search.fill(task['number'].lower())
    click(panel, '执行人 成员甲')
    click(panel, 'Agent 任务')
    expect(panel.locator('article')).to_have_count(2)
    expect(panel).to_contain_text('Codex')
    expect(panel).to_contain_text('Claude Desktop')
    capture('agents')
    panel.locator('.chips button').filter(has_text='Codex').click()
    expect(panel.locator('article')).to_have_count(1)
    expect(panel).to_contain_text('已核对单笔导出')
    click(panel, '查看流转 →')
    expect(panel).to_contain_text('成员甲')
    expect(panel).to_contain_text('接力领取')
    panel.get_by_role('combobox').select_option('')
    panel.get_by_role('searchbox').fill('归档上周反馈')
    expect(panel).to_contain_text('验收通过')
    capture('history')
    mine = panel.get_by_role('checkbox', name='只看成员甲参与的记录')
    mine.check()
    expect(panel).not_to_contain_text('验收通过')
    expect(panel.get_by_role('listitem')).to_have_count(3)
    panel.get_by_role('checkbox', name='只看交接').check()
    expect(panel.get_by_role('listitem')).to_have_count(2)
    expect(panel).to_contain_text('提交验收 v1')
    mine.uncheck()
    panel.locator('li .subject').first.click()
    click(panel, '交付版本')
    expect(panel).to_contain_text('v1')
    click(panel, '步骤回放')
    expect(panel.get_by_role('combobox').locator('option:checked')).to_contain_text('归档上周反馈')
    page.keyboard.press('Escape')
    expect(panel).to_be_hidden()
    page.set_viewport_size({'width':375,'height':812})
    fits(counts)
    capture('mobile')
    click(counts, '进行中 1')
    expect(panel.locator('article')).to_have_count(1)
    fits(panel)
    capture('mobile-lookup')
    page.keyboard.press('Escape')
    expect(panel).to_be_hidden()
    click(counts, '成员 3')
    panel.get_by_role('searchbox').fill('成员甲')
    panel.locator('.person').click()
    expect(panel).to_contain_text('工作队列')
    fits(panel)
    click(panel, '个人流转')
    click(panel, '下一页')
    expect(panel).to_contain_text('接力领取')
    panel.get_by_role('combobox').select_option(task['id'])
    route = panel.get_by_role('listitem').filter(has_text='接力领取').locator('.route')
    expect(route).to_contain_text('Codex')
    expect(route).to_contain_text('Claude Desktop')
    fits(panel)
    capture('mobile-history')
    page.keyboard.press('Escape')
    expect(panel).to_be_hidden()
    click(page.locator('.office'), '查找与记录')
    click(panel, '脱敏大屏')
    expect(counts.locator('button')).to_have_count(0)
    expect(page.locator('.office')).not_to_contain_text('成员甲')
    page.keyboard.press('Escape')
    click(counts, '排队任务 1')
    click(panel,'补充报表回归用例')
    page.wait_for_url('**/tasks/*')
    page.goto(ORIGIN+'/office?task='+task['id'])
    click(panel, '任务流转')
    expect(panel).to_contain_text('正在核对批量导出')
    expect(panel).not_to_contain_text('归档上周反馈')
