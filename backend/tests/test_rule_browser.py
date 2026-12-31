"""四条业务规则的窄屏走查。复用拦截全部外部请求的临时 Chrome 环境。"""
from test_api import api_ctx
from test_personal_browser import ORIGIN, click, confirm, dialog, pytestmark, ui
from test_rule_r01 import linked, retrieve
from test_rule_r02 import cancel, new
from test_rule_r03 import change_project
from test_rule_r04 import downgrade
from test_stage_dispatch import finished
from test_ticket_workflow import action, draft


def test_f10_paused_project_blocks_resume_in_browser(ui, api_ctx):
    from playwright.sync_api import expect
    c,login,_,_=api_ctx
    login('admin')
    task=action(c,new(c,'等待恢复'),'pause',reason='等待恢复')
    change_project(c,'paused')
    ui.goto(ORIGIN+'/tasks/'+task['id'])
    expect(ui.locator('.next-panel')).to_contain_text('项目已暂停')
    expect(ui.get_by_role('button',name='继续任务',exact=True)).to_have_count(0)
    assert retrieve(c,task)['version']==task['version']


def test_f07_f11_proxy_then_handover_in_browser(ui, api_ctx):
    from playwright.sync_api import expect
    from test_rule_f11 import assigned
    c,login,_,_=api_ctx
    login('admin')
    task=assigned(c)
    login('bob')
    task=action(c,task,'start')
    url=ORIGIN+'/tasks/'+task['id']
    ui.goto(url)
    click(ui.locator('.detail-actions'),'提交验收')
    form=dialog(ui)
    form.get_by_text('代录他人成果',exact=True).click()
    for label,value in [('材料出处','现场回单第23号'),('代录原因','现场离线')]:
        form.locator('.el-form-item').filter(has_text=label).locator('input').fill(value)
    form.locator('textarea').first.fill('现场对账一致')
    confirm(ui)
    assert retrieve(c,task)['status']=='pending_review'
    login('admin')
    downgrade(c)
    ui.reload()
    click(ui,'保留本版原归属')
    expect(dialog(ui)).to_contain_text('现场回单第23号')
    dialog(ui).locator('textarea').fill('已核实原主办送验时仍能办理')
    confirm(ui)
    expect(ui.get_by_text('本版已确认原归属，仍需独立验收')).to_be_visible()
    click(ui.locator('.detail-actions'),'验收通过')
    dialog(ui).get_by_text('已核对本版完成人、参与情况和出处',exact=True).click()
    confirm(ui)
    assert retrieve(c,task)['status']=='accepted'


def test_paused_draft_then_assignment_warning(ui, api_ctx):
    from playwright.sync_api import expect
    c,login,_,_=api_ctx
    login('admin')
    task=draft(c,acceptor_id='admin').json()
    change_project(c,'paused')
    url=ORIGIN+'/tasks/'+task['id']
    ui.goto(url)
    expect(ui.locator('.next-panel')).to_contain_text('项目已暂停')
    expect(ui.get_by_role('button',name='发布',exact=True)).to_have_count(0)
    downgrade(c)
    change_project(c,'active')
    ui.reload()
    expect(ui.locator('.next-panel')).to_contain_text('请指定可办理的主执行人')
    expect(ui.get_by_role('button',name='发布',exact=True)).to_have_count(0)
    assert retrieve(c,task)['status']=='draft'


def test_confirm_current_round_delivery_in_browser(ui, api_ctx):
    from playwright.sync_api import expect
    c,login,_,_=api_ctx
    parent,_=finished(c,login,'development')
    task=linked(c,parent)
    sent=action(c,action(c,task,'start'),'submit',summary='同版单次和批量样表齐全')
    ui.goto(ORIGIN+'/tasks/'+sent['id'])
    click(ui.locator('.detail-actions'),'验收通过')
    form=dialog(ui)
    expect(form.locator('button[type=submit]')).to_be_disabled()
    form.get_by_text('已确认材料齐全且对应本轮成果',exact=True).click()
    confirm(ui)
    assert retrieve(c,task)['status']=='accepted'


def test_change_readonly_reviewer_and_keep_unassigned(ui, api_ctx):
    from playwright.sync_api import expect
    c,login,_,_=api_ctx
    login('admin')
    item=new(c,'补交验收依据',assignee_id=None,acceptor_id='alice')
    downgrade(c)
    ui.goto(ORIGIN+'/tasks/'+item['id'])
    click(ui,'更换验收人')
    form=dialog(ui)
    form.locator('.el-select').click()
    options=ui.locator('.el-select-dropdown__item:visible')
    expect(options.filter(has_text='alice')).to_have_count(0)
    options.filter(has_text='admin').click()
    form.locator('textarea').fill('主管接手验收')
    confirm(ui)
    expect(ui.locator('.next-panel')).to_contain_text('待项目成员认领')
    saved=retrieve(c,item)
    assert saved['acceptor_id']=='admin' and saved['assignee_id'] is None


def test_replace_cancelled_dependency_in_browser(ui, api_ctx):
    from playwright.sync_api import expect
    c,login,_,_=api_ctx
    login('admin')
    original=new(c,'原样表')
    task=linked(c,original)
    cancel(c,original)
    other=new(c,'等效脱敏样表')
    ui.goto(ORIGIN+'/tasks/'+task['id'])
    click(ui,'替换已终止的前置')
    form=dialog(ui)
    form.locator('.el-select').last.click()
    ui.locator('.el-select-dropdown__item:visible').filter(has_text=other['number']).click()
    form.locator('textarea').fill('客户要求的列序和覆盖场景一致')
    expect(form.get_by_role('button',name='确认替换')).to_be_disabled()
    form.locator('.confirm-replacement').click()
    click(form,'确认替换')
    expect(ui.locator('.dependency-replacement summary')).to_contain_text('前置替换记录')
    row=retrieve(c,task)
    assert row['strict_dependency_ids']==[other['id']] and row['dependency_blocked']
