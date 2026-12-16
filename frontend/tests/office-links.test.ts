import {afterEach,expect,it,vi} from 'vitest'
import {createRenderer,h,nextTick,ssrContextKey} from 'vue'
import {createMemoryHistory,createRouter} from 'vue-router'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import VirtualOffice from '../src/components/VirtualOffice.vue'
import OfficeDirectory from '../src/components/OfficeDirectory.vue'
import DeskActivity from '../src/components/DeskActivity.vue'

const at='2026-12-16T06:00:00Z'
const worker={id:'u',name:'小林',complete:true,current:null,queue:[],waiting:[]}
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
it('从已验收任务打开原执行人工位和该任务步骤，不生成假动画，撤权后关闭',async()=>{
 const {state,app}=await office()
 expect(state.events).toEqual([]);expect(state.view).toBe('scene')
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
it('等待时长基于送验开始时间而非最近更新，时间缺失不计超时',async()=>{
 const review={...node,status:'pending_review',steps:[{at:'2026-12-16T04:00:00Z',action:'submit'},{at,action:'reply'}]}
 const legacy={...review,id:'old',steps:[],updated_at:'2020-01-01T00:00:00Z'}
 const {state,app}=await office({...base,desks:[{...worker,waiting:[legacy]},{...manager,waiting:[review]}],nodes:[review,legacy]},'/office')
 expect(state.view).toBe('floor')
 state.mode='waiting';await nextTick()
 expect(state.desks.map((d:any)=>d.id)).toEqual(['m'])
 expect(state.waitLabel('t')).toContain('120')
 expect(state.waitLabel('old')).toContain('未记录')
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

it('阻塞解除后再次阻塞从新起点计时，整一小时不列为超过一小时',async()=>{
 const blocked={...node,status:'in_progress',blocked:true,steps:[
  {at:'2026-12-16T01:00:00Z',after:{blocked:true}},
  {at:'2026-12-16T02:00:00Z',after:{blocked:false}},
  {at:'2026-12-16T05:00:00Z',after:{blocked:true}},
  {at:'2026-12-16T05:59:00Z',after:{blocked:true}}
 ]}
 const payload={...base,nodes:[blocked],desks:[{...worker,waiting:[blocked]}]}
 const {state,app}=await office(payload,'/office')
 state.mode='waiting'
 expect(state.waitingMinutes.get('t')).toBe(60)
 expect(state.desks).toHaveLength(0)
 state.snapshot={...payload,as_of:'2026-12-16T06:01:00Z'}
 expect(state.desks.map((d:any)=>d.id)).toEqual(['u'])
 app.unmount()
})
