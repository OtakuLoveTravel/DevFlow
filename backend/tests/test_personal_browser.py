"""可选的真实 Chrome 回归。页面只访问 api_ctx 提供的隔离库，所有外部请求都会被拦截。"""
from datetime import datetime, timedelta, timezone
import mimetypes
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from task_center.models import Delivery
from task_center.today_plan import today
from test_api import api_ctx
from test_first_use import empty_workspace
from test_ticket_workflow import TASKS, action, draft


ROOT = Path(__file__).resolve().parents[2]
SITE = Path(os.environ.get('DEVFLOW_PERSONAL_DIST', ROOT / 'frontend/dist')).resolve()
ORIGIN = 'https://devflow.test'
pytestmark = pytest.mark.skipif(os.environ.get('DEVFLOW_PERSONAL_BROWSER') != '1',
                                reason='requires a frontend build, Playwright and Chrome')


@pytest.fixture
def ui(api_ctx):
    from playwright.sync_api import sync_playwright
    assert (SITE / 'index.html').is_file(), '请先构建前端'
    client = api_ctx[0]
    errors = []

    def respond(route):
        request = route.request
        url = urlsplit(request.url)
        if url.scheme != 'https' or url.netloc != 'devflow.test':
            route.abort()
        elif url.path.startswith(('/api/', '/health/')):
            path = url.path + ('?' + url.query if url.query else '')
            headers = {k:v for k,v in request.headers.items()
                       if k in ('content-type', 'x-csrf-token', 'accept-language')}
            response = client.request(request.method, path, headers=headers, content=request.post_data_buffer)
            accepted = {k:v for k,v in response.headers.items() if k in ('content-type','content-disposition')}
            route.fulfill(status=response.status_code, headers=accepted, body=response.content)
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
                                    viewport={'width':390, 'height':844}, service_workers='block')
            page.set_default_timeout(8000)
            page.route('**/*', respond)
            page.on('pageerror', lambda error: errors.append(str(error)))
            yield page
            assert not errors
        finally:
            browser.close()


def click(scope, label):
    scope.get_by_role('button', name=label, exact=True).first.click()


def dialog(page):
    return page.locator('.el-dialog:visible').last


def confirm(page):
    form = dialog(page)
    form.locator('button[type=submit]').click()
    form.wait_for(state='hidden')


def published(client, title, **fields):
    task = draft(client, **{'title':title, 'type':'development', **fields})
    assert task.is_success, task.text
    return action(client, task.json(), 'publish')


def test_first_project_and_typed_title(ui, api_ctx):
    from playwright.sync_api import expect
    client, login, factory, _ = api_ctx
    empty_workspace(factory)
    login('admin')
    ui.goto(ORIGIN + '/')
    ui.locator('.first-project input').first.fill('客户支持')
    click(ui, '创建并进入今日计划')
    title = ui.locator('.personal-entry input').first
    title.fill('昨天已完成了核对账单')
    ui.locator('.start-links button').filter(has_text='补录已完成').click()
    expect(dialog(ui).locator('input').first).to_have_value('核对账单')
    click(dialog(ui), '取消')
    expect(title).to_have_value('昨天已完成了核对账单')
    title.fill('核对账单，明天截止')
    ui.locator('.date-choice button').first.click()
    expect(title).to_have_value('核对账单')
    click(ui, '撤销')
    expect(title).to_have_value('核对账单，明天截止')
    ui.locator('.date-choice button').first.click()
    title.press('Enter')
    ui.get_by_role('button', name='开始做', exact=True).first.wait_for()
    task, = client.get(TASKS).json()
    assert task['title']=='核对账单' and task['due_date']==(today()+timedelta(days=1)).isoformat()
    assert task['status']=='todo' and not task['ai_execution_confirmed']


def test_completed_title_stays_intact_until_editing_ends(ui, api_ctx):
    from playwright.sync_api import expect
    client, login, _, _ = api_ctx
    login('alice')
    ui.goto(ORIGIN+'/feature-02')
    ui.locator('.start-links button').filter(has_text='补录已完成').click()
    field = dialog(ui).locator('.personal-entry input').first
    text = '昨天已完成了核对导出表'
    field.press_sequentially(text)
    expect(field).to_have_value(text)
    field.press('Tab')
    expect(field).to_have_value('核对导出表')
    click(dialog(ui), '恢复原文')
    expect(field).to_have_value(text)
    field.fill('昨天已完成了')
    click(dialog(ui), '保存完成记录')
    expect(dialog(ui)).to_contain_text('请填写完成的工作')
    expect(field).to_have_value('')
    field.press_sequentially('核对导出表')
    assert not client.get(TASKS).json()
    click(dialog(ui), '保存完成记录')
    ui.locator('.day-list').get_by_text('核对导出表').wait_for()
    row, = client.get(TASKS).json()
    assert row['title']=='核对导出表' and row['completed_at']==(today()-timedelta(days=1)).isoformat()
    assert row['recorded_by_self'] and not row['accepted_at'] and not row['ai_execution_confirmed']


