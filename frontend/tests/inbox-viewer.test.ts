import {afterEach,expect,it,vi} from 'vitest'
import {createRenderer,createSSRApp,h,ssrContextKey} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import {createMemoryHistory,createRouter} from 'vue-router'
import {locale} from '../src/i18n'
import InboxPanel from '../src/components/InboxPanel.vue'
import Feature03 from '../src/components/Feature03.vue'
import {useWorkspace} from '../src/stores/workspace'

const routerForTest=()=>createRouter({history:createMemoryHistory(),routes:[
 {path:'/',component:InboxPanel},{path:'/tasks/:id',component:InboxPanel}
]})
const messages=[
 {id:'1',task_id:'a',kind:'review',delivery_id:'d2',delivery_version:2,title:'A'},
 {id:'2',task_id:'a',kind:'returned',next_action:'submit',title:'A'},
 {id:'3',task_id:'b',kind:'assigned',title:'B'}
]
afterEach(()=>{vi.unstubAllGlobals();locale.value='zh-CN'})

it.each(['zh-CN','en-US'] as const)('只读成员仅保留可查看的消息入口 %s',async lang=>{
 locale.value=lang
 const pinia=createPinia()
 useWorkspace(pinia).user={id:'v',role:'viewer'}
 const page=await renderToString(createSSRApp(Feature03).use(routerForTest()).use(pinia))
 expect(page).not.toMatch(/提醒规则|Reminders|使用帮助与示例|Codex/)
 const panel={...InboxPanel,setup:(props:any,ctx:any)=>{
  const state=(InboxPanel as any).setup(props,ctx)
  state.items.value=messages
  state.toggle('task:a')
  return state
 }}
 const html=await renderToString(createSSRApp(panel,{viewer:true}).use(routerForTest()))
 expect(html).toContain(lang==='zh-CN'?'查看交付 v2':'View delivery v2')
 expect(html).toContain(lang==='zh-CN'?'查看任务':'View task')
 expect(html).not.toMatch(/标为已读|Mark read|Snooze|小时后提醒|免打扰|quiet hours|修改后送验|Revise/)
})
it('只读打开消息不写已读或取偏好，交付固定到对应版本',async()=>{
 const router=routerForTest()
 const fetch=vi.fn(async()=>Response.json({items:messages,total:messages.length}))
 vi.stubGlobal('fetch',fetch)
 const renderer=createRenderer<object,object>({
  createElement:()=>({}),createText:()=>({}),createComment:()=>({}),setText:()=>{},setElementText:()=>{},
  parentNode:()=>null,nextSibling:()=>null,insert:()=>{},remove:()=>{},patchProp:()=>{}
 })
 const app=renderer.createApp({...InboxPanel,render:()=>h('div')},{viewer:true})
 app.provide(ssrContextKey,{modules:new Set()})
 app.use(router).mount({})
 try{
  const state=(app as any)._instance.setupState
  await vi.waitFor(()=>expect(state.items.length).toBe(3))
  await state.act('1','open')
  expect(router.currentRoute.value.fullPath).toBe('/tasks/a?delivery=d2')
  await state.act('3','open')
  expect(router.currentRoute.value.fullPath).toBe('/tasks/b')
  await state.act('3','read')
  await state.act('3','later')
  await state.save()
  expect(fetch).toHaveBeenCalledTimes(1)
  expect(fetch).toHaveBeenCalledWith(expect.stringContaining('/notifications?'),expect.objectContaining({method:'GET'}))
 }finally{app.unmount()}
})
