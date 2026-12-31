import { t as tr, locale } from './i18n'
import {businessDate,fmtDate, isOverdue, statisticalTasks, weekStartDate, type Row} from './domain'

export type View = 'mine' | 'owned' | 'review' | 'project' | 'team' | 'organization'
export function scopeFor(user:Row, projects:Row[], teams:Row[]) {
  const admin=user.role==='admin'
  const organization=admin || user.role==='viewer'
  const visible=new Set(projects.filter(p=>p.status!=='paused').map(p=>p.id))
  const managed=new Set(projects.filter(p=>visible.has(p.id)).filter(p=>organization || p.manager_ids?.includes(user.id) ||
    user.managed_project_ids?.includes(p.id) || p.members?.some((m:Row)=>m.user_id===user.id && m.role==='manager')).map(p=>p.id))
  const groups=new Set(teams.filter(t=>organization || t.manager_id===user.id || user.managed_team_ids?.includes(t.id) ||
    t.members?.some((m:Row)=>m.user_id===user.id && m.role==='manager')).map(t=>t.id))
  const views:{id:View;label:string}[]=[
    {id:'mine',label:tr('我的工作')}, {id:'owned',label:tr('我提出或负责')}, {id:'review',label:tr('我验收')}
  ]
  if(managed.size) views.push({id:'project',label:tr('项目进展')})
  if(groups.size) views.push({id:'team',label:tr('团队任务')})
  if(organization) views.push({id:'organization',label:tr('组织概览')})
  return {id:user.id, visible, managed, groups, admin, organization, views}
}
export const isOpen=(t:Row)=>['todo','in_progress','pending_review'].includes(t.status)
export const executes=(t:Row,id:string)=>t.assignee_id===id || !!t.collaborator_ids?.includes(id)
export const reviews=(t:Row,id:string)=>!t.recorded_by_self&&(t.acceptor_id===id || !!t.owner_ids?.includes(id)) &&
  (t.status!=='pending_review'||!Array.isArray(t.allowed_actions)||t.allowed_actions.some((a:string)=>a==='accept'||a==='reject'))
export function viewTasks(tasks:Row[], view:View, scope:ReturnType<typeof scopeFor>) {
  const seen=new Set<string>()
  return statisticalTasks(tasks).filter(t=>{
    if(!scope.id || !scope.visible.has(t.project_id) || t.status==='cancelled' || seen.has(t.id))return false
    seen.add(t.id)
    switch(view){
      case 'mine':return (t.status!=='draft' && executes(t,scope.id)) || (t.status==='pending_review' && reviews(t,scope.id))
      case 'owned':return t.created_by===scope.id || !!t.owner_ids?.includes(scope.id)
      case 'review':return ['pending_review','accepted'].includes(t.status) && reviews(t,scope.id)
      case 'project':return scope.managed.has(t.project_id)
      case 'team':return scope.groups.has(t.owner_team_id)
      case 'organization':return scope.organization
      default:return false
    }
  })
}