def test_convert_already_finished_todo_in_place(ui, api_ctx):
    from playwright.sync_api import expect
    client, login, _, _ = api_ctx
    login('alice')
    ui.goto(ORIGIN+'/feature-02')
    title=ui.locator('.plan-start .personal-entry input').first
    title.fill('昨天已完成了核对报表')
    click(ui,'改为补录')
    expect(dialog(ui).locator('input').first).to_have_value('核对报表')
    click(dialog(ui),'取消')
    expect(title).to_have_value('昨天已完成了核对报表')
    title.fill('跟进客户反馈')
    click(ui,'加入我的待办')
    ui.locator('.day-list').get_by_text('跟进客户反馈').wait_for()
    click(ui,'添加待办')
    field=dialog(ui).locator('.personal-entry input').first
    field.fill('昨天已完成了核对报表')
    click(dialog(ui),'改为补录')
    expect(ui.locator('.el-dialog:visible')).to_have_count(1)
    expect(field).to_have_value('核对报表')
    click(dialog(ui),'改回待办')
    expect(field).to_have_value('昨天已完成了核对报表')
    click(dialog(ui),'改为补录')
    assert len(client.get(TASKS).json())==1
    click(dialog(ui),'保存完成记录')
    expect(ui.locator('.day-list')).to_contain_text('核对报表')
    recorded,original=client.get(TASKS).json()
    assert recorded['recorded_by_self'] and recorded['completed_at']==(today()-timedelta(days=1)).isoformat()
    assert original['title']=='跟进客户反馈' and original['status']=='todo'
    click(ui,'添加待办')
    expect(dialog(ui)).to_contain_text('加入我的待办')


def test_retry_draft_does_not_replace_another_edit(ui, api_ctx):
    from playwright.sync_api import expect
    from task_center.models import Customer, ProjectCustomer
    client, login, factory, _ = api_ctx
    with factory() as db:
        db.add(Customer(id='customer', name='演示客户'))
        db.flush()
        db.add(ProjectCustomer(project_id='project', customer_id='customer'))
        db.commit()
    login('admin')
    ui.goto(ORIGIN+'/mine')
    click(ui, '新建任务')
    dialog(ui).get_by_text('团队草稿', exact=True).click()
    form = dialog(ui).locator('.task-form')
    title = form.locator('.task-title-input input')
    title.fill('导出原稿')
    ui.route(ORIGIN+'/api/v1/files', lambda route: route.fulfill(status=503, json={'message':'测试上传失败'}), times=1)
    form.locator('input[type=file]').set_input_files(dict(name='retry.txt', mimeType='text/plain', buffer=b'retry'))
    click(form, '保存草稿')
    expect(form.locator('.attachment-list')).to_contain_text('上传失败')
    row, = client.get(TASKS).json()
    path = TASKS+'/'+row['id']
    changed = client.patch(path, json=dict(title='同事更新', expected_version=row['version']))
    assert changed.is_success
    title.fill('我的改动')
    click(form, '保存草稿')
    expect(ui.locator('.el-message--error')).to_contain_text('同一项已被修改')
    expect(title).to_have_value('我的改动')
    assert client.get(path).json()['title'] == '同事更新'
    title.fill('同事更新')
    click(form, '保存草稿')
    expect(form).not_to_be_visible()
    final, = client.get(TASKS).json()
    assert final['version'] == changed.json()['version']
    assert len(client.get('/api/v1/files', params={'task_id':row['id']}).json()) == 1


def test_resubmit_after_history_failure_uses_only_new_file(ui, api_ctx):
    from playwright.sync_api import expect
    client, login, _, _ = api_ctx
    login('admin')
    task = published(client, '核对第二版样表', require_file=True)
    login('alice')
    path = TASKS+'/'+task['id']
    task = action(client, task, 'start')
    old = client.post('/api/v1/files', files={'file':('sample.txt', b'old', 'text/plain')},
                      data={'task_id':task['id'], 'kind':'output'}).json()['id']
    task = action(client, task, 'submit', file_ids=[old], summary='旧样表')
    login('bob')
    action(client, task, 'reject', reason='补批量样表')
    login('alice')
    ui.route(ORIGIN+path+'/deliveries', lambda route: route.fulfill(status=503, json={'message':'临时失败'}), times=1)
    ui.goto(ORIGIN+'/tasks/'+task['id']+'?action=submit_own')
    form = dialog(ui)
    expect(form).to_contain_text('未自动选择已有文件')
    expect(form.locator('button[type=submit]')).to_be_disabled()
    form.locator('textarea').first.fill('补交批量样表')
    form.locator('.delivery-upload input').set_input_files(dict(name='sample.txt', mimeType='text/plain', buffer=b'new'))
    expect(form).to_contain_text('本次上传')
    click(form, '重试读取交付记录')
    expect(form).not_to_contain_text('未自动选择已有文件')
    expect(form.locator('textarea').first).to_have_value('补交批量样表')
    confirm(ui)
    latest, prior = client.get(path+'/deliveries').json()
    assert prior['file_ids'] == [old]
    new, = latest['file_ids']
    assert new != old and client.get('/api/v1/files/'+new+'/download').content == b'new'


