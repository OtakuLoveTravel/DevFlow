"""Local end-to-end acceptance. Requires running service; uses synthetic data only."""
import json
import os
import time
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

BASE=os.getenv('TASK_CENTER_TEST_URL','http://127.0.0.1:8000')
OUT=Path('.agent-tmp/implementation/browser');OUT.mkdir(parents=True,exist_ok=True)

def run():
 errors=[];steps=[]
 with sync_playwright() as p:
  browser=p.chromium.launch(channel='chrome',headless=True)
  context=browser.new_context(viewport={'width':1440,'height':1040},locale='zh-CN')
  page=context.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
  page.goto(BASE);page.get_by_placeholder('请输入登录密码').fill('Admin123!');page.get_by_role('button',name='登录',exact=True).click()
  expect(page.get_by_role('heading',name='工作总览',exact=True)).to_be_visible();steps.append('admin login')
  for route,heading in [('/tasks','任务中心'),('/mine','我的任务'),('/timeline','计划与甘特'),('/reports','报表与周报'),('/assistant','Agent 助手'),('/organization','团队与项目'),('/settings','系统设置')]:
   page.goto(BASE+route);expect(page.get_by_role('heading',name=heading,exact=True)).to_be_visible();page.wait_for_timeout(250)
   page.screenshot(path=str(OUT/(route[1:]+'.png')),full_page=True);steps.append('page '+route)
  page.goto(BASE+'/tasks');page.get_by_role('button',name='新建任务',exact=True).click();dlg=page.get_by_role('dialog',name='新建任务',exact=True)
  title='端到端验收 '+str(int(time.time()))
  dlg.get_by_placeholder('用一句话描述要交付的结果').fill(title)
  dlg.locator('.el-form-item').filter(has=page.locator('label',has_text='任务类型')).locator('.el-select').click()
  page.locator('.el-select-dropdown:visible').get_by_text('缺陷',exact=True).click()
  for label,value in [('复现步骤','选择中国日期查询合成记录'),('预期结果','筛选结果符合北京时间'),('实际结果','旧实现存在日期偏移'),('影响范围','合成测试数据'),('验证方式','运行浏览器与接口验证')]:
   dlg.get_by_label(label,exact=True).fill(value)
  select=dlg.locator('.el-form-item').filter(has=page.locator('label',has_text='主负责人')).locator('.el-select').first
  select.click();page.locator('.el-select-dropdown:visible').get_by_text('陈晨',exact=True).click()
  dlg.get_by_label('交付物 / 产出要求').fill('修复代码、结果说明和测试证据')
  dlg.get_by_placeholder('描述如何判断任务完成，发布前必填').fill('以浏览器完成创建、发布、工时、送验、退回、再验收，并保留历史')
  dlg.get_by_role('button',name='保存草稿',exact=True).click()
  expect(page.get_by_role('heading',name=title,exact=True)).to_be_visible()
  task_url=page.url;steps.append('create task through UI')
  page.get_by_role('button',name='确认发布',exact=True).click()
  action=page.get_by_role('dialog',name='确认发布',exact=True);action.get_by_role('button',name='确认发布',exact=True).click()
  expect(page.get_by_role('button',name='开始执行',exact=True)).to_be_visible();steps.append('publish through UI')
  # Log out of the admin session and operate as the assigned member.
  page.get_by_role('button',name='关闭 ✕',exact=True).click();page.get_by_role('button',name='退出登录').click()
  page.get_by_placeholder('name@company.com').fill('alice@example.local');page.get_by_placeholder('请输入登录密码').fill('Member123!');page.get_by_role('button',name='登录',exact=True).click()
  expect(page.get_by_role('heading',name='任务中心',exact=True)).to_be_visible();page.goto(task_url)
  expect(page.get_by_role('heading',name=title,exact=True)).to_be_visible();page.get_by_role('button',name='开始执行',exact=True).click()
  expect(page.get_by_role('button',name='提交验收',exact=True)).to_be_visible();steps.append('member start through UI')
  page.get_by_role('tab',name='工时 0',exact=True).click();page.get_by_role('button',name='登记工时',exact=True).click()
  work=page.get_by_role('dialog',name='登记实际工时',exact=True);work.get_by_role('button',name='保存工时',exact=True).click();expect(page.get_by_role('tab',name='工时 1',exact=True)).to_be_visible();steps.append('worklog through UI')
  page.get_by_role('button',name='提交验收',exact=True).click();submit=page.get_by_role('dialog',name='提交验收',exact=True)
  submit.get_by_placeholder('描述交付结果，以及如何满足验收标准').fill('完成真实浏览器操作验收，自动化流程正常。')
  submit.get_by_role('button',name='提交验收',exact=True).click();expect(page.get_by_role('tab',name='交付历史 1',exact=True)).to_be_visible();steps.append('submit through UI')
  page.screenshot(path=str(OUT/'member-delivery.png'),full_page=True)
  page.get_by_role('button',name='关闭 ✕',exact=True).click();page.get_by_role('button',name='退出登录').click()
  page.get_by_placeholder('name@company.com').fill('admin@example.local');page.get_by_placeholder('请输入登录密码').fill('Admin123!');page.get_by_role('button',name='登录',exact=True).click();expect(page.get_by_role('heading',name='任务中心',exact=True)).to_be_visible();page.goto(task_url)
  page.get_by_role('button',name='退回修改',exact=True).click();rejection=page.get_by_role('dialog',name='退回修改',exact=True)
  rejection.get_by_label('操作原因 *').fill('补充第二轮验证证据');rejection.get_by_role('button',name='退回修改',exact=True).click();expect(page.get_by_role('button',name='提交验收',exact=True)).to_be_visible();steps.append('reject through UI')
  page.get_by_role('button',name='关闭 ✕',exact=True).click();page.get_by_role('button',name='退出登录').click()
  page.get_by_placeholder('name@company.com').fill('alice@example.local');page.get_by_placeholder('请输入登录密码').fill('Member123!');page.get_by_role('button',name='登录',exact=True).click();expect(page.get_by_role('heading',name='任务中心',exact=True)).to_be_visible();page.goto(task_url)
  page.get_by_role('button',name='提交验收',exact=True).click();resubmission=page.get_by_role('dialog',name='提交验收',exact=True);resubmission.get_by_placeholder('描述交付结果，以及如何满足验收标准').fill('已补充第二轮验证，原交付版本仍保留。');resubmission.get_by_role('button',name='提交验收',exact=True).click();expect(page.get_by_role('tab',name='交付历史 2',exact=True)).to_be_visible();steps.append('resubmit version 2 through UI')
  page.get_by_role('button',name='关闭 ✕',exact=True).click();page.get_by_role('button',name='退出登录').click()
  page.get_by_placeholder('name@company.com').fill('admin@example.local');page.get_by_placeholder('请输入登录密码').fill('Admin123!');page.get_by_role('button',name='登录',exact=True).click();expect(page.get_by_role('heading',name='任务中心',exact=True)).to_be_visible();page.goto(task_url)
  page.get_by_role('button',name='验收通过',exact=True).click();accept=page.get_by_role('dialog',name='验收通过',exact=True);accept.get_by_role('button',name='验收通过',exact=True).click();expect(page.get_by_role('button',name='登记上线',exact=True)).to_be_visible();steps.append('accept through UI')
  page.screenshot(path=str(OUT/'accepted.png'),full_page=True)
  browser.close()
 assert not errors,errors
 print(json.dumps({'steps':steps,'page_errors':errors,'task_url':task_url},ensure_ascii=False,indent=2))

if __name__=='__main__':run()
