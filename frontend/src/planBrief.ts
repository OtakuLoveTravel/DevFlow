import type {Row} from './domain'
import {tr} from './personal'
import {planPaused,planRows,type PlanTab} from './planList'

export type BriefItem={key:string,label:string,tab:PlanTab,rows:Row[]}
export type BriefSection={key:string,label:string,items:BriefItem[],total:number}

function age(row:Row,now:number){
 const elapsed=now-Date.parse(row.latest_delivery_at||'')
 return Number.isFinite(elapsed)&&elapsed>=0?elapsed:-1
}

// 各组与服务端计划共用同一批可见记录。重点只影响顺序，每条只按第一项匹配条件计数。
export function planBrief(plan:Row,now:number):BriefSection[]{
 const groups:BriefSection[]=[]
 const seen=new Set<string>()
 function section(key:string,label:string){
  const group:BriefSection={key,label,items:[],total:0}
  groups.push(group)
  return group
 }
 function classify(group:BriefSection,tab:PlanTab,conditions:[string,string,((r:Row)=>boolean)?][]){
  const byKey=new Map<string,BriefItem>()
  for(const row of planRows(plan,tab)){
   if(seen.has(row.id))continue
   const match=conditions.find(([, ,test])=>!test||test(row))
   if(!match)continue
   const [key,label]=match
   const item=byKey.get(key)||{key,label,tab,rows:[] as Row[]}
   item.rows.push(row)
   byKey.set(key,item)
   group.total++
   seen.add(row.id)
  }
  for(const [key] of conditions){
   const item=byKey.get(key)
   if(!item)continue
   if(tab==='review'||key==='theirReviews'||key==='theirLateReviews'){
    item.rows.sort((a,b)=>age(b,now)-age(a,now))
   }
   group.items.push(item)
  }
 }
 const needs=section('mine',tr('要我处理','On my list'))
 classify(needs,'review',[
  ['myLateReviews',tr('待我验收满 24 小时','My reviews · 24h+'),r=>age(r,now)>=86400000],
  ['myReviews',tr('待我验收','For my review')]
 ])
 classify(needs,'open',[
  ['returned',tr('退回待改','Changes requested'),r=>!!r.returned_for_changes],
  ['late',tr('已逾期','Overdue'),r=>!!r.due_date&&r.due_date<plan.today],
  ['due',tr('今天到期','Due today'),r=>r.due_date===plan.today],
  ['reminder',tr('提醒已到','Reminder due'),r=>Date.parse(r.remind_at)<=now],
  ['notes',tr('私人速记','Private notes'),r=>!r.number&&!!r.text],
  ['ready',tr('其余待办','Other tasks')]
 ])
 const waiting=section('waiting',tr('我在等','Waiting'))
 classify(waiting,'waiting',[
  ['paused',tr('已暂停','Paused'),planPaused],
  ['stale',tr('上游已变更','Upstream changed'),r=>!!r.stage_stale],
  ['dependency',tr('等前置任务','Prerequisites'),r=>!!r.dependency_blocked],
  ['blocked',tr('有阻塞待处理','Blocked'),r=>!!r.blocked_reason],
  ['reserved',tr('已派单或执行中','Assigned or running'),r=>!!r.execution_reserved||r.phase==='peer'],
  ['personal',tr('我标记的等待','Marked as waiting'),r=>!!r.waiting],
  ['theirLateReviews',tr('送验满 24 小时','Sent for review · 24h+'),r=>r.status==='pending_review'&&age(r,now)>=86400000],
  ['theirReviews',tr('等别人验收','Awaiting others'),r=>r.status==='pending_review'],
  ['other',tr('其他等待','Other waits')]
 ])
 classify(section('later',tr('以后再做','Later')),'later',[['deferred',tr('已延后','Deferred')]])
 classify(section('done',tr('当日完成','Completed on this date')),'done',[
  ['recorded',tr('本人补录','Self-recorded'),r=>!!r.recorded_by_self],
  ['accepted',tr('已通过验收','Accepted'),r=>!!r.number&&r.review_confirmed===true],
  ['unconfirmed',tr('无验收时间','No review date'),r=>!!r.number],
  ['completedNotes',tr('完成的速记','Completed notes')]
 ])
 return groups.filter(group=>group.total>0)
}
