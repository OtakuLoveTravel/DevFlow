// Simulated MCP Apps host. Keep test data and credentials out of real workspaces.
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {chromium}=require('playwright-core')

async function test(){
  const browser=await chromium.launch({channel:'chrome'})
  try{
    const page=await browser.newPage({viewport:{width:850,height:840}})
    const errors=[]
    page.on('pageerror',err=>errors.push(err.message))
    page.setDefaultTimeout(4000)
    await page.route('https://host.invalid/',route=>route.fulfill({contentType:'text/html',
      body:'<style>body{margin:0}iframe{border:none;width:736px;height:820px}</style><iframe sandbox="allow-scripts"></iframe>'}))
    await page.goto('https://host.invalid/')
    await page.evaluate(()=>{
      const frame=document.querySelector('iframe')
      window.calls=[]
      window.send=packet=>frame.contentWindow.postMessage({jsonrpc:'2.0',...packet},'*')
      window.result=data=>({structuredContent:{ok:true,data}})
      window.rows=(count,start=0)=>Array.from({length:count},(_,i)=>{
        const n=start+i+1
        const status=n===1?'in_progress':n===2||n===7?'draft':'accepted'
        const title=['样式调整','测试数据治理平台','数据治理平台回归测试','CI/CD 部署、文件服务断流及集成服务内存不足修复','优化数据源连接配置和异常提示'][n-1]||'任务 '+n
        return {id:'t'+n,number:'TC-'+String(n).padStart(8,'0'),title,version:1,project_id:'p',project:'数据治理平台',customer:'成都研发部',
          due_date:'2027-01-01',status,phase:status,progress:20,type:n===3?'ticket':'development',
          allowed_actions:status==='draft'?['publish']:status==='accepted'?['return_accepted']:[],
          ...(status==='accepted'?{delivery_id:'d',deliveries:[{version:1,summary:'已完成'}]}:{})}
      })
      window.seed=(n,more=false)=>{const args={view:'created',project_id:'p'}
        send({method:'ui/notifications/tool-input',params:{arguments:args}})
        send({method:'ui/notifications/tool-result',params:result({view:args.view,counts:{all:73,draft:2,in_progress:1,accepted:70},
          items:rows(n),as_of:'2026-12-23T02:15:00Z',next_cursor:more?'seed':null})})
      }
      window.addEventListener('message',({data:m})=>{
        if(m.method==='ui/initialize')return send({id:m.id,result:{hostContext:{locale:window.lang||'zh-CN'},
          hostCapabilities:window.readonly?{}:{serverTools:{},openLinks:{}}}})
        if(m.method==='ui/notifications/initialized'){window.ready=true;return}
        if(m.method!=='tools/call')return
        const {name,arguments:a}=m.params
        window.calls.push([name,a])
        const start=a.cursor?5:a.offset||0
        const reply=data=>send({id:m.id,result:result(data)})
        const respond=()=>{
          if(window.failNext){window.failNext=false;return send({id:m.id,result:{isError:true,structuredContent:{ok:false,message:'读取失败'}}})}
          if(name==='list_projects')return reply({items:[{id:'p',name:'数据治理平台',customer_links:[{customer_id:'c',customer_name:'成都研发部'}]}]})
          if(name==='list_devices')return reply({requests:[],devices:['d1','d2'].map(id=>({id,name:'设备 '+id,
            capabilities:['execute'],online:true,enabled:true,paused:window.paused}))})
          if(name==='request_run')return reply({...a,id:'request',status:'pending'})
          if(name==='get_workbench'||name==='list_my_tasks'){
            const filtered=a.q==='单条'||a.phase==='draft'
            const items=filtered?rows(1,1):rows(a.cursor?2:5,start)
            if(window.duplicate&&a.cursor)items.unshift({...rows(1,1)[0],version:2})
            return reply({view:a.view,items,
              counts:{all:7,draft:1,in_progress:1,accepted:5,review:7},next_cursor:a.cursor||filtered?null:'next'})
          }
          if(name==='get_today_plan')return reply({running:rows(start?2:5,start),notes:start?[]:[{text:'速记'}],counts:{running:7,notes:1},next_offset:start?null:5})
          if(name==='get_notifications')return reply({items:rows(start?2:5,start),total:7,next_cursor:start?null:'inbox-next'})
          if(name==='get_workspace_section')return reply({section:a.section,items:rows(start?2:5,start),available_sections:['projects','schedule'],next_offset:start?null:5})
          if(name==='get_weekly_report'||name==='get_monthly_report')return reply({items:rows(11)})
          if(name==='platform_query')return reply({items:rows(start?2:a.limit,start),total:7,next_offset:start?null:a.limit})
          if(name==='preview_selected_task_drafts')return reply({items:a.tasks,count:a.tasks.length})
          throw Error('Unexpected tool '+name)
        }
        if(window.delayNext){window.delayNext=false;window.finish=respond}else respond()
      })
    })
    const f=page.frameLocator('iframe')
    const mount=async(name='workbench-v2',lang='zh-CN',readonly=false)=>{
      const config={base:'https://example.invalid',paths:['/mine'],projects:true,work:true,dispatch:true,create:true,
        tools:['get_workbench','list_projects','get_today_plan','get_notifications','get_workspace_section','get_weekly_report',
          'get_monthly_report','list_devices','request_run','claim_task_direct','create_task_intent','publish_task','get_team_flow','preview_selected_task_drafts',
          'create_batch_publish_intent','get_task_form_options','create_task']}
      const source=readFileSync(require.resolve('../src/task_center/entrypoints/mcp/'+name+'.html'),'utf8')
      const html=source.replace('__DEVFLOW_HOST__',JSON.stringify(config)).replace('CAN_CREATE','false')
      await page.evaluate(({html,lang,readonly})=>{
        Object.assign(window,{ready:false,lang,readonly,calls:[]})
        document.querySelector('iframe').srcdoc=html
      },{html,lang,readonly})
      await page.waitForFunction(()=>window.ready)
    }
    const seed=async(n,more=false)=>{
      await page.evaluate(({n,more})=>window.seed(n,more),{n,more})
      await f.locator('article').first().waitFor()
    }
    const titles=f.locator('main article h2')
    const click=(label,scope=f)=>scope.getByRole('button',{name:label,exact:true}).click()
    const fit=async width=>{
      await page.locator('iframe').evaluate((frame,width)=>frame.style.width=width+'px',width)
      await f.locator('body').evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>resolve())))
      assert(await f.locator('html').evaluate(e=>e.scrollWidth<=e.clientWidth+1),'horizontal overflow at '+width)
    }
    await mount()
    await seed(73)
    const metrics=await f.locator('main').evaluate(el=>({rows:el.children.length,height:el.offsetHeight,
      firstFive:el.children[4].getBoundingClientRect().bottom-el.getBoundingClientRect().top}))
    console.log('Created by me, 73 rows supplied',metrics)
    assert.equal(metrics.rows,5)
    assert(metrics.height<=465)
    const pager=f.locator('#taskPages')
    assert.equal(await pager.locator('.range').textContent(),'1–5 / 73')
    assert.equal(await f.locator('#filters button').first().textContent(),'全部 73')
    if(process.env.DEVFLOW_SCREEN_DIR){
      for(const width of [736,350]){
        await fit(width)
        const height=await f.locator('body').evaluate(body=>body.offsetHeight)
        await page.screenshot({path:process.env.DEVFLOW_SCREEN_DIR+'/card-'+width+'.png',clip:{x:0,y:0,width,height}})
      }
      await fit(736)
    }
    await click('下一页')
    assert.equal(await titles.first().textContent(),'任务 6')
    assert.equal(await titles.count(),5)
    await click('上一页')
    assert.equal(await titles.first().textContent(),'样式调整')
    assert.equal(await page.evaluate(()=>window.calls.filter(([n])=>n==='get_workbench').length),0)
    for(let i=1;i<15;i++)await click('下一页')
    assert.equal(await titles.count(),3)
    assert.equal(await titles.last().textContent(),'任务 73')
    assert(await f.getByRole('button',{name:'下一页'}).isDisabled())
    for(const width of [320,375,736])await fit(width)
    await seed(5,true)
    await f.getByLabel('选中草稿 TC-00000002').check()
    await page.evaluate(()=>{window.failNext=true})
    await click('下一页',pager)
    await pager.locator('[role=alert]').waitFor()
    assert.equal(await titles.count(),5)
    await click('下一页',pager)
    await f.getByLabel('选中草稿 TC-00000007').check()
    assert.equal(await titles.count(),2)
    assert.deepEqual(await page.evaluate(()=>window.calls.at(-1)),['get_workbench',{view:'created',project_id:'p',limit:5,cursor:'seed'}])
    await click('上一页',pager)
    assert(await f.getByLabel('选中草稿 TC-00000002').isChecked())
    await click('预览批量发布 · 2')
    await f.getByText('拟发布 2 条草稿').waitFor()
    assert.deepEqual(await page.evaluate(()=>window.calls.at(-1)[1].tasks.map(t=>t.id)),['t2','t7'])
    await click('下一页',pager)
    await click('草稿 1')
    await pager.waitFor({state:'hidden'})
    assert.equal(await titles.count(),1)
    assert.deepEqual(await page.evaluate(()=>window.calls.at(-1)[1]),{view:'created',project_id:'p',limit:5,phase:'draft'})
    await page.evaluate(()=>{window.delayNext=true})
    await click('我验收')
    await page.waitForFunction(()=>!!window.finish)
    assert(await f.locator('main').evaluate(el=>el.inert))
    await page.evaluate(()=>{window.finish();window.finish=null})
    await pager.waitFor()
    assert(!await f.locator('main').evaluate(el=>el.inert))
    assert.equal(await titles.count(),5)
    await page.evaluate(()=>{window.delayNext=true})
    await click('下一页',pager)
    await page.waitForFunction(()=>!!window.finish)
    await f.locator('#q').fill('单条')
    await click('查询')
    await pager.waitFor({state:'hidden'})
    await page.evaluate(()=>window.finish())
    await f.locator('main:not([aria-busy])').waitFor()
    assert.equal(await titles.count(),1)
    assert.equal(await titles.first().textContent(),'测试数据治理平台')
    await click('重置')
    await pager.waitFor()
    assert.equal(await pager.locator('.range').textContent(),'1–5 / 7')
    await click('我创建')
    await f.getByLabel('选中草稿 TC-00000002').check()
    await page.evaluate(()=>{window.duplicate=true})
    await click('下一页',pager)
    await f.getByText('任务 7',{exact:true}).waitFor()
    assert.equal(await titles.count(),2)
    await click('上一页',pager)
    assert(!await f.getByLabel('选中草稿 TC-00000002').isChecked())
    await page.evaluate(()=>{window.duplicate=false})
    await click('我执行')
    await f.locator('#views [data-view=execute][aria-pressed=true]').waitFor()
    assert.deepEqual(await page.evaluate(()=>window.calls.at(-1)[1]),{view:'execute',limit:5})
    await f.locator('#quick summary').click()
    const box=f.locator('#toolbox')
    for(const name of ['今日任务','收件提醒','项目与计划','周报','月报']){
      await click(name)
      await box.locator('.pager:not([hidden])').waitFor()
      const records=box.locator('.page-items>p')
      assert.equal(await records.count(),5,name)
      await click('下一页',box)
      await box.getByText(/任务 7/).waitFor()
      assert.equal(await records.count(),name==='今日任务'?3:['周报','月报'].includes(name)?5:2)
      if(name==='今日任务')assert((await box.innerText()).includes('速记'))
      if(name==='收件提醒')assert.deepEqual(await page.evaluate(()=>window.calls.at(-1)[1]),{limit:5,cursor:'inbox-next',filter:'all'})
      if(name==='项目与计划')assert.deepEqual(await page.evaluate(()=>window.calls.at(-1)[1]),{project_id:'p',section:'projects',offset:5,limit:5})
      await click('上一页',box)
      assert.equal(await records.count(),5)
    }
    const dispatchCard=async(ids,paused=false)=>{
      await page.evaluate(({ids,paused})=>{
        window.paused=paused
        send({method:'ui/notifications/tool-result',params:result({view:'execute',counts:{all:1},
          items:[{...rows(1)[0],dispatch_device_ids:ids,allowed_actions:['request_run','start_here','claim_task_direct']}]})})
      },{ids,paused})
      await f.getByRole('button',{name:'在此对话领取'}).waitFor()
    }
    const writes=()=>page.evaluate(()=>window.calls.filter(([name])=>['request_run','claim_task_direct'].includes(name)))
    await dispatchCard(['d1'],true)
    await click('交给订阅')
    await f.getByText(/没有在线的执行器/).waitFor()
    assert.deepEqual(await writes(),[])
    await dispatchCard(['d1','d2'])
    await click('交给订阅')
    await f.getByLabel('选择执行设备').selectOption('d2')
    assert.deepEqual(await writes(),[])
    await click('提交到设备')
    await f.locator('#notice').getByText(/等待订阅扫描/).waitFor()
    await dispatchCard(['d1'])
    await click('交给订阅')
    await f.locator('#notice').getByText(/等待订阅扫描/).waitFor()
    const queue=await writes()
    assert.deepEqual(queue.map(([name,a])=>[name,a.task_id,a.device_id,a.expected_version]),
      [['request_run','t1','d2',1],['request_run','t1','d1',1]])
    assert(queue[0][1].request_id&&queue[0][1].request_id!==queue[1][1].request_id)
    await mount('workbench-v2','en-US',true)
    await seed(9,true)
    await click('Next',pager)
    assert.equal(await titles.count(),4)
    assert(await pager.getByRole('button',{name:'Next'}).isDisabled())
    assert.deepEqual(await page.evaluate(()=>window.calls),[])
    await mount('workbench')
    await seed(11)
    assert.equal(await f.locator('main article').count(),5)
    await click('加载更多')
    assert.equal(await f.locator('main article').count(),10)
    await click('加载更多')
    assert.equal(await f.locator('main article').count(),11)
    assert(await f.locator('#more').isHidden())
    await mount('platform')
    await click('待处理')
    await f.locator('#items button').first().waitFor()
    assert.equal(await f.locator('#items button').count(),5)
    await click('下一页')
    await f.getByText('任务 7',{exact:false}).waitFor()
    assert.equal(await f.locator('#items button').count(),2)
    assert.deepEqual(await page.evaluate(()=>window.calls.at(-1)[1]),{action:'tasks.list',limit:5,offset:5,query:{mine_view:'pending'}})
    await click('上一页')
    await f.getByText('样式调整',{exact:false}).waitFor()
    await click('已完成')
    await f.locator('#items button').first().waitFor()
    assert.equal(await f.locator('#items button').count(),5)
    assert.deepEqual(errors,[])
  }finally{await browser.close()}
}
test().catch(error=>{console.error(error);process.exitCode=1})
