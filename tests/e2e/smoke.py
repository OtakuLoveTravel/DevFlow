"""在独立的本地演示库运行。会创建并验收合成任务，不使用真实账号和投递服务。"""
import json
import os
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

BASE = os.getenv('TASK_CENTER_TEST_URL', 'http://127.0.0.1:8000').rstrip('/')
OUT = Path('.agent-tmp/e2e/browser')


def button(scope, label):
    return scope.get_by_role('button', name=label, exact=True).first


def login(browser, name, password, errors):
    context = browser.new_context(viewport={'width': 1440, 'height': 970},
                                  locale='zh-CN', timezone_id='Asia/Shanghai')
    context.route('**/*', lambda route: route.continue_() if route.request.url.startswith(
        (BASE+'/', 'data:', 'blob:')) else route.abort())
    page = context.new_page()
    page.set_default_timeout(8000)
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(BASE)
    page.get_by_placeholder('请输入用户名或已绑定邮箱').fill(name+'@example.local')
    page.get_by_placeholder('请输入登录密码').fill(password)
    button(page, '登录').click()
    expect(page.locator('.role-board')).to_be_visible()
    return page


def act(page, label, fill=None):
    button(page.locator('.task-drawer'), label).click()
    dialog = page.get_by_role('dialog', name=label, exact=True)
    expect(dialog).to_be_visible()
    if fill:
        fill(dialog)
    button(dialog, label).click()
    expect(dialog).to_be_hidden()
    page.wait_for_load_state('networkidle')


def run():
    if urlsplit(BASE).hostname not in {'localhost','127.0.0.1','::1'}:
        raise ValueError('演示验收仅允许本机实例')
    OUT.mkdir(parents=True, exist_ok=True)
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=True)
        admin = login(browser,'admin','Admin123!',errors)
        worker = login(browser,'alice','Member123!',errors)
        for route, heading in [('/tasks','任务中心'),('/mine','我的任务'),('/timeline','计划与甘特'),
                               ('/reports','报告中心'),('/automation','智能订阅'),
                               ('/organization','团队与项目'),('/settings','系统设置')]:
            admin.goto(BASE+route,wait_until='networkidle')
            expect(admin.locator('.breadcrumb b')).to_have_text(heading)
            if route=='/reports':
                expect(admin.get_by_text('本周总结',exact=True)).to_be_visible()
                button(admin,'团队报告').click()
                tabs = admin.get_by_role('navigation', name='报告范围').get_by_role('button')
                expect(tabs).to_have_count(4)
                for width in (1440, 1303, 1024, 768, 390, 360):
                    admin.set_viewport_size({'width': width, 'height': 940})
                    boxes = [tab.bounding_box() for tab in tabs.all()]
                    assert max(b['y'] for b in boxes)-min(b['y'] for b in boxes) <= 1
                    assert boxes[-1]['x']+boxes[-1]['width'] <= width
                    assert all(a['x']+a['width'] <= b['x'] for a,b in zip(boxes, boxes[1:]))
                    if width >= 1024:
                        assert admin.locator('.report-controls').bounding_box()['height'] <= 96
                admin.set_viewport_size({'width': 1440, 'height': 970})
                button(admin,'月报').click()
                expect(admin.get_by_text('本月总结',exact=True)).to_be_visible()
                expect(admin.get_by_text('下月工作计划',exact=True)).to_be_visible()
            if route=='/settings':
                for width in (1303,390):
                    admin.set_viewport_size({'width':width,'height':955})
                    rows = admin.locator('.binding-row')
                    expect(rows).to_have_count(2)
                    for row in rows.all():
                        field = row.locator('.el-input').bounding_box()
                        action = row.locator('button').bounding_box()
                        assert abs(field['y']-action['y']) <= 1
                        assert action['x']+action['width'] <= width
                admin.set_viewport_size({'width':1440,'height':970})
            print('已检查', heading)
        admin.goto(BASE+'/tasks',wait_until='networkidle')
        button(admin,'新建任务').click()
        dlg = admin.get_by_role('dialog', name='新建任务', exact=True)
        title = '演示工单 · 核对导出顺序 '+str(time.time_ns())
        dlg.get_by_placeholder('用一句话描述要交付的结果').fill(title)
        for field, option in [('任务类型','工单'), ('所属项目','研发效能平台'), ('执行人（可多选）','陈晨')]:
            dlg.locator('.el-form-item').filter(has=admin.locator('label',has_text=field)).locator('.el-select').first.click()
            admin.locator('.el-select-dropdown:visible').get_by_text(option,exact=True).click()
            if field=='执行人（可多选）':
                admin.keyboard.press('Escape')
        dlg.get_by_label('工作说明',exact=True).fill('用演示数据核对导出的表头顺序')
        dlg.get_by_label('完成要求',exact=True).fill('与列表列名一致，附复核步骤和回复记录')
        button(dlg,'保存草稿').click()
        admin.wait_for_url('**/tasks/*')
        task_url = admin.url
        expect(admin.locator('.task-drawer')).to_contain_text(title)
        act(admin,'确认发布')
        print('已创建并派发演示工单')
        worker.goto(task_url,wait_until='networkidle')
        drawer = worker.locator('.task-drawer')
        button(drawer,'开始执行').click()
        expect(button(drawer,'提交验收')).to_be_visible()
        drawer.get_by_role('tab',name='工时 0',exact=True).click()
        button(drawer,'登记工时').click()
        work = worker.get_by_role('dialog',name='登记实际工时',exact=True)
        work.get_by_text('按分钟补录',exact=True).click()
        work.get_by_role('spinbutton').fill('30')
        work.get_by_label('工作说明',exact=True).fill('检查导出文件')
        button(work,'保存工时').click()
        expect(work).to_be_hidden()
        expect(drawer.get_by_role('tab',name='工时 1',exact=True)).to_be_visible()
        print('已登记工时')
        for version in (1,2):
            worker.goto(task_url,wait_until='networkidle')
            act(worker,'提交验收',lambda form: form.get_by_placeholder('请写明处理结论、实际回复和反馈记录').fill(
                f'第{version}版。表头与列表顺序一致，已回复并补充复核结果。'))
            admin.goto(task_url,wait_until='networkidle')
            if version==1:
                act(admin,'退回修改',lambda form: form.get_by_placeholder('请说明未满足的标准及需要修改的内容').fill('请补充第二轮复核记录'))
            else:
                act(admin,'验收通过')
            print('已检查交付版本',version)
        expect(admin.locator('.task-drawer')).to_contain_text('已完成')
        expect(admin.locator('.task-drawer').get_by_role('tab',name='交付历史 2',exact=True)).to_be_visible()
        admin.screenshot(path=str(OUT/'accepted.png'))
        browser.close()
    assert not errors, errors
    print(json.dumps({'accepted':True,'versions':2,'page_errors':errors},ensure_ascii=False))


if __name__=='__main__':
    run()
