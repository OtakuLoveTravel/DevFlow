import {computed} from 'vue'
import { t as tr } from './i18n'
export type Row = Record<string, any>
export const statuses: Record<string,string> = {get paused(){return tr('已暂停')},get draft(){return tr('草稿')},get todo(){return tr('待开始')},get in_progress(){return tr('进行中')},get pending_review(){return tr('待验收')},get accepted(){return tr('已完成')},get cancelled(){return tr('已终止')}}
export const types: Record<string,string> = {get requirement(){return tr('需求')},get ticket(){return tr('工单')},get bug(){return tr('缺陷')},get development(){return tr('开发任务')},get document(){return tr('文件任务')}}
export const priorities:Record<string,string> = {get urgent(){return tr('紧急')},get high(){return tr('高')},get normal(){return tr('中')},get low(){return tr('低')}}
export const statusLabel=(status:string)=>statuses[status]||status||'—'
export const isManager=(user:Row)=>['admin','manager','project_manager','team_manager','supervisor'].includes(user?.role)||!!user?.managed_project_ids?.length||!!user?.managed_team_ids?.length
export const canCreateTasks=(user:Row|null,_projects:Row[])=>!!user&&user.active!==false&&!user.agent_id
export function allowedActions(task:Row,user:Row):string[]{
 if(Array.isArray(task.allowed_actions))return task.allowed_actions
 const result:string[]=[],manager=isManager(user), mine=task.assignee_id===user.id
 if(task.status==='draft'&&manager)result.push('publish')
 if(task.status==='todo'&&(mine||manager))result.push('start')
 if(task.status==='in_progress'&&(mine||manager))result.push('progress','submit')
 if(task.status==='pending_review'&&(manager||task.acceptor_id===user.id))result.push('accept','reject')
 if(manager&&['draft','todo','in_progress','pending_review'].includes(task.status))result.push('reassign','reschedule','cancel')
 if(manager&&['todo','in_progress','pending_review'].includes(task.status))result.push('pause')
 if(manager&&task.status==='paused')result.push('resume','cancel')
 if(manager&&task.status==='accepted')result.push('release')
 return result
}
export function isOverdue(task:Row,today=new Date().toLocaleDateString('en-CA',{timeZone:'Asia/Shanghai'})){return !!task.due_date&&task.project_status!=='paused'&&['todo','in_progress','pending_review'].includes(task.status)&&task.due_date<today}
export const parseSkills=(value:string)=>[...new Set(value.split(/[,，\n]/).map(t=>t.trim()).filter(Boolean))]
export function fmtDate(value?:string){
 if(!value)return '—'
 if(/^\d{4}-\d{2}-\d{2}$/.test(value))return value
 const date=new Date(value);if(Number.isNaN(date.getTime()))return '—'
 const parts=Object.fromEntries(new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'}).formatToParts(date).map(p=>[p.type,p.value]))
 return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}:${parts.second}`
}
export const hours=(minutes:number=0)=>`${(minutes/60).toFixed(minutes%60?1:0)} h`
export const today=()=>new Date().toLocaleDateString('en-CA',{timeZone:'Asia/Shanghai'})
export function nameOf(rows:Row[],id?:string){return rows.find(r=>r.id===id)?.name||tr('未分配')}
export const typeFields:Record<string,{key:string;label:string}[]>={
 requirement:[{key:'problem',label:'需要解决的问题'},{key:'affected_users',label:'受影响的人'},{key:'scope',label:'功能范围'},{key:'examples',label:'验收例子'}],
 ticket:[{key:'channel',label:'问题来源'},{key:'symptom',label:'问题现象'},{key:'impact',label:'影响范围'},{key:'expected_reply',label:'期望回复'}],
 bug:[{key:'environment',label:'复现环境'},{key:'steps',label:'复现步骤'},{key:'expected',label:'预期结果'},{key:'actual',label:'实际结果'},{key:'impact',label:'影响范围'},{key:'verification',label:'验证方式'}],
 development:[{key:'scope',label:'工作范围'},{key:'dependencies',label:'依赖条件'},{key:'output',label:'预期产出'}],
 document:[{key:'template_version',label:'模板版本'},{key:'format',label:'交付格式'},{key:'sample',label:'样例说明'}],
}
export const taskGuides:Record<string,{input:string;output:string}>={
 requirement:{get input(){return tr('谁在什么场景遇到问题？可附原型或样例。')},get output(){return tr('用验收例子核对业务场景和结果')}},
 ticket:{get input(){return tr('客户或同事遇到了什么问题？可粘贴现场截图。')},get output(){return tr('记录处理结论、回复内容和反馈情况')}},
 bug:{get input(){return tr('如何复现这个问题？可附截图和脱敏日志。')},get output(){return tr('说明修复内容、复现前后结果和回归证据')}},
 development:{get input(){return tr('明确工作范围、前置条件，可附接口或设计资料。')},get output(){return tr('说明变更链接、验证结果和预期产出')}},
 document:{get input(){return tr('明确交付格式，可附模板和成品样例。')},get output(){return tr('核对模板版本、产出文件和检查结果')}},
}
export function relatedDraft(task:Row):Row{
 return {related_task_id:task.id,project_id:task.project_id,customer_id:task.customer_id??null,owner_team_id:task.owner_team_id,type:task.type==='ticket'?'bug':'development'}
}
export function publicationRecipients(task:Row):string[]{
 return task.assignee_id?[...new Set<string>([task.assignee_id,...(task.collaborator_ids||[])].filter(Boolean))]:[]
}
export function deliveryFiles(delivery:Row,files:Row[]):Row[]{
 return files.filter(file=>file.kind==='output'&&delivery.file_ids?.includes(file.id))
}
export function taskNextStep(task:Row,latest:Row|null){
 const allowed:string[]=task.allowed_actions||[]
 const owner=task.owner_ids?.[0]||task.created_by
 const step=(action:string,responsible:string,label:string,reason='')=>({
  action:action==='deliveries'||allowed.includes(action)?action:'',responsible,label,reason
 })
 switch(task.status){
  case 'draft':return step('publish',owner,tr('核对并发布'))
  case 'paused':return step('resume',owner,tr('等待恢复'))
  case 'todo':
   if(!task.assignee_id)return step('claim','',tr('待项目成员认领'),task.return_reason)
   if(task.blocked_reason)return step('progress',task.assignee_id,tr('协调解除阻塞'),task.blocked_reason)
   return step('start',task.assignee_id,tr('开始执行'),task.return_reason)
  case 'in_progress':{
   if(task.blocked_reason)return step('progress',task.assignee_id,tr('协调解除阻塞'),task.blocked_reason)
   const rejection=latest?.reviews?.find((review:Row)=>['reject','return_accepted'].includes(review.result))
   if(rejection||task.returned_for_changes)return step('submit',task.assignee_id,tr('修改后重新送验'),rejection?.reason||task.return_reason||'')
   return step('submit',task.assignee_id,tr('完成工作并送验'))
  }
  case 'pending_review':return step('deliveries',task.acceptor_id||owner,tr('核对交付并验收'))
  case 'accepted':return step(latest?'deliveries':'','',tr('已完成'))
  case 'cancelled':return step('','',tr('已终止'))
  default:return step('','',tr('状态待确认'))
 }
}

export function endExclusive(value:string){const date=new Date(value+'T00:00:00Z');date.setUTCDate(date.getUTCDate()+1);return date.toISOString().slice(0,10)}
export function weeklyReportData(report:Row|null|undefined):Row{
 if(!report||typeof report!=='object')return {}
 for(const key of ['data','snapshot','content']){
  const value=report[key]
  if(value&&typeof value==='object'&&!Array.isArray(value))return value
 }
 return report
}
export function taskFieldDefinitions(type:string,fields:Row={}):{key:string;label:string}[]{
 const aliases:Record<string,string[]>={problem:['问题'],dependencies:['依赖','依赖任务/条件'],output:['产出'],steps:['复现步骤'],expected:['预期结果'],actual:['实际结果']}
 const result=(typeFields[type]||[]).map(field=>{
  const candidates=[field.key,field.label,...(aliases[field.key]||[])]
  const key=candidates.find(key=>Object.hasOwn(fields,key))||field.key
  return {key,label:tr(field.label)}
 })
 for(const key of Object.keys(fields))if(!result.some(field=>field.key===key))result.push({key,label:key})
 return result
}
export function editableTaskPatch(original:Row,edited:Row):Row{
 const published=['title','type','priority','customer_id','description','acceptance_criteria','deliverable','due_date']
 if(original.type==='ticket')published.push('project_id')
 const allowed=original.status&&original.status!=='draft'?published:['execution_mode','owner_ids','customer_id','title','type','priority','assignee_id','acceptor_id','description','deliverable','acceptance_criteria','estimated_minutes','start_date','due_date','test_date','review_date','release_date','require_file','fields','collaborator_ids','dependency_ids','source_file_ids','template_file_ids','milestone_id','recommendation_id']
 return Object.fromEntries(allowed.filter(key=>Object.hasOwn(edited,key)&&JSON.stringify(original[key]??null)!==JSON.stringify(edited[key]??null)).map(key=>[key,edited[key]]))
}
export function applyRecommendationBatch(form:Row,response:Row[]|Row):Row[]{
 const candidates:Row[]=Array.isArray(response)?response:response.candidates||[]
 const recommendationId=(!Array.isArray(response)&&response.recommendation_id)||candidates.find(candidate=>candidate.recommendation_id)?.recommendation_id
 if(recommendationId)form.recommendation_id=recommendationId
 else delete form.recommendation_id
 return candidates
}

export const systemTaskFieldKeys=['github_issue_url','_discarded_draft','source','_paused_from','testers','signers','agent_execution_allowed']
export function applyTaskTemplate(current:Row,template:Row[]|Row):Row{
 const fields:Row={}
 const apply=(key:string,value:unknown)=>{if(key&&!systemTaskFieldKeys.includes(key))fields[key]=current[key]??value??''}
 if(Array.isArray(template))template.forEach(field=>apply(field.key||field.name||field.label,field.default))
 else Object.entries(template).forEach(([key,value])=>apply(key,value))
 for(const key of systemTaskFieldKeys)if(Object.hasOwn(current,key))fields[key]=current[key]
 return fields
}

export const clampPage=(page:number,total:number,size:number)=>Math.max(1,Math.min(page,Math.max(1,Math.ceil(total/size))))
export function workspaceChecklist(projects:Row[],workspaces:Row[]):Row[]{
 const defaults=new Map<string,Row>(),customers=new Map<string,Row[]>()
 for(const row of workspaces){
  if(!row.local_directory?.trim())continue
  if(!row.customer_id)defaults.set(row.project_id,row)
  else{
   const group=customers.get(row.project_id)??[]
   group.push(row)
   customers.set(row.project_id,group)
  }
 }
 return projects.map(project=>{
  const base=defaults.get(project.id),customerDirectories=customers.get(project.id)??[]
  return {...project,project_id:project.id,workspace_id:base?.id,local_directory:base?.local_directory||'',
          customerDirectories,configured:!!base||customerDirectories.length>0}
 })
}

export function taskStatusSummary(tasks:Row[]):Record<string,number>{
 const result:Record<string,number>={total:tasks.length,effective:0,unassigned:0}
 for(const status of Object.keys(statuses))result[status]=0
 for(const task of tasks){result[task.status]=(result[task.status]||0)+1;if(!['draft','cancelled'].includes(task.status))result.effective++;if(task.status==='todo'&&!task.assignee_id)result.unassigned++}
 return result
}
export function businessDate(value?:string){if(!value)return '';const formatted=fmtDate(value);return formatted==='—'?'':formatted.slice(0,10)}
export function completionDate(task:Row){return businessDate(task.accepted_at||task.completed_at)}
export interface TrendWeek {week_start:string;created:number;completed:number}
export function weekStartDate(value:string){const d=new Date(value+'T12:00:00Z');d.setUTCDate(d.getUTCDate()-((d.getUTCDay()+6)%7));return d.toISOString().slice(0,10)}
export function weeklyTaskTrend(tasks:Row[],asOf=new Date()):TrendWeek[]{
 const current=weekStartDate(businessDate(asOf.toISOString())),lastDay=businessDate(asOf.toISOString())
 const weeks=Array.from({length:8},(_,i)=>{const d=new Date(current+'T12:00:00Z');d.setUTCDate(d.getUTCDate()-(7-i)*7);return {week_start:d.toISOString().slice(0,10),created:0,completed:0}})
 function add(value:string|undefined,key:'created'|'completed'){const day=businessDate(value);if(!day||day>lastDay||((value?.length||0)>10&&new Date(value!).getTime()>asOf.getTime()))return;const week=weeks.find(w=>w.week_start===weekStartDate(day));if(week)week[key]++}
 for(const task of tasks){add(task.created_at,'created');add(task.accepted_at||task.completed_at,'completed')}
 return weeks
}
export function periodComparison(current:number,previous:number){if(current===previous)return tr('持平');if(!previous)return tr('新增 {v0} 项', {v0: current});const diff=current-previous;return tr('{v0}{v1} 项（{v2}{v3}%）', {v0: diff>0?'+':'', v1: diff, v2: diff>0?'+':'', v3: (diff/previous*100).toFixed(1)})}
export function readableDeploymentSource(source:string){
 try{return JSON.stringify(JSON.parse(source),function(key,value){if(/base64|^original_file$|^binary$/i.test(key))return tr('[附件内容已省略]');return value},2)}catch{return source.replace(/data:[^;\s]+;base64,[A-Za-z0-9+/=]+/g,tr('[附件内容已省略]'))}
}
export function selectMetricTasks(tasks:Row[],metric:string,options:Row={}):Row[]{
 const scoped=tasks.filter(task=>(!options.project_id||task.project_id===options.project_id)&&(!options.customer_id||task.customer_id===options.customer_id)&&(!options.user_id||task.assignee_id===options.user_id||task.owner_ids?.includes(options.user_id)))
 const inRange=(day:string)=>!!day&&(!options.start||day>=options.start)&&(!options.end||day<options.end)&&(!options.as_of||day<=options.as_of)
 return scoped.filter(task=>{
  if(metric==='total')return true
  if(metric==='effective'||metric==='planned')return !['draft','cancelled'].includes(task.status)
  if(metric==='unassigned')return task.status==='todo'&&!task.assignee_id
  if(metric==='overdue')return isOverdue(task,options.as_of)
  if(metric==='blocked')return !['draft','cancelled'].includes(task.status)&&!!task.blocked_reason
  if(metric==='created')return inRange(businessDate(task.created_at))
  if(metric==='completed')return inRange(completionDate(task))
  if(metric==='accepted_period')return task.status==='accepted'&&inRange(completionDate(task))
  if(metric==='on_time_denominator'||metric==='on_time')return task.status==='accepted'&&!!task.due_date&&inRange(completionDate(task))&&(metric==='on_time_denominator'||completionDate(task)<=task.due_date)
  return task.status===metric
 })
}

export function weekRangeLabel(value:string){const start=weekStartDate(value);const d=new Date(start+'T12:00:00Z');d.setUTCDate(d.getUTCDate()+6);return tr('{v0}～{v1}（周一至周日）', {v0: start, v1: d.toISOString().slice(0,10)})}

export const effortRule=computed(()=>tr('同一成员的真实时间区间先合并，重叠只计一次，再分摊到并行任务；不同成员分别累计。只有日期的任务按每天8小时预算去重分摊，仍标记为日期推算。手工登记优先，跨周按发生日期计入；旧日志只有分钟而没有起止时间，无法按区间去重，保留原值待核对。推算不是考勤，异常日期不补造。'))
export function effortSourceLabel(source?:string){return source==='plan_derived'?tr('计划日期推算'):source==='date_derived'?tr('日期推算'):source==='manual'?tr('手工登记'):tr('来源待核对')}
export function effortEntries(value:Row):Row[]{return Array.isArray(value.effort_entries)?value.effort_entries:(value.worklogs||[]).map((row:Row)=>({...row,source:row.source||'manual'}))}
export function effortBreakdown(value:Row){const entries=effortEntries(value),sum=(source:string)=>entries.filter(row=>row.source===source).reduce((total,row)=>total+Number(row.minutes||0),0),manual=Number(value.manual_minutes??sum('manual')),derived=Number(value.date_derived_minutes??sum('date_derived'));return {manual,derived,total:Number(value.actual_minutes??manual+derived)}}
export function effortIssueLabel(issue:Row|string){const reason=typeof issue==='string'?issue:issue.reason||issue.status||issue.code;const labels:Record<string,string>={missing_start:tr('缺少开始日期'),missing_end:tr('缺少完成日期'),missing_completion:tr('缺少完成日期'),missing_finish:tr('缺少完成日期'),finish_before_start:tr('完成日期早于开始日期'),unassigned:tr('没有可归属的执行人'),not_accepted:tr('任务尚未完成，暂不推算'),end_before_start:tr('完成日期早于开始日期'),invalid_date:tr('日期格式无效'),no_executors:tr('没有可归属的执行人')};return tr('待核对：{v0}', {v0: typeof issue==='object'&&(issue.message||issue.description)||labels[reason]||reason||tr('日期依据不完整')})}

export function customerDeploymentProjects(projects:Row[],links:Row[],userId?:string,customerId?:string){return projects.filter(project=>(project.manager_ids||[]).includes(userId)&&(!customerId||links.some(link=>link.project_id===project.id&&link.customer_id===customerId)))}

export function statisticalTasks(tasks:Row[],projects:Row[]=[]){const paused=new Set(projects.filter(project=>project.status==='paused').map(project=>project.id));return tasks.filter(task=>task.status!=='paused'&&task.project_status!=='paused'&&!paused.has(task.project_id))}

export function sortTasks(rows:Row[],field='start_date',direction='asc'):Row[]{
 const stamp=(row:Row,key:string)=>{const value=row[key];if(!value)return null;const n=Date.parse(String(value));return Number.isFinite(n)?n:null}
 return [...rows].sort((a,b)=>{const x=stamp(a,field),y=stamp(b,field);if(x===null&&y!==null)return 1;if(y===null&&x!==null)return -1;if(x!==null&&y!==null&&x!==y)return (x-y)*(direction==='desc'?-1:1);const ac=stamp(a,'created_at')??0,bc=stamp(b,'created_at')??0;return bc-ac||String(a.id||'').localeCompare(String(b.id||''))})
}
export function worklogPayload(work:Row,mode:string):Row{
 if(mode!=='interval')return {work_date:work.work_date,minutes:work.minutes,note:work.note||''}
 const normalized=(value:any)=>{const text=String(value||'').trim().replace(' ','T');return /(?:Z|[+-]\d\d:\d\d)$/.test(text)?text:text+'+08:00'}
 if(!work.started_at||!work.ended_at)throw new Error(tr('请完整填写开始和结束时间'))
 const started=normalized(work.started_at),ended=normalized(work.ended_at),duration=(Date.parse(ended)-Date.parse(started))/60000
 if(!Number.isFinite(duration)||duration<1||duration>1440)throw new Error(tr('结束时间须晚于开始时间，单条工时为1分钟至24小时'))
 return {work_date:businessDate(started),minutes:Math.round(duration),note:work.note||'',started_at:started,ended_at:ended}
}
export function effortEntryDescription(row:Row):string{
 if(row.source==='plan_derived')return tr('{v0} 至 {v1}；预计投入按计划日期每天8小时，同成员重叠去重后分摊到任务；不是实际考勤', {v0: row.start_date||row.work_date||'—', v1: row.end_date||row.work_date||'—'})
 if(row.interval_precision==='exact'||(row.started_at&&row.ended_at))return tr('{v0} 至 {v1}；原区间 {v2}，重叠去重后分摊 {v3}', {v0: fmtDate(row.started_at), v1: fmtDate(row.ended_at), v2: hours(row.raw_minutes??row.minutes), v3: hours(row.minutes)})
 if(row.source==='date_derived')return tr('{v0} 至 {v1}；日期推算，同成员重叠日期共享每天8小时预算，再分摊到任务', {v0: row.start_date||row.work_date||'—', v1: row.end_date||row.work_date||'—'})
 return tr('{v0}；仅记录分钟，缺少起止时间，无法按区间去重', {v0: row.note||tr('本人手工登记')})
}
