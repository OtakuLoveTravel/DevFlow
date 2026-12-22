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
   if(init.method==='POST')return stale?Response.json({code:'STALE_NOTIFICATION',message:'expired'},{status:409}):Response.json({url:'/tasks/t?delivery=v2'})
   return Response.json({items:stale?[]:[{id:'t:review:1'}],total:stale?0:1})
  })
  vi.stubGlobal('fetch',fetch)
  const app=renderer.createApp({...InboxPanel,render:()=>h('div')})
  app.provide(ssrContextKey,{modules:new Set()})
  app.use(router).mount({})
  const state=(app as any)._instance.setupState
  await vi.waitFor(()=>expect(state.items.length).toBe(1))
  expect(fetch.mock.calls.some(([path])=>path.endsWith('/preferences'))).toBe(false)
  await state.togglePreferences(true)
  await state.togglePreferences(false)
  await state.togglePreferences(true)
  expect(fetch.mock.calls.filter(([path])=>path.endsWith('/preferences'))).toHaveLength(1)
  expect(state.primaryAction({kind:'review',task_id:'t'})).toBe('查看任务')
  const review={kind:'review',task_id:'t',delivery_id:'v2',delivery_version:2}
  expect(state.primaryAction(review)).toBe('查看交付 v2')
  locale.value='en-US'
  expect(state.primaryAction(review)).toBe('Review delivery v2')
  stale=true
  state.act('t:review:1','open')
  await vi.waitFor(()=>expect(state.error).toContain('The list has been refreshed.'))
  expect(state.items).toEqual([])
  expect(router.currentRoute.value.path).toBe('/')
  stale=false
  state.act('t:review:2','open')
  await vi.waitFor(()=>expect(router.currentRoute.value.fullPath).toBe('/tasks/t?delivery=v2'))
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

it('以任务编号归组，标题相同和无任务的消息互不合并',async()=>{
 const {groupNotices}=await import('../src/feature03')
 const items=[
  {id:'one',kind:'due',task_id:'a',title:'同名',read:true},
  {id:'two',kind:'assigned',task_id:'b',title:'同名',read:false},
  {id:'three',kind:'assigned',task_id:'a',title:'同名',read:false},
  {id:'a',kind:'reminder',title:'同名'},
  {id:'b',kind:'reminder',title:'同名'}
 ]
 const result=groupNotices(items)
 expect(result.map(g=>g.messages.map(m=>m.id))).toEqual([['one','three'],['two'],['a'],['b']])
 expect(result[0].unread).toBe(true)
 expect(result[0].reasons).toEqual(['assigned','due'])
 expect(result[0].primary.id).toBe('three')
})

it.each(['zh-CN','en-US'] as const)('首屏单行任务与展开后的逐条操作 %s',async lang=>{
 locale.value=lang
 const en=lang==='en-US'
 const items=['due','stale','assigned'].map((kind,i)=>({
  task_id:'t',title:'Demo task',id:'id-'+i,kind,read:i===0,source:'task',
  updated_at:'2026-12-15T16:08:47Z',next_action:['open','verify','start'][i]
 }))
 const requests=vi.fn(async(path:string,init:RequestInit)=>Response.json(init.method==='POST'
  ? {ok:true}:{items,total:3,summary:{tasks:1,unread:2,by_kind:{due:1,assigned:1,stale:1}}}))
 vi.stubGlobal('fetch',requests)
 let instance:any
 const render=(expanded=false)=>{
  const probe={...InboxPanel,setup:(props:any,context:any)=>{
   const state=(InboxPanel as any).setup(props,context)
   instance=state
   state.items.value=items
   state.total.value=items.length
   state.summary.value={tasks:1,unread:2,by_kind:{assigned:2,due:1}}
   if(expanded)state.toggle('task:t')
   return state
  }}
  return renderToString(createSSRApp(probe).use(fakeRouter()))
 }
 const collapsed=await render()
 expect(collapsed).not.toContain(en?'Decide whether AI can work on this':'待确认是否交给 AI')
 expect(collapsed).not.toContain(en?'Browse by category':'按类型查看')
 expect(collapsed).toContain(en?'Assigned to me · 2':'新分配给我 · 2')
 expect(collapsed.match(/Demo task/g)).toHaveLength(1)
 expect(collapsed).toContain(en?'Assigned to me · Due · Inactive for 7 days':'新分配给我 · 已到期 · 七天未更新')
 expect(collapsed).toContain(en?'1 task':'1 个任务')
 expect(collapsed).toContain(en?'3 messages':'3 条消息')
 expect(collapsed).toContain('12-16 00:08<')
 expect(collapsed).not.toContain(en?'Mark read':'标为已读')
 expect(collapsed).not.toContain(en?'Snooze 1h':'1 小时后提醒')
 expect(collapsed).toContain('aria-expanded="false"')
 const expanded=await render(true)
 expect(expanded.match(en?/Mark read/g:/标为已读/g)).toHaveLength(2)
 expect(expanded.match(en?/Snooze 1h/g:/1 小时后提醒/g)).toHaveLength(3)
 expect(expanded.match(/Demo task/g)).toHaveLength(1)
 expect(requests).not.toHaveBeenCalled()
 instance.act('id-1','read')
 await vi.waitFor(()=>expect(requests).toHaveBeenCalledTimes(2))
 const writes=requests.mock.calls.filter(([,init])=>init.method==='POST')
 expect(writes).toHaveLength(1)
 expect(JSON.parse(String(writes[0][1].body))).toEqual({id:'id-1',action:'read'})
 expect(requests.mock.calls[1][0]).toContain('group_tasks=true')
})
