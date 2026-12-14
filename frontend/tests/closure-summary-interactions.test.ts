import {describe,it,expect,vi} from 'vitest'
import {createRenderer,h,ssrContextKey} from 'vue'
import TaskClosureStats from '../src/components/TaskClosureStats.vue'
type Node={children:Node[];parent?:Node;text?:string}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:text=>({children:[],text}),createComment:()=>({children:[]}),setText:(n,t)=>{n.text=t},setElementText:(n,t)=>{n.text=t},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
describe('闭环数字都能打开同口径明细',()=>{
 it('比例打开分母，其他数字打开对应任务，零值也可下钻',()=>{
  const app=renderer.createApp({...TaskClosureStats,render:()=>h('div')},{tasks:[{id:'d',status:'accepted',completed_at:'2026-12-14',due_date:'2026-12-14'},{id:'p',status:'pending_review',owner_ids:['me'],due_date:'2026-12-13'}],userId:'me',asOf:'2026-12-14T04:00:00Z'})
  app.provide(ssrContextKey,{modules:new Set()});app.mount({children:[]});const state=(app as any)._instance.setupState,open=vi.fn();state.details={open}
  for(const card of state.cards)state.drill(card)
  expect(open).toHaveBeenCalledTimes(6)
  expect(open.mock.calls[0][1].map((t:any)=>t.id)).toEqual(['d','p'])
  expect(open.mock.calls[2][1].map((t:any)=>t.id)).toEqual(['p'])
  expect(open.mock.calls.every((args:any[])=>typeof args[2]==='string'&&args[2].length>10)).toBe(true)
  expect(state.value({key:'on_time_closure_rate',percent:true})).toBe('100%')
  app.unmount()
 })
})
