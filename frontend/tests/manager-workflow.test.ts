import {afterEach,expect,it,vi} from 'vitest'
import {createRenderer,h,ssrContextKey,nextTick,createSSRApp} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import {createMemoryHistory,createRouter} from 'vue-router'
import {useWorkspace} from '../src/stores/workspace'
import TaskDetail from '../src/components/TaskDetail.vue'
import Feature05 from '../src/components/Feature05.vue'
import WorkflowRules from '../src/components/WorkflowRules.vue'
import OfficeDecisions from '../src/components/OfficeDecisions.vue'
import {actions} from '../src/execution05'
import {decisionQueue} from '../src/office'

const renderer=createRenderer<any,any>({createElement:()=>({}),createText:()=>({}),createComment:()=>({}),setText:()=>{},setElementText:()=>{},parentNode:()=>null,nextSibling:()=>null,insert:()=>{},remove:()=>{},patchProp:()=>{}})
async function mount(component:any,path:string,response:(url:string)=>any,props:any={}){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'u',name:'主管',role:'member'}
 store.projects=[{id:'p',team_ids:['one']}]
 store.teams=[{id:'one'},{id:'two'}]
 const router=createRouter({history:createMemoryHistory(),routes:['/feature-05','/tasks/:id','/feature-03'].map(path=>({path,component}))})
 await router.push(path)
 vi.stubGlobal('fetch',vi.fn(async url=>new Response(JSON.stringify(response(url)))))
 vi.stubGlobal('document',{addEventListener:vi.fn(),removeEventListener:vi.fn()})
 const app=renderer.createApp({...component,render:()=>h('div')},props)
 app.use(pinia);app.use(router);app.provide(ssrContextKey,{modules:new Set()});app.mount({})
 return {state:(app as any)._instance.setupState,router,app}
}
afterEach(()=>vi.unstubAllGlobals())

it('工位转到第二页，换任务清空旧确认，撤权后不能误选另一任务',async()=>{
 let rows=Array.from({length:11},(_,i)=>({id:'t'+i,title:'任务'+i,number:'DF'+i}))
 const {state,router,app}=await mount(Feature05,'/feature-05?task=t9',url=>url.endsWith('/execution')?{items:rows}:{status:{task_id:url.split('/').pop()}})
 await vi.waitFor(()=>expect(state.view?.status.task_id).toBe('t9'))
 expect(state.visible.index).toBe(2)
 state.page=1;await state.load();expect(state.visible.index).toBe(1)
 state.ticket={impact:{task_id:'t9'}};state.reason='撤销'
 await router.push('/feature-05?task=t1')
 await vi.waitFor(()=>expect(state.view?.status.task_id).toBe('t1'))
 expect(state.reason).toBe('');expect(state.ticket).toBeNull()
 state.query='任务5';await nextTick();expect(state.inResults).toBe(false)
 rows=rows.filter(t=>t.id!=='t1');await state.load()
 expect(state.view).toBeNull();expect(state.selected).toBe('');expect(state.error).toBeTruthy()
 expect(vi.mocked(fetch).mock.calls.some(([url])=>String(url).endsWith('/execution/t0'))).toBe(false)
 app.unmount()
})

it('定位旧交付且保留最新版本的验收语义，未知编号不能冒充交付',async()=>{
 const {state,router,app}=await mount(TaskDetail,'/tasks/t?delivery=first',url=>url.endsWith('/deliveries')?[{version:1,id:'first'},{version:2,id:'new'}]:url.endsWith('/tasks/t')?{id:'t',status:'pending_review',allowed_actions:['accept']}:[],{id:'t'})
 await vi.waitFor(()=>expect(state.tab).toBe('deliveries'))
 expect(state.targetDelivery.id).toBe('first');expect(state.latestDelivery.id).toBe('new')
 await router.push('/tasks/t?delivery=removed')
 expect(state.targetDelivery).toBeUndefined()
 expect(vi.mocked(fetch).mock.calls.every(([,o])=>o?.method==='GET')).toBe(true)
 app.unmount()
})

it('规则只保存可见字段，保留预览的当地时区和偏移',async()=>{
 const {state,app}=await mount(WorkflowRules,'/feature-03',()=>({items:[],channels:[]}))
 Object.assign(state.form,{action:'draft',trigger:'weekly',team_id:'one',lead_days:4,priority:'P1',weekday:3})
 expect(state.spec.team_id).toBe('one');expect(state.teams.map((t:any)=>t.id)).toEqual(['one'])
 for(const key of ['lead_days','status','priority','channel','mine'])expect(state.spec).not.toHaveProperty(key)
 Object.assign(state.form,{action:'remind',trigger:'due'})
 expect(state.spec.lead_days).toBe(4)
 expect(state.spec).not.toHaveProperty('team_id');expect(state.spec).not.toHaveProperty('weekday')
 expect(state.scheduled('2026-11-02T09:00:00-05:00','America/New_York')).toBe('2026-11-02 09:00 · America/New_York (UTC-05:00)')
 app.unmount()
})

it('已验收仅有权管理者可退回，不能催办或重试',()=>{
 const view={manager:true,status:{phase:'accepted',delivery:{id:'v'}},approver:'u',progress:{assignee:'worker'},agents:[]}
 expect(actions(view)).toEqual(['return_accepted'])
 expect(actions({...view,manager:false,own:true})).toEqual([])
})
it('受影响的前置优先，信号未知只核实，旁观者不显示操作',async()=>{
 const at='2026-12-10T10:00:00Z'
 const base={blocked:false,id:'n',title:'核实会话',assignee_id:'worker',status:'in_progress',updated_at:at,steps:[],sessions:[],next_actions:[]}
 const snapshot:any={viewer_id:'worker',desks:[],decisions:['a','b'],nodes:[
  {...base,sessions:[{current:true,state:'unknown',occurred_at:at}]},
  {...base,id:'b',blocked:true,title:'等待'},
  {...base,id:'a',blocked:true,title:'修复故障',next_actions:['b']}]}
 expect(decisionQueue(snapshot).map(row=>row.node.id)).toEqual(['a','b','n'])
 const render=()=>renderToString(createSSRApp(OfficeDecisions,{snapshot}))
 expect(await render()).toContain('核实进展')
 snapshot.viewer_id='observer'
 const html=await render()
 expect(html).not.toContain('核实进展');expect(html).toContain('查看任务')
})
