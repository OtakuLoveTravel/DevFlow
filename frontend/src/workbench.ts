import { t as tr, locale } from './i18n'
import {isOverdue, statisticalTasks, type Row} from './domain'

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
  if(groups.size) views.push({id:'team',label:tr('团队负荷')})
  if(organization) views.push({id:'organization',label:tr('组织概览')})
  return {id:user.id, visible, managed, groups, admin, organization, views}
}
export const isOpen=(t:Row)=>['todo','in_progress','pending_review'].includes(t.status)
export const executes=(t:Row,id:string)=>t.assignee_id===id || !!t.collaborator_ids?.includes(id)
export const reviews=(t:Row,id:string)=>(t.acceptor_id===id || !!t.owner_ids?.includes(id)) &&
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
const blocked=(t:Row)=>isOpen(t) && !!t.blocked_reason
const pending=(t:Row)=>t.status==='pending_review'
const unassigned=(t:Row)=>t.status==='todo' && !t.assignee_id
const priorities:Record<string,number>={urgent:0,high:1,normal:2,low:3}
export function riskOrder(tasks:Row[],day:string) {
  function rank(t:Row) {
    if(!isOpen(t))return t.status==='draft'?7:8
    if(t.returned_for_changes)return 0
    if(overdue(t,day))return 1
    if(blocked(t))return 2
    if(pending(t))return 3
    if(t.due_date===day || t.priority==='urgent')return 4
    if(unassigned(t))return 5
    return 6
  }
  return [...tasks].sort((a,b)=>{
    const first=rank(a), difference=first-rank(b)
    if(difference || first===8)return difference
    return (priorities[a.priority]??2)-(priorities[b.priority]??2) ||
    (a.due_date||'9999').localeCompare(b.due_date||'9999') ||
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
  const today=metric(tr('今日到期'),'green',t=>isOpen(t)&&t.due_date===day)
  const groups={
    mine:[metric(tr('退回待改'),'amber',t=>t.returned_for_changes),late,stuck,today],
    owned:[draft,vacant,late,feedback],
    review:[review,metric(tr('再次送验'),'green',t=>pending(t)&&t.delivery_count>1),late,metric(tr('今日到期'),'amber',t=>t.due_date===day)],
    project:[vacant,late,metric(tr('未结缺陷'),'amber',t=>isOpen(t)&&t.type==='bug'),feedback],
    team:[metric(tr('进行中'),'green',t=>t.status==='in_progress'),stuck,late,review],
    organization:[today,late,stuck,review],
  }
  return {rows,groups:groups[view]}
}

export function waitLabel(t:Row,asOf:Date) {
  const label=t.delivery_count>1?tr('再次送验'):tr('待验收')
  const minutes=Math.floor((asOf.getTime()-Date.parse(t.latest_delivery_at))/60000)
  if(!Number.isFinite(minutes)||minutes<0)return label
  return label+tr(' · 已等 ')+(minutes<60?minutes+tr(' 分钟'):minutes<1440?Math.floor(minutes/60)+tr(' 小时'):Math.floor(minutes/1440)+tr(' 天'))
}
export function nextStep(t:Row) {
  const candidates:Record<string,string[]>={
    draft:['publish'], todo:t.assignee_id?['start']:['claim','reassign'],
    in_progress:t.blocked_reason||t.returned_for_changes?['progress','submit']:['submit','progress'],
    pending_review:['accept']
  }
  const labels:Record<string,string>={publish:tr('核对发布'),claim:tr('认领'),reassign:tr('派发'),start:tr('开始执行'),progress:tr('更新进展'),submit:tr('提交验收'),accept:tr('查看交付')}
  const action=candidates[t.status]?.find(a=>t.allowed_actions?.includes(a))||''
  return {action,label:labels[action]||tr('查看详情')}
}

export function teamLoad(tasks:Row[],report:Row[],users:Row[]) {
  const active=tasks.filter(isOpen)
  const members=new Map(report.map(m=>[m.user_id,m]))
  return users.map(user=>{
    const rows=active.filter(t=>executes(t,user.id)), m=members.get(user.id)
    return {id:user.id,name:user.name,capacity:user.available===false?0:user.weekly_capacity,
      actual:m?.actual_minutes??0,planned:m?.planned_minutes??0,tasks:rows,blocked:rows.filter(blocked).length}
  }).sort((a,b)=>b.blocked-a.blocked || b.tasks.length-a.tasks.length || b.planned-a.planned)
}

// 所有排期均以传入的北京时间自然日为准，日历计算不受浏览器所在时区影响。
export function deadlineWeek(tasks:Row[],day:string) {
  const cursor=new Date(day+'T00:00:00Z')
  const buckets=new Map<string,Row[]>()
  for(const t of tasks){
    if(!isOpen(t)||t.project_status==='paused'||!t.due_date)continue
    if(!buckets.has(t.due_date))buckets.set(t.due_date,[])
    buckets.get(t.due_date)!.push(t)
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
  const due=t.due_date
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
  if(order==='due')return [...tasks].sort((a,b)=>(a.due_date||'9999').localeCompare(b.due_date||'9999'))
  return tasks
}