const overdue=isOverdue
export const blocked=(t:Row)=>isOpen(t) && !!(t.blocked_reason||t.dependency_blocked||t.stage_stale||t.needs_coordination)
export function canPrepareDelivery(row:Row|null,data:Row){
  return !!row&&Number(data.progress)===100&&!data.blocked_reason&&!row.execution_reserved&&
    !row.dependency_blocked&&!row.stage_stale&&row.project_status!=='paused'&&
    ['todo','in_progress'].includes(row.status)&&!!row.allowed_actions?.includes('submit_own')
}
export function claimChangeNotice(error:unknown):string {
 const code=(error as {code?:string}|null)?.code
 return code==='NOT_FOUND'||code==='VERSION_CONFLICT'||code==='INVALID_TRANSITION'
   ?tr('任务状态或查看权限已变化，请从最新列表选择下一项'):''
}
export function personalGroup(t:Row,id:string) {
  if(!id||!isOpen(t))return ''
  if(t.plan_hold&&(executes(t,id)||(t.status==='pending_review'&&reviews(t,id))))return 'waiting'
  if(t.status==='pending_review'&&reviews(t,id))return blocked(t)||t.project_status==='paused'?'waiting':'review'
  if(t.status==='todo'&&!t.assignee_id&&!blocked(t)&&!t.execution_reserved&&t.project_status!=='paused'&&
    (t.allowed_actions?.includes('claim_start')||t.allowed_actions?.includes('claim')))return 'claimable'
  if(!executes(t,id))return ''
  if(t.status==='pending_review'||blocked(t)||t.project_status==='paused'||t.execution_reserved)return 'waiting'
  return 'ready'
}
// 只沿用当前列表的顺序与服务端授权。查看另一项不会领取、开工或委派。
export function nextPersonalItem(rows:Row[],id:string,exclude=''){
  if(!id)return
  return rows.find(row=>{
    if(!row.id||row.id===exclude||!['todo','in_progress'].includes(row.status)||
       row.waiting||row.plan_hold||blocked(row)||row.project_status==='paused'||row.execution_reserved||
       ['blocked','peer','claimed','running'].includes(row.phase))return false
    if(Array.isArray(row.allowed_actions)){
      return executes(row,id)&&row.allowed_actions.includes('submit_own')
    }
    return !!row.number&&row.can_submit_own===true
  })
}
export function waitReason(t:Row) {
  if(t.stage_stale)return tr('上游已变更，请从最新一轮交接')
  if(t.project_status==='paused')return tr('项目已暂停')
  if(t.blocked_reason)return t.blocked_reason
  if(t.dependency_round_blocked)return tr('前置轮次已失效，请从最新一轮交接')
  if(t.dependency_blocked)return tr('等待前置验收')
  if(t.execution_reserved)return tr('已派单、执行中或正在交接')
  if(t.plan_hold){
    if(t.plan_hold_kind==='later')return tr('今日计划已延后')
    if(t.plan_hold_kind==='waiting')return tr('今日计划已设为等待')
    return tr('今日计划已暂缓')
  }
  return ''
}
export function handoffMetrics(tasks:Row[],asOf:Date){
 const day=businessDate(asOf.toISOString()),monday=weekStartDate(day)
 const rows=[...new Map(statisticalTasks(tasks).map(row=>[row.id,row])).values()]
 const unclaimed=rows.filter(row=>row.status==='todo'&&!row.assignee_id&&!blocked(row)&&!row.execution_reserved&&row.project_status!=='paused'&&
  ['development','test','operations'].includes(row.workflow_stage))
 const overdue=rows.filter(row=>{
  if(!pending(row)||!row.latest_delivery_at)return false
  const sent=Date.parse(row.latest_delivery_at)
  return Number.isFinite(sent)&&asOf.getTime()-sent>=86400000
 })
 const recorded=rows.filter(row=>{
  if(row.status!=='accepted'||!row.recorded_by_self||!row.completed_at)return false
  const completed=businessDate(row.completed_at)
  return completed>=monday&&completed<=day
 })
 return [
  {label:tr('交接后待认领'),rows:unclaimed,note:tr('已转开发、测试或运维，当前可领取且未分配的任务。')},
  {label:tr('受阻任务'),rows:rows.filter(blocked),note:tr('本人标记受阻、等待前置验收或上游版本已变更的未完成任务，按任务去重。')},
  {label:tr('待验收满 24 小时'),rows:overdue,note:tr('从最近一次送验起计算，缺少送验时间、暂停或待协调的任务不计。')},
  {label:tr('本周本人补录'),rows:recorded,note:tr('按实际完成日统计当前范围内执行人自行登记的工作，不代表由验收人确认。')}
 ]
}
const pending=(t:Row)=>t.status==='pending_review'&&!t.needs_coordination&&t.phase!=='coordination'&&
 !t.stage_stale&&!t.dependency_blocked&&!t.dependency_round_blocked&&t.project_status!=='paused'
const unassigned=(t:Row)=>t.status==='todo' && !t.assignee_id
const priorities:Record<string,number>={urgent:0,high:1,normal:2,low:3}
export function riskOrder(tasks:Row[],day:string) {
  function rank(t:Row) {
    if(!isOpen(t))return t.status==='draft'?7:8
    if(t.returned_for_changes)return 0
    if(overdue(t,day))return 1
    if(blocked(t))return 2
    if(pending(t))return 3
    if(businessDate(t.due_date)===day || t.priority==='urgent')return 4
    if(unassigned(t))return 5
    return 6
  }
  return [...tasks].sort((a,b)=>{
    const first=rank(a), difference=first-rank(b)
    if(difference || first===8)return difference
    return (priorities[a.priority]??2)-(priorities[b.priority]??2) ||
    (businessDate(a.due_date)||'9999-12-31').localeCompare(businessDate(b.due_date)||'9999-12-31') ||
    (a.latest_delivery_at||'').localeCompare(b.latest_delivery_at||'') ||
    (b.created_at||'').localeCompare(a.created_at||'') || String(a.id).localeCompare(String(b.id))
  })
}

