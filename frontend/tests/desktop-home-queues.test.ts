import {afterEach,expect,it,vi} from 'vitest'
import {createRenderer,h,ssrContextKey} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import DesktopHome from '../src/components/DesktopHome.vue'

const renderer=createRenderer<object,object>({
 createElement:()=>({}),createText:()=>({}),createComment:()=>({}),parentNode:()=>null,nextSibling:()=>null,
 setText:()=>{},setElementText:()=>{},insert:()=>{},remove:()=>{},patchProp:()=>{}
})
const review={id:'t',delivery_id:'v1',status:'pending_review'}
async function mount(scoped=false){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'u',role:'member'}
 if(scoped)store.projectId='p'
 const env={hidden:false,addEventListener:vi.fn(),removeEventListener:vi.fn()}
 vi.stubGlobal('window',env);vi.stubGlobal('document',env)
 const failures:Record<string,number>={relay:503}
 const fetch=vi.fn(async(path:string)=>{
  const url=new URL(path,'http://local')
  const key=url.pathname.endsWith('/relays')?'relay':url.searchParams.get('view')||'plan'
  if(failures[key])return Response.json({message:'temporary'},{status:failures[key]})
  return Response.json(key==='plan'?{user_id:'u',focus:['priv'],notes:[{id:'priv',text:'Private'}]}:
   key==='relay'?[]:{items:key==='review'?[review]:[],counts:{all:0,review:1}})
 })
 vi.stubGlobal('fetch',fetch)
 const app=renderer.createApp({...DesktopHome,render:()=>h('div')})
 app.provide(ssrContextKey,{modules:new Set()})
 app.use(pinia);app.mount({})
 const state=(app as any)._instance.setupState
 await vi.waitFor(()=>expect(state.busy).toBe(false))
 return {state,app,fetch,failures,store}
}
afterEach(()=>vi.unstubAllGlobals())
it('仅有验收任务时直接展示并链接到对应版本，接力异常不影响任务和今日重点',async()=>{
 const {state,app,failures,store}=await mount()
 expect(state.reviewMode).toBe(true)
 expect(state.shown.items).toEqual([review])
 expect(state.deliveryPath(review)).toEqual({path:'/tasks/t',query:{delivery:'v1'}})
 expect(state.deliveryPath({id:'a'})).toBe('/tasks/a')
 expect(state.relayFailed).toBe(true)
 expect(state.showRelayPanel).toBe(true)
 expect(state.showGuide).toBe(false)
 expect(state.priorities[0].text).toBe('Private')
 expect(state.error).toBe('')
 state.reviewMode=false
 failures.relay=0
 await state.refresh()
 expect(state.relayFailed).toBe(false)
 expect(state.showRelayPanel).toBe(false)
 state.plan={focus:[],notes:[],active_count:0}
 state.review={items:[],counts:{review:0}}
 expect(state.showGuide).toBe(false)
 store.projects=[{id:'p'}]
 expect(state.showGuide).toBe(true)
 state.work={items:[{id:'active'}],counts:{all:1}}
 expect(state.showGuide).toBe(false)
 expect(state.reviewMode).toBe(false)
 failures.execute=401
 await state.refresh()
 expect(state.review).toBeUndefined()
 expect(state.priorities).toEqual([])
 expect(state.error).toBeTruthy()
 app.unmount()
})
it('项目范围不读取私人计划，执行清单异常仍可验收，验收清单异常不冒充无任务',async()=>{
 const {state,app,fetch,failures}=await mount(true)
 failures.execute=503
 await state.refresh()
 expect(state.workFailed).toBe(true)
 expect(state.shown.items).toEqual([review])
 failures.execute=0
 failures.review=503
 await state.refresh()
 expect(state.reviewFailed).toBe(true)
 expect(state.work.items).toEqual([])
 expect(state.shown).toBeUndefined()
 for(const [path] of fetch.mock.calls){
  expect(path).not.toContain('/today/plan')
  if(path.includes('view='))expect(path).toContain('project_id=p')
 }
 app.unmount()
})

it('接力记录按任务和项目筛选，避免在限定范围里混入其他项目或猜测客户归属',async()=>{
 const {state,app,store}=await mount(true)
 state.relays=[{project_id:'q',task_id:'foreign'},{project_id:'p',task_id:'unknown'},{project_id:'p',task_id:'t'}]
 expect(state.recent.map((r:any)=>r.task_id)).toEqual(['unknown','t'])
 store.customerId='c'
 expect(state.recent.map((r:any)=>r.task_id)).toEqual(['t'])
 store.projectId='';store.customerId='';store.teamId='team'
 expect(state.recent.map((r:any)=>r.task_id)).toEqual(['t'])
 app.unmount()
})

it('按期优先仅用于执行清单，跨北京时间午夜刷新，不把暂停与无期限标为逾期',async()=>{
 const {locale}=await import('../src/i18n')
 const before=locale.value
 vi.useFakeTimers()
 vi.setSystemTime(new Date('2026-12-16T15:59:55Z'))
 const {state,app,fetch}=await mount()
 try{
  const row={due_date:'2026-12-16',status:'todo'}
  const calls=()=>fetch.mock.calls.map(([path])=>new URL(path,'http://local').searchParams)
  expect(calls().filter(params=>params.has('due_first')).map(params=>params.get('view'))).toEqual(['execute'])
  locale.value='zh-CN'
  expect(state.deadline(row)).toBe('今天到期')
  await vi.advanceTimersByTimeAsync(5100)
  expect(state.day).toBe('2026-12-17')
  expect(state.deadline(row)).toBe('已逾期')
  expect(state.deadline({...row,status:'paused'})).toBe('')
  expect(state.deadline({...row,project_status:'paused'})).toBe('')
  expect(state.deadline({})).toBe('未设期限')
  expect(calls().filter(params=>params.get('view')==='execute')).toHaveLength(2)
  locale.value='en-US'
  expect(state.deadline(row)).toBe('Overdue')
  expect(state.deadline({})).toBe('No due date')
  expect(state.deadline({...row,due_date:state.day})).toBe('Due today')
 }finally{app.unmount();vi.useRealTimers();locale.value=before}
})