def test_delivery_text_survives_a_closed_dialog(ui, api_ctx):
    from playwright.sync_api import expect
    client, login, _, _ = api_ctx
    login('alice')
    result = client.post(TASKS+'/add-todo', json=dict(
        request_id='my-report', project_id='project', title='报表核对'))
    assert result.is_success
    ui.goto(ORIGIN + '/feature-02')
    click(ui, '开始做')
    click(ui, '更新进展')
    progress = dialog(ui).locator('.el-input-number input')
    progress.fill('100')
    progress.press('Tab')
    dialog(ui).locator('textarea').first.fill('合计行与明细一致')
    click(dialog(ui), '保存并填写交付')
    expect(dialog(ui).locator('textarea').first).to_have_value('合计行与明细一致')
    dialog(ui).locator('.optional-evidence>summary').click()
    dialog(ui).locator('textarea').nth(1).fill('12 行比对通过')
    click(dialog(ui), '稍后继续')
    click(ui.locator('.detail-actions'), '提交验收')
    expect(dialog(ui).locator('textarea').nth(1)).to_have_value('12 行比对通过')
    confirm(ui)
    expect(ui.locator('.next-panel')).to_contain_text('已提交，请核对结果后点「验收通过」')
    delivery, = client.get(TASKS+'/'+result.json()['id']+'/deliveries').json()
    assert delivery['test_evidence']=='12 行比对通过' and delivery['summary']=='合计行与明细一致'


def test_block_then_continue_an_independent_task(ui, api_ctx):
    from playwright.sync_api import expect
    client, login, _, _ = api_ctx
    login('admin')
    first = published(client, '核对客户样表', acceptor_id='alice')
    private = published(client, '内部预算明细', assignee_id='bob', acceptor_id='admin')
    child = published(client, '比对样表', dependency_ids=[first['id'], private['id']])
    free = published(client, '整理操作手册')
    login('alice')
    action(client, first, 'start')
    ui.goto(ORIGIN + '/feature-02')
    click(ui, '更新进展')
    dialog(ui).locator('textarea').last.fill('等客户提供样表')
    confirm(ui)
    panel = ui.locator('.other-work')
    expect(panel).to_contain_text(free['title'])
    expect(panel).not_to_contain_text(child['title'])
    panel.get_by_role('button').click()
    expect(ui.locator('.detail-heading')).to_have_text(free['title'])
    assert client.get(TASKS+'/'+free['id']).json()['status']=='todo'
    plan = client.get('/api/v1/today/plan').json()
    assert {row['id'] for row in plan['waiting']}=={child['id'], first['id']}
    ui.locator('.task-drawer .detail-top button').last.click()
    ui.locator('.plan-tabs button').filter(has_text='我在等').click()
    click(ui, child['title'])
    deps = ui.locator('.prerequisites')
    expect(deps).to_contain_text(first['title'])
    expect(deps).not_to_contain_text(private['title'])
    expect(deps).not_to_contain_text(private['id'])
    expect(deps).to_contain_text('部分前置任务不可见')
    deps.get_by_role('button').click()
    expect(ui.locator('.detail-heading')).to_have_text(first['title'])


def test_returned_upstream_no_longer_asks_me_to_approve_old_work(ui, api_ctx):
    from playwright.sync_api import expect
    from test_stage_dispatch import transfer
    from test_test_dispatch import finished
    client, login, _, _ = api_ctx
    source, delivery = finished(client, login, 'requirement')
    login('alice')
    child = transfer(client, source, 'development').json()['ticket']
    action(client, child, 'submit-own', request_id=child['id'], summary='已按旧版要求实现')
    login('admin')
    action(client, source, 'return_accepted', delivery_id=delivery['id'], reason='需求变更')
    login('alice')
    ui.goto(ORIGIN+'/feature-02')
    ui.locator('.plan-tabs button').filter(has_text='我在等').click()
    listing=ui.locator('.day-list')
    expect(listing).to_contain_text(child['title'])
    expect(listing).to_contain_text('上游已变更')
    for redundant in ('待我验收','查看交付并验收','等 alice 验收','刚送验','已等 '):
        expect(listing).not_to_contain_text(redundant)
    click(ui, child['title'])
    expect(ui.locator('.next-panel')).to_contain_text('上游已变更')
    expect(ui.get_by_role('button',name='验收通过',exact=True)).to_have_count(0)


