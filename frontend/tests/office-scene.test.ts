import {describe, it, expect} from 'vitest'
import {createSSRApp, h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import OfficeScene from '../src/components/OfficeScene.vue'
import {deskState, deliveryQueue, deliveryFrame, pathPoint} from '../src/officeMotion'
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
 it('桌右递交一次，原路空手回座，多行及窄屏均不越过桌面',()=>{
  for(const [dx,dy] of [[260,0],[0,-280],[-260,280]]){
   const frame=(progress:number)=>deliveryFrame(dx,dy,progress)
   expect(frame(0)).toMatchObject({x:0,y:0,carrying:true,walking:false})
   expect(frame(.46)).toMatchObject({x:dx+48,y:dy,carrying:true,receiving:true})
   expect(frame(.54)).toMatchObject({x:dx+48,y:dy,carrying:false,receiving:true})
   expect(frame(1)).toMatchObject({x:0,y:0,carrying:false,walking:false})
   for(let i=0;i<=100;i++){
    const {x,y}=frame(i/100)
    expect(y===70||x===48||x===dx+48||(y===0&&x>=0&&x<=48)).toBe(true)
   }
  }
 })
 it('静态渲染保留键盘按钮、姓名、选中状态、任务与计数，切换语言不翻译业务内容',async()=>{
  const render=()=>renderToString(createSSRApp({render:()=>h(OfficeScene,{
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

it('沿用设计图的五座房间和原型画布，不把多余座位当作员工',async()=>{
 const desks=Array.from({length:6},(_,i)=>({...idle,id:String(i)}))
 const html=await renderToString(createSSRApp({render:()=>h(OfficeScene,{desks,selected:'0',handoffs:[]})}))
 expect(html.match(/viewBox="0 0 1080 542"/g)).toHaveLength(2)
 expect(html.match(/class="of-seat"/g)).toHaveLength(6)
 expect(html).toContain('translate(715 410)')
 expect(html).toContain('translate(171 164)')
})

it('设计图两排共用通道，递交后空手返回，文件停在接收方桌面',async()=>{
 const {roomFrame}=await import('../src/officeMotion')
 const {seats}=await import('../src/officeArt')
 for(const origin of seats)for(const target of seats){
  if(origin===target)continue
  expect(roomFrame(origin,target,0).x).toBe(origin[0])
  expect(roomFrame(origin,target,1).x).toBe(origin[0])
  expect(roomFrame(origin,target,.5).hand).toBe(true)
  expect(roomFrame(origin,target,1).paperX).toBeCloseTo(target[0]-34)
 }
})

it('跨房间递送，送达后文件留在目标房间，小人回到原座',async()=>{
 const {tripFrame}=await import('../src/officeMotion')
 const {seats}=await import('../src/officeArt')
 expect(tripFrame(seats,0,6,0).room).toBe(0)
 expect(tripFrame(seats,0,6,.5)).toMatchObject({room:1,hand:true,paperRoom:1})
 expect(tripFrame(seats,0,6,1)).toMatchObject({room:0,paperRoom:1,x:seats[0][0],paperX:seats[1][0]-34})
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
 const render=(item:OfficeTask)=>renderToString(createSSRApp({render:()=>h(OfficeScene,{
  desks:[{...idle,waiting:[item]}],handoffs:[],selected:'a'
 })}))
 expect(await render({...task,transfer:'ready'})).toContain('待接力')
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

import {roomFrame,tripFrame} from '../src/officeMotion'
import {seats} from '../src/officeArt'

// 选中框包含完整两行工牌。预留发髻、耳机、手臂摆动、鞋尖和文件的边界。
function checkWalk(frame:ReturnType<typeof roomFrame>){
 const {x,y,paperX,paperY}=frame
 if(![x,y,paperX,paperY].every(Number.isFinite))throw new Error('invalid motion frame')
 for(const [cx,cy] of seats){
  const overlap=(left:number,top:number,right:number,bottom:number)=>
    left<cx+115&&right>cx-115&&top<cy+118&&bottom>cy+58
  if(overlap(x-32,y-92,x+32,y+3)||overlap(paperX-17,paperY-15,paperX+17,paperY+13)){
    throw new Error(JSON.stringify({frame,cx,cy}))
  }
 }
 if(x<32||x>1048||paperX<17||paperX>1063)throw new Error('outside room: '+JSON.stringify(frame))
}
it('所有桌间、公共收件位和跨房间路线在移动、送达、回座时始终不遮挡固定工牌',()=>{
 for(const [i,start] of seats.entries()){
  for(const [j,end] of [...seats,[968,410]].entries()){
   for(let frame=0;frame<=440;frame++){
    if(i!==j)checkWalk(roomFrame(start,end,frame/440))
    if(j<5)checkWalk(tripFrame(seats,i,j+5,frame/440))
   }
   if(i!==j){
    expect(roomFrame(start,end,.5)).toMatchObject({walking:false,hand:true})
    expect(roomFrame(start,end,1).paperX).toBeCloseTo(end[0]-34)
   }
  }
 }
})
it('两人同时送达下排时各用一侧过道，工牌保持位置且显示在小人之后的绘制层',async()=>{
 const desks=seats.map((_,i)=>({...idle,id:String(i)}))
 const transfers=[{...event,from_id:'0',to_id:'4'},{...event,id:'2',from_id:'1',to_id:'2'}]
 const q=deliveryQueue()
 q.sync(desks,transfers)
 const group=q.takeFree([])
 expect(group).toHaveLength(2)
 for(const time of [.18,.24,.43,.5,.63,.77,.9]){
  const frames=group.map(t=>tripFrame(seats,Number(t.from_id),Number(t.to_id),time))
  frames.forEach(checkWalk)
  expect(frames[0].x).not.toEqual(frames[1].x)
 }
 const html=await renderToString(createSSRApp(OfficeScene,{desks,selected:'1',handoffs:transfers}))
 expect(html).toContain('class="of-badges"')
 expect(html.split('class="of-badges"')[1]).toContain('translate(540 164)')
 expect(html).not.toContain('translate(0 -211)')
})


it('离线演示沿用相同的座位和过道，递交前后均不碰工牌',()=>{
 const source=officeDemo('zh-CN')
 const script=source.slice(source.indexOf('function route('),source.indexOf('const duration='))
 const frame=new Function('seats','i','j','t',script+';return position(route(i,j),t)')
 for(const [i,from] of seats.entries())for(const [j,to] of seats.entries()){
  if(i===j)continue
  for(const time of [0,.05,.11,.18,.21,.27,.33,.39,.43]){
   const [x,y]=frame(seats,i,j,time/.43)
   const actual=roomFrame(from,to,time)
   expect(x).toBeCloseTo(actual.x)
   expect(y-actual.y).toBeGreaterThanOrEqual(-1e-8)
   expect(y-actual.y).toBeLessThanOrEqual(9.00001)
  }
 }
})

it('缺少工具时桌前和选中横条不显示占位符或多余分隔，保留工牌与并行数，不绘制空位',async()=>{
 const render=(desk:OfficeDesk)=>renderToString(createSSRApp(OfficeScene,{desks:[desk],selected:desk.id,handoffs:[]}))
 const plain=await render({...idle,current:task})
 expect(plain).toContain('林悦')
 expect(plain).toContain('DF-1024')
 expect(plain).not.toContain('空位')
 expect(plain).not.toContain('—')
 expect(plain).not.toMatch(/ · (?:<|")/)
 const parallel=await render({...idle,current:task,parallel:[task]})
 expect(parallel).toContain('+1 并行')
 expect(parallel).not.toContain(' · +1')
 const human=await render({...idle,current:{...task,mode:'human'},parallel:[task]})
 expect(human).toContain('Web')
 expect(human).toContain(' · +1 并行')
 expect(human).toContain('等待 0 项 · Web')
})

it('工作汇总按工位计数，焦点横条和排队按任务计数',async()=>{
 const desks=[{...idle,waiting:[task,{...task,id:'t2'}]}, {...other,queue:[task]}]
 const render=()=>renderToString(createSSRApp(OfficeScene,{desks,selected:idle.id,handoffs:[]}))
 const previous=locale.value
 try{
  locale.value='zh-CN'
  const zh=await render()
  expect(zh).toContain('等待或异常 1 工位')
  expect(zh).toContain('等待 2 项')
  expect(zh).toContain('排队 1 项')
  locale.value='en-US'
  const en=await render()
  expect(en).toContain('Waiting or unavailable 1 desk')
  expect(en).toContain('Waiting 2 tasks')
  expect(en).toContain('Queued 1 task')
 }finally{locale.value=previous}
})
