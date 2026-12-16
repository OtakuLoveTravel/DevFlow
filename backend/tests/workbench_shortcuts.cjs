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
        if(m.method==='ui/initialize')return reply({hostInfo:{name:window.host},hostCapabilities:{serverTools:{}}})
        if(m.method!=='tools/call')return
        const {name,arguments:args}=m.params
        window.calls.push([name,args])
        const data={
          get_workbench:args.q==='TC-02'?{items:[],relay_receipts:[
            {task_id:'ended',number:'TC-02',title:'回归',state:'submitted',session_count:2,
              handoffs_completed:1,latest_delivery_version:1,task_status:'accepted'}
          ]}:{items:[{id:'t',number:'TC-01',title:'复核',confirmed:true,status:'todo'}]},
          list_projects:{items:[{name:'例子',id:'p'}]},
          get_today_plan:{running:[{title:'<img src=x>',number:'01'}],notes:[{text:'仅我可见'}]},
          get_notifications:{items:[{kind:'review',number:'02',title:'核对方案'}]},
          get_handoff:{snapshot:{version:2,state:'ready',evidence:{next:'接续测试'}},blockers:[]},
          extract_material:{items:[{line:1,title:'提取内容'}]},
          get_daily_report:{projects:[{items:[{number:'03',title:'演示',evidence:[{kind:'submit'}]}]}]},
          get_integration_capabilities:{tools:['get_workbench'],version:1}
        }[name]
        const respond=()=>reply({structuredContent:{ok:true,data}})
        if(window.delay===name)window.finish=respond
        else respond()
      })
    })
    const load=async(host,config)=>{
      await page.evaluate(({host,html})=>new Promise(resolve=>{
        window.host=host
        const frame=document.querySelector('iframe')
        frame.onload=()=>resolve()
        frame.srcdoc=html
      }),{host,html:source.replace('__DEVFLOW_HOST__',JSON.stringify({base:'https://example.invalid',...config}))})
      await page.frameLocator('iframe').locator('#reload').waitFor()
    }
    const f=page.frameLocator('iframe')
    const menu=f.locator('#shortcuts button'),result=f.locator('#toolbox .results')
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
    assert.deepEqual(await page.evaluate(()=>window.calls.map(c=>c[0])),['list_projects'])
    await click('今日任务');await expect('仅我可见');await expect('<img src=x>')
    assert.equal(await result.locator('img').count(),0)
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
    await click('集成状态');await expect('接口 v1')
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
    assert.deepEqual(errors,[])
  }finally{await browser.close()}
}
test().catch(e=>{console.error(e);process.exitCode=1})