def test_self_handoff_through_operations(ui, api_ctx):
    from playwright.sync_api import expect
    client, login, _, _ = api_ctx
    login('alice')
    result = client.post(TASKS+'/add-todo', json=dict(
        request_id='requirement', project_id='project', type='requirement', title='客户月报增加汇总行'))
    assert result.is_success
    ui.goto(ORIGIN+'/tasks/'+result.json()['id'])
    actions = ui.locator('.detail-actions')
    for label, summary in [('我来开发','已确定汇总口径'), ('我来测试','已完成公式和显示'), ('转运维','空数据和整月数据核对通过')]:
        click(actions, '我已做完')
        dialog(ui).locator('textarea').first.fill(summary)
        confirm(ui)
        click(actions, '验收通过')
        confirm(ui)
        click(actions, label)
        if label=='转运维':
            button = dialog(ui).get_by_role('button', name='交给执行人')
            expect(button).to_be_disabled()
            dialog(ui).get_by_text('已核对本轮测试结果，确认通过').click()
            button.click()
        expect(ui.locator('.next-panel')).to_contain_text('开始执行')
    rows = client.get(TASKS).json()
    assert len(rows)==4
    assert all(t['assignee_id']==t['acceptor_id']=='alice' and not t['ai_execution_confirmed']
               and not t['actual_release_at'] for t in rows)
    assert [(t.get('workflow_stage', t['type']), t['status']) for t in reversed(rows)]==[
        ('requirement','accepted'), ('development','accepted'), ('test','accepted'), ('operations','todo')]


def test_personal_brief_filters_and_review(ui, api_ctx):
    from playwright.sync_api import expect
    client, login, factory, _ = api_ctx
    login('admin')
    mine = published(client, '月报汇总行', assignee_id='bob', acceptor_id='alice')
    theirs = published(client, '操作手册')
    published(client, '独立任务')
    for member, row in [('bob',mine),('alice',theirs)]:
        login(member)
        action(client, row, 'submit-own', request_id=row['id'], summary='已逐项核对')
    with factory() as db:
        for delivery in db.query(Delivery):
            delivery.created_at=(datetime.now(timezone.utc)-timedelta(hours=27)).isoformat()
        db.commit()
    ui.goto(ORIGIN+'/feature-02')
    click(ui, '个人简报')
    brief = ui.locator('.plan-brief')
    expect(brief).to_contain_text('送验满 24 小时')
    brief.locator('button').filter(has_text='待我验收满 24 小时').click()
    items = ui.locator('.day-list .day-row')
    expect(items).to_have_count(1)
    expect(items.first).to_contain_text(mine['title'])
    click(ui, '查看交付并验收')
    click(ui.locator('.detail-actions'), '验收通过')
    confirm(ui)
    ui.locator('.task-drawer .detail-top button').last.click()
    click(ui, '个人简报')
    expect(brief).to_contain_text('已通过验收')
    expect(brief).not_to_contain_text('待我验收满 24 小时')
    assert ui.evaluate('document.documentElement.scrollWidth<=innerWidth')


def test_small_screen_keeps_work_visible_and_all_filters_reachable(ui, api_ctx):
    from playwright.sync_api import expect
    client,login,_,_=api_ctx
    login('admin')
    for title in ['检查本月发票','确认报表口径','整理操作说明']:
        published(client,title)
    published(client,'等待客户回信',dependency_ids=[client.get(TASKS).json()[0]['id']])
    login('alice')
    ui.set_viewport_size({'width':320,'height':710})
    for path in ('/mine','/tasks'):
        ui.goto(ORIGIN+path)
        rows=ui.locator('.mobile-tasks article')
        expect(rows).to_have_count(4)
        assert rows.first.bounding_box()['y']<=275
        assert rows.nth(1).bounding_box()['y']+rows.nth(1).bounding_box()['height']<=ui.locator('.table-footer').bounding_box()['y']
        assert ui.evaluate('document.documentElement.scrollWidth<=innerWidth')
        expect(ui.locator('.next-work')).to_have_count(0)
        expect(ui.get_by_role('button',name='新建任务',exact=True)).to_be_visible()
        expect(ui.get_by_role('button',name='补录已完成',exact=True)).to_be_visible()
        click(ui,'列表工具')
        expect(ui.get_by_text('刷新任务',exact=True).first).to_be_visible()
        expect(ui.get_by_text('Excel 明细',exact=True).filter(visible=True)).to_have_count(1)
        ui.keyboard.press('Escape')
        expect(ui.get_by_text('刷新任务',exact=True).first).not_to_be_visible()
        click(ui,'筛选与排序')
        panel=ui.locator('#task-filters')
        expect(panel).to_be_visible()
        panel.get_by_role('combobox',name='筛选项目').click()
        ui.get_by_role('option',name='授权项目',exact=True).click()
        click(ui,'查看结果')
        expect(panel).not_to_be_visible()
        expect(ui.locator('.scope-summary')).to_contain_text('授权项目')
        click(ui,'清除项目和客户筛选')
        expect(ui.locator('.scope-summary')).to_have_count(0)
        expect(rows).to_have_count(4)
    row=rows.filter(has_text='检查本月发票')
    expect(row.get_by_role('button',name='开始做',exact=True)).to_be_visible()
    expect(row.get_by_role('button',name='我已做完',exact=True)).to_be_visible()
    expect(row.get_by_role('button',name='更新进展',exact=True)).not_to_be_visible()
    row.locator('summary').click()
    click(row,'更新进展')
    expect(dialog(ui)).to_contain_text('阻塞原因')


