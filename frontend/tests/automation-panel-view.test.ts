import {afterEach,expect,it,vi} from 'vitest'
import {createPinia} from 'pinia'
import {createSSRApp,shallowRef} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {locale,t} from '../src/i18n'
import {useWorkspace} from '../src/stores/workspace'
import AutomationPanel from '../src/components/AutomationPanel.vue'

const relayFailure=vi.hoisted(()=>({failed:false,transfer:'',extra:[] as object[],projects:[] as object[]}))
vi.mock('../src/automation',async importOriginal=>({
 ...await importOriginal<typeof import('../src/automation')>(),
 useAutomationData:(path:()=>string)=>{
   if(path()==='/workbench/relays'&&relayFailure.failed)return {error:shallowRef('offline'),value:shallowRef(null)}
   const row={id:'task',phase:'ready',version:1,number:'T1',title:'Export',project:'Web',type:'development',confirmed:true,gaps:[]}
   if(relayFailure.transfer)Object.assign(row,{phase:'handoff',handoff_state:relayFailure.transfer})
   const request={device_id:'d',task_id:'task',status:'expired',expected_version:1,expires_at:'2020-01-01T00:00:00Z'}
   const devices=[
    {id:'d',client:'codex',name:'Worker',online:true,enabled:false,capabilities:['execute']},
    {id:'p',client:'codex',name:'PluginOnly',can_work:true,online:true,capabilities:['execute']},
   ]
   return {error:shallowRef(""),value:shallowRef(!path()?null:path()==='/devices'?{devices,requests:[request]}:
    path()==='/workbench/relays'?[]:{tasks:[row,{...row,id:'b',title:'Tests',phase:'review'},...relayFailure.extra],projects:relayFailure.projects,subscription_url:'https://test.invalid'})}
 },
}))
afterEach(()=>{locale.value='zh-CN';relayFailure.failed=false;relayFailure.transfer='';relayFailure.extra=[];relayFailure.projects=[]})
async function render(role:string,preview?:string){
 const pinia=createPinia()
 useWorkspace(pinia).user={id:'u',role}
 const app=createSSRApp(AutomationPanel,{preview}).use(pinia)
 app.component('RouterLink',{props:['to'],template:`<a :href="typeof to==='string'?to:to.path+'?task='+to.query.task"><slot/></a>`})
 for(const name of ['el-dialog','el-input','el-button','el-form','el-form-item'])app.component(name,{render:()=>null})
 return renderToString(app)
}
it.each([
 ['正常送验','in_progress','missing',['progress','submit','submit_own'],['更新进展','提交验收']],
 ['主办待交接','in_progress','missing',['progress','record_test'],['更新进展']],
 ['双暂停','paused','missing',['edit'],[]],
 ['严格轮次失效','in_progress','blocked',[],[]],
 ['协调保留退回','pending_review','review',['reject'],[]]
] as const)('G07 %s 只展示服务端可办操作',async(title,status,phase,allowed,visible)=>{
 relayFailure.extra=[{id:'checked',title,status,phase,allowed_actions:allowed,handling:'personal',gaps:[]}]
 const html=await render('member')
 const row=html.match(/<article[^>]*>.*?<\/article>/gs)?.find(r=>r.includes(title))
 expect(row).toBeTruthy()
 for(const label of ['更新进展','提交验收','恢复任务','我已做完','通过']){
  expect(row?.includes('>'+label+'<')).toBe((visible as readonly string[]).includes(label))
 }
})

it('定向超时和送验按业务状态分别提示，费用说明限启用操作，插件不出现在执行设备中',async()=>{
 for(const language of ['zh-CN','en-US'] as const){
  locale.value=language
  const html=await render('member','codex')
  expect(html).toContain(t('管理指定设备'))
  expect(html).toContain(t('请求超时'))
  expect(html).toContain(t('已送验，等待人工验收。'))
  expect(html).toContain(t('未启用执行'))
  expect(html).not.toContain('PluginOnly')
  const charge=t('执行可能消耗第三方额度，未上报费用不代表免费。')
  expect(html).toContain(charge)
  expect(await render('member')).not.toContain(charge)
  if(language==='en-US')expect(html).not.toMatch(/[一-龥]/)
 }
})

it('每个阶段只保留一个筛选入口，缺项先展示下一步，暂停仅给有权限的人恢复入口',async()=>{
 const remedies=[{action:'set_ai_execution',label:'请本人确认 AI 自主执行'},{action:'repository',label:'项目未配置 Git 地址'},{action:'workspace',label:'未配置个人工作区'}]
 const missing={id:'m',phase:'missing',title:'Import',gaps:remedies.map(item=>item.label),remedies,allowed_actions:['set_ai_execution']}
 relayFailure.extra=[missing,
   {...missing,id:'a',status:'paused',allowed_actions:['resume']},
   {...missing,id:'b2',status:'paused',allowed_actions:[]}]
 const html=await render('member')
 expect(html).not.toContain('class="distribution"')
 expect(html).toContain('确认 AI 执行')
 expect(html).not.toContain('还有 2 项')
 expect(html).toContain('登记本机目录')
 expect(html).toContain('请项目负责人填写 Git 地址')
 expect(html).not.toContain('未配置个人工作区')
 expect(html.match(/恢复任务/g)).toHaveLength(1)
})
it('普通用户没有项目维护权限时直接说明由谁处理，避免点了才提示无权',async()=>{
 relayFailure.extra=[{id:'m',phase:'missing',title:'Import',gaps:['项目未配置 Git 地址'],
  remedies:[{action:'repository',label:'项目未配置 Git 地址'}]}]
 const html=await render('member')
 expect(html).toContain('请项目负责人填写 Git 地址')
 expect(html).not.toMatch(/<button[^>]*>项目未配置 Git 地址/)
})
it('只读用户不能借预览参数打开安装、凭证和设备入口',async()=>{
 const html=await render('viewer','codex')
 for(const label of ['安装插件','我的设备','管理凭证','订阅设置','复制订阅指令','指定执行设备','管理指定设备'])expect(html).not.toContain(label)
})

