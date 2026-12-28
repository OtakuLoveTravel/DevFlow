import type {OfficeAgent, OfficeDesk, OfficeHandoff, OfficeNode, OfficeSession, OfficeSnapshot} from './office'
import {officeControlActions} from './office'
import {statusLabel} from './domain'
import {tr} from './execution05'
import {locale,t} from './i18n'

export type OfficeList = 'people'|'open'|'running'|'blocked'|'queued'|'review'|'claim'|'transfer'|'closed'
export function listLabel(key:OfficeList) {
 return {
  people:tr('成员','People'),open:tr('在办任务','Open tasks'),running:t('进行中'),
  blocked:t('阻塞'),queued:tr('排队任务','Queued tasks'),review:t('待验收'),
  claim:t('待认领'),transfer:tr('交接中','Handoffs'),closed:tr('已结束','Closed')
 }[key]
}

// 工位是人的视角。列表、总数和筛选都使用同一组去重后的任务编号。
export function workIndex(desks:OfficeDesk[],unassigned:OfficeSnapshot['unassigned']=[]) {
 const lists={
  open:new Set<string>(),running:new Set<string>(),blocked:new Set<string>(),queued:new Set<string>(),
  review:new Set<string>(),claim:new Set<string>(),transfer:new Set<string>()
 }
 for(const desk of desks) {
  const active=desk.current?[desk.current,...desk.parallel??[]]:[]
  for(const item of active)lists.running.add(item.id)
  for(const item of desk.queue)lists.queued.add(item.id)
  for(const item of [...active,...desk.queue,...desk.waiting]){
   lists.open.add(item.id)
   if(item.blocked)lists.blocked.add(item.id)
   if(item.status==='pending_review')lists.review.add(item.id)
   if(item.needs_claim)lists.claim.add(item.id)
   if(item.transfer)lists.transfer.add(item.id)
  }
 }
 for(const item of unassigned) {
  lists.open.add(item.id)
  lists.claim.add(item.id)
  if(item.blocked)lists.blocked.add(item.id)
 }
 return lists
}
export type WorkIndex=ReturnType<typeof workIndex>

const clients:Record<string,string>={codex:'Codex',claude:'Claude Desktop',cursor:'Cursor',codebuddy:'CodeBuddy CLI','codebuddy-ide':'CodeBuddy IDE'}
export function clientName(id?:string){
 return id&&Object.hasOwn(clients,id)?clients[id]:'Agent'
}
export function agentName(agent:OfficeAgent){
 return clientName(agent.client)+' · '+agent.key.slice(0,6).toUpperCase()
}

export function matches(query:string,fields:(string|null|undefined)[]){
 const source=fields.filter(Boolean).join(' ').toLowerCase()
 return query.trim().toLowerCase().split(/\s+/).every(token=>source.includes(token))
}
export function taskMatches(node:OfficeNode,query:string,people:string[],project?:string){
 if(!query.trim())return true
 return matches(query,[node.number,node.title,project,node.position,...people,
  node.last_claim&&agentName(node.last_claim.agent),
  ...node.sessions.flatMap(s=>[s.session_alias,s.step_id,s.client,s.agent&&agentName(s.agent)]),
  ...node.steps.flatMap(s=>[s.agent&&agentName(s.agent),s.previous_agent&&agentName(s.previous_agent)])])
}

// 成员下钻和任务检索共用参与人记录。旧交付中缺失的接收人不能用今天的分工补齐。
export function taskMembers(snapshot:OfficeSnapshot){
 const result=new Map<string,Set<string>>()
 for(const node of snapshot.nodes){
  const ids=new Set<string>()
  function add(id?:string|null){if(id&&id!=='@inbox')ids.add(id)}
  add(node.assignee_id)
  add(node.acceptor_id)
  add(node.last_claim?.actor_id)
  for(const d of node.deliveries)add(d.from_id)
  for(const session of node.sessions)add(session.actor_id)
  for(const step of node.steps){
   add(step.actor_id)
   add(step.previous_assignee_id)
   add(step.receiver_id)
   step.after?.executors?.forEach(add)
  }
  result.set(node.id,ids)
 }
 for(const h of snapshot.handoffs??[]){
  const ids=result.get(h.task_id)
  if(h.from_id!=='@inbox')ids?.add(h.from_id)
  if(h.recorded!==false&&h.to_id!=='@inbox')ids?.add(h.to_id)
 }
 return result
}
export function memberTasks(snapshot:OfficeSnapshot,desk:OfficeDesk) {
 return relatedTasks(snapshot,[desk])
}
export function relatedTasks(snapshot:OfficeSnapshot,desks:OfficeDesk[],participants=taskMembers(snapshot)){
 const members=new Set(desks.map(d=>d.id))
 const ids=workIndex(desks).open
 return snapshot.nodes.filter(n=>ids.has(n.id)||[...participants.get(n.id)??[]].some(id=>members.has(id)))
}

