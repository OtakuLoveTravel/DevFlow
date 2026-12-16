import {afterEach,expect,it,vi} from 'vitest'
import {createPinia} from 'pinia'
import {createSSRApp,shallowRef} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {locale,t} from '../src/i18n'
import {useWorkspace} from '../src/stores/workspace'
import AutomationPanel from '../src/components/AutomationPanel.vue'

const relayFailure=vi.hoisted(()=>({failed:false,transfer:''}))
vi.mock('../src/components/CodexRelayPanel.vue',()=>({default:{render:()=>null}}))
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
    path()==='/workbench/relays'?[]:{tasks:[row,{...row,id:'b',title:'Tests',phase:'review'}],projects:[],subscription_url:'https://test.invalid'})}
 },
}))
afterEach(()=>{locale.value='zh-CN';relayFailure.failed=false;relayFailure.transfer=''})
async function render(role:string,preview?:string){
 const pinia=createPinia()
 useWorkspace(pinia).user={id:'u',role}
 const app=createSSRApp(AutomationPanel,{preview}).use(pinia)
 app.component('RouterLink',{props:['to'],template:`<a :href="typeof to==='string'?to:to.path+'?task='+to.query.task"><slot/></a>`})
 app.component('el-dialog',{render:()=>null})
 return renderToString(app)
}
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
it('只读用户不能借预览参数打开安装、凭证和设备入口',async()=>{
 const html=await render('viewer','codex')
 for(const label of ['安装插件','我的设备','管理凭证','后台自动执行','生成启用指引','指定执行设备','管理指定设备'])expect(html).not.toContain(label)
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
 expect(html).toContain(t('未能核对设备指定或接力状态，请刷新后查看。'))
 expect(html).toContain(t('需刷新'))
 expect(html).toContain(t('已送验，等待人工验收。'))
 for(const key of ['等待指定设备','指定执行设备','管理指定设备','生成启用指引','已授权，等待客户端核查并领取。']){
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
