import {afterEach,expect,it,vi} from 'vitest'
import {createRenderer,h,nextTick,ssrContextKey} from 'vue'
import {createMemoryHistory,createRouter} from 'vue-router'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import VirtualOffice from '../src/components/VirtualOffice.vue'
import OfficeDirectory from '../src/components/OfficeDirectory.vue'
import DeskActivity from '../src/components/DeskActivity.vue'

const at='2026-12-16T06:00:00Z'
const worker={id:'u',name:'小林',complete:true,current:null,queue:[],waiting:[],profile:{role:'member',active:true,teams:[]}}
const manager={...worker,id:'m',name:'主管'}
const node={id:'t',number:'TC-1',title:'修复列表',status:'accepted',updated_at:at,assignee_id:'u',acceptor_id:'m',sessions:[],next_actions:[],steps:[{id:'e',at,actor_id:'m',action:'accept'}],deliveries:[{from_id:'u',id:'v1',version:1,at},{from_id:'u',id:'v2',version:2,at}]}
const base={viewer_id:'m',as_of:at,desks:[worker,manager],nodes:[node],handoffs:[],edges:[],decisions:[]}

const renderer=createRenderer<any,any>({
 createElement:()=>({}),createText:()=>({}),createComment:()=>({}),
 setText:()=>{},setElementText:()=>{},parentNode:()=>null,nextSibling:()=>null,
 insert:()=>{},remove:()=>{},patchProp:()=>{}
})
async function office(payload:any=base,route='/office?task=t'){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'m',role:'manager',name:'主管'}
 const component={...VirtualOffice,render:()=>h('div')}
 const router=createRouter({history:createMemoryHistory(),routes:[{path:'/office',component},{path:'/tasks/:id',component}]})
 await router.push(route)
 vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify(payload))))
 vi.stubGlobal('window',{setTimeout:vi.fn(),clearTimeout:vi.fn()})
 vi.stubGlobal('document',{addEventListener:vi.fn(),removeEventListener:vi.fn()})
 const app=renderer.createApp(component)
 app.use(pinia);app.use(router);app.provide(ssrContextKey,{modules:new Set()});app.mount({children:[]})
 const state=(app as any)._instance.setupState
 await vi.waitFor(()=>expect(state.snapshot).toBeTruthy())
 return {app,state,router}
}
afterEach(()=>vi.unstubAllGlobals())
it('离职和停用成员不占实时工位，任务直达、回放和返回时仍有历史署名',async()=>{
 const disabled={...worker,id:'former',name:'已停用',profile:{active:false,teams:[]},queue:[node]}
 const historical={...worker,id:'old',name:'原同事',profile:undefined}
 const event={id:'handoff',from_id:'u',to_id:'m',recorded:true,task_id:'t',step_id:'e',at,number:'TC-1'}
 const payload={...base,desks:[manager,disabled,historical],history_people:[{id:worker.id,name:worker.name}],handoffs:[event]}
 const {state,app}=await office(payload)
 try{
  expect(state.focused).toBe('t')
  expect(state.desks.map((d:any)=>d.id)).toEqual(['m'])
  expect(state.names.get('u')).toBe('小林')
  state.drawer=false
  state.filter='小林'
  expect(state.desks).toHaveLength(0)
  state.startReplay()
  expect(state.desks.map((d:any)=>d.id)).toContain('u')
  expect(state.handover).toEqual(event)
  state.replayId=''
  expect(state.desks.map((d:any)=>d.id)).toEqual(['m'])
  state.screen=true
  expect(state.desks.map((d:any)=>d.id)).toEqual(['m'])
 }finally{app.unmount()}
})