export interface AgentWork {
 node:OfficeNode;at:string;claimed?:string;sessions:OfficeSession[]
}
export interface AgentGroup {key:string;name:string;tasks:AgentWork[]}
export function agentGroups(desk:OfficeDesk,nodes:OfficeNode[]):AgentGroup[]{
 const groups=new Map<string,AgentGroup>()
 for(const node of nodes){
  const records=new Map<string,AgentWork>()
  function add(key:string,name:string,at:string){
   let work=records.get(key)
   if(!work){
    work={node,at,sessions:[]}
    records.set(key,work)
    if(!groups.has(key))groups.set(key,{key,name,tasks:[]})
    groups.get(key)!.tasks.push(work)
   }
   if(at>work.at)work.at=at
   return work
  }
  const claim=node.last_claim
  if(claim?.actor_id===desk.id)add(claim.agent.key,agentName(claim.agent),claim.at).claimed=claim.at
  for(const s of node.steps){
   if(s.actor_id===desk.id&&s.agent&&['claim','start','progress','submit','session_signal','receive_handoff','claim_codex_relay'].includes(s.action)){
    add(s.agent.key,agentName(s.agent),s.at)
   }
  }
  // 旧快照只在步骤中标明上报人。不能把整张任务的会话归给当前执行人或验收人。
  for(const s of node.sessions){
   const owner=s.actor_id??node.steps.find(e=>e.signal?.attempt_id===s.attempt_id&&e.signal.session_alias===s.session_alias)?.actor_id
   if(owner!==desk.id)continue
   const key=s.agent?.key??JSON.stringify([node.id,s.attempt_id,s.session_alias])
   const name=s.agent?agentName(s.agent):[clientName(s.client),s.session_alias].join(' · ')
   const work=add(key,name,s.received_at)
   const idx=work.sessions.findIndex(x=>x.attempt_id===s.attempt_id&&x.session_alias===s.session_alias)
   if(idx<0)work.sessions.push(s)
   else if(s.received_at>work.sessions[idx].received_at)work.sessions[idx]=s
  }
 }
 for(const group of groups.values())group.tasks.sort((a,b)=>b.at.localeCompare(a.at))
 return [...groups.values()].sort((a,b)=>b.tasks[0].at.localeCompare(a.tasks[0].at))
}

