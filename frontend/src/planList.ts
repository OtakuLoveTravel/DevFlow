import type {Row} from './domain'
import {tr,shiftDay} from './personal'
import {locale} from './i18n'

export type PlanTab='open'|'review'|'waiting'|'later'|'done'|'focus'
export function planTabs(plan:Row){
 const groups:{key:PlanTab,label:string,rows:Row[]}[]=[
  {key:'open',label:tr('待办','To do'),rows:[...plan.notes,...plan.running]},
  {key:'review',label:tr('待验收','To review'),rows:plan.review},
  {key:'waiting',label:tr('等待','Waiting'),rows:plan.waiting},
  {key:'later',label:tr('已延后','Deferred'),rows:plan.later},
  {key:'done',label:tr('已完成','Done'),rows:plan.done}
 ]
 return groups.filter(group=>group.rows.length||['open','done'].includes(group.key))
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

export function planDate(row:Row,tab:PlanTab,today:string){
 if(tab==='done')return {text:'',late:false}
 const deferred=tab==='later'
 const key=deferred?row.day:row.due_date
 if(!key)return {text:'',late:false}
 const late=!deferred&&key<today
 const label=key===today?tr('今天','Today'):key===shiftDay(today,1)?tr('明天','Tomorrow'):
   new Intl.DateTimeFormat(locale.value,{timeZone:'UTC',month:'short',day:'numeric',
     year:key.slice(0,4)===today.slice(0,4)?undefined:'numeric'}).format(new Date(key+'T00:00:00Z'))
 const prefix=late?tr('逾期 ','Overdue '):deferred?tr('延至 ','Until '):''
 return {text:prefix+label,late}
}
