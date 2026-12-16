import {type Row,statisticalTasks,businessDate,weekStartDate} from './domain'
export function taskClosure(tasks:Row[],userId?:string,asOf=new Date(),projects:Row[]=[]){
 const today=businessDate(asOf.toISOString()),weekStart=weekStartDate(today),seen=new Set<string>()
 const effective=statisticalTasks(tasks,projects).filter(t=>{if(!['todo','in_progress','pending_review','accepted'].includes(t.status)||t.id&&seen.has(t.id))return false;if(t.id)seen.add(t.id);return true})
 const closed=effective.filter(t=>t.status==='accepted'),open=effective.filter(t=>t.status!=='accepted')
 function validDay(value:unknown){if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value))return '';const parsed=new Date(value+'T00:00:00Z');return Number.isFinite(parsed.getTime())&&parsed.toISOString().slice(0,10)===value?value:''}
 function completionInfo(t:Row):{day:string;future:boolean}{const value=t.accepted_at||t.completed_at;if(typeof value!=='string'||!value)return {day:'',future:false};if(value.length===10){const day=validDay(value);return {day:day&&day<=today?day:'',future:!!day&&day>today}}const normalized=value.trim().replace(' ','T'),stamp=Date.parse(/(?:Z|[+-]\d\d:\d\d)$/.test(normalized)?normalized:normalized+'Z');if(!Number.isFinite(stamp))return {day:'',future:false};return {day:stamp<=asOf.getTime()?businessDate(new Date(stamp).toISOString()):'',future:stamp>asOf.getTime()}}
 const completion=(t:Row)=>completionInfo(t).day,due=(t:Row)=>validDay(t.due_date)
 const eligible=closed.filter(t=>completion(t)&&due(t)),ontime=eligible.filter(t=>completion(t)<=due(t))
 const dueTasks=effective.filter(t=>due(t)&&due(t)<today)
 const met=dueTasks.filter(t=>t.status==='accepted'&&completion(t)&&completion(t)<=due(t))
 const rows:Record<string,Row[]>={due_tasks:dueTasks,due_met:met,effective,closed,open,pending_acceptance:open.filter(t=>t.status==='pending_review'&&!!userId&&(t.acceptor_id===userId||t.owner_ids?.includes(userId))),overdue_open:open.filter(t=>due(t)&&due(t)<today),blocked_open:open.filter(t=>!!t.blocked_reason),week_closed:closed.filter(t=>completion(t)&&completion(t)>=weekStart),on_time_eligible:eligible,on_time_closed:ontime}
 const totals:Row=Object.fromEntries(Object.entries(rows).map(([key,value])=>[key+'_count',value.length]))
 Object.assign(totals,{due_rate:dueTasks.length?Math.round(met.length*1000/dueTasks.length)/10:null,closure_rate:effective.length?Math.round(closed.length*1000/effective.length)/10:0,on_time_closure_rate:eligible.length?Math.round(ontime.length*1000/eligible.length)/10:null,unknown_completion_count:closed.filter(t=>!completion(t)&&!completionInfo(t).future).length,future_completion_count:closed.filter(t=>completionInfo(t).future).length})
 return {totals,rows,weekStart,today}
}
