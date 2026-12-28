// Product regression, run only through test_plugin_browser._browser_check on an isolated demo.
const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
const path=require('node:path')
const {createHash}=require('node:crypto')
const base=process.argv[2], samples=process.env.DEVFLOW_UI_EXAMPLES
assert.match(base,/^http:\/\/127\.0\.0\.1:\d+$/)

const checks=[
 ['feature-02','.personal-plan .day-list','today'],
 ['feature-03','.module03 article','inbox'],
 ['feature-04','.work-brief','report'],
 ['feature-05','.execution article, .execution button[aria-current]','handoff'],
 ['feature-06','.material-entry textarea','notes'],
 ['feature-01','.connections','plugins']
]

async function layout(page,label) {
 // The floor map fits its canvas in a ResizeObserver after a window resize.
 await page.evaluate(async()=>{
   await document.fonts.ready
   await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve())))
 })
 const stats=await page.evaluate(()=>{
   const visual=el=>el.clientWidth>0 && el.clientHeight>0
   const main=document.querySelector('main.main')
   const out=[]
   if(document.querySelectorAll('main.main > .topbar').length!==1)out.push('top bar must be unique')
   for(const el of [document.documentElement,main,...main.querySelectorAll('*')]){
     if(!visual(el))continue
     const bounds=el.getBoundingClientRect(), css=getComputedStyle(el)
     if(el.matches('button, a, input, select, textarea, summary')&&css.visibility!=='hidden'&&bounds.width>4
       &&(bounds.left< -2||bounds.right>innerWidth+2))out.push('clipped '+el.tagName+' '+el.className)
     if(el.matches('.feature-workspace, .page-body, .page-content, main.main, .relay-panel, .topbar, .desktop-home, .page-guide, .material-entry')&&el.scrollWidth-el.clientWidth>2)
       out.push('overflow '+el.className+' '+(el.scrollWidth-el.clientWidth))
     if(el.closest('.execution') && ['scroll','auto'].includes(css.overflowY) && el.scrollHeight-el.clientHeight>2)out.push('nested y '+el.className)
   }
   return out
 })
 assert.deepEqual(stats,[],label+': '+stats.slice(0,8).join(', '))
}
async function reachableDesks(page){
 const seats=page.locator('.office .viewport .of-seat')
 assert.ok(await seats.count()>0)
 for(const seat of await seats.all()){
   await seat.scrollIntoViewIfNeeded()
   assert.ok(await seat.evaluate(btn=>{
     const pane=btn.closest('.office .viewport').getBoundingClientRect(),r=btn.getBoundingClientRect()
     return r.left>=Math.max(0,pane.left)-1 && r.right<=Math.min(innerWidth,pane.right)+1 &&
       btn.contains(document.elementFromPoint((r.left+r.right)/2,(r.top+r.bottom)/2))
   }), 'desk must be visible and clickable after scrolling')
 }
}
async function sample(page,name){
 if(!samples)return
 const {width,height}=page.viewportSize()
 // Keep the guide's frame tight while preserving the actual controls at desktop width.
 const contentHeight=({today:560,handoff:676,inbox:624,messages:725,plugins:456,relay:310,home:595})[name]
 const clip=contentHeight?{x:0,y:0,width,height:Math.min(height,contentHeight)}:undefined
 await page.screenshot({path:path.join(samples,name+'.png'),animations:'disabled',clip})
}
async function verifyWindows(page){
 const downloadPanel=page.getByRole('button',{name:'下载 Windows 版'})
 await downloadPanel.click()
 await layout(page,'windows')
 const links=page.locator('.downloads article a[download]')
 assert.equal(await links.count(),2)
 const checked=new Set()
 for (const link of await links.all()){
   const name=await link.getAttribute('download')
   const arch=/^DevFlow-Windows-(x64|arm64)-\d+\.\d+\.\d+\.zip$/.exec(name)
   assert.ok(arch)
   const article=link.locator('xpath=ancestor::article')
   await article.locator('summary').click()
   const expected=await article.locator('code').innerText()
   assert.match(expected,/^[a-f0-9]{64}$/)
   const [file]=await Promise.all([page.waitForEvent('download'),link.click()])
   assert.equal(file.suggestedFilename(),name)
   const sha=createHash('sha256')
   for await (const chunk of await file.createReadStream()) sha.update(chunk)
   assert.equal(sha.digest('hex'),expected)
   await file.delete()
   checked.add(arch[1])
 }
 assert.deepEqual(checked,new Set(['arm64','x64']))
 await page.setViewportSize({width:320,height:700})
 await layout(page,'windows-mobile')
 await downloadPanel.click()
 console.log('verified both Windows ZIP downloads and checksums')
}
async function roleOverview(browser){
 const ctx=await browser.newContext({locale:'zh-CN',viewport:{width:1280,height:790}})
 try{
   const page=await ctx.newPage()
   page.setDefaultTimeout(10000)
   page.on('pageerror',error=>console.error('admin page error',error.message))
   await page.goto(base+'/')
   await page.locator('input[autocomplete=username]').fill('admin@example.local')
   await page.locator('input[autocomplete=current-password]').fill('Admin123!')
   await page.locator('.login-submit').click()
   await page.locator('.app-shell .breadcrumb').getByText('工作总览',{exact:true}).waitFor()
   assert.equal(new URL(page.url()).pathname,'/')
   await page.locator('.role-board:visible').waitFor()
   await page.locator('main .el-loading-mask:visible').first().waitFor({state:'hidden'})
   await layout(page,'admin overview')
   await sample(page,'admin')
   console.log('administrator overview ok')
   page.on('response',response=>{
     if(response.status()>=400) console.error('admin response',response.status(),new URL(response.url()).pathname)
   })
   await page.goto(base+'/organization')
   const offboarding=page.locator('.offboarding')
   await page.getByRole('tab',{name:'权限与离职'}).click()
   const employee=offboarding.locator('select').first()
   await employee.selectOption({label:'陈晨'})
   await offboarding.getByText('离职影响清单',{exact:true}).waitFor()
   await offboarding.locator('fieldset:not([disabled])').waitFor()
   assert.ok(await offboarding.getByRole('button',{name:'确认离职并交接'}).isDisabled())
   assert.equal(await offboarding.locator('.counts span').filter({hasText:/ 0$/}).count(),0)
   assert.equal(await offboarding.locator('.transfer select').first().evaluate(el=>el.selectedIndex),0)
   await sample(page,'offboarding')
   const role=offboarding.locator('select').nth(1)
   await role.selectOption('viewer')
   await offboarding.locator('fieldset:not([disabled])').waitFor()
   assert.equal(await offboarding.getByRole('button',{name:'确认离职并交接'}).count(),0)
   await offboarding.getByRole('button',{name:/结束模拟/}).click()
   await offboarding.locator('fieldset:not([disabled])').waitFor()
   assert.ok(await offboarding.getByRole('button',{name:'确认离职并交接'}).isDisabled())
   for(const width of [960,390,320]){
     await page.setViewportSize({width,height:700})
     await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))))
     if(width<760)assert.equal(await page.locator('select.org-sections:visible').inputValue(),'offboarding')
     if(width===320){
       await offboarding.evaluate(el=>el.scrollTo(0,0))
       await sample(page,'offboarding-mobile')
     }
     for(const control of await offboarding.locator('button:visible, select:visible, input:visible').all()){
       await control.scrollIntoViewIfNeeded()
       assert.ok(await control.evaluate(el=>{
         const b=el.getBoundingClientRect(),p=el.closest('.offboarding').getBoundingClientRect()
         return b.left>=Math.max(0,p.left)-1&&b.right<=Math.min(p.right,innerWidth)+1&&
          b.top>=Math.max(0,p.top)-1&&b.bottom<=Math.min(p.bottom,innerHeight)+1
       }), 'offboarding controls must be accessible at '+width)
     }
   }
   console.log('administrator preview ok')
   await page.setViewportSize({width:1060,height:770})
   await page.goto(base+'/tasks')
   await page.locator('.workspace-links').getByRole('link',{name:'批量建单'}).click().catch(async error=>{
     console.error('admin navigation',new URL(page.url()).pathname,(await page.locator('body').innerText()).slice(0,200))
     throw error
   })
   const rules=page.locator('.material-policy')
   await rules.locator('summary').click()
   await rules.getByLabel('允许作者逐批分享粘贴的摘录').check()
   await rules.getByLabel('到期清除新摘录及原件引用').check()
   const days=rules.getByLabel('保留天数')
   const saveRules=rules.getByRole('button',{name:'保存摘录规则'})
   await days.fill('0')
   assert.ok(await saveRules.isDisabled())
   await days.fill('7')
   await page.setViewportSize({width:320,height:690})
   await layout(page,'project excerpt settings')
   const review=async (target,approve)=>{
      const onDialog=page.waitForEvent('dialog').then(async d=>{
        const msg=d.message()
        if(approve)await d.accept()
        else await d.dismiss()
        return msg
      })
      return (await Promise.all([onDialog,target.click()]))[0]
   }
   assert.match(await review(saveRules,false),/7 天/)
   assert.ok(await saveRules.isVisible())
   assert.match(await review(saveRules,true),/旧分享一律停止/)
   await rules.locator('summary').filter({hasText:'新摘录保留 7 天'}).waitFor()
   await page.setViewportSize({width:1060,height:770})
   await page.locator('.material-entry textarea').first().fill('核对周三的对账清单')
   await page.getByRole('button',{name:'整理待办',exact:true}).click()
   await page.locator('.candidate-line').first().getByRole('checkbox').check()
   await page.getByRole('button',{name:'保存草稿',exact:true}).click()
   const grant=page.getByRole('button',{name:'分享这批摘录'})
   await page.locator('.row06 small').filter({hasText:/原文仅自己可见.*保留至/}).waitFor()
   assert.match(await review(grant,false),/查看本批全部任务/)
   assert.ok(await grant.isVisible())
   assert.match(await review(grant,true),/原文摘录/)
   await page.getByRole('button',{name:'停止分享'}).click()
   await grant.waitFor()
   assert.equal(await page.locator('.history-line').count(),1)
   console.log('administrator excerpt settings and author sharing ok')
   await page.goto(base+'/feature-05')
   const search=page.locator('.execution input[type=search], .execution input[placeholder*=搜索]').first()
   await search.fill('TC-DEMO-014')
   await page.locator('.execution aside button').filter({hasText:'TC-DEMO-014'}).click()
   const editor=page.locator('.execution article nav a[href*="tab=workflow"]').first()
   const target=new URL(await editor.getAttribute('href'),base)
   assert.ok(target.searchParams.get('task')&&target.searchParams.get('project'))
   await editor.click()
   const root=page.getByLabel('用哪项任务试排')
   await page.getByText(/试排任务.*TC-DEMO-014/).first().waitFor()
   assert.equal(await root.inputValue(),target.searchParams.get('task'))
   assert.equal(await page.locator('.content06 .tool-strip select').inputValue(),target.searchParams.get('project'))
   target.searchParams.set('task','unavailable')
   await page.goto(target.href)
   await page.getByText(/原任务不可见/).waitFor()
   assert.equal(await root.inputValue(),'')
   assert.ok(await page.getByRole('button',{name:'预览分工'}).isDisabled())
   console.log('workflow target and stale link ok')
 }finally{await ctx.close()}
}
async function captureWhileEditing(page){
 const source=page.locator('.material-entry textarea').first()
 const original=await source.inputValue()
 const url=page.url()
 await page.keyboard.press('Alt+n')
 const modal=page.getByRole('dialog',{name:'快速建单'})
 const raw=modal.locator('textarea').first()
 await raw.fill('明天下班前修复导出列顺序，张三处理，李四验收')
 await page.keyboard.press('Alt+n')
 assert.equal(await modal.count(),1)
 const keep=page.waitForEvent('dialog').then(async d=>{await d.dismiss();return d.message()})
 const [question]=await Promise.all([keep,page.keyboard.press('Escape')])
 assert.match(question,/未保存/)
 assert.match(await raw.inputValue(),/修复导出列顺序/)
 const discard=page.waitForEvent('dialog').then(d=>d.accept())
 await Promise.all([discard,modal.getByRole('button',{name:'关闭',exact:true}).click()])
 await modal.waitFor({state:'hidden'})
 assert.equal(page.url(),url)
 assert.equal(await source.inputValue(),original)
}
async function run(browser,desktop){
 const opts={locale:'zh-CN',timezoneId:'Asia/Shanghai',reducedMotion:'reduce',viewport:{width:desktop?1060:1280,height:770}}
 if(desktop)opts.userAgent='Mozilla/5.0 DevFlowDesktop/1 DevFlowLocale/zh-CN'
 const ctx=await browser.newContext(opts)
 try{
  const page=await ctx.newPage()
  page.setDefaultTimeout(8500)
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  await page.goto(base+'/')
  await page.locator('input[autocomplete=username]').fill('alice@example.local')
  await page.locator('input[autocomplete=current-password]').fill('Member123!')
  await page.locator('.login-submit').click()
  await page.locator('.app-shell').waitFor()
  if(desktop) {
    await page.locator('.desktop-home .subject').first().waitFor()
    await layout(page,'home')
    const todo=page.locator('.desktop-home article.task').filter({hasText:'TC-DEMO-014'})
    const submitOwn=todo.getByRole('link',{name:'我已做完'})
    assert.equal(await submitOwn.getAttribute('href'),(await todo.locator('.subject').getAttribute('href'))+'?action=submit_own')
    const firstTask=page.locator('.desktop-home article.task').first()
    assert.match(await firstTask.innerText(),/TC-DEMO-001/)
    assert.match(await firstTask.innerText(),/已逾期/)
    await sample(page,'home')
    await submitOwn.click()
    const personal=page.getByRole('dialog',{name:'提交成果',exact:true})
    await personal.getByText('交付说明 *').waitFor()
    assert.equal(await page.locator('.detail-top .task-number').innerText(),'TC-DEMO-014')
    assert.equal(await personal.locator('textarea').first().inputValue(),'')
    await personal.getByRole('button',{name:'取消',exact:true}).click()
    await personal.waitFor({state:'hidden'})
    await page.goto(base+'/')
    await page.locator('.desktop-home .subject').first().waitFor()
    await page.locator('.desktop-home').getByRole('link',{name:'自动接力'}).click()
    await page.locator('.desktop-relay summary').filter({hasText:'首次使用'}).click()
    const guide=page.locator('.desktop-relay details[open]')
    await guide.getByRole('link',{name:'个人工作台'}).waitFor()
    assert.equal(await guide.getByRole('link',{name:'连接插件'}).getAttribute('href'),'/feature-01')
    await layout(page,'opened relay guide')
    await sample(page,'guide')
    await guide.getByRole('link',{name:'个人工作台'}).click()
    await page.locator('.desktop-home .subject').first().waitFor()
    await page.getByRole('button',{name:'快速建单',exact:true}).click()
    const dialog=page.getByRole('dialog',{name:'快速建单'})
    await dialog.locator('textarea').waitFor()
    await page.keyboard.press('Escape')
    await dialog.waitFor({state:'hidden'})
    await page.getByRole('link',{name:'记一件事'}).click()
    await page.locator('.personal-plan textarea').first().waitFor()
    await page.goto(base+'/')
    await page.locator('.desktop-home .subject').first().waitFor()
    await page.getByRole('button',{name:/^待我验收/}).click()
    await page.getByRole('link',{name:'查看全部'}).click()
    await page.waitForURL(base+'/mine?queue=review')
    await page.locator('.task-quick-filters button[aria-pressed=true]').filter({hasText:'待我验收'}).waitFor()
  }else{
    await page.waitForURL(base+'/feature-02')
    await page.locator('.personal-plan .day-list').waitFor()
    await page.getByRole('button',{name:'可认领',exact:true}).click()
    await page.waitForURL(base+'/mine?queue=claimable')
    const filters=page.locator('.personal-filters')
    await filters.locator('button[aria-pressed=true]').filter({hasText:'可认领'}).waitFor()
    await page.setViewportSize({width:390,height:844})
    await layout(page,'手机个人队列')
    assert(await filters.evaluate(el=>el.clientWidth>=el.scrollWidth-1))
    await page.getByRole('button',{name:'补录已完成',exact:true}).click()
    const completed=page.getByRole('dialog',{name:'补录已完成'})
    const title=completed.locator('.personal-entry input').first()
    // 整句输入立即预览日期，逐字输入需要等到用户结束编辑。
    await title.fill('昨天 修复月报导出')
    assert.equal(await title.inputValue(),'修复月报导出')
    await completed.getByRole('button',{name:'恢复原文',exact:true}).click()
    assert.equal(await title.inputValue(),'昨天 修复月报导出')
    await title.clear()
    await title.pressSequentially('昨天 核对月报日期')
    assert.equal(await title.inputValue(),'昨天 核对月报日期')
    await title.press('Tab')
    assert.equal(await title.inputValue(),'核对月报日期')
    await completed.getByRole('button',{name:'取消',exact:true}).click()
    await completed.waitFor({state:'hidden'})
  }
  const pages=[...checks,...(desktop?[['automation?relay=1','.relay-panel','relay']]:[]),['office','.office .station','office']]
  for(const [route,selector,name] of pages){
    await page.setViewportSize(opts.viewport)
    await page.goto(base+'/'+route)
    if(name==='report'){
      // Existing /feature-04 bookmarks should land on the consolidated report tab.
      await page.locator('.report-tabs [aria-pressed=true]').filter({hasText:'工作记录'}).waitFor()
      assert.equal(new URL(page.url()).pathname,'/reports')
      assert.equal(new URL(page.url()).searchParams.get('tab'),'activity')
      await page.locator('.f04 .tool-strip [aria-pressed=true]').filter({hasText:'任务与提交'}).waitFor()
      await layout(page,'work log')
      await page.locator('.f04 nav').getByRole('button',{name:'项目证据与导出',exact:true}).click()
    }
    await page.locator(selector).first().waitFor()
    await page.locator('.page-body [role=alert]').filter({visible:true}).first().waitFor({state:'hidden'})
    await layout(page,name)
    if(name==='office'){
      const office=page.locator('.office')
      assert.equal(await office.locator('#office-display,.filters,.office-inbox,.of-summary').count(),0)
      assert.equal(await office.getByRole('button',{name:/布局与外观|查看动画与回放|适应全图/}).count(),0)
      await office.locator('.workstation .figure').first().waitFor()
      await reachableDesks(page)
      await office.locator('.station').first().click()
      await page.getByRole('dialog').getByRole('button',{name:'工作队列',exact:true}).waitFor()
      await page.keyboard.press('Escape')
      await page.getByRole('dialog').waitFor({state:'hidden'})
      await office.getByRole('button',{name:'查找与记录'}).click()
      await page.getByRole('dialog').getByRole('searchbox').waitFor()
      await page.keyboard.press('Escape')
      await page.getByRole('dialog').waitFor({state:'hidden'})
      await layout(page,'office')
    }
    if(name==='handoff'){
      await page.locator('.execution aside button').filter({hasText:'TC-DEMO-011'}).click()
      await page.locator('.execution article h3').filter({hasText:'补充工单处理记录'}).waitFor()
      await layout(page,'accepted')
    }
    if(name==='plugins'&&process.env.DEVFLOW_TEST_WINDOWS_PACKAGES==='1'){
      if(desktop)assert.equal(await page.getByRole('button',{name:'下载 Windows 版'}).count(),0)
      else await verifyWindows(page)
    }
    if(desktop)await sample(page,name)
    if(name==='handoff'){
      const side=page.locator('.execution aside')
      await side.getByRole('button',{name:'下一页',exact:true}).click()
      assert.equal(await side.getByText(/TC-DEMO-011/).count(),0)
      assert.equal(await page.locator('.execution article h3').filter({hasText:'补充工单处理记录'}).count(),0)
      await side.getByRole('button',{name:'上一页',exact:true}).click()
      await side.locator('button').filter({hasText:'TC-DEMO-011'}).click()
      await page.locator('.execution article h3').filter({hasText:'补充工单处理记录'}).waitFor()
    }
    if(desktop&&name==='inbox'){
      const control=page.locator('.module03 article .text-action[aria-expanded]').first()
      await control.click()
      await page.locator('.notice-details').first().waitFor()
      await layout(page,'inbox-expanded')
      await sample(page,'messages')
      await control.click()
    }
    if(name==='today'){
      await page.getByRole('button',{name:'记一件事',exact:true}).waitFor()
    }
    for(const width of (desktop?[700]:[820,390,320])){
      await page.setViewportSize({width,height:700})
      await layout(page,name+' '+width)
      if(name==='office')await reachableDesks(page)
    }
    if(name==='inbox'){
      const more=page.locator('.module03 article .text-action[aria-expanded=false]').first()
      await more.click()
      await page.locator('.notice-details').first().waitFor()
      await layout(page,'inbox-details')
      await page.getByText('1 小时后提醒',{exact:true}).first().waitFor()

    }
    if(checks.some(entry=>entry[2]===name)){
      const summary=page.locator('.feature-workspace > details.page-guide > summary')
      const body=page.locator('.feature-workspace > details.page-guide .guide-columns')
      await summary.scrollIntoViewIfNeeded()
      await summary.focus()
      await summary.press('Enter')
      await body.waitFor()
      await layout(page,name+' help')
      await page.getByRole('button',{name:'English',exact:true}).click()
      await summary.filter({hasText:'Help'}).waitFor()
      await summary.scrollIntoViewIfNeeded()
      await layout(page,name+' English help')
      await page.getByRole('button',{name:'简体中文',exact:true}).click()
      await summary.filter({hasText:'使用帮助'}).waitFor()
      await summary.press('Space')
      await body.waitFor({state:'hidden'})
      await page.locator('.page-body').evaluate(el=>el.scrollTop=0)
    }
    if(name==='today'){
      // 缩至 700 或 320 后，私人速记从「计划选项」进入。
      await page.getByRole('button',{name:'计划选项',exact:true}).click()
      await page.getByRole('menuitem',{name:'记一件事',exact:true}).click()
      await page.locator('.personal-plan textarea').first().focus()
      await layout(page,'quick-note')
      assert.equal(await page.getByText('手机确认与安装').count(),0)
    }
    if(name==='report'){
      await page.locator('.f04 summary').filter({hasText:'导出、历史版本和团队记录'}).click()
      await layout(page,'report-tools')
      await page.getByRole('button',{name:'English',exact:true}).click()
      await page.getByText('Work log',{exact:true}).first().waitFor()
      await layout(page,'report-en')
      await page.getByRole('button',{name:'简体中文',exact:true}).click()
      await page.getByText('项目证据与导出',{exact:true}).first().waitFor()
      const selectedProject=await page.locator('.f04 .tool-strip select').inputValue()
      await page.reload()
      await page.locator('.work-brief').waitFor()
      assert.equal(await page.locator('.f04 .tool-strip select').inputValue(),selectedProject)
      await page.locator('.report-tabs').getByRole('button',{name:'个人报告'}).click()
      await page.waitForURL(base+'/reports?tab=personal')
      await page.reload()
      await page.locator('.report-tabs [aria-pressed=true]').filter({hasText:'个人报告'}).waitFor()
      await page.goto(base+'/reports?tab=activity&project=unavailable')
      await page.getByText(/工作记录链接无效/).waitFor()
      assert.equal(await page.locator('.f04 .tool-strip select').inputValue(),'')
      assert.equal(await page.locator('.work-brief').count(),0)
    }
    if(name==='notes'){
      await page.setViewportSize(opts.viewport)
      await page.locator(selector).fill('周五前修复导出乱码\n核对移动端验收入口')
      await captureWhileEditing(page)
      await page.getByRole('button',{name:'整理待办',exact:true}).click()
      await page.getByRole('button',{name:/^保存草稿/}).waitFor()
      await layout(page,'review-notes')
      const drafts=page.locator('.candidate-line')
      assert.equal(await drafts.count(),2)
      assert.equal(await drafts.first().locator('select').inputValue(),'bug')
      assert.ok(await drafts.first().locator('.draft-title').evaluate(e=>e.clientWidth>e.closest('fieldset').clientWidth/2))
      await drafts.first().getByRole('checkbox').check()
      assert.equal(await page.getByRole('button',{name:/^保存草稿/}).isEnabled(),true)
      if(desktop)await sample(page,'tasks')
      await drafts.first().getByRole('button',{name:'更多'}).click()
      await page.locator('.more-fields').first().waitFor()
      await layout(page,'assignment')
      await page.setViewportSize({width:350,height:720})
      await layout(page,'assignment-mobile')
      await page.setViewportSize(opts.viewport)
      await page.getByRole('button',{name:'分工示例'}).click()
      await page.getByText('整理私有待办',{exact:true}).first().waitFor()
      await layout(page,'examples')
      if(desktop)await sample(page,'examples')
      await page.locator('.tool-strip nav').getByRole('button',{name:'从材料建任务'}).click()
      const firstTitle=drafts.first().locator('.draft-title')
      await firstTitle.fill('修复导出乱码并补测试')
      const project=page.locator('.content06 .tool-strip select')
      const before=await project.inputValue()
      await page.getByRole('button',{name:'重新加载',exact:true}).click()
      await page.waitForFunction(()=>document.querySelector('.content06 .tool-strip select')?.disabled===false)
      assert.equal(await firstTitle.inputValue(),'修复导出乱码并补测试')
      assert.ok(await drafts.first().getByRole('checkbox').isChecked())
      const other=await project.locator('option').evaluateAll((items,prev)=>items.find(i=>i.value&&i.value!==prev)?.value,before)
      assert.ok(other)
      const decision=page.waitForEvent('dialog').then(async d=>{const msg=d.message();await d.dismiss();return msg})
      const [msg]=await Promise.all([decision,project.selectOption(other)])
      assert.match(msg,/未保存/)
      assert.equal(await project.inputValue(),before)
      assert.equal(await firstTitle.inputValue(),'修复导出乱码并补测试')
      page.once('dialog',async d=>{if(d.type()!=='beforeunload')errors.push('unexpected '+d.type());await d.accept()})
    }
    if(name==='relay'){
      assert.equal(await page.locator('input[type=url],input[placeholder*=链接]').count(),0)
      await page.getByText(/在 Codex 里说/).waitFor()
      await page.locator('.desktop-relay summary').filter({hasText:'首次使用'}).click()
      await layout(page,'relay-setup')
    }
    console.log(desktop?'desktop':'web',name,'ok')
  }
  // Leaving the account must be cancellable before the request clears local drafts.
  await page.setViewportSize(opts.viewport)
  await page.goto(base+'/feature-02')
  await page.getByRole('button',{name:'记一件事'}).click()
  const note=page.locator('.personal-plan textarea').first()
  await note.fill('保留这一条私人速记')
  const logout=page.getByRole('button',{name:'退出登录'})
  let requests=0
  page.on('request',request=>{if(new URL(request.url()).pathname.endsWith('/auth/logout'))requests++})
  for(const discard of [false,true]){
    const reply=page.waitForEvent('dialog').then(async d=>{
      const message=d.message()
      if(discard)await d.accept()
      else await d.dismiss()
      return message
    })
    const [message]=await Promise.all([reply,logout.click()])
    assert.match(message,/未保存/)
    if(!discard){
      assert.equal(requests,0)
      assert.equal(await note.inputValue(),'保留这一条私人速记')
    }
  }
  await page.locator('.login-submit').waitFor()
  assert.equal(requests,1)
  console.log(desktop?'desktop':'web','logout guard ok')
  assert.deepEqual(errors,[])
 }finally{await ctx.close()}
}
;(async()=>{
 const browser=await chromium.launch({channel:'chrome'})
 try{
   for(const desktop of [true,false])await run(browser,desktop)
   await roleOverview(browser)
 }
 finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
