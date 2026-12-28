import {describe, it, expect} from 'vitest'
import {createSSRApp, h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import OfficeFloor from '../src/components/OfficeFloor.vue'
import {deskState, deliveryQueue, pathPoint} from '../src/officeMotion'
import type {OfficeDesk, OfficeTask} from '../src/office'
import {locale} from '../src/i18n'

const idle:OfficeDesk={id:'a',name:'林悦',complete:true,current:null,queue:[],waiting:[]}
const other={...idle,id:'b',name:'阿拓'}
const task:OfficeTask={id:'t',number:'DF-1024',title:'<导出>',status:'in_progress',role:'execute',blocked:false,priority:'P1',updated_at:''}
const event={id:'1',from_id:'a',to_id:'b',task_id:'t',number:'DF-1024',at:''}
describe('办公室',()=>{
 it('仅完整且清空的工位显示暂无任务，待办和阻塞停手',()=>{
  expect(deskState(idle)).toBe('idle')
  expect(deskState({...idle,complete:false})).toBe('unknown')
  expect(deskState({...idle,queue:[task]})).toBe('ready')
  expect(deskState({...idle,waiting:[task]})).toBe('waiting')
  expect(deskState({...idle,waiting:[{...task,role:'review',status:'pending_review'}]})).toBe('review')
  expect(deskState({...idle,current:task})).toBe('typing')
  expect(deskState({...idle,current:{...task,blocked:true}})).toBe('waiting')
  expect(deskState({...idle,current:{...task,status:'todo'}})).toBe('ready')
 })
 it('跨快照交接去重，缺失接手人或撤权时清除待播放项',()=>{
  const q=deliveryQueue()
  const events=Array.from({length:11},(_,i)=>({...event,id:String(i)}))
  q.sync([idle,other],[...events,event,{...event,to_id:'c',id:'12'}])
  expect(q.next()).toEqual(events[0])
  q.sync([idle,other],events)
  expect(Array.from({length:10},()=>q.next())).toEqual(events.slice(1))
  expect(q.next()).toBeUndefined()
  q.sync([idle,other],[{...event,id:'13'}])
  q.sync([idle],[])
  expect(q.next()).toBeUndefined()
 })
 it('沿过道匀速行走，回程可沿原路反向取点',()=>{
  const path=[{x:0,y:0},{x:50,y:0},{x:50,y:150}]
  expect(pathPoint(path,0)).toEqual(path[0])
  expect(pathPoint(path,.25)).toEqual(path[1])
  expect(pathPoint(path,.5)).toEqual({x:50,y:50})
  expect(pathPoint(path,1)).toEqual(path[2])
 })
 it('静态渲染保留键盘按钮、姓名、选中状态、任务与计数，切换语言不翻译业务内容',async()=>{
  const render=()=>renderToString(createSSRApp({render:()=>h(OfficeFloor,{department:'',masked:false,
   desks:[idle,{...other,current:task,queue:[task],waiting:[task]}],handoffs:[],selected:'b'
  })}))
  const html=await render()
  expect(html).toContain('暂无任务')
  expect(html).toMatch(/<button[^>]+aria-pressed="true"/)
  expect(html).toContain('DF-1024')
  expect(html).toContain('排队 1')
  expect(html).toContain('等待 1')
  try{
   locale.value='en-US'
   const english=await render()
   expect(english).toContain('Queued 1')
   expect(english).toContain('&lt;导出&gt;')
  }finally{locale.value='zh-CN'}
 })
})

it('跨项目撤权时双方仍有座位也清除待播和在途交接',()=>{
 const q=deliveryQueue()
 const visible=[idle,other]
 q.sync(visible,[event,{...event,id:'2'}],new Set(['1','2']))
 const trip=q.next()!
 expect(q.sync(visible,[],new Set(),trip)).toBe(false)
 expect(q.next()).toBeUndefined()
})

it('可并行交接，无抢占和同人分身',()=>{
 const q=deliveryQueue()
 const desks=['a','b','c','d','e','f'].map(id=>({...idle,id}))
 const trips=[event,{...event,id:'2',to_id:'c'},{...event,id:'3',from_id:'c',to_id:'d'},{...event,id:'4',from_id:'e',to_id:'f'}]
 q.sync(desks,trips)
 expect(q.takeFree([])).toEqual([trips[0],trips[3]])
 expect(q.takeFree([trips[0]])).toEqual([])
 expect(q.takeFree([])).toEqual([trips[1]])
 expect(q.takeFree([])).toEqual([trips[2]])
})

it('默认同一场景绘制全部可见账号，工位和汇总均可点击，不再提供布局与外观操作区',async()=>{
 const desks=Array.from({length:6},(_,i)=>({...idle,id:String(i)}))
 const html=await renderToString(createSSRApp(OfficeFloor,{desks,masked:false,department:'',selected:'0',handoffs:[]}))
 expect(html.match(/class="plan"/g)).toHaveLength(1)
 expect(html.match(/<button[^>]+\bof-seat\b/g)).toHaveLength(6)
 expect(html.match(/class="workstation"/g)).toHaveLength(6)
 expect(html.match(/aria-haspopup="dialog"/g)).toHaveLength(5)
 expect(html).not.toMatch(/布局与外观|查看动画与回放|<select|<details|适应全图|空位/)
})

it('公共收件位只接受有权限的递送，不生成员工',()=>{
 const q=deliveryQueue()
 const incoming={...event,to_id:'@inbox'}
 q.sync([idle],[incoming],new Set(['1']))
 expect(q.takeFree([])).toEqual([incoming])
 expect(q.sync([idle],[],new Set(),incoming)).toBe(false)
})

import OfficeDirectory from '../src/components/OfficeDirectory.vue'
it('员工、项目、岗位分别呈现，两个虚拟岗位的同一负责人只统计一次',async()=>{
 const root={id:'r',number:'R',title:'需求',project_id:'p',deliveries:[]}
 const child={...root,id:'a1',assignee_id:'a',job:{root_id:'r',name:'阿拓',concurrency:1},status:'accepted',mode:'ai'}
 const snapshot={nodes:[root,child,{...child,id:'a2'}],desks:[idle]} as unknown as import('../src/office').OfficeSnapshot
 const render=(lanes=false,positions=false)=>renderToString(createSSRApp({render:()=>h(OfficeDirectory,{projects:[{id:'p',name:'项目甲'}],desks:[idle],snapshot,lanes,positions})}))
 expect(await render()).toContain('<tbody')
 expect(await render(true)).toContain('项目甲')
 const jobs=await render(false,true)
 expect(jobs).toContain('阿拓')
 expect(jobs).toMatch(/(责任人|Owners) 1/)
 expect(jobs).toContain('2 / 2')
})

it('交接等待和送验分工明确，验收人不沿用执行者的工具',async()=>{
 const render=(item:OfficeTask)=>renderToString(createSSRApp({render:()=>h(OfficeFloor,{department:'',masked:false,
  desks:[{...idle,waiting:[item]}],handoffs:[],selected:'a'
 })}))
 expect(await render({...task,transfer:'ready'})).toContain('等待接力')
 const sent={...task,status:'pending_review',sessions:[{current:true,client:'codex',state:'succeeded'}]} as OfficeTask
 expect(await render(sent)).toContain('等验收')
 const review=await render({...sent,role:'review'})
 expect(review).toContain('待验收')
 expect(review).not.toContain('Codex')
})

import DeskActivity from '../src/components/DeskActivity.vue'
import {officeDemo} from '../src/officeDemo'
it('英文演示保留动画脚本，界面没有遗留中文',()=>{
 const html=officeDemo('en-US')
 expect(html).not.toMatch(/[一-鿿]/u)
 expect(html).toContain('Virtual office')
 expect(officeDemo('zh-CN')).toContain('虚拟办公室')
 for(const match of html.matchAll(/<script>([\s\S]*?)<\/script>/g))expect(()=>new Function(match[1])).not.toThrow()
})
it('抽屉冻结状态、上报和步骤按界面语言切换，用户内容保持原样',async()=>{
 const desk={...idle,current:task}
 const at='2026-12-16T06:00:00Z'
 const session={current:true,client:'codex',session_alias:'C-1',attempt_id:'A-1',step_id:'S-1',state:'unknown',summary:'用户内容',received_at:at,occurred_at:at}
 const n={...task,transfer:'frozen',steps:[{at,id:'s',action:'claim',actor_id:'a'}],deliveries:[],next_actions:[],sessions:[session],updated_at:at}
 const snapshot={desks:[desk],nodes:[n],edges:[]} as unknown as import('../src/office').OfficeSnapshot
 const render=()=>renderToString(createSSRApp({render:()=>h(DeskActivity,{desk,snapshot})}))
 const saved=locale.value
 try{
  locale.value='en-US'
  const html=await render()
  for(const label of ['用户内容','Frozen, awaiting stop','Step ID','Signal unknown','No deliveries yet'])expect(html).toContain(label)
  expect(html).not.toContain('认领')
  locale.value='zh-CN'
  expect(await render()).toContain('交接冻结，等待停机')
 }finally{locale.value=saved}
})

it('离线演示保留其独立的五座路线，递交前后不碰工牌',()=>{
 const source=officeDemo('zh-CN')
 const seats:number[][]=JSON.parse(source.match(/const seats=(\[.*\])/)![1])
 const script=source.slice(source.indexOf('function route('),source.indexOf('const duration='))
 const frame=new Function('seats','i','j','t',script+';return position(route(i,j),t)')
 for(const i of seats.keys())for(const j of seats.keys()){
  if(i===j)continue
  for(const time of [0,.05,.11,.18,.21,.27,.33,.39,.43]){
   const [x,y]=frame(seats,i,j,time/.43)
   expect(x>=32&&x<=1048).toBe(true)
   expect(seats.every(([cx,cy])=>x+32<=cx-115||x-32>=cx+115||y+3<=cy+58||y-92>=cy+118)).toBe(true)
  }
 }
})

it('缺少工具时工位提示不显示占位符或多余分隔，保留工牌与并行数，不绘制空位',async()=>{
 const render=(desk:OfficeDesk)=>renderToString(createSSRApp(OfficeFloor,{department:'',masked:false,desks:[desk],selected:desk.id,handoffs:[]}))
 const plain=await render({...idle,current:task})
 expect(plain).toContain('林悦')
 expect(plain).toContain('DF-1024')
 expect(plain).not.toContain('空位')
 expect(plain).not.toContain('—')
 expect(plain).not.toMatch(/ · (?:<|")/)
 const parallel=await render({...idle,current:task,parallel:[task]})
 expect(parallel).toContain('并行 1')
 expect(parallel).not.toContain(' · +1')
 const human=await render({...idle,current:{...task,mode:'human'},parallel:[task]})
 expect(human).toContain('Web')
 expect(human).toContain(' · 并行 1')
 expect(human).toContain('等待 0 · Web')
})

it('工作汇总按任务去重，零值可见，送验保留在明细',async()=>{
 const review={...task,id:'review',status:'pending_review',role:'review' as const}
 const desks=[{...idle,waiting:[review,{...review,id:'t2'}],queue:[task]}, {...other,queue:[task]}]
 const render=()=>renderToString(createSSRApp(OfficeFloor,{department:'',masked:false,desks,selected:idle.id,handoffs:[]}))
 const previous=locale.value
 try{
  locale.value='zh-CN'
  const zh=await render()
  const header=zh.slice(0,zh.indexOf('class="viewport"'))
  expect(header).not.toContain('待验收')
  expect(header).toMatch(/在办任务 <b[^>]*>3<\/b>/)
  expect(header).toMatch(/进行中 <b[^>]*>0<\/b>/)
  expect(header).toMatch(/阻塞 <b[^>]*>0<\/b>/)
  expect(header.match(/<button /g)).toHaveLength(5)
  expect(zh).toMatch(/排队任务 <b[^>]*>1<\/b>/)
  expect(zh).toContain('等待 2')
  expect(zh).toContain('排队 1')
  locale.value='en-US'
  const en=await render()
  expect(en).toMatch(/Queued tasks <b[^>]*>1<\/b>/)
  expect(en).toContain('Waiting 2')
  expect(en).toContain('Queued 1')
 }finally{locale.value=previous}
})

it('并行和阻塞按任务显示，验收不覆盖进行中的工牌，脱敏和回放关闭下钻',async()=>{
 const review={...task,id:'v',status:'pending_review',role:'review' as const}
 const blocked={...task,id:'b',blocked:true}
 const desks=[{...idle,current:task,parallel:[{...task,id:'p'}],waiting:[review,blocked]},
  {...other,current:task,waiting:[blocked]}]
 const render=(masked=false,historyMode=false)=>renderToString(createSSRApp(OfficeFloor,{department:'',desks,masked,historyMode}))
 const html=await render()
 expect(html).toMatch(/进行中 <b[^>]*>2<\/b>/)
 expect(html).toMatch(/阻塞 <b[^>]*>1<\/b>/)
 expect(html).toMatch(/<small[^>]*>进行中 2 · 阻塞 1<\/small>/)
 const busy=await renderToString(createSSRApp(OfficeFloor,{department:'',masked:false,desks:[{...idle,current:task,waiting:[review]}]}))
 expect(busy).toMatch(/<button[^>]*class="[^"]*\btyping\b[^"]*"[^>]*data-id="a"/)
 expect(busy).not.toMatch(/<small[^>]*>待验收/)
 for(const output of [await render(true),await render(false,true)]){
  expect(output.slice(0,output.indexOf('class="viewport"'))).not.toContain('<button')
 }
})
