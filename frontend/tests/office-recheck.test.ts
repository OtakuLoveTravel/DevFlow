import {afterEach,expect,it,vi} from 'vitest'
import {createRenderer,h,nextTick,ssrContextKey} from 'vue'
import {createMemoryHistory,createRouter} from 'vue-router'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import VirtualOffice from '../src/components/VirtualOffice.vue'
import {locale} from '../src/i18n'
import {downstreamLabels} from '../src/officeNext'
import type {OfficeNode} from '../src/office'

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

afterEach(()=>{vi.unstubAllGlobals();locale.value='zh-CN'})

it('上游返工后当前交付待验收人复核，旧验收仅用于回放，重新复核后恢复下游提示',async()=>{
 const review={...node,id:'review',number:'DF-2',status:'todo',steps:[],deliveries:[]}
 const regression={...node,needs_review:true,next_actions:['review'],next_steps:[{task_id:'review',state:'ready',owner_id:'u'}]}
 const {state,app}=await office({...base,nodes:[regression,review],decisions:['t']})
 try{
  expect(state.chosen.id).toBe('m')
  expect(state.downstream).toEqual([])
  expect(state.nextStep).toBe('交付待复核 · 主管')
  expect(state.liveRecheck).toBe(true)
  state.replayId='e'
  expect(state.nextStep).toBe('验收通过')
  expect(state.liveRecheck).toBe(false)
  state.replayId=''
  locale.value='en-US'
  expect(state.nextStep).toBe('Recheck delivery · 主管')
  locale.value='zh-CN'
  state.snapshot={...base,nodes:[{...regression,needs_review:false},review]}
  await nextTick()
  expect(state.liveRecheck).toBe(false)
  expect(state.nextStep).toBe('DF-2 · 可接手 · 小林')
 }finally{app.unmount()}
})

it('已复核的并行分支不放行缺少有效交付的汇合节点，待复核分支只标验收人',()=>{
 const source={...node,next_actions:['review'],next_steps:[{task_id:'review',state:'ready',owner_id:'u'}]} as OfficeNode
 const child={...node,id:'review',number:'DF-2',status:'todo',missing:['test']} as OfficeNode
 const names=new Map([['u','小林'],['m','主管']])
 expect(downstreamLabels(source,[child],names,'zh-CN')).toEqual(['DF-2 · 等待前置任务 · 小林'])
 const stale={...child,status:'accepted',needs_review:true}
 expect(downstreamLabels(source,[stale],names,'zh-CN')).toEqual(['DF-2 · 交付待复核 · 主管'])
 expect(downstreamLabels(source,[stale],new Map(),'en-US')).toEqual(['DF-2 · Recheck delivery · Reviewer unknown'])
 expect(downstreamLabels(source,[{...stale,needs_review:false}],names,'zh-CN')).toEqual([])
})