it('设置不重复列出任务，受阻或暂停时优先解释原因，未启用的设备不可派发',async()=>{
 const missing={id:'missing',phase:'missing',title:'Import',gaps:['未配置个人工作区'],type:'development'}
 relayFailure.extra=[missing,{...missing,id:'paused',status:'paused',pause_reason:'等待排期',title:'Check'},
  {...missing,id:'blocked',phase:'blocked',blocked_reason:'等待业务回复',title:'Review'},
  {...missing,id:'ready',phase:'ready',confirmed:true,title:'Ready',gaps:[]}]
 const html=await render('member','codex')
 expect(html.match(/Import/g)).toHaveLength(1)
 expect(html.match(/未配置个人工作区/g)).toHaveLength(1)
 expect(html).toContain('等待排期')
 expect(html).toContain('等待业务回复')
 expect(html).not.toContain('指定执行设备')
 expect(html).not.toContain('install=codex')
 expect(html).toContain('复制订阅指令')
})

it('只在最近的领取或指定请求到期时改变本地展示，卸载清理，不请求网络',async()=>{
 const {createRenderer,h,nextTick,ssrContextKey}=await import('vue')
 vi.useFakeTimers()
 const fetch=vi.fn()
 vi.stubGlobal('fetch',fetch)
 const renderer=createRenderer<object,object>({
  createElement:()=>({}),createText:()=>({}),createComment:()=>({}),parentNode:()=>null,nextSibling:()=>null,
  setText:()=>{},setElementText:()=>{},insert:()=>{},remove:()=>{},patchProp:()=>{}
 })
 const pinia=createPinia()
 useWorkspace(pinia).user={id:'u',role:'member'}
 const app=renderer.createApp({...AutomationPanel,render:()=>h('div')})
 app.provide(ssrContextKey,{modules:new Set()})
 app.use(pinia)
 app.mount({})
 try{
  const state=(app as any)._instance.setupState
  state.data={tasks:[100,200,300].map(ms=>({id:String(ms),phase:'claimed',lease_expires_at:new Date(Date.now()+ms).toISOString()}))}
  await nextTick()
  expect(vi.getTimerCount()).toBe(1)
  await vi.advanceTimersByTimeAsync(100)
  expect(state.allTasks.map((row:any)=>row.phase)).toEqual(['stale','claimed','claimed'])
  await vi.advanceTimersByTimeAsync(100)
  expect(state.allTasks.map((row:any)=>row.phase)).toEqual(['stale','stale','claimed'])
  expect(fetch).not.toHaveBeenCalled()
  app.unmount()
  expect(vi.getTimerCount()).toBe(0)
 }finally{
  vi.useRealTimers()
  vi.unstubAllGlobals()
 }
})

it('接力状态未核对时保留任务，不误报待领取、过期指定或允许派发',async()=>{
 relayFailure.failed=true
 const html=await render('member','codex')
 expect(html).toContain('Export')
 const notice=t('未能核对设备指定或接力状态，请刷新后查看。')
 for(const view of [html,await render('member')])expect(view.split(notice)).toHaveLength(2)
 expect(html).toContain(t('需刷新'))
 expect(html).toContain(t('已送验，等待人工验收。'))
 for(const key of ['等待指定设备','指定执行设备','管理指定设备','复制订阅指令','已授权，等待客户端核查并领取。']){
  expect(html).not.toContain(t(key))
 }
})

it.each(['frozen','ready'])('待交接任务显示进度链接，不允许指定设备或沿用过期派单 %s',async state=>{
 relayFailure.transfer=state
 for(const language of ['zh-CN','en-US'] as const){
  locale.value=language
  const html=await render('member')
  expect(html).toContain(t(state==='frozen'?'等待原设备停止并同步。':'原设备已停止，等待新设备接手。'))
  expect(html).toContain('href="/feature-05?task=task"')
  expect(html).not.toContain(t('指定执行设备'))
  expect(html).not.toContain(t('管理指定设备'))
  if(language==='en-US')expect(html).not.toMatch(/[一-龥]/)
 }
})

it('多个项目可用同一份个人凭证，项目列表只给一个创建入口并保留逐项目核对',async()=>{
 relayFailure.projects=['Web','Docs'].map(name=>({id:name,name,credentials:[],workspace:false,repository:true}))
 relayFailure.projects.push({id:'old',name:'Paused',paused:true,credentials:[]})
 relayFailure.extra=[{id:'doc',project_id:'Docs',phase:'ready',type:'document',confirmed:true,gaps:[],dispatch_device_ids:[]}]
 const normal=await render('member')
 expect(normal).toContain('没有可领取此任务的在线设备。')
 expect(normal.split('项目目录').at(-1)).toContain('Docs')
 expect(normal.split('项目目录').at(-1)).not.toContain('Web')
 const html=await render('member','codex')
 expect(html).not.toContain('Paused')
 const section=html.split('项目目录').at(-1)!
 expect(html.match(/创建凭证/g)).toHaveLength(1)
 expect(html).toContain('管理凭证')
 expect(section.match(/<div[^>]*class="project"/g)).toHaveLength(2)
 expect(section).toContain('Docs')
})
