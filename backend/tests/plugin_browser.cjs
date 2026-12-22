// Simulated MCP Apps host, real Chromium, signed MCPB bridge, HTTP API and disposable demo database.
const {chromium}=require('playwright-core')
const fs=require('node:fs'),path=require('node:path')
const {spawn,execFileSync}=require('node:child_process'),readline=require('node:readline'),assert=require('node:assert/strict')
const base=process.argv[2]
assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(base))
const dir=fs.mkdtempSync(path.join(process.cwd(),'plugin-'))
const deadline=ms=>new Promise(r=>setTimeout(r,ms))
const pending=new Map(),errors=[]
let stream, browser, serial=0, app, account, called=[],opened='',refreshing=0
const rpc=(method,params={})=>new Promise((resolve,reject)=>{
 const id=++serial
 const timer=setTimeout(()=>reject(Error('timeout '+method)),18000)
 pending.set(id,res=>{clearTimeout(timer);res.error?reject(Error(res.error.message)):resolve(res.result)})
 stream.stdin.write(JSON.stringify({id,method,params,jsonrpc:'2.0'})+'\n')
})
async function call(name,args={}){
 called.push(name)
 const r=await rpc('tools/call',{name,arguments:args})
 if(r.isError)console.log(name,r.structuredContent?.code,r.structuredContent?.message)
 return r
}
async function waitFor(test){
 for(let i=0;i<150;i++){if(await test())return;await deadline(100)}
 throw Error('wait timeout')
}
const image=async(name)=>app.screenshot({path:path.join(process.cwd(),'mcp-'+(process.argv.includes('--desktop')?'desktop-':'')+name+'.png')})
async function run(){
 const response=await fetch(base+'/agent-subscription/plugins/claude.mcpb')
 assert.equal(response.status,200)
 const zip=path.join(dir,'plugin.zip')
 fs.writeFileSync(zip,Buffer.from(await response.arrayBuffer()))
 execFileSync(process.env.DEVFLOW_TEST_PYTHON,['-m','zipfile','-e',zip,dir])
 stream=spawn(process.execPath,['bridge.cjs'],{cwd:dir,env:{HOME:dir,USERPROFILE:dir,PATH:process.env.PATH,DEVFLOW_NO_BROWSER:'1'},stdio:'pipe'})
 readline.createInterface({input:stream.stdout}).on('line',line=>{
  const m=JSON.parse(line)
  if(m.method==='notifications/tools/list_changed')refreshing++
  if(m.id){const resolve=pending.get(m.id);pending.delete(m.id);resolve?.(m)}
 })
 stream.stderr.on('data',()=>{})
 const hello=await rpc('initialize',{protocolVersion:'2025-11-25',capabilities:{},clientInfo:{name:'DevFlow testing',version:'1'}})
 assert.equal(hello.protocolVersion,'2025-11-25')
 stream.stdin.write(JSON.stringify({method:'notifications/initialized',jsonrpc:'2.0'})+'\n')
 const info=(await call('connect_devflow')).content[0].text
 const url=info.match(/http:\/\/127\.0\.0\.1:\d+\/automation\?device=[A-Za-z0-9_-]+/)?.[0]
 assert(url&&url.startsWith(base+'/automation?device='))
 browser=await chromium.launch({channel:'chrome'})
 const ctx=await browser.newContext({locale:'zh-CN',timezoneId:'Asia/Shanghai',viewport:{width:1280,height:860}})
 ctx.setDefaultTimeout(14000)
 account=await ctx.newPage()
 account.on('pageerror',e=>errors.push(e.message))
 await account.goto(url,{waitUntil:'networkidle'})
 await account.locator('input[autocomplete=username]').fill('admin@example.local')
 await account.locator('input[autocomplete=current-password]').fill('Admin123!')
 await account.locator('.login-submit').click()
 await account.locator('.plugin-panel code').waitFor()
 assert(info.includes(await account.locator('.plugin-panel code').innerText()))
 const panel=account.locator('.plugin-panel')
 await panel.locator('.projects input[value="project-platform"]').check()
 for(const name of ['新增草稿','在此对话处理','已核对设备与核对码']){
   await panel.getByRole('checkbox',{name}).check()
 }
 await panel.getByRole('button',{name:'授权所选项目'}).click()
 await waitFor(()=>refreshing>0)
 const tools=await rpc('tools/list')
 const workbench=tools.tools.find(t=>t.name==='get_workbench')
 assert.equal(workbench._meta['devflow/workbenchMode'],'interactive')
 const canUpload=tools.tools.some(t=>t.name==='upload_output')
 assert(!tools.tools.some(t=>['claim_task','get_team_flow','request_run'].includes(t.name)))
 const {contents:[{text:html}]}=await rpc('resources/read',{uri:workbench._meta.ui.resourceUri})
 assert(canUpload && tools.tools.some(t=>t.name==='review_delivery'))
 app=await browser.newPage({locale:'zh-CN',viewport:process.argv.includes('--desktop')?{width:650,height:880}:{width:360,height:810},hasTouch:true})
 app.setDefaultTimeout(14000)
 app.on('pageerror',e=>errors.push(e.message))
 app.on('console',m=>{if(m.type()==='error')errors.push(m.text().slice(0,120))})

 await app.route('https://host.invalid/**',r=>r.fulfill({contentType:'text/html',body:'<style>body{margin:0}iframe{width:100%;display:block;height:100dvh;border:none}</style><iframe sandbox="allow-scripts"></iframe>'}))
 await app.goto('https://host.invalid/')
 await app.exposeFunction('invoke',async({name,arguments:args})=>await call(name,args))
 await app.exposeFunction('openURL',url=>{if(!url.startsWith(base+'/automation?intent=')&&!url.startsWith(base+'/office?task='))throw Error('unknown');opened=url;return {}})
 await app.evaluate(html=>{
   const f=document.querySelector('iframe')
   const send=x=>f.contentWindow.postMessage({jsonrpc:'2.0',...x},'*')
   window.addEventListener('message',async e=>{
     const {id,method,params}=e.data||{}
     if(method==='ui/initialize')send({id,result:{hostCapabilities:{serverTools:{},openLinks:{}}}})
     if(method==='ui/notifications/initialized')send({method:'ui/notifications/tool-result',params:await window.invoke({name:'get_workbench',arguments:{view:'execute'}})})
     if(method==='tools/call')send({id,result:await window.invoke(params)})
     if(method==='ui/open-link')send({id,result:await window.openURL(params.url)})
   })
   f.srcdoc=html
 },html)
 const f=app.frameLocator('iframe')
 const click=async label=>f.getByRole('button',{name:label,exact:true}).click()
 const id=Date.now().toString().slice(-6),title='核对分页筛选 '+id
 const row=f.locator('article').filter({hasText:title}).first()
 const action=async name=>row.getByRole('button',{name,exact:true}).click()
 const select=async (key,value)=>f.locator('#'+key).selectOption(value)
 const intent=async(name,value)=>{
   opened=''
   await action(name)
   assert.equal(opened,'')
   await row.getByRole('link',{name:'打开本人确认页',exact:true}).click()
   await waitFor(()=>!!opened)
   await account.goto(opened)
   if(value)await account.locator('.plugin-panel textarea').fill(value)
   const confirm=account.locator('.plugin-panel button.primary')
   await confirm.waitFor()
   const [r]=await Promise.all([account.waitForResponse(r=>r.url().endsWith('/confirm')),confirm.click()])
   if(!r.ok())throw Error(name+' '+(await r.json()).code)
   await account.locator('.plugin-panel p[role=status]').filter({hasText:'已'}).waitFor()
   await click('刷新')
   await f.locator('main:not([aria-busy])').waitFor()

 }
 const create=async titles=>{
   await click('新增任务')
   await select('project','project-platform')
   await select('team','team-dev')
   await select('kind','ticket')
   await select('assignee','admin')
   await select('acceptor','admin')
   await f.locator('#due').fill(new Date(Date.now()+7*86400000).toISOString().slice(0,10))
   await f.locator('#titles').fill(titles.join('\n'))
   await f.locator('#criteria').fill('切换分页后应保留筛选条件，附复验步骤。')
   await f.locator('#deliverable').fill('复验说明和证据')
   await click('预览草稿')
   assert.match(await f.locator('#context').innerText(),/复验说明和证据/)
   if(titles.length>1)await image('drafts')
   const n=called.filter(x=>x==='create_task'||x==='draft_tasks').length
   await click('确认保存 '+titles.length+' 条草稿')
   await f.locator('#notice').filter({hasText:'已保存草稿'}).waitFor()
   assert.equal(called.filter(x=>x==='create_task'||x==='draft_tasks').length,n+1)
 }
 await f.locator('#time').filter({hasText:'更新于'}).waitFor()
 await create(['校对开发文档 '+id,'整理复验步骤 '+id])
 await create([title])
 await row.waitFor()
 assert.equal(await row.getByRole('link',{name:'虚拟办公室'}).count(),0)
 await intent('发布')
 await click('我执行')
 await row.waitFor()
 await f.locator('#q').fill(title);await f.locator('#q').press('Enter');await f.locator('main:not([aria-busy])').waitFor()
 await intent('授权执行','只核对本次演示中的列表分页与排序，给出复验步骤。')
 opened=''
 await row.getByRole('link',{name:'虚拟办公室'}).click()
 await waitFor(()=>opened.startsWith(base+'/office?task='))
 assert.match(new URL(opened).searchParams.get('task'),/^[A-Za-z0-9_-]{1,128}$/)
 await image('workbench')
 await intent('在此对话处理')
 await action('回报进度')
 await row.locator('input[type=number]').fill('65')
 await row.locator('textarea').first().fill('已复现切换至第 2 页后排序重置。')
 await click('保存进度')
 await row.getByText('进度 65%').waitFor()
 await action('续期');await click('确认续期')
 await f.locator('#notice').filter({hasText:'已续期'}).waitFor()

 await image('active')
 const submit=async v=>{
  await action('送验')
  await row.getByText(/送验前核对/).waitFor()
  await row.locator('textarea').nth(0).fill('第 '+v+' 版已保留跟随分页的排序参数。')
  await row.locator('textarea').nth(1).fill('回环测试 · 第 1 页切换至第 2 页，排序参数相同。')
  await row.locator('textarea').nth(2).fill('对照演示记录核对数字和复验范围。')
  await row.locator('input[type=file]').setInputFiles({name:'复验-'+v+'.txt',mimeType:'text/plain',buffer:Buffer.from((v===1?'[待填写]\n':'')+'示例复验记录。\n'.repeat(10000))})
  await row.locator('button.primary').scrollIntoViewIfNeeded()
  if(!process.argv.includes('--desktop'))await row.locator('button.primary').tap()
  else await click('提交验收')
  if(v===1){
   await row.getByText('请核对以下内容，尚未送验').waitFor()
   assert(await row.getByText(/第1行.*占位文字/).count())
   assert.equal(called.filter(n=>n==='submit_result').length,0)
   await image('review-warning')
   if(process.argv.includes('--desktop'))await click('核对后送验')
   else await row.getByRole('button',{name:'核对后送验',exact:true}).tap()
  }
  await f.locator('#notice').filter({hasText:'已送验'}).waitFor()
  await row.locator('summary').filter({hasText:'交付 v'+v}).waitFor()

 }
 await submit(1)

 await click('我验收')
 await row.waitFor()
 await intent('验收通过')
 await f.locator('#filters button').filter({hasText:'已验收'}).click()
 await row.waitFor()
 await image('accepted')
 await intent('退回返工','请补充第二页返回首页的复验。')
 await click('我执行')
 await row.getByText(/请补充第二页/).first().waitFor()
 await intent('在此对话处理')
 await submit(2)
 await row.locator('summary').click()
 await row.getByText(/与 v1 相比/).waitFor()
 {
  assert.equal(called.filter(x=>x==='upload_output').length,6)
  assert.equal(called.filter(x=>x==='review_delivery').length,2)
  assert.equal(await row.getByText('附件 1 个',{exact:true}).count(),2)
  assert.match(await row.getByText(/与 v1 相比/).innerText(),/附件有变更/)
 }
 await image('v2')
 await click('我验收')
 await intent('验收通过')
 await click('我执行')
 await f.locator('main:not([aria-busy])').waitFor()
 assert.equal(await row.count(),0)
 assert.deepEqual(errors,[])
 console.log('MCP iframe and browser lifecycle passed',called.length,'calls')
}
run().catch(async e=>{
 console.error(String(e).replace(/intent=[a-f0-9]+/g,'intent=[redacted]').slice(0,340),errors)
 if(app){
  console.log('last calls',called.slice(-6))
  await image('issue').catch(()=>{})
 }
 process.exitCode=1
}).finally(async()=>{
 if(browser)await browser.close()
 if(stream){stream.stdin.end();await deadline(500);if(stream.exitCode===null)stream.kill()}
 fs.rmSync(dir,{recursive:true,force:true})
})
