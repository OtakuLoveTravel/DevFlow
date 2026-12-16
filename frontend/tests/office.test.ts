import {it,expect} from 'vitest'
import {newHandoffs,type OfficeHandoff} from '../src/office'
const event=(id:string,at='2026-12-16T10:00:00Z'):OfficeHandoff=>({id,at,from_id:'a',to_id:'b',task_id:'t',number:'DF-1'})
it('首次加载和恢复连接不重放历史，同一交付只送一次',()=>{
 const old=event('1')
 expect(newHandoffs(null,[old])).toEqual([])
 const next=event('2','2026-12-16T10:01:00Z')
 expect(newHandoffs([old],[next,next,old])).toEqual([next])
 expect(newHandoffs([old,next],[next])).toEqual([])
 expect(newHandoffs([], [next])).toEqual([next])
})
it('新增交付按发生时间播放，不修改快照',()=>{
 const a=event('a'),b=event('b','2026-12-16T10:02:00Z')
 const source=[b,a]
 expect(newHandoffs([],source)).toEqual([a,b])
 expect(source).toEqual([b,a])
})
it('授权新增的历史记录不会播放',()=>{
 const previous='2026-12-16T10:01:00Z'
 const next=event('2','2026-12-16T10:01:01Z')
 expect(newHandoffs([], [event('1'),next],previous)).toEqual([next])
})

import {historicalDesks,type OfficeSnapshot} from '../src/office'
it('回看只使用当时已记录的分工和状态，不沿用当前队列或会话',()=>{
 const state={status:'todo',executors:['a'],reviewers:['b'],blocked:false,priority:'high'}
 const snap={desks:['a','b'].map(id=>({id,name:id,queue:[{id:'future'}],complete:true})),
 nodes:[{id:'1',title:'旧任务',number:'DF-1',steps:[
  {id:'p',at:'2026-12-16T01:00:00Z',after:state},
  {id:'s',at:'2026-12-16T01:01:00Z',after:{...state,status:'in_progress'}},
  {id:'d',at:'2026-12-16T01:02:00Z',after:{...state,status:'pending_review'}}
 ]}]} as unknown as OfficeSnapshot
 const queue=historicalDesks(snap,'p')
 expect(queue[0].queue.map(t=>t.id)).toEqual(['1'])
 expect(historicalDesks(snap,'s')[0].current?.id).toBe('1')
 expect(historicalDesks(snap,'d')[1].waiting[0].role).toBe('review')
 expect(historicalDesks(snap,'d')[0].current).toBeNull()
 expect(queue[0].complete).toBe(false)
 expect(snap.desks[0].queue[0].id).toBe('future')
})

it('接力回看按步骤恢复当时的会话，停止后不再打字',()=>{
 const after={status:'in_progress',executors:['a'],reviewers:['b'],blocked:false,priority:'normal'}
 const steps=['running','stopped','running'].map((state,i)=>({
  id:String(i),actor_id:'a',after,at:'2026-12-16T01:00:0'+i+'Z',signal:{state,session_alias:i===2?'B':'A'}
 }))
 const snap={desks:[{id:'a',name:'研发'}],nodes:[{id:'t',steps}]} as unknown as OfficeSnapshot
 expect(historicalDesks(snap,'0')[0].current?.sessions?.[0].session_alias).toBe('A')
 expect(historicalDesks(snap,'1')[0].current).toBeNull()
 expect(historicalDesks(snap,'2')[0].current?.sessions?.[0].session_alias).toBe('B')
})

import {focusRunningSession,type OfficeDesk} from '../src/office'
it('并行执行时优先展示有最新运行信号的工作，不修改原顺序和队列',()=>{
 const d={current:{id:'manual'},parallel:[{id:'agent',sessions:[{state:'running',current:true,received_at:'2026-12-16T02:00:00Z'}]}],queue:[{id:'later'}]} as unknown as OfficeDesk
 const focused=focusRunningSession(d)
 expect(focused.current?.id).toBe('agent')
 expect(focused.parallel?.[0].id).toBe('manual')
 expect(focused.queue).toBe(d.queue)
 expect(d.current?.id).toBe('manual')
 d.parallel![0].sessions![0].state='unknown'
 expect(focusRunningSession(d)).toBe(d)
})

it('回放交接期间工位等待，领取后恢复工作',()=>{
 const after={status:'in_progress',executors:['a'],reviewers:[],blocked:false,priority:'normal'}
 const steps=['save_handoff','confirm_handoff_stop','receive_handoff'].map((action,i)=>({
  action,actor_id:'a',after,id:String(i),at:String(i)
 }))
 const snap={desks:[{id:'a',name:'A'}],nodes:[{id:'t',steps}]} as unknown as OfficeSnapshot
 expect(historicalDesks(snap,'0')[0].waiting[0].transfer).toBe('frozen')
 expect(historicalDesks(snap,'1')[0].waiting[0].transfer).toBe('ready')
 expect(historicalDesks(snap,'2')[0].current?.id).toBe('t')
})

it('回放按当时的优先级和到期日排队，阻塞、待认领和暂停验收不计入队列',()=>{
 const after={status:'todo',executors:['a'],reviewers:['b'],blocked:false,priority:'normal'}
 const nodes=[{due_date:'2026-12-31'},{due_date:'2026-12-17'},{priority:'urgent'},
    {dependency_blocked:true},{needs_claim:true},{status:'paused',paused_review:true}].map((state,i)=>({
   id:String(i),steps:[{id:String(i),at:String(i),after:{...after,...state}}]
 }))
 const desks=historicalDesks({desks:[{id:'a'},{id:'b'}],nodes} as unknown as OfficeSnapshot,'5')
 expect(desks[0].queue.map(t=>t.id)).toEqual(['2','1','0'])
 expect(desks[0].waiting.map(t=>t.id)).toEqual(['3','4','5'])
 expect(desks[1].waiting[0].role).toBe('review')
})
it('辅助会话等待不会覆盖并行中的主会话，换尝试后旧信号失效',()=>{
 const after={status:'in_progress',executors:['a'],reviewers:[],blocked:false,priority:'normal'}
 const steps=['running','waiting','waiting'].map((state,i)=>({id:String(i),at:String(i),after,actor_id:'a',
   signal:{state,session_alias:i===1?'B':'A',attempt_id:i===2?'new':'old',step_id:'audit'}}))
 const snap={desks:[{id:'a'}],nodes:[{id:'t',steps}]} as unknown as OfficeSnapshot
 expect(historicalDesks(snap,'1')[0].current?.sessions).toHaveLength(2)
 expect(historicalDesks(snap,'2')[0].waiting[0].sessions).toHaveLength(1)
})