export function focusQueue(tasks:Row[],view:View,day:string) {
  const rows=riskOrder(tasks.filter(t=>isOpen(t)||t.status==='draft'),day)
  const metric=(label:string,tone:string,predicate:(t:Row)=>boolean)=>({label,tone,rows:rows.filter(predicate)})
  const late=metric(tr('已逾期'),'red',t=>overdue(t,day)), stuck=metric(tr('受阻'),'amber',blocked)
  const review=metric(tr('待验收'),'blue',pending), vacant=metric(tr('待认领'),'green',unassigned)
  const draft=metric(tr('待发布'),'green',t=>t.status==='draft')
  const feedback=metric(tr('待反馈工单'),'blue',t=>isOpen(t)&&t.type==='ticket')
  const today=metric(tr('今日到期'),'green',t=>isOpen(t)&&businessDate(t.due_date)===day)
  const groups={
    mine:[metric(tr('退回待改'),'amber',t=>t.returned_for_changes),late,stuck,today],
    owned:[draft,vacant,late,feedback],
    review:[review,metric(tr('再次送验'),'green',t=>pending(t)&&t.delivery_count>1),
      ...(rows.some(t=>t.needs_coordination)?[metric(tr('待协调'),'amber',t=>!!t.needs_coordination)]:[]),
      late,metric(tr('今日到期'),'amber',t=>businessDate(t.due_date)===day)],
    project:[vacant,late,metric(tr('未结缺陷'),'amber',t=>isOpen(t)&&t.type==='bug'),feedback],
    team:[metric(tr('进行中'),'green',t=>t.status==='in_progress'),stuck,late,review],
    organization:[today,late,stuck,review],
  }
  return {rows,groups:groups[view]}
}

export function waitLabel(t:Row,asOf:Date) {
  if(t.needs_coordination)return tr('待协调')
  const label=t.delivery_count>1?tr('再次送验'):tr('待验收')
  if(!(Date.parse(t.latest_delivery_at)<=asOf.getTime()))return label
  return label+' · '+fmtDate(t.latest_delivery_at).slice(0,16)
}
export function nextStep(t:Row) {
  if(t.stage_stale||t.dependency_blocked||t.execution_reserved||t.project_status==='paused')return {action:'',label:tr('查看详情')}
  const candidates:Record<string,string[]>={
    draft:['publish'], todo:t.blocked_reason?['progress']:t.assignee_id?['start']:['claim_start','claim','reassign'],
    in_progress:t.blocked_reason||t.returned_for_changes?['progress','submit']:['submit','progress'],
    pending_review:['accept']
  }
  const labels:Record<string,string>={publish:tr('核对发布'),claim:tr('认领'),reassign:tr('派发'),start:tr('开始执行'),progress:tr('更新进展'),submit:tr('提交验收'),accept:tr('查看交付')}
  const action=candidates[t.status]?.find(a=>t.allowed_actions?.includes(a))||''
  return {action,label:action==='claim_start'?tr('我来做'):labels[action]||tr('查看详情')}
}

export function teamLoad(tasks:Row[],users:Row[]) {
  const active=tasks.filter(isOpen)
  return users.map(user=>{
    const rows=active.filter(task=>executes(task,user.id))
    return {id:user.id,name:user.name,tasks:rows,blocked:rows.filter(blocked).length,
      review:rows.filter(task=>task.status==='pending_review').length}
  }).sort((a,b)=>b.blocked-a.blocked || b.tasks.length-a.tasks.length)
}

// 所有排期均以传入的北京时间自然日为准，日历计算不受浏览器所在时区影响。
export function deadlineWeek(tasks:Row[],day:string) {
  const cursor=new Date(day+'T00:00:00Z')
  const buckets=new Map<string,Row[]>()
  for(const t of tasks){
    if(!isOpen(t)||t.project_status==='paused')continue
    const due=businessDate(t.due_date)
    if(!due)continue
    if(!buckets.has(due))buckets.set(due,[])
    buckets.get(due)!.push(t)
  }
  return Array.from({length:7},()=>{
    const date=cursor.toISOString().slice(0,10)
    const weekday=locale.value==='en-US'?cursor.toLocaleDateString('en-US',{weekday:'short',timeZone:'UTC'}):'日一二三四五六'[cursor.getUTCDay()]!
    cursor.setUTCDate(cursor.getUTCDate()+1)
    return {date,weekday,rows:buckets.get(date)||[]}
  })
}
export function deadlineLabel(t:Row,day:string) {
  if(!t.due_date)return tr('未设期限')
  const due=businessDate(t.due_date)
  if(!due)return tr('日期异常')
  const offset=(Date.parse(due)-Date.parse(day))/86400000
  if(isOverdue(t,day)&&Number.isInteger(offset))return tr('逾期 ')+(-offset)+tr(' 天')
  if(isOpen(t)&&offset===0)return tr('今天到期')
  if(isOpen(t)&&offset===1)return tr('明天到期')
  return due.slice(0,4)===day.slice(0,4)?due.slice(5):due
}
export type QueueOrder='priority'|'recent'|'due'
export function orderTasks(tasks:Row[],order:QueueOrder){
  const time=(t:Row)=>Date.parse(t.updated_at||t.created_at||'')||0
  if(order==='recent')return [...tasks].sort((a,b)=>time(b)-time(a))
  if(order==='due')return [...tasks].sort((a,b)=>(businessDate(a.due_date)||'9999-12-31').localeCompare(businessDate(b.due_date)||'9999-12-31'))
  return tasks
}