def test_claim_preserves_queue_and_detail_tools_on_mobile(ui, api_ctx):
    from playwright.sync_api import expect
    client, login, _, _ = api_ctx
    login('admin')
    row=published(client,'核对客户回款',assignee_id=None)
    login('alice')
    ui.set_viewport_size({'width':320,'height':710})
    ui.goto(ORIGIN+'/mine?queue=claimable&source=plan')
    click(ui,'筛选与排序')
    ui.locator('#task-filters').get_by_role('combobox',name='任务状态').click()
    ui.get_by_role('option',name='待开始',exact=True).click()
    click(ui,'查看结果')
    ui.locator('.task-quick-filters button').filter(has_text='可认领').first.click()
    click(ui,'我来做')
    ui.wait_for_url(lambda url:'queue=ready' in url and 'source=plan' in url)
    ui.reload()
    expect(ui.locator('.task-quick-filters [aria-pressed=true]')).to_contain_text('现在能做')
    click(ui,row['title'])
    expect(ui.locator('.detail-heading')).to_have_text(row['title'])
    wrap=ui.locator('.detail-wrap')
    expect(wrap.get_by_role('button',name='提交验收',exact=True)).to_be_visible()
    # 抽屉已遮住原列表，辅助工具应只能定位当前交互层的同名按钮。
    expect(ui.get_by_role('button',name='提交验收',exact=True)).to_have_count(1)
    expect(wrap.get_by_role('button',name='更新进展',exact=True)).to_be_visible()
    expect(wrap.get_by_role('button',name='导出',exact=True)).not_to_be_visible()
    assert ui.locator('.task-drawer').bounding_box()['width']>=319
    assert ui.locator('.detail-top').bounding_box()['height']<60
    tabs=wrap.locator('.el-tabs__nav-wrap').first
    assert not tabs.evaluate("el=>el.classList.contains('is-scrollable')")
    click(wrap,'更多操作')
    for entry in ['关联新任务','Word 明细','Excel 明细','虚拟办公室']:
        expect(ui.get_by_role('menuitem',name=entry,exact=True)).to_be_visible()
    ui.keyboard.press('Escape')
    expect(ui.get_by_role('menuitem',name='虚拟办公室',exact=True)).not_to_be_visible()
    expect(wrap).to_be_visible()
    ui.locator('.task-drawer .detail-top button').last.click()
    ui.locator('.task-quick-filters button').filter(has_text='我在等').first.click()
    ui.wait_for_url(lambda url:'queue=waiting' in url)
    ui.locator('.task-quick-filters button').filter(has_text='未完成').first.click()
    ui.wait_for_url(lambda url:'queue=' not in url and 'source=plan' in url)


def test_team_handoff_previews_assignment_before_publishing(ui, api_ctx):
    from playwright.sync_api import expect
    from test_test_dispatch import finished
    client,login,_,_=api_ctx
    source,_=finished(client,login,'development')
    login('alice')
    ui.goto(ORIGIN+'/tasks/'+source['id'])
    click(ui.locator('.detail-actions'),'转测试')
    expect(dialog(ui)).to_contain_text('下一步由谁处理')
    expect(dialog(ui)).to_contain_text('发布待认领任务')
    click(dialog(ui),'取消')
    assert len(client.get(TASKS).json())==1
    click(ui.locator('.detail-actions'),'转测试')
    click(dialog(ui),'发布待认领任务')
    expect(ui.locator('.detail-heading')).to_contain_text('测试')
    child,original=client.get(TASKS).json()
    assert original['id']==source['id'] and child['assignee_id'] is None
    assert child['workflow_stage']=='test' and child['status']=='todo'