it('从已验收任务打开原执行人工位和该任务步骤，不生成假动画，撤权后关闭',async()=>{
 const {state,app}=await office()
 expect(state.events).toEqual([]);expect(state.tools).toBe(false);expect(state.point).toBe(-1)
 expect(state.filter).toBe('');expect(state.chosen.id).toBe('u')
 expect(state.drawer).toBe(true);expect(state.tab).toBe('步骤回放')
 expect(state.focused).toBe('t')
 vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({...base,nodes:[]})))
 await state.refresh();await nextTick()
 expect(state.drawer).toBe(false);expect(state.focused).toBe('');expect(state.missing).toBe(true)
 app.unmount()
})
it('同页切换待验收、待认领和失效编号，不将待认领误归给发布人',async()=>{
 const unassigned={...node,id:'new',needs_claim:true,assignee_id:null,status:'todo',deliveries:[],steps:[{at,id:'post',actor_id:'m',action:'publish'}]}
 const {state,router,app}=await office({...base,nodes:[{...node,status:'pending_review'},unassigned]})
 expect(state.chosen.id).toBe('m')
 await router.push('/office?task=new')
 await vi.waitFor(()=>expect(state.chosen?.id).toBe('@inbox'))
 expect(state.chosen.name).toContain('待认领')
 const child=renderer.createApp({...DeskActivity,render:()=>h('div')},{snapshot:state.snapshot,desk:state.chosen,linked:true,initial:state.focused})
 child.provide(ssrContextKey,{modules:new Set()});child.mount({children:[]})
 expect((child as any)._instance.setupState.node.id).toBe('new')
 child.unmount()
 await router.push('/office?task=hidden')
 await vi.waitFor(()=>expect(state.missing).toBe(true))
 expect(state.drawer).toBe(false);expect(state.focused).toBe('')
 expect(vi.mocked(fetch).mock.calls.every(([,o])=>o?.method==='GET')).toBe(true)
 app.unmount()
})
it('等待筛选按实际状态显示，包含没有起点的历史工单',async()=>{
 const review={...node,status:'pending_review',steps:[{at:'2026-12-16T04:00:00Z',action:'submit'},{at,action:'reply'}]}
 const legacy={...review,id:'old',steps:[],updated_at:'2020-01-01T00:00:00Z'}
 const {state,app}=await office({...base,desks:[{...worker,waiting:[legacy]},{...manager,waiting:[review]}],nodes:[review,legacy]},'/office')
 expect(state.drawer).toBe(false);expect(state.tools).toBe(false)
 state.mode='waiting';await nextTick()
 expect(state.desks.map((d:any)=>d.id).sort()).toEqual(['m','u'])
 expect(state.waitingMinutes).toBeUndefined()
 app.unmount()
})
it('今日已交付的每个版本按钮都传入本任务对应交付标识',async()=>{
 const open=vi.fn()
 const app=renderer.createApp({...OfficeDirectory,render:()=>h('div')} as any,{snapshot:base,desks:[worker],projects:[],lanes:false,onOpen:open})
 const root={children:[]}
 app.provide(ssrContextKey,{modules:new Set()});app.mount(root)
 const state=(app as any)._instance.setupState
 for(const item of state.rows[0].groups[5])state.openItem(item)
 expect(open.mock.calls).toEqual([['t','v1'],['t','v2']])
 app.unmount()
})

it('任务直达聚焦正在并行的目标和对应步骤，关闭后切回标签页不强制重开',async()=>{
 const active={...node,status:'in_progress'}
 const other={...active,id:'other',steps:[{at:'2026-12-16T06:00:20Z',action:'start',id:'newer'}]}
 const payload={...base,nodes:[active,other],desks:[{...worker,current:other,parallel:[active]}]}
 const {state,app}=await office(payload)
 expect(state.event.node.id).toBe('t')
 expect(state.chosen.current.id).toBe('t')
 expect(state.snapshot.desks[0].current.id).toBe('other')
 state.drawer=false
 expect(state.event.node.id).toBe('other')
 vi.stubGlobal('document',{hidden:true,removeEventListener:vi.fn()})
 state.visibilityChanged()
 vi.stubGlobal('document',{hidden:false,removeEventListener:vi.fn()})
 state.visibilityChanged()
 await vi.waitFor(()=>expect(state.snapshot).toBeTruthy())
 expect(state.drawer).toBe(false)
 app.unmount()
})

it('阻塞状态不再按等待小时数排除工位',async()=>{
 const blocked={...node,status:'in_progress',blocked:true,steps:[
  {at:'2026-12-16T01:00:00Z',after:{blocked:true}},
  {at:'2026-12-16T02:00:00Z',after:{blocked:false}},
  {at:'2026-12-16T05:00:00Z',after:{blocked:true}},
  {at:'2026-12-16T05:59:00Z',after:{blocked:true}}
 ]}
 const payload={...base,nodes:[blocked],desks:[{...worker,waiting:[blocked]}]}
 const {state,app}=await office(payload,'/office')
 state.mode='waiting'
 expect(state.desks.map((d:any)=>d.id)).toEqual(['u'])
 state.snapshot={...payload,as_of:'2026-12-16T06:01:00Z'}
 expect(state.desks.map((d:any)=>d.id)).toEqual(['u'])
 app.unmount()
})