interface Participant {id?:string;name?:string;agent?:OfficeAgent;tool?:string}
export interface FlowEntry {
 id:string;node:OfficeNode;at:string;action:string;version?:number;deliveryId?:string
 from:Participant;to?:Participant;operator?:Participant;signal?:OfficeNode['steps'][number]['signal']
}
export function inFlow(row:FlowEntry,transfersOnly:boolean,memberId?:string){
 if(transfersOnly&&!row.to)return false
 return !memberId||[row.from,row.to,row.operator].some(p=>p?.id===memberId)
}
export function taskTrail(node:OfficeNode,handoffs:OfficeHandoff[]):FlowEntry[]{
 const routes=new Map(handoffs.filter(h=>h.step_id).map(h=>[h.step_id,h]))
 const deliveries=new Map(node.deliveries.map(v=>[v.version,v.id]))
 const submissions=new Map(handoffs.filter(h=>h.version&&(h.kind??'submit')==='submit').map(h=>[h.version,h]))
 const recorded=new Set<string>()
 function recipient(h:OfficeHandoff){
  return h.recorded===false?{name:t('历史接收人未知')}:{id:h.to_id}
 }
 const claim=node.last_claim
 let claimedInRelay=false
 const entries:FlowEntry[]=node.steps.map(s=>{
  const route=routes.get(s.id)??(s.action==='submit'&&s.delivery_version?submissions.get(s.delivery_version):undefined)
  if(route)recorded.add(route.id)
  const version=s.delivery_version??route?.version
  let from:Participant={id:s.actor_id}
  let operator:Participant|undefined
  if(s.source==='agent'){
   if(s.agent)from.agent=s.agent
   else from.tool=clientName(s.signal?.client)
  }
  let to:Participant|undefined=route?recipient(route):undefined
  if(s.action==='reassign'){
   if(s.receiver_id)to={id:s.receiver_id}
   if(s.previous_assignee_id){
    operator=from
    from={id:s.previous_assignee_id}
   }
  }
  if(s.action==='claim'){
   to=from
   from={id:'@inbox'}
  }
  if(s.action==='start'&&s.source==='agent'){
   to={...from}
   from={id:s.actor_id}
  }
  if(s.action==='submit'&&!route){
   const versionRecord=node.deliveries.find(v=>v.version===version)
   if(!versionRecord?.recorded)to={name:t('历史接收人未知')}
  }
  if(s.action==='receive_handoff'){
   to={...from}
   from.agent=s.previous_agent
   from.tool=s.previous_agent?undefined:tr('原 Agent 未记录','Previous agent unknown')
   if(!to.agent)to.tool=tr('接手 Agent 未记录','Receiving agent unknown')
   if(claim&&s.agent?.key===claim.agent.key&&s.actor_id===claim.actor_id&&claim.at<=s.at)claimedInRelay=true
  }
  return {node,from,to,operator,id:s.id,at:s.at,action:s.action,version,signal:s.signal,
   deliveryId:version?deliveries.get(version):undefined}
 })
 if(claim&&!claimedInRelay)entries.push({node,id:'claim-'+node.id,action:'agent_claim',at:claim.at,
  from:{id:claim.actor_id},to:{id:claim.actor_id,agent:claim.agent}})
 for(const h of handoffs){
  if(recorded.has(h.id))continue
  entries.push({node,id:h.id,at:h.at,action:h.kind??'submit',from:{id:h.from_id},to:recipient(h),
   version:h.version,deliveryId:h.version?deliveries.get(h.version):undefined})
 }
 const submitted=new Set(entries.filter(e=>e.action==='submit').map(e=>e.deliveryId))
 for(const v of node.deliveries){
  if(!submitted.has(v.id))entries.push({node,id:v.id,at:v.at,action:'submit',from:{id:v.from_id},
   to:v.recorded?undefined:{name:t('历史接收人未知')},version:v.version,deliveryId:v.id})
 }
 return entries.sort((a,b)=>a.at.localeCompare(b.at)||a.id.localeCompare(b.id))
}

export const officeActions:Record<string,string>={...officeControlActions,agent_claim:'Agent 领取',session_signal:'会话上报',claim:'认领',set_owners:'负责人',publish:'分派',reassign:'改派',start:'开始',submit:'提交验收',reject:'退回',accept:'验收通过',return_accepted:'验收后退回',progress:'更新进度',pause:'暂停',resume:'继续',cancel:'终止',dispatch_test:'派发测试工单',record_test:'登记测试',authorize_relay:'授权自动接力',claim_codex_relay:'自动领取',reserve_codex_successor:'申请启动后继会话',revoke_relay:'撤销接力',save_handoff:'保存交接',confirm_handoff_stop:'确认停机',receive_handoff:'接力领取',release:'上线'}
export const signalLabels:Record<string,string>={
 running:'运行中',waiting:'等待中',unknown:'信号未知',stopping:'停止中',stopped:'已停止',succeeded:'成功',failed:'失败',starting:'启动中'
}
export function workStatus(n:OfficeNode){
 if(n.needs_review)return tr('交付待复核','Recheck delivery')
 if(n.transfer)return t(n.transfer==='ready'?'已停机，等待接力':'交接冻结，等待停机')
 if(n.blocked)return t('阻塞')+(n.status==='paused'?' · '+statusLabel(n.status):'')
 if(n.needs_claim)return t('待认领')
 return statusLabel(n.status)
}
export function officeTime(at:string,seconds=false){
 return new Date(at).toLocaleString(locale.value,{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:seconds?'2-digit':undefined,timeZone:'Asia/Shanghai'})
}
