import type {Row} from './domain'
import {tr,shiftDay} from './personal'
import {locale} from './i18n'

export type PlanTab='open'|'review'|'waiting'|'later'|'done'|'focus'
export function planTabs(plan:Row){
 const groups:{key:PlanTab,label:string,rows:Row[]}[]=[
  {key:'open',label:tr('现在能做','Ready'),rows:[...plan.notes,...plan.running]},
  {key:'review',label:tr('待我验收','To review'),rows:plan.review},
  {key:'waiting',label:tr('我在等','Waiting'),rows:plan.waiting},
  {key:'later',label:tr('已延后','Deferred'),rows:plan.later},
  {key:'done',label:tr('已完成','Done'),rows:plan.done}
 ]
 return groups.filter(group=>group.rows.length||['open','done'].includes(group.key))
}

// 首次进入与切换日期时优先看本人选定的重点。主动切换页签后，刷新保留选择。
export function defaultPlanTab(plan:Row):PlanTab{
 if(plan.focus?.length&&planRows(plan,'focus').length)return 'focus'
 if(plan.notes.length||plan.running.length)return 'open'
 if(plan.review.length)return 'review'
 return plan.waiting.length?'waiting':'open'
}

// 送验的执行人也能看到 pending_review。只有服务端的 review 清单表示轮到本人验收。
export function myReviews(plan:Row){
 return new Set<string>(plan.review.map((row:Row)=>row.id))
}

// Keep the server's ordering for equal deadlines. Pinning doesn't change a team's priorities.
export function planRows(plan:Row,tab:PlanTab){
 const groups=planTabs(plan)
 const positions=new Map<string,number>(plan.focus.map((id:string,i:number)=>[id,i]))
 if(tab==='focus'){
  const items=new Map(groups.flatMap(g=>g.rows).map(row=>[row.id,row]))
  return (plan.focus as string[]).map(id=>items.get(id)).filter((r):r is Row=>!!r)
 }
 const rows=groups.find(g=>g.key===tab)?.rows||[]
 if(tab==='done')return rows
 const date=(r:Row)=>(tab==='later'?r.day:r.due_date||r.day)||'9999-12-31'
 return [...rows].sort((a,b)=>((positions.get(a.id)??3)-(positions.get(b.id)??3))||date(a).localeCompare(date(b)))
}

export const planPaused=(row:Row)=>row.status==='paused'||row.project_status==='paused'

export function canClearWait(row:Row){
 return !!row.waiting&&!planPaused(row)&&!row.blocked_reason&&!row.execution_reserved&&!row.stage_stale&&
   !row.dependency_blocked&&!['peer','blocked'].includes(row.phase)
}

export function reviewTarget(row:Row,users:Row[]){
 const name=users.find(person=>person.id===row.acceptor_id)?.name?.trim()
 const who=name&&/[a-z0-9]/i.test(name)?' '+name+' ':name
 return name?tr('等'+who+'验收','Waiting for '+name+' to review'):tr('等待验收','Awaiting review')
}

export function reviewAge(stamp:string|undefined,now:number){
 const minutes=Math.floor((now-Date.parse(stamp||''))/60000)
 if(!Number.isFinite(minutes)||minutes<0)return ''
 if(minutes<1)return tr('刚送验','Just submitted')
 const [amount,zh,en]=minutes>=1440?[Math.floor(minutes/1440),'天','day'] as const:
   minutes>=60?[Math.floor(minutes/60),'小时','hour'] as const:[minutes,'分钟','minute'] as const
 return tr('已等 '+amount+' '+zh,'Waiting '+amount+' '+en+(amount===1?'':'s'))
}

export function planDate(row:Row,tab:PlanTab,today:string,selected=today){
 if(tab==='done'||(tab!=='later'&&planPaused(row)))return {text:'',late:false}
 const deferred=tab==='later'
 const key=deferred?row.day:row.due_date
 if(!key)return {text:'',late:false}
 const date=new Date(key+'T00:00:00Z')
 if(!/^\d{4}-\d{2}-\d{2}$/.test(key)||key.startsWith('0000')||!Number.isFinite(date.getTime())||date.toISOString().slice(0,10)!==key)
   return {text:tr('日期异常','Invalid date'),late:false}
 const late=!deferred&&key<today
 const label=selected===today&&key===today?tr('今天','Today'):selected===today&&key===shiftDay(today,1)?tr('明天','Tomorrow'):
   new Intl.DateTimeFormat(locale.value,{timeZone:'UTC',month:'short',day:'numeric',
     year:key.slice(0,4)===today.slice(0,4)?undefined:'numeric'}).format(date)
 const prefix=late?tr('逾期 ','Overdue '):deferred?tr('延至 ','Until '):''
 return {text:prefix+label,late}
}