it('回放保持部门归属和用户形象，只还原当时的队列，返回实时后不重复送件',async()=>{
 const team={id:'qa',name:'测试组',role:'member'}
 const profile={role:'member',active:true,teams:[team]}
 const evt={id:'handoff',from_id:'u',to_id:'m',recorded:true,task_id:'t',step_id:'e',at,number:'TC-1'}
 const payload={...base,desks:[{...worker,profile,queue:[node]},manager],handoffs:[evt]}
 const {state,app}=await office(payload,'/office')
 const look=state.cast.get('u')
 expect(state.events).toEqual([])
 state.filter='主管'
 expect(state.desks).toHaveLength(1)
 state.tools=true;state.startReplay()
 expect(state.tools).toBe(false)
 expect(state.desks).toHaveLength(2)
 expect(state.handover).toEqual(evt)
 expect(state.desks[0].profile.teams).toEqual([team])
 expect(state.desks[0].queue).toEqual([])
 expect(state.cast.get('u')).toBe(look)
 await state.refresh()
 state.replayId=''
 expect(state.desks[0].queue).toHaveLength(1)
 expect(state.events).toEqual([])
 app.unmount()
})

it('脱敏切换会丢弃旧动画、关闭抽屉并清空身份筛选，不读取任何旧布局偏好',async()=>{
 const storage={getItem:vi.fn(),setItem:vi.fn()}
 vi.stubGlobal('localStorage',storage)
 const {state,app}=await office(base,'/office')
 state.events=[{id:'old'}]
 state.filter='小林';state.inspect('u')
 state.screen=true
 expect(state.drawer).toBe(false)
 expect(state.filter).toBe('')
 expect(state.events).toEqual([])
 await state.refresh()
 state.screen=false
 expect(state.events).toEqual([])
 expect(storage.getItem).not.toHaveBeenCalled()
 expect(storage.setItem).not.toHaveBeenCalled()
 app.unmount()
})

it('同步失败清除快照和详情，恢复后以第一份快照为基线',async()=>{
 const {state,app}=await office(base,'/office')
 state.inspect('u')
 vi.mocked(fetch).mockRejectedValueOnce(new Error('offline'))
 await state.refresh()
 expect(state.snapshot).toBeNull()
 expect(state.drawer).toBe(false)
 expect(state.error).toBeTruthy()
 vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({...base,handoffs:[{id:'past',from_id:'u',to_id:'m',at}]})))
 await state.refresh()
 expect(state.error).toBe('')
 expect(state.events).toEqual([])
 app.unmount()
})

it('任务弹窗与工位筛选范围一致，未指派不算在发布人名下，脱敏、回放和同步失败都不能下钻',async()=>{
 const running={...node,status:'in_progress'}
 const task={...running,role:'execute',blocked:false}
 const blocked={...task,id:'b',blocked:true}
 const inbox={...task,id:'i',status:'todo',needs_claim:true,assignee_id:null}
 const payload={...base,nodes:[running,blocked,inbox],unassigned:[inbox],
  desks:[{...worker,current:task,parallel:[],waiting:[blocked]},{...manager,current:task}]}
 const {state,app}=await office(payload,'/office')
 try{
  expect(state.work?.open?.size).toBe(3)
  expect([...state.work.running]).toEqual(['t'])
  expect([...state.work.blocked]).toEqual(['b'])
  state.filter='主管'
  expect([...state.work.open]).toEqual(['t'])
  state.browse('running')
  expect(state.browser).toBe('running')
  state.inspect('m')
  expect(state.browser).toBe('')
  expect(state.chosen.id).toBe('m')
  state.drawer=false
  state.browse('blocked')
  state.screen=true
  state.browse('people')
  expect(state.browser).toBe('')
  state.screen=false
  state.startReplay()
  state.browse('open')
  expect(state.browser).toBe('')
  state.replayId=''
  state.browse('open')
  vi.mocked(fetch).mockRejectedValueOnce(new Error('offline'))
  await state.refresh()
  expect(state.browser).toBe('')
 }finally{app.unmount()}
})

it('工位可以查看 Agent 领取但还未上报的任务，流转保留原工位，撤权清理历史选择',async()=>{
 const claim={actor_id:'u',at,agent:{key:'012345',client:'codex'}}
 const payload={...base,nodes:[{...node,last_claim:claim}]}
 const {state,app}=await office(payload,'/office')
 try{
  state.inspect('u')
  expect(state.agents?.length).toBe(1)
  expect(state.agents[0].tasks[0].node.number).toBe('TC-1')
  state.showFlow('t')
  expect(state.tab).toBe('个人流转')
  expect(state.flowTask).toBe('t')
  expect(state.chosen.id).toBe('u')
  expect(state.focused).toBe('')
  state.snapshot={...payload,nodes:[]}
  await nextTick()
  expect(state.flowTask).toBe('')
  expect(state.agents).toEqual([])
  state.drawer=false
  state.inspect('m')
  expect(state.tab).toBe('工作队列')
  expect(state.flowTask).toBe('')
 }finally{app.unmount()}
})
