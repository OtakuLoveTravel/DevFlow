// Isolated simulated host, synthetic payloads only. Run with node and playwright-core.
const {chromium}=require('playwright-core')
const {readFileSync}=require('node:fs')
const assert=require('node:assert/strict')
const source=readFileSync(require.resolve('../src/task_center/entrypoints/mcp/workbench-v2.html'),'utf8')
const tools=['get_today_plan','get_notifications','get_handoff','extract_material','get_daily_report','get_integration_capabilities','list_projects','get_workbench']
async function test(){
  const browser=await chromium.launch({channel:'chrome'})
  try{
    const page=await browser.newPage({viewport:{width:390,height:740}})
    page.setDefaultTimeout(4500)
    const errors=[]
    page.on('pageerror',e=>errors.push(e.message))
    await page.route('https://host.invalid/**',r=>r.fulfill({contentType:'text/html',body:'<iframe sandbox="allow-scripts" style="width:350px;height:680px"></iframe>'}))
    await page.goto('https://host.invalid/')
    await page.evaluate(()=>{
      const frame=document.querySelector('iframe')
      window.calls=[]
      window.addEventListener('message',({data:m})=>{
        const reply=result=>frame.contentWindow.postMessage({jsonrpc:'2.0',id:m.id,result},'*')
        if(m.method==='ui/initialize')return reply({
          hostInfo:{name:window.host},hostContext:{locale:window.locale},
          hostCapabilities:window.readonly?{}:{serverTools:{}}
        })
        if(m.method!=='tools/call')return
        const {name,arguments:args}=m.params
        window.calls.push([name,args])
        const data={
          get_workbench:args.q==='TC-02'?{items:[],relay_receipts:[
            {task_id:'ended',number:'TC-02',title:'回归',state:'submitted',session_count:2,
              handoffs_completed:1,latest_delivery_version:1,task_status:'accepted'}
          ]}:{counts:{all:1},items:[{id:'t',number:'TC-01',title:'复核',confirmed:true,status:'todo'}]},
          list_projects:{items:[{name:'例子',id:'p'}]},
          get_today_plan:{running:[{title:'<img src=x>',number:'01'}],notes:[{text:'仅我可见'}]},
          get_notifications:{items:[{kind:'review',number:'02',title:'核对方案'}]},
          get_handoff:{snapshot:{version:2,state:'ready',evidence:{next:'接续测试'}},blockers:[]},
          extract_material:{items:[{line:1,title:'提取内容'}]},
          get_daily_report:{projects:[{items:[{number:'03',title:'演示',evidence:[{kind:'submit'}]}]}]},
          get_workspace_section:args.section==='schedule'?
            {section:'schedule',items:[{id:'schedule',title:'已排期任务',start:'2026-12-18',end:'2026-12-22',progress:50}]}:
            {section:'projects',can_change_workspace:!!window.workspaceAdmin,can_change_settings:!!window.workspaceAdmin,
              available_sections:['projects','schedule'],items:[{kind:'project',id:'p',title:'可见项目'}]},
          get_workspace_settings:{timeout_seconds:60},
          prepare_workspace_change:{url:(window.fixtureBase||'https://example.invalid')+'/api/v1/workspace-change/'+'b'.repeat(64),change:args},
          preview_selected_task_drafts:{count:1,items:[{number:'TC-BATCH',title:'批量测试草稿',version:1}]},
          create_batch_publish_intent:{url:(window.fixtureBase||'https://example.invalid')+'/devflow-batch-publish/'+'c'.repeat(64),id:'c'.repeat(64)},
          apply_task_decision:{task_id:args.task_id,action:args.action,version:4,delivery_id:args.delivery_id,
            status:args.action==='accept'?'accepted':'todo',ai_execution_confirmed:args.action==='authorize'},
          confirm_devflow_native:{status:'confirmed',kind:args.kind},
          get_team_flow:{desks:[{name:'当前成员',current:{id:'t',title:'正在处理',status:'in_progress'}}],nodes:[{id:'t',run_id:'t'}]},
          get_node_activity:{steps:[{action:'start',at:'2026-12-18T02:00:00Z'}]},
          get_weekly_report:args.format==='csv'?{filename:'devflow-report-week-2026-12-14.csv',mime_type:'text/csv;charset=utf-8',content:'标题\r\n周报任务\r\n'}:{items:[{title:'周报任务'}]},
          get_monthly_report:{items:[{title:'月报任务'}]},
          get_integration_capabilities:window.capabilities||{tools:['get_workbench'],version:1}
        }[name]
        const respond=()=>reply(window.failProjects&&name==='list_projects'?
          {isError:true,structuredContent:{ok:false,code:'INTERNAL_ERROR',request_id:'incident-test',message:'generic failure'}}:
          {structuredContent:{ok:true,data}})
        if(window.delay===name)window.finish=respond
        else respond()
      })
    })
    const load=async(host,config,locale,readonly=false)=>{
      await page.evaluate(({host,html,locale,readonly,fixtureBase})=>new Promise(resolve=>{
        window.fixtureBase=fixtureBase;window.host=host;window.locale=locale;window.readonly=readonly
        const frame=document.querySelector('iframe')
        frame.onload=()=>resolve()
        frame.srcdoc=html
      }),{host,locale,readonly,fixtureBase:config.base,html:source.replace('__DEVFLOW_HOST__',JSON.stringify({base:'https://example.invalid',...config}))})
      await page.frameLocator('iframe').locator(readonly?'#fallback':'#reload').waitFor()
    }
    const f=page.frameLocator('iframe')
    const menu=f.locator('#shortcuts button'),result=f.locator('#toolbox .results')
    const openTools=()=>f.locator('#quick summary').click()
    const click=name=>f.getByRole('button',{name,exact:true}).click()
    const expect=async text=>result.filter({hasText:text}).waitFor()
    await load('DevFlow CodeBuddy',{tools})
    assert.equal(await menu.count(),0)
    await load('Legacy',{})
    assert.equal(await menu.count(),0)
    await load('App',{tools:['get_notifications']})
    assert.deepEqual(await menu.allTextContents(),['收件提醒'])
    await load('App',{tools,projects:true})
    assert.equal(await menu.count(),6)
    assert(await menu.first().isHidden())
    assert.equal(await f.locator('#quick summary').textContent(),'更多工具')
    assert.deepEqual(await page.evaluate(()=>window.calls.map(c=>c[0])),['list_projects'])
    await page.evaluate(()=>{window.failProjects=true})
    await load('App',{tools,projects:true})
    await page.evaluate(()=>{
      const frame=document.querySelector('iframe')
      frame.contentWindow.postMessage({jsonrpc:'2.0',method:'ui/notifications/tool-result',params:{
        structuredContent:{ok:true,data:{view:'execute',counts:{total:1},items:[{id:'row',number:'TC-KEEP',title:'任务保留',status:'todo'}]}}
      }},'*')
    })
    await f.getByText('任务保留',{exact:true}).waitFor()
    await f.locator('#projectNotice').filter({hasText:'incident-test'}).waitFor()
    assert.equal(await f.locator('#notice').textContent(),'')
    await page.evaluate(()=>{window.failProjects=false})
    await click('重试加载筛选项')
    await f.locator('#projectNotice').waitFor({state:'hidden'})
    await f.getByText('任务保留',{exact:true}).waitFor()


    await openTools()
    await click('今日任务');await expect('仅我可见');await expect('<img src=x>')
    assert.equal(await result.locator('img').count(),0)
    const beforeClose=await page.evaluate(()=>window.calls.length)
    await openTools()
    await f.locator('#toolbox .results').waitFor({state:'detached'})
    assert.equal(await f.locator('#toolbox').textContent(),'')
    await openTools()
    assert.deepEqual(await page.evaluate(()=>window.calls.length),beforeClose)
    await click('收件提醒');await expect('核对方案')
    await click('交接状态');await expect('接续测试')
    await f.getByLabel('查找交接记录').fill('TC-02')
    await click('重新读取')
    await expect('2 个会话已领取');await expect('已交接 1 次');await expect('最新交付 v1');await expect('验收已通过')
    assert.equal(await page.evaluate(()=>window.calls.filter(([n])=>n==='get_handoff').length),1)
    await click('材料提取')
    await f.getByLabel('会议纪要').fill('前端调整')
    await click('提取行动项');await expect('提取内容')
    await click('开发活动');await expect('送验')
    await click('集成状态');await expect('未开通建草稿')
    assert((await result.textContent()).includes('接口 v1'))
    assert.equal(await result.locator('a').count(),1)
    assert.equal(await result.locator('a').getAttribute('href'),'https://example.invalid/feature-01')
    const calls=await page.evaluate(()=>window.calls)
    assert.deepEqual(calls.find(c=>c[0]==='extract_material')[1],{source:'minutes',project_id:'p',text:'前端调整'})
    assert.deepEqual(calls.find(c=>c[0]==='get_handoff')[1],{task_id:'t'})
    assert(calls.every(([name])=>tools.includes(name)))
    await page.evaluate(()=>window.delay='get_today_plan')
    await click('今日任务');await page.waitForFunction(()=>!!window.finish)
    await click('收件提醒');await expect('核对方案')
    await page.evaluate(()=>window.finish())
    await click('收起')
    assert.equal(await f.locator('#toolbox').textContent(),'')
    await page.evaluate(()=>window.delay='')
    await load('Claude Desktop',{tools,projects:true},'en-US')
    assert.deepEqual(await menu.allTextContents(),['Today','Inbox','Handoffs','From notes','Activity','Integration'])
    assert.equal(await f.locator('html').getAttribute('lang'),'en-US')
    assert.equal(await f.locator('#q').getAttribute('placeholder'),'Title or number')
    assert.equal(await f.locator('#quick summary').textContent(),'More tools')
    await openTools()
    await click('Today');await expect('Private notes');await expect('仅我可见')
    await click('Inbox');await expect('Unread');await expect('核对方案')
    await click('Handoffs');await expect('Next step');await expect('接续测试')
    await click('From notes')
    await f.getByLabel('Meeting notes').fill('前端调整')
    await click('Extract actions');await expect('提取内容')
    await click('Activity');await expect('Submit for review')
    await click('Integration');await expect('Draft creation unavailable')
    await page.evaluate(()=>window.capabilities={
      version:1,plugin_version:'2.1.4',connection:{client:'codebuddy-ide',reported_version:'2.1.3'},
      tools:['get_workbench','get_integration_capabilities','device_heartbeat','request_run','claim_codex_relay','create_task'],
      help:'/api/v1/integrations/help',feedback:'/api/v1/integrations/help#feedback'
    })
    await load('DevFlow CodeBuddy',{sidebarTools:true,locale:'en-US',tools})
    await openTools()
    await click('Integration');await expect('Available package v2.1.4');await expect('Last reported v2.1.3')
    await expect('Draft creation unavailable');await expect('separate subscription')
    assert(!(await result.textContent()).includes('claim_codex_relay'))
    assert(!(await result.textContent()).includes('device_heartbeat'))
    assert.deepEqual(await result.locator('a').evaluateAll(as=>as.map(a=>a.href)),[
      'https://example.invalid/feature-01','https://example.invalid/api/v1/integrations/help?lang=en-US',
      'https://example.invalid/api/v1/integrations/help?lang=en-US#feedback'])
    await page.evaluate(()=>Object.assign(window.capabilities,{help:'https://other.invalid',feedback:'//other.invalid'}))
    await load('App',{tools,projects:true})
    await openTools()
    await click('集成状态');await expect('可安装版本 v2.1.4')
    assert.equal(await result.locator('a').count(),1)
    await load('DevFlow CodeBuddy',{sidebarTools:true,locale:'en-US',tools:['get_notifications']})
    assert.deepEqual(await menu.allTextContents(),['Inbox'])
    await openTools()
    await click('Inbox');await expect('核对方案')
    const workspace=['get_workspace_section','get_team_flow','get_node_activity','get_weekly_report','get_monthly_report']
    await load('Codex',{tools:[...tools,...workspace],projects:true})
    await openTools()
    await click('项目与计划');await expect('可见项目')
    await f.getByLabel('功能模块').selectOption('schedule');await expect('已排期任务')
    assert(!(await f.getByLabel('功能模块').textContent()).includes('客户档案'))
    await click('虚拟办公室');await expect('正在处理')
    await click('步骤明细');await expect('开始')
    await click('周报');await expect('周报任务')
    await click('导出 CSV')
    await f.getByLabel('报告 CSV 内容').waitFor()
    assert((await f.getByLabel('报告 CSV 内容').inputValue()).includes('周报任务'))
    assert((await page.evaluate(()=>window.calls)).some(([name,args])=>name==='get_weekly_report'&&args.format==='csv'&&args.project_id==='p'))
    await click('月报');await expect('月报任务')
    assert(await f.getByLabel('团队口径').isHidden())
    await page.evaluate(()=>{window.workspaceAdmin=true})
    await load('Codex',{tools:[...tools,...workspace,'get_workspace_settings','prepare_workspace_change',
      'preview_selected_task_drafts','create_batch_publish_intent'],projects:true,nativeApproval:true,base:'http://192.168.1.105:8000'})
    await openTools()
    await click('项目与计划')
    await expect('可见项目')
    await click('改名')
    await f.getByLabel('新名称').fill('新项目名')
    await click('生成变更确认')
    await f.getByRole('link',{name:'打开本人确认页'}).waitFor()
    await expect('可见项目 → 新项目名')
    await f.getByLabel('功能模块').selectOption('settings')
    await f.getByLabel('超时秒数').fill('90')
    await click('生成变更确认')
    await expect('60 → 90')
    await click('收起')
    await page.evaluate(()=>{
      document.querySelector('iframe').contentWindow.postMessage({jsonrpc:'2.0',
        method:'ui/notifications/tool-result',params:{structuredContent:{ok:true,data:{view:'created',
          counts:{all:1,draft:1},items:[{id:'draft',number:'TC-BATCH',title:'批量测试草稿',version:1,
            status:'draft',allowed_actions:['publish']}]}}}},'*')
    })
    await f.getByLabel('选中草稿 TC-BATCH').check()
    await click('预览批量发布 · 1')
    await f.getByText('拟发布 1 条草稿').waitFor()
    await click('生成本人确认请求')
    assert((await f.getByRole('link',{name:'打开批量发布确认页'}).getAttribute('href')).endsWith('/'+'c'.repeat(64)))
    await click('使用 Mac 验证确认')
    await f.getByText('已由本人确认。',{exact:true}).waitFor()
    const nativeCall=(await page.evaluate(()=>window.calls)).find(([name])=>name==='confirm_devflow_native')
    assert.deepEqual(nativeCall?.[1],{kind:'batch',intent_id:'c'.repeat(64),decision:{}})

    await load('Codex',{tools:[...tools,'create_task_intent','apply_task_decision'],work:true})
    await page.evaluate(()=>{window.calls=[]})
    for(const [action,label,receipt] of [['accept','直接验收通过','已验收通过'],['authorize','交给 AI 执行','已确认 AI 执行']]){
      await page.evaluate(action=>{
        document.querySelector('iframe').contentWindow.postMessage({jsonrpc:'2.0',method:'ui/notifications/tool-result',
          params:{structuredContent:{ok:true,data:{view:action==='accept'?'review':'execute',
            counts:{all:1},items:[{id:'t',number:'TC-01',title:'直接操作',version:3,delivery_id:'d',status:action==='accept'?'pending_review':'todo',
              ...(action==='authorize'?{phase:'missing',handling:'personal',gaps:[]}:{}),allowed_actions:[action]}]}}}},'*')
      },action)
      if(action==='authorize')await f.getByText('本人办理',{exact:true}).first().waitFor()
      await click(label)
      await f.locator('#notice').filter({hasText:receipt}).waitFor()
    }
    const requests=await page.evaluate(()=>window.calls.filter(([name])=>name!=='get_workbench'))
    assert.deepEqual(requests.map(([name,args])=>[name,args.action,args.delivery_id,args.expected_version]),
      [['apply_task_decision','accept','d',3],['apply_task_decision','authorize',undefined,3]])
    assert(requests.every(([,args])=>args.request_id))
    await load('Codex',{tools:[...tools,'create_task_intent'],work:true})
    await page.evaluate(()=>{
      window.calls=[]
      const send=data=>document.querySelector('iframe').contentWindow.postMessage({jsonrpc:'2.0',method:'ui/notifications/tool-result',
          params:{structuredContent:{ok:true,data}}},'*')
      const item={id:'t',number:'TC-08',title:'对话中处理',phase:'missing',status:'todo',
        allowed_actions:['start_here'],gaps:['未配置个人工作区','缺少有效的本人凭证']}
      send({view:'execute',counts:{all:4,missing:2,blocked:1,ready:1,running:0},items:[item,
        {...item,id:'r',title:'等设备领取',phase:'ready',allowed_actions:[],gaps:[]},
        {...item,id:'p',title:'暂停中',status:'paused',allowed_actions:[]},
        {...item,id:'b',title:'受阻中',phase:'blocked',allowed_actions:[]}]})
    })
    await f.getByText('对话中处理',{exact:true}).waitFor()
    assert.equal(await f.locator('#chart').count(),0)
    assert.equal(await f.locator('#filters button').count(),4)
    assert.equal(await f.locator('main summary').count(),1)
    assert.equal(await f.locator('article').filter({hasText:'等设备领取'}).locator('.stage').textContent(),'待领取')
    assert.equal(await f.locator('article').filter({hasText:'对话中处理'}).locator('.stage').textContent(),'可在对话处理')
    assert.equal(await f.locator('article').filter({hasText:'暂停中'}).locator('.stage').textContent(),'已暂停')
    assert.equal(await f.getByRole('button',{name:'待领取 1',exact:true}).count(),1)
    assert(await f.getByRole('button',{name:'在此对话处理'}).isVisible())
    assert(await f.getByText('未配置个人工作区',{exact:false}).isHidden())
    await f.locator('main summary').click()
    assert(await f.getByText('未配置个人工作区',{exact:false}).isVisible())
    assert.deepEqual(await page.evaluate(()=>window.calls),[])
    await load('Preview',{tools},'en-US',true)
    await f.getByText('Preview only.',{exact:false}).waitFor()
    assert.equal(await menu.count(),0)
    assert(await f.locator('#reload').isHidden())
    assert(await f.locator('#views button').first().isDisabled())
    assert.equal(await f.locator('#site').getAttribute('href'),'https://example.invalid/automation')
    assert.deepEqual(errors,[])
  }finally{await browser.close()}
}
test().catch(e=>{console.error(e);process.exitCode=1})
