import {type Row,statisticalTasks,businessDate,businessTime,weekStartDate} from './domain'
export function taskClosure(tasks:Row[],userId?:string,asOf=new Date(),projects:Row[]=[]){
 const today=businessDate(asOf.toISOString()),weekStart=weekStartDate(today),seen=new Set<string>()
 const effective=statisticalTasks(tasks,projects).filter(t=>{if(!['todo','in_progress','pending_review','accepted'].includes(t.status)||t.id&&seen.has(t.id))return false;if(t.id)seen.add(t.id);return true})
 const closed=effective.filter(t=>t.status==='accepted'),open=effective.filter(t=>t.status!=='accepted')
 const completions=new Map(closed.map(t=>{
  const {day,instant}=businessTime(t.accepted_at||t.completed_at)
  const future=instant===undefined?day>today:instant>asOf.getTime()
  return [t,{day:future?'':day,future}]
 }))
 const completionInfo=(t:Row)=>completions.get(t)!
 const planned=new Map(effective.map(t=>[t,businessDate(t.due_date)]))
 const completion=(t:Row)=>completionInfo(t).day,due=(t:Row)=>planned.get(t)||''
 const eligible=closed.filter(t=>completion(t)&&due(t)),ontime=eligible.filter(t=>completion(t)<=due(t))
 const dueTasks=effective.filter(t=>due(t)&&due(t)<today)
 const met=dueTasks.filter(t=>t.status==='accepted'&&completion(t)&&completion(t)<=due(t))
 const rows:Record<string,Row[]>={due_tasks:dueTasks,due_met:met,effective,closed,open,pending_acceptance:open.filter(t=>t.status==='pending_review'&&!!userId&&(t.acceptor_id===userId||t.owner_ids?.includes(userId))),overdue_open:open.filter(t=>due(t)&&due(t)<today),blocked_open:open.filter(t=>!!t.blocked_reason),week_closed:closed.filter(t=>completion(t)&&completion(t)>=weekStart),on_time_eligible:eligible,on_time_closed:ontime}
 const totals:Row=Object.fromEntries(Object.entries(rows).map(([key,value])=>[key+'_count',value.length]))
 totals.invalid_due_date_count=effective.filter(t=>t.due_date&&!due(t)).length
 totals.missing_due_date_count=effective.filter(t=>!t.due_date).length
 Object.assign(totals,{due_rate:dueTasks.length?Math.round(met.length*1000/dueTasks.length)/10:null,closure_rate:effective.length?Math.round(closed.length*1000/effective.length)/10:0,on_time_closure_rate:eligible.length?Math.round(ontime.length*1000/eligible.length)/10:null,unknown_completion_count:closed.filter(t=>!completion(t)&&!completionInfo(t).future).length,future_completion_count:closed.filter(t=>completionInfo(t).future).length})
 return {totals,rows,weekStart,today}
}
