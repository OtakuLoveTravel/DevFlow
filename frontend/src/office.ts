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
 profile?:{role:string;active:boolean;teams:OfficeTeam[];position?:'owner'|'general'|'manager'|'lead'|'reception'}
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
export interface OfficeSession {
 client?:string; device_last_seen_at?:string
 session_alias:string; attempt_id:string; step_id:string; state:string; current:boolean
 occurred_at:string; received_at:string; summary:string
}
export interface OfficeNode {
 transfer?:'frozen'|'ready'|null
 project_id?:string
 job?:{root_id:string;node_id:string;name:string;concurrency:number;review:boolean}|null
 position:string|null; mode:string|null
 id:string; number:string; title:string; status:string; updated_at:string
 assignee_id:string|null; acceptor_id:string|null; needs_claim:boolean; blocked:boolean
 sessions:OfficeSession[]; next_actions:string[]
 steps:{after?:OfficeState;signal?:Omit<OfficeSession,"current">;id:string;action:string;actor_id:string;at:string;source:string}[]
 deliveries:{id:string;version:number;from_id:string;at:string;recorded:boolean}[]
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
 handoffs:OfficeHandoff[]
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
}
export function historicalDesks(snapshot:OfficeSnapshot,eventId:string):OfficeDesk[]{
 const desks:OfficeDesk[]=snapshot.desks.map(({id,name})=>({
  id,name,current:null,complete:false,parallel:[],waiting:[],queue:[]
 }))
 const byId=new Map(desks.map(d=>[d.id,d]))
 const events=snapshot.nodes.flatMap(n=>n.steps.map(step=>({step,n})))
  .sort((a,b)=>a.step.at.localeCompare(b.step.at)||a.step.id.localeCompare(b.step.id))
 const end=events.findIndex(e=>e.step.id===eventId)
 const latest=new Map(events.slice(0,end+1).map(e=>[e.n.id,e]))
 // Only replay recorded public roles. A missing event cannot establish an idle desk.
 for(const {n,step} of latest.values()){
  const state=step.after
  if(!state||['accepted','cancelled','draft'].includes(state.status))continue
  const review=state.status==='pending_review'
  const roles=new Map<string,'execute'|'review'>()
  for(const id of state.executors)roles.set(id,'execute')
  if(review)for(const id of state.reviewers)if(!roles.has(id)||id===state.reviewers[0])roles.set(id,'review')
  for(const [id,role] of roles){
   const desk=byId.get(id)
   if(!desk)continue
   const item:OfficeTask={id:n.id,title:n.title,number:n.number,updated_at:step.at,role,
    status:state.status,blocked:state.blocked,priority:state.priority}
   if(step.signal&&step.actor_id===id&&state.status==='in_progress'){
    item.sessions=[{...step.signal,current:true}]
   }
   if(step.actor_id===id){
    if(step.action==='save_handoff')item.transfer='frozen'
    if(step.action==='confirm_handoff_stop'||step.action==='reserve_codex_successor')item.transfer='ready'
   }
   if((step.action==='revoke_relay'&&step.actor_id===id)||item.transfer||review||state.blocked||state.status==='paused'||item.sessions?.some(s=>s.state!=='running'))desk.waiting.push(item)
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
