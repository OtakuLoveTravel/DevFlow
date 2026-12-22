import {afterEach,expect,it,vi} from 'vitest'
import {createRenderer,h,ssrContextKey,nextTick} from 'vue'
import {createMemoryHistory,createRouter} from 'vue-router'
import Feature05 from '../src/components/Feature05.vue'
import {api} from '../src/api/client'
import {hasUnsavedDraft} from '../src/desktop'

vi.mock('../src/api/client',async original=>({...await original<typeof import('../src/api/client')>(),api:vi.fn()}))
const renderer=createRenderer<any,any>({
 createElement:()=>({}),createText:()=>({}),createComment:()=>({}),setText:()=>{},setElementText:()=>{},
 parentNode:()=>null,nextSibling:()=>null,insert:()=>{},remove:()=>{},patchProp:()=>{}
})
const rows=Array.from({length:10},(_,i)=>({id:'t'+i,project_id:'p',title:'Task '+i,number:'DF-'+i,version:4,status:'todo'}))
async function mount(narrow=false){
 const posts:any[]=[]
 vi.mocked(api).mockImplementation(async(url,method,body)=>{
  if(url==='/execution')return {items:rows}
  if(method==='POST'){
    posts.push(body)
    return {confirmation:'ticket',impact:{task_id:'t0',version:4}}
  }
  return {status:{task_id:url.split('/').pop(),phase:'todo',version:4,policy:{}},templates:[],manager:true}
 })
 const router=createRouter({history:createMemoryHistory(),routes:[{path:'/feature-05',component:Feature05}]})
 await router.push(narrow?'/feature-05':'/feature-05?task=t0')
 const confirm=vi.fn(()=>false)
 const events={addEventListener:vi.fn(),removeEventListener:vi.fn()}
 vi.stubGlobal('document',events)
 vi.stubGlobal('window',{...events,confirm,matchMedia:()=>({matches:narrow})})
 const app=renderer.createApp({...Feature05,render:()=>h('div')})
 app.provide(ssrContextKey,{modules:new Set()})
 app.use(router).mount({})
 const state=(app as any)._instance.setupState
 if(narrow)await vi.waitFor(()=>expect(state.tasks).toHaveLength(10))
 else await vi.waitFor(()=>expect(state.view?.status.task_id).toBe('t0'))
 return {state,app,posts,confirm,router}
}
afterEach(()=>{vi.resetAllMocks();vi.unstubAllGlobals()})

it('分页确认只影响当前操作，翻页后旧任务和旧票据不再可写，返回列表和定位详情可用',async()=>{
 const {state,app,posts,confirm}=await mount()
 try{
  const list={focus:vi.fn(),scrollIntoView:vi.fn()},detail={focus:vi.fn(),scrollIntoView:vi.fn()}
  state.listHeader=list;state.detailTitle=detail
  state.action='pause';state.reason='pause 0'
  await state.send()
  expect(hasUnsavedDraft()).toBe(true)
  state.changePage(2)
  expect(confirm).toHaveBeenCalledTimes(1)
  expect(state.visible.index).toBe(1)
  expect(state.ticket.confirmation).toBe('ticket')
  confirm.mockReturnValue(true)
  state.changePage(2)
  await nextTick()
  expect(state.visible.index).toBe(2)
  expect(list.focus).toHaveBeenCalled()
  expect(state.inResults).toBe(false)
  expect(state.reason).toBe('')
  expect(state.ticket).toBeNull()
  expect(hasUnsavedDraft()).toBe(false)
  state.action='pause'
  state.ticket={impact:{task_id:'t0'},confirmation:'old'}
  await state.send()
  await state.send(true)
  expect(posts).toHaveLength(1)
  await state.choose('t9')
  await vi.waitFor(()=>expect(detail.focus).toHaveBeenCalled())
  expect(state.selected).toBe('t9')
  expect(state.inResults).toBe(true)
  expect(state.ticket).toBeNull()
 }finally{app.unmount()}
})

it('未保存时取消切换、搜索和异常筛选，确认搜索会清空上一个任务表单',async()=>{
 const {state,app,confirm}=await mount()
 try{
  state.reason='retain';state.action='pause'
  await state.choose('t1')
  expect(state.selected).toBe('t0')
  const search={type:'search',value:'Task 9'}
  const checkbox={type:'checkbox',checked:true}
  state.updateFilter({target:search})
  state.updateFilter({target:checkbox})
  expect(confirm).toHaveBeenCalledTimes(3)
  expect(search.value).toBe('')
  expect(checkbox.checked).toBe(false)
  expect(state.reason).toBe('retain')
  confirm.mockReturnValue(true)
  state.updateFilter({target:{type:'search',value:'Task 9'}})
  await nextTick()
  expect(state.visible.rows.map((row:any)=>row.id)).toEqual(['t9'])
  expect(state.inResults).toBe(false)
  expect(state.action).toBe('')
  expect(state.reason).toBe('')
 }finally{app.unmount()}
})

it('终止节点提供详情，草稿不能下钻，其他页任务通过列表定位',async()=>{
 const {state,app}=await mount()
 try{
  expect(state.flowDetail({status:'cancelled',id:'ended+1'})).toBe('/tasks/ended%2B1')
  expect(state.flowDetail({status:'draft',id:'hidden'})).toBe('')
  expect(state.flowDetail({status:'todo',id:'t8'})).toBe('')
  await state.choose('t8')
  await vi.waitFor(()=>expect(state.visible.index).toBe(2))
  expect(state.selected).toBe('t8')
  expect(state.inResults).toBe(true)
 }finally{app.unmount()}
})

it('小屏先看任务列表，选中才取详情，返回时保留搜索和页码',async()=>{
 const {state,app,router,confirm}=await mount(true)
 try{
  expect(vi.mocked(api).mock.calls.map(([path])=>path)).toEqual(['/execution'])
  state.query='Task'
  await nextTick()
  state.changePage(2)
  await state.choose('t9')
  await vi.waitFor(()=>expect(state.view?.status.task_id).toBe('t9'))
  expect(router.currentRoute.value.query.task).toBe('t9')
  state.reason='操作草稿'
  await state.backToList()
  expect(confirm).toHaveBeenCalledOnce()
  expect(state.selected).toBe('t9')
  confirm.mockReturnValue(true)
  await state.backToList()
  await vi.waitFor(()=>expect(state.selected).toBe(''))
  expect(state.query).toBe('Task')
  expect(state.visible.index).toBe(2)
  expect(router.currentRoute.value.query.task).toBeUndefined()
  expect(vi.mocked(api).mock.calls.map(([path])=>path)).toEqual(['/execution','/execution/t9'])
 }finally{app.unmount()}
})