def test_plan_navigation_and_dates_are_aligned(ui, api_ctx):
    from playwright.sync_api import expect
    client,login,_,_=api_ctx
    login('admin')
    published(client,'标记需补发的发票',due_date=today().isoformat())
    published(client,'整理回执',due_date=(today()+timedelta(days=1)).isoformat())
    row=published(client,'整理季度对账单')
    login('alice')
    action(client,row,'start')
    ui.set_viewport_size({'width':1280,'height':840})
    ui.goto(ORIGIN+'/tasks')
    ui.locator('.sidebar').get_by_role('link',name='我的任务',exact=True).click()
    ui.wait_for_url(ORIGIN+'/feature-02')
    expect(ui.locator('.plan-tabs button').first).to_contain_text('现在能做')
    due=ui.locator('.day-item time')
    expect(due).to_have_count(2)
    assert abs(due.first.bounding_box()['x']-due.last.bounding_box()['x'])<2
    actions=ui.locator('.day-item .item-actions')
    expect(actions).to_have_count(3)
    left=actions.evaluate_all('nodes=>nodes.map(n=>n.offsetLeft)')
    assert max(left)-min(left)<2
    ui.set_viewport_size({'width':320,'height':710})
    expect(ui.locator('.day-item .item-number').first).not_to_be_visible()
    expect(ui.locator('.day-item').first).to_contain_text('待开始')
    expect(ui.locator('.day-item time').first).to_be_visible()
    assert ui.evaluate('document.documentElement.scrollWidth<=innerWidth')
    ui.locator('.workspace-links').get_by_role('link',name='任务列表').click()
    ui.wait_for_url(ORIGIN+'/mine')
    expect(ui.locator('.mobile-tasks article')).to_have_count(3)


def test_report_date_range_fits_small_screen(ui, api_ctx):
    from playwright.sync_api import expect
    _,login,_,_=api_ctx
    login('alice')
    ui.set_viewport_size({'width':320,'height':710})
    ui.goto(ORIGIN+'/reports')
    date=ui.locator('.navigator .weekly input')
    expect(date).to_be_visible()
    expect(ui.locator('.stage-paper')).to_be_visible()
    for width in (320,375,390,430,640):
        ui.set_viewport_size({'width':width,'height':710})
        expect(date).not_to_have_value('')
        assert date.evaluate('el=>el.scrollWidth<=el.clientWidth'), (width,date.input_value())
        assert ui.evaluate('document.documentElement.scrollWidth<=innerWidth')
    click(ui,'上一周')
    expect(date).not_to_have_value('')
    assert date.evaluate('el=>el.scrollWidth<=el.clientWidth')


def test_filter_blocked_tasks_and_open_prerequisite_without_scrolling_sideways(ui, api_ctx):
    from playwright.sync_api import expect
    client,login,_,_=api_ctx
    login('admin')
    waiting=published(client,'等客户回复',due_date=(today()-timedelta(days=2)).isoformat())
    published(client,'按新口径核对报表',dependency_ids=[waiting['id']])
    published(client,'整理文档',assignee_id=None)
    login('alice')
    action(client,waiting,'start')
    ui.set_viewport_size({'width':320,'height':710})
    ui.goto(ORIGIN+'/tasks')
    rows=ui.locator('.mobile-tasks article')
    expect(rows).to_have_count(3)
    filters=ui.locator('.task-quick-filters')
    assert filters.evaluate('el=>el.scrollWidth<=el.clientWidth')
    click(filters,'更多快捷筛选')
    ui.get_by_role('menuitem').filter(has_text='受阻').click()
    expect(rows).to_have_count(1)
    expect(filters.locator('[aria-pressed=true]')).to_contain_text('受阻')
    click(rows.first,'查看前置')
    deps=ui.locator('.prerequisites')
    expect(deps).to_contain_text('等客户回复')
    deps.get_by_role('button').click()
    expect(ui.locator('.detail-heading')).to_have_text('等客户回复')
    ui.locator('.task-drawer .detail-top button').last.click()
    expect(rows).to_have_count(1)
    filters.get_by_role('button').filter(has_text='全部').click()
    expect(rows).to_have_count(3)


def test_keep_unsubmitted_team_files_on_personal_save(ui, api_ctx):
    from playwright.sync_api import expect
    client,login,_,_=api_ctx
    login('alice')
    ui.goto(ORIGIN+'/mine')
    click(ui,'新建任务')
    editor=dialog(ui)
    editor.get_by_text('团队草稿',exact=True).click()
    team=editor.locator('.task-form')
    team.locator('.task-title-input input').fill('整理交接清单')
    team.locator('input[type=file]').set_input_files({
        'name':'仅供团队核对.txt','mimeType':'text/plain','buffer':b'local-only'
    })
    expect(team.locator('.attachment-list')).to_contain_text('仅供团队核对.txt')
    editor.get_by_text('自己做',exact=True).click()
    expect(editor).to_contain_text('仅保留在本页')
    expect(editor.locator('.personal-entry input').first).to_have_value('整理交接清单')
    click(editor,'加入我的待办')
    expect(ui.locator('.detail-heading')).to_have_text('整理交接清单')
    ui.locator('.task-drawer .detail-top button').last.click()
    row,=client.get(TASKS).json()
    assert row['status']=='todo'
    assert client.get('/api/v1/files',params={'task_id':row['id']}).json()==[]
    click(ui,'继续编辑团队草稿')
    expect(team.locator('.task-title-input input')).to_have_value('整理交接清单')
    expect(team.locator('.attachment-list')).to_contain_text('仅供团队核对.txt')
    click(team,'取消')
    expect(ui.locator('.saved-team-notice')).to_have_count(0)
    click(ui,'新建任务')
    editor.get_by_text('团队草稿',exact=True).click()
    expect(team.locator('.attachment-list')).to_have_count(0)
    expect(team.locator('.task-title-input input')).to_have_value('')


