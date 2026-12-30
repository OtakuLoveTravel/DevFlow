export interface OfficeTask {
 transfer?:'frozen'|'ready'|null
 id:string
 number:string
 title:string
 status:string
 priority:string
 role:'execute'|'review'
 position?:string|null
 mode?:string|null
 needs_claim?:boolean
 sessions?:OfficeSession[]
 execution?:{state:string}
 blocked:boolean
 updated_at:string
}
export interface OfficeTeam {id:string;name:string;role:string}
export interface OfficeDesk {
 leave?:string
 profile?:{gender?:'male'|'female'|null;role:string;active:boolean;teams:OfficeTeam[];position?:'owner'|'general'|'manager'|'lead'|'reception'}
 id:string
 name:string
 complete:boolean
 current:OfficeTask|null
 parallel?:OfficeTask[]
 queue:OfficeTask[]
 waiting:OfficeTask[]
}
export interface OfficeHandoff {
 id:string
 step_id?:string|null
 kind?:string
 recorded?:boolean
 version?:number
 from_id:string
 to_id:string
 task_id:string
 number:string
 at:string
}
export interface OfficeAgent {key:string;client?:string}
export interface OfficeSession {
 actor_id?:string;agent?:OfficeAgent
 client?:string; device_last_seen_at?:string
 session_alias:string; attempt_id:string; step_id:string; state:string; current:boolean
 occurred_at:string; received_at:string; summary:string
}
export interface OfficeNode {
 last_claim?:{actor_id:string;at:string;agent:OfficeAgent}
 can_coordinate?:boolean
 transfer?:'frozen'|'ready'|null
 project_id?:string
 job?:{root_id:string;node_id:string;name:string;concurrency:number;review:boolean}|null
 position:string|null; mode:string|null
 id:string; number:string; title:string; status:string; updated_at:string
 assignee_id:string|null; acceptor_id:string|null; needs_claim:boolean; blocked:boolean
 sessions:OfficeSession[]; next_actions:string[]
 next_steps?:{task_id:string;state:string;owner_id:string|null}[]
 received?:string[];missing?:string[];needs_review?:boolean
 steps:{
  id:string;action:string;actor_id:string;at:string;source:string
  agent?:OfficeAgent;previous_agent?:OfficeAgent;previous_assignee_id?:string;receiver_id?:string
  delivery_version?:number;after?:OfficeState;signal?:Omit<OfficeSession,"current">
 }[]
 deliveries:{id:string;version:number;from_id:string;at:string;recorded:boolean;decisions?:{actor_id:string;action:string;at:string}[]}[]
}
export interface OfficeSnapshot {
 viewer_id:string
 nodes:OfficeNode[]
 edges:{from_id:string;to_id:string}[]
 decisions:string[]
 cursor:string|null
 unassigned?:Pick<OfficeTask,'id'|'number'|'title'|'blocked'>[]
 as_of:string
 desks:OfficeDesk[]
 history_people?:Pick<OfficeDesk,'id'|'name'>[]
 handoffs:OfficeHandoff[]
}

// 旧快照可能把仅参与过交接、没有当前通讯录资料的人也列在 desks 中。
export function liveDesks(snapshot:OfficeSnapshot){
 return snapshot.desks.filter(d=>d.profile?.active===true)
}

// 任务署名可包含已离职成员，仅在历史回放时为他们还原工位。
export function officeNames(snapshot:OfficeSnapshot|null){
 const names=new Map<string,string>()
 for(const person of snapshot?.desks??[])names.set(person.id,person.name)
 for(const person of snapshot?.history_people??[])names.set(person.id,person.name)
 return names
}

// A new connection is a baseline. Never animate an initial or recovered history.
export function newHandoffs(previous:OfficeHandoff[]|null,current:OfficeHandoff[],after?:string):OfficeHandoff[] {
 if(previous===null)return []
 const known=new Set(previous.map(item=>item.id))
 return current.filter(item=>{
  if(item.recorded===false||after&&Date.parse(item.at)<=Date.parse(after))return false
  if(known.has(item.id))return false
  known.add(item.id)
  return true
 }).sort((a,b)=>Date.parse(a.at)-Date.parse(b.at))
}

