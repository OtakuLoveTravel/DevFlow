import {afterEach,describe,expect,it,vi} from 'vitest'
import {createRenderer,createSSRApp,h,ssrContextKey} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import {createMemoryHistory,createRouter} from 'vue-router'
import {locale} from '../src/i18n'
import {mergeEvents} from '../src/feature03'
import InboxPanel from '../src/components/InboxPanel.vue'
import WorkflowRules from '../src/components/WorkflowRules.vue'
import {useWorkspace} from '../src/stores/workspace'

const fakeRouter=()=>createRouter({history:createMemoryHistory(),routes:[
 {path:'/',component:InboxPanel},{path:'/tasks/:id',component:InboxPanel}
]})
afterEach(()=>{vi.unstubAllGlobals();locale.value='zh-CN'})
describe('收件箱、规则和增量',()=>{
 it('重复、迟到及撤权时只保留可见的顺序记录',()=>{
  const signal=(seq:number,task_id='a')=>({id:String(seq),seq,task_id,action:'submit',at:'',current:{number:'T'}})
  expect(mergeEvents([signal(3),signal(2,'b')],{visible_ids:['a'],items:[signal(1),signal(3)]})).toEqual([signal(3),signal(1)])
  expect(mergeEvents([signal(1)],{visible_ids:[],items:[]})).toEqual([])
 })
 it.each(['zh-CN','en-US'] as const)('两种语言可渲染 %s',async lang=>{
  locale.value=lang
  const pinia=createPinia()
  useWorkspace(pinia).user={id:'me',name:'Member'}
  const render=(component:any)=>renderToString(createSSRApp(component).use(pinia).use(fakeRouter()))
  expect(await render(InboxPanel)).toContain(lang==='en-US'?'Unread':'未读')
  expect(await render(WorkflowRules)).toContain(lang==='en-US'?'Preview':'试算')
 })
 it('点击核对当前版本，失效后清空旧数据，不跳转',async()=>{
  const router=fakeRouter()
  type Node={parent?:Node}
  const renderer=createRenderer<Node,Node>({
   createElement:()=>({}),createText:()=>({}),createComment:()=>({}),setText:()=>{},setElementText:()=>{},
   parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p},remove:()=>{},patchProp:()=>{}
  })
  let stale=false
  const fetch=vi.fn(async(path:string,init:RequestInit)=>{
   if(path.endsWith('/preferences'))return Response.json({prefs:{},tasks:[]})
   if(init.method==='POST')return stale?Response.json({message:'expired'},{status:409}):Response.json({url:'/tasks/t'})
   return Response.json({items:stale?[]:[{id:'t:review:1'}],total:stale?0:1})
  })
  vi.stubGlobal('fetch',fetch)
  const app=renderer.createApp({...InboxPanel,render:()=>h('div')})
  app.provide(ssrContextKey,{modules:new Set()})
  app.use(router).mount({})
  const state=(app as any)._instance.setupState
  await vi.waitFor(()=>expect(state.items.length).toBe(1))
  stale=true
  state.act('t:review:1','open')
  await vi.waitFor(()=>expect(state.error).toBe('expired'))
  expect(state.items).toEqual([])
  expect(router.currentRoute.value.path).toBe('/')
  stale=false
  state.act('t:review:2','open')
  await vi.waitFor(()=>expect(router.currentRoute.value.path).toBe('/tasks/t'))
  app.unmount()
 })
})

import {shiftDays,shiftedDate} from '../src/feature03'
it('日历拖动按自然日预览，跨月、跨年和越界',()=>{
 expect(shiftDays('2028-03-01','2028-02-28')).toBe(-2)
 expect(shiftedDate('2028-02-28',1)).toBe('2028-02-29')
 expect(shiftedDate('2026-12-31',1)).toBe('2027-01-01')
 expect(shiftedDate('9999-12-31',1)).toBe('')
 expect(shiftDays('2026-01-01','2028-01-01')).toBe(0)
})

it('消息来源、提醒渠道和操作随界面切换，保留自定义名称',async()=>{
 const {messageTerm}=await import('../src/feature03')
 locale.value='zh-CN'
 expect(['reminded','wecom','accept','Example team'].map(messageTerm)).toEqual(['已提醒','企业微信','验收通过','Example team'])
 locale.value='en-US'
 expect(['reminded','wecom','accept','Example team'].map(messageTerm)).toEqual(['Reminded','WeCom','Accepted','Example team'])
})