@pytest.mark.parametrize('kind',['waiting','later'])
def test_locate_personal_hold_and_return_to_today(ui, api_ctx, kind):
    from playwright.sync_api import expect
    client,login,_,_=api_ctx
    login('admin')
    row=published(client,'核对外部数据')
    published(client,'整理联系人')
    login('alice')
    plan=client.get('/api/v1/today/plan').json()
    change={'waiting':'等客户的对账单'} if kind=='waiting' else {'defer_until':(today()+timedelta(days=1)).isoformat()}
    response=client.post('/api/v1/today/preferences',json={
        'request_id':'hold','version':plan['version'],'day':plan['day'],
        'task_id':row['id'],'task_version':row['version'],**change})
    assert response.is_success,response.text
    ui.goto(ORIGIN+'/mine?queue=waiting')
    card=ui.locator('.mobile-tasks article').filter(has_text=row['title'])
    expect(card).to_be_visible()
    expect(card).not_to_contain_text('等客户的对账单')
    expect(card.get_by_role('button',name='开始做',exact=True)).not_to_be_visible()
    click(card,'调整计划')
    target=ui.locator('.day-row.is-located')
    expect(target).to_contain_text(row['title'])
    expect(target.get_by_role('button',name='开始做',exact=True)).not_to_be_visible()
    click(target,'取消等待' if kind=='waiting' else '移回今天')
    current=ui.locator('.plan-tabs button[aria-pressed=true]')
    expect(current).to_contain_text('现在能做')
    target=ui.locator('.day-row').filter(has_text=row['title'])
    expect(target.get_by_role('button',name='开始做',exact=True)).to_be_visible()
    current_row=client.get(TASKS+'/'+row['id']).json()
    assert current_row['status']=='todo' and current_row['version']==row['version']


def test_narrow_english_controls_keep_full_accessible_names(ui, api_ctx):
    from playwright.sync_api import expect
    client,login,_,_=api_ctx
    login('admin')
    row=published(client,'Monthly report')
    published(client,'User guide',assignee_id=None)
    login('alice')
    action(client,row,'start')
    ui.set_viewport_size({'width':320,'height':710})
    ui.goto(ORIGIN+'/mine')
    click(ui,'English')
    expect(ui.get_by_role('button',name='简体中文')).to_be_enabled()
    expect(ui.locator('.mobile-tasks article')).to_have_count(1)
    assert ui.locator('.mobile-tasks article').first.bounding_box()['y']<=275
    expect(ui.get_by_role('button',name='Log completed work',exact=True)).to_be_visible()
    expect(ui.get_by_role('button',name='Available to claim 1',exact=True)).to_be_visible()
    click(ui,'Monthly report')
    track=ui.locator('.stage-track li')
    expect(track).to_have_count(5)
    assert track.evaluate_all('nodes=>nodes.every(n=>n.clientHeight<30 && n.scrollWidth<=n.clientWidth)')
    ui.locator('.task-drawer .detail-top button').last.click()
    ui.locator('.workspace-links').get_by_role('link',name='Today').click()
    expect(ui.get_by_role('button',name='Personal briefing')).to_be_visible()
    expect(ui.get_by_role('button',name='Log completed work',exact=True)).to_be_visible()
    expect(ui.locator('.day-row')).to_have_count(1)
    assert ui.locator('.day-row').first.bounding_box()['y']<=295
    assert ui.evaluate('document.documentElement.scrollWidth<=innerWidth')