interface OfficeState {
 status:string; executors:string[]; reviewers:string[]; blocked:boolean; priority:string
 dependency_blocked?:boolean;needs_claim?:boolean;paused_review?:boolean;created_at?:string;due_date?:string|null
}
export function historicalDesks(snapshot:OfficeSnapshot,eventId:string):OfficeDesk[]{
 const desks:OfficeDesk[]=Array.from(officeNames(snapshot),([id,name])=>({
  id,name,current:null,complete:false,parallel:[],waiting:[],queue:[]
 }))
 const byId=new Map(desks.map(d=>[d.id,d]))
 const events=snapshot.nodes.flatMap(n=>n.steps.map(step=>({step,n})))
  .sort((a,b)=>a.step.at.localeCompare(b.step.at)||a.step.id.localeCompare(b.step.id))
 const end=events.findIndex(e=>e.step.id===eventId)
 const history=events.slice(0,end+1)
 const latest=new Map(history.map(e=>[e.n.id,e]))
 const sessions=new Map<string,Map<string,{actor:string,session:OfficeSession}>>()
 const transfer=new Map<string,'ready'|'frozen'>()
 const stopped=new Set<string>()
 for(const {step,n} of history){
  const key=n.id
  if(step.after?.status!=='in_progress'||['receive_handoff','claim_codex_relay','flow_retry','flow_reset'].includes(step.action)){
   sessions.delete(key);transfer.delete(key);stopped.delete(key)
  }
  if(step.action==='save_handoff')transfer.set(key,'frozen')
  if(['confirm_handoff_stop','reserve_codex_successor','recover'].includes(step.action))transfer.set(key,'ready')
  if(['revoke_relay','execution_stopped','abort_handoff'].includes(step.action)){
   stopped.add(key)
   if(step.action==='abort_handoff')transfer.delete(key)
  }
  if(step.signal){
   const signal=step.signal
   const group=sessions.get(key)??new Map<string,{actor:string,session:OfficeSession}>()
   if(group.size&&group.values().next().value?.session.attempt_id!==signal.attempt_id)group.clear()
   group.set(JSON.stringify([step.actor_id,signal.session_alias,signal.step_id]),{actor:step.actor_id,session:{...signal,current:true}})
   sessions.set(key,group)
   if(signal.state==='running')stopped.delete(key)
  }
 }
 const priorities:Record<string,number>={urgent:0,high:1,normal:2,low:3}
 const sorted=[...latest.values()].sort((a,b)=>{
  const x=a.step.after,y=b.step.after
  if(!x||!y)return Number(!x)-Number(!y)
  return (priorities[x.priority]??4)-(priorities[y.priority]??4)||
   (x.due_date||'9999').localeCompare(y.due_date||'9999')||
   (x.created_at||'').localeCompare(y.created_at||'')||a.n.id.localeCompare(b.n.id)
 })
 // Only replay recorded public roles. A missing event cannot establish an idle desk.
 for(const {n,step} of sorted){
  const state=step.after
  if(!state||['accepted','cancelled','draft'].includes(state.status))continue
  const review=state.status==='pending_review'||state.paused_review
  const roles=new Map<string,'execute'|'review'>()
  for(const id of state.executors)roles.set(id,'execute')
  if(review)for(const id of state.reviewers)if(!roles.has(id)||id===state.reviewers[0])roles.set(id,'review')
  for(const [id,role] of roles){
   const desk=byId.get(id)
   if(!desk)continue
   const item:OfficeTask={id:n.id,title:n.title,number:n.number,updated_at:step.at,role,
    status:state.status,blocked:state.blocked||!!state.dependency_blocked,priority:state.priority,needs_claim:state.needs_claim}
   const sessionGroup=sessions.get(n.id)
   if(sessionGroup&&state.status==='in_progress'){
    item.sessions=Array.from(sessionGroup.values()).reverse().filter(entry=>entry.actor===id).map(entry=>entry.session)
   }
   item.transfer=transfer.get(n.id)
   if(stopped.has(n.id)||item.transfer||review||item.blocked||item.needs_claim||state.status==='paused'||
      (item.sessions?.length&&!item.sessions.some(s=>s.state==='running')))desk.waiting.push(item)
   else if(state.status==='in_progress'){
    if(desk.current)desk.parallel!.push(item)
    else desk.current=item
   }else desk.queue.push(item)
  }
 }
 return desks
}

// 只切换展示焦点，不改业务优先级、执行权和待办顺序。
export function focusRunningSession(desk:OfficeDesk):OfficeDesk{
 if(!desk.current||!desk.parallel?.length)return desk
 const tasks=[desk.current,...desk.parallel]
 const last=(item:OfficeTask)=>Math.max(0,...(item.sessions??[])
  .filter(s=>s.current&&s.state==='running').map(s=>Date.parse(s.received_at)||0))
 const focus=tasks.reduce((best,next)=>last(next)>last(best)?next:best)
 if(focus===desk.current)return desk
 return {...desk,current:focus,parallel:tasks.filter(item=>item!==focus)}
}

export const officeControlActions:Record<string,string>={
 execution_remind:'催办',execution_materials:'请求补材料',execution_stop:'请求停止',execution_takeover:'请求人工接管',
 execution_stopped:'已确认停机',execution_retry:'请求重试',flow_retry:'批准重试',flow_reset:'人工复核恢复',
 flow_return:'退回前置成果',recover:'人工恢复交接',abort_handoff:'终止交接'
}


export function unknownSignal(node:OfficeNode){
 return node.status==='in_progress'&&node.sessions.some(s=>s.current&&s.state==='unknown')
}

export function decisionSince(node:OfficeNode){
 if(node.transfer)return [...node.steps].reverse().find(s=>s.action==='save_handoff')?.at
 if(node.status==='pending_review')return [...node.steps].reverse().find(s=>s.action==='submit')?.at
 if(node.blocked){
  let since:string|undefined
  for(const s of node.steps){
   if(!s.after)continue
   if(s.after.blocked||s.after.dependency_blocked||s.after.status==='paused')since??=s.at
   else since=undefined
  }
  return since
 }
 if(node.needs_claim)return [...node.steps].reverse().find(s=>s.action==='publish'||s.action==='reassign')?.at
 if(unknownSignal(node))return node.sessions.filter(s=>s.current&&s.state==='unknown').map(s=>s.occurred_at).sort()[0]
}

export function decisionQueue(data:OfficeSnapshot){
 const ids=new Set(data.decisions)
 const nodes=new Map(data.nodes.map(n=>[n.id,n]))
 return data.nodes.filter(n=>ids.has(n.id)||unknownSignal(n)).map(n=>({
  node:n,since:decisionSince(n),affected:n.next_actions.filter(id=>{
   const child=nodes.get(id)
   return child&&child.blocked&&!['accepted','cancelled'].includes(child.status)
  }).length
 })).sort((a,b)=>b.affected-a.affected||Number(b.node.blocked)-Number(a.node.blocked)||
  (a.since||a.node.updated_at).localeCompare(b.since||b.node.updated_at))
}
