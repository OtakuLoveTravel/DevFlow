import {afterEach,expect,it,vi} from 'vitest'
import {createRenderer,h,nextTick,ssrContextKey} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import RoleWorkbench from '../src/components/RoleWorkbench.vue'
import AutomationPanel from '../src/components/AutomationPanel.vue'

const renderer=createRenderer<object,object>({
 createElement:()=>({}),createText:()=>({}),createComment:()=>({}),parentNode:()=>null,nextSibling:()=>null,
 setText:()=>{},setElementText:()=>{},insert:()=>{},remove:()=>{},patchProp:()=>{}
})
function mount(component:typeof RoleWorkbench|typeof AutomationPanel){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'u',role:'admin'}
 store.projects=[{id:'p',name:'测试项目'}]
 const tasks=Array.from({length:24},(_,i)=>({id:String(i),project_id:'p',title:'任务 '+i,
  assignee_id:'u',status:'in_progress',phase:'ready',due_date:'2026-12-14'}))
 vi.stubGlobal('fetch',vi.fn(async()=>Response.json({tasks,projects:[]})))
 const props=component===RoleWorkbench?{tasks,asOf:new Date('2026-12-14T03:00:00Z'),loading:false}:{}
 const app=renderer.createApp({...component,render:()=>h('div')},props)
 app.provide(ssrContextKey,{modules:new Set()})
 app.use(pinia);app.mount({})
 const state=(app as any)._instance.setupState
 state.taskList={scrollTop:250}
 return {state,app}
}
afterEach(()=>vi.unstubAllGlobals())

it('总览翻页、排序、搜索和重点筛选只复位任务列表，切换视角再复位右栏',async()=>{
 const {app,state}=mount(RoleWorkbench)
 state.insights={scrollTop:40}
 state.insightList={scrollTop:120}
 for(const change of [()=>state.page=2,()=>state.order='due',()=>state.keyword='任务',()=>state.pickGroup('现在能做')]){
  state.taskList.scrollTop=250
  change()
  await nextTick()
  expect(state.taskList.scrollTop).toBe(0)
  expect(state.insights.scrollTop).toBe(40)
  expect(state.insightList.scrollTop).toBe(120)
 }
 state.taskList.scrollTop=250
 expect(state.view).toBe('mine')
 state.view='organization'
 await nextTick()
 expect(state.taskList.scrollTop).toBe(0)
 expect(state.insights.scrollTop).toBe(0)
 expect(state.insightList.scrollTop).toBe(0)
 app.unmount()
})

it('任务订阅加载更多及展开设置保留位置，切换阶段从头查看',async()=>{
 const {app,state}=mount(AutomationPanel)
 state.limit+=20
 state.guide=true
 await nextTick()
 expect(state.taskList.scrollTop).toBe(250)
 state.phase='ready'
 await nextTick()
 expect(state.limit).toBe(20)
 expect(state.taskList.scrollTop).toBe(0)
 app.unmount()
})