def test_long_titles_and_reasons_stay_in_their_rows(ui, api_ctx):
    from playwright.sync_api import expect
    client,login,_,_=api_ctx
    title='核对导出字段'+('税' * 294)
    reason='等客户补发字段清单'+('A' * 136)
    login('admin')
    long_task=published(client,title)
    published(client,'确认本月模板')
    login('alice')
    action(client,long_task,'progress',progress=15,blocked_reason=reason)
    ui.set_viewport_size({'width':320,'height':710})
    ui.goto(ORIGIN+'/mine')
    row=ui.locator('.mobile-tasks article').filter(has_text=title)
    expect(row).to_be_visible()
    assert row.evaluate('el=>el.scrollWidth<=el.clientWidth')
    assert row.bounding_box()['height']<280
    click(row,title)
    expect(ui.locator('.detail-heading')).to_have_text(title)
    expect(ui.locator('.detail-wrap')).to_contain_text(reason)
    ui.locator('.task-drawer .detail-top button').last.click()
    click(ui,'新建任务')
    editor=dialog(ui)
    editor.locator('.personal-entry input').first.fill(title)
    editor.get_by_text('团队草稿',exact=True).click()
    expect(editor.locator('.task-title-input input')).to_have_value(title)
    click(editor.locator('.task-form'),'取消')
    assert len(client.get(TASKS).json())==2
    ui.goto(ORIGIN+'/feature-02')
    ui.locator('.plan-tabs button').filter(has_text='我在等').click()
    waiting=ui.locator('.day-row').filter(has_text=title)
    expect(waiting).to_be_visible()
    assert waiting.evaluate('el=>el.scrollWidth<=el.clientWidth')
    assert waiting.bounding_box()['height']<280
    subject=waiting.get_by_role('button',name=title,exact=True)
    subject.press('Enter')
    expect(ui.locator('.detail-wrap')).to_contain_text(reason)
    ui.keyboard.press('Escape')
    expect(subject).to_be_focused()
    expect(ui.locator('.plan-tabs [aria-pressed=true]')).to_contain_text('我在等')


def test_related_tasks_failure_removes_old_results_until_retry(ui, api_ctx):
    from playwright.sync_api import expect
    client, login, _, _ = api_ctx
    login('admin')
    task = published(client, '切换范围前的任务')
    ui.set_viewport_size({'width':1280, 'height':800})
    ui.goto(ORIGIN + '/tasks')
    title = ui.locator('.desktop-tasks').get_by_role('button',name=task['title'],exact=True)
    expect(title).to_be_visible()
    ui.locator('.desktop-tasks .el-table__body .el-checkbox').first.click()
    expect(ui.locator('.task-batch')).to_be_visible()
    ui.route('**/api/v1/tasks?*task_scope=related*',
             lambda route:route.fulfill(status=503, json={'message':'暂时不可用'}), times=1)
    ui.get_by_text('我的相关任务',exact=True).first.click()
    expect(ui.locator('.task-list-empty')).to_contain_text('任务加载失败')
    expect(title).to_have_count(0)
    expect(ui.locator('.task-batch')).to_have_count(0)
    expect(ui.locator('.task-tools').get_by_role('button',name='导出')).to_have_count(0)
    click(ui, '重新加载')
    expect(title).to_be_visible()
    expect(ui.locator('.task-batch')).to_have_count(0)
    assert client.get(TASKS + '/' + task['id']).json()['version'] == task['version']


def test_edit_restricted_published_title_without_authorizing_ai(ui, api_ctx):
    from playwright.sync_api import expect
    client, login, _, _ = api_ctx
    login('admin')
    task = published(client, '原有设置任务', fields={'agent_execution_allowed':False})
    ui.set_viewport_size({'width':1280, 'height':800})
    ui.goto(ORIGIN + '/tasks/' + task['id'])
    expect(ui.locator('.detail-heading')).to_have_text(task['title'])
    click(ui.locator('.detail-wrap'), '更多操作')
    ui.get_by_role('menuitem', name='编辑', exact=True).click()
    editor = dialog(ui)
    expect(editor).to_contain_text('编辑任务内容不会解除限制')
    expect(editor.get_by_text('解除智能执行限制')).to_have_count(0)
    editor.locator('.task-content-form input').first.fill('人工处理任务')
    confirm(ui)
    expect(ui.locator('.detail-heading')).to_have_text('人工处理任务')
    saved = client.get(TASKS + '/' + task['id']).json()
    assert saved['fields'] == task['fields'] and not saved['ai_execution_confirmed']
    assert saved['version'] == task['version'] + 1


def test_open_desktop_detail_by_keyboard_and_return_to_title(ui, api_ctx):
    from playwright.sync_api import expect
    client,login,_,_=api_ctx
    login('admin')
    task=published(client,'核对月末发票',due_date=(today()-timedelta(days=1)).isoformat())
    login('alice')
    ui.set_viewport_size({'width':880,'height':720})
    ui.goto(ORIGIN+'/tasks')
    click(ui,'English')
    expect(ui.get_by_role('button',name='简体中文')).to_be_enabled()
    table=ui.locator('.desktop-tasks')
    due=table.locator('.overdue').filter(has_text='Overdue').first
    expect(due).to_be_visible()
    assert due.evaluate("node=>{const box=node.closest('.cell');return box.scrollWidth<=box.clientWidth}")
    button=table.get_by_role('button',name=task['title'],exact=True)
    button.focus()
    button.press('Enter')
    expect(ui.locator('.detail-heading')).to_have_text(task['title'])
    expect(table.get_by_role('button',name=task['title'],exact=True)).to_have_count(0)
    ui.keyboard.press('Escape')
    expect(ui.locator('.detail-wrap')).not_to_be_visible()
    expect(button).to_be_focused()
    assert client.get(TASKS+'/'+task['id']).json()['version']==task['version']
