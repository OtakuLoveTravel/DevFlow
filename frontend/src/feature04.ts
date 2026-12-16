import {locale} from './i18n'

export const tr=(zh:string,en:string)=>locale.value==='en-US'?en:zh
export const kinds=['git','merge','review','ci','build','deploy','document','ai','test','case','block','unblock','intervention']
const labels:Record<string,[string,string]>={
 task_record:['任务记录','Task record'],execution_attempt:['执行尝试','Execution attempt'],
 task_review:['验收记录','Review record'],weekly_capacity:['周容量与任务估时','Weekly capacity and estimates'],
 activity:['任务与提交','Tasks & commits'],report:['项目证据与导出','Evidence & exports'],risks:['风险简报','Risks'],
 day:['日报','Daily report'],week:['周报','Weekly report'],month:['月报','Monthly report'],
 failed:['失败','Failed'],succeeded:['成功','Succeeded'],git:['提交','Commit'],merge:['合并请求','Merge request'],review:['审查','Review'],ci:['持续集成','CI'],
 build:['构建','Build'],deploy:['部署','Deploy'],document:['文档','Document'],ai:['智能体成果','AI output'],
 test:['测试','Test'],case:['案例引用','Case reference'],block:['开始阻塞','Block started'],unblock:['解除阻塞','Unblock'],
 intervention:['人工介入','Human intervention'],todo:['待开始','To do'],in_progress:['进行中','In progress'],
 pending_review:['待验收','Pending review'],accepted:['验收通过','Accepted'],paused:['已暂停','Paused'],
 done:['已完成','Done'],resume:['恢复','Resume'],continue:['继续推进','Continue'],start:['开始','Started'],
 progress:['更新进度','Progress'],worklog:['工时','Work log'],submit:['送验','Submitted'],submitted:['送验','Submitted'],
 accept:['通过','Accepted'],reject:['退回','Returned'],return_accepted:['验收后退回','Reopened'],next:['下一步','Next'],
 delay:['预计延期','Likely delay'],blocked_until:['预计解除阻塞日期','Expected unblock date'],
 blocked:['阻塞','Blocked'],overdue:['逾期','Overdue'],failure:['连续失败或退回','Repeated failure or return'],
 backlog:['待验收 ≥ 24 小时','Review ≥ 24 h'],overload:['本周估时超出容量','Over capacity this week'],due:['三天内到期','Due in three days'],
 on_time:['按期率','On-time rate'],first_pass:['一次通过率','First pass'],rework:['返工率','Rework'],
 cycle_hours:['发布至验收','Publish to acceptance'],waiting_hours:['送验等待','Review wait'],blocked_hours:['阻塞时长','Blocked time'],
 ai_completed:['AI 执行成功率','AI completion'],case_reuse:['案例引用率','Case reuse'],manual:['手动','Manual']
}
export function label(key:string){return labels[key]?tr(...labels[key]):key}
export function beijing(d=new Date()){return new Date(d.getTime()+28800000).toISOString().slice(0,16)}
export function display(value:string){
 if(!value)return tr('未知','Unknown')
 if(value.length<=10)return value
 return beijing(new Date(value)).replace('T',' ')
}
export function evidenceUrl(value:string){
 try{
  const u=new URL(value)
  return u.protocol==='https:'&&!u.username&&!u.password&&!u.search&&!u.hash?u.href:''
 }catch{return ''}
}
export type Choice={id:string,number:string,title:string}
export type EventRow={id:string,task_id:string|null,number:string|null,kind:string,occurred_at:string,
 source:string,event_id:string,evidence_ref:string,editable:boolean,outcome?:string,automated:boolean,version:number,
 history:{at:string,reason:string,before:string|null,after:string|null}[]}
export type Source={id:string,name:string,enabled:boolean}
export type Timeline={tasks:Choice[],items:EventRow[],sources:Source[],manage:boolean,writable:boolean}
export type Brief={start:string,end_exclusive:string,team:boolean,cadence:string,standup:Record<string,string[]>,
 items:{task_id:string,title:string,number:string,status:string,progress?:number|null,due_date?:string,blocked_reason?:string,accepted_at:string,risk:string,next_step:string,missing:boolean,
 evidence:{id:string,version?:number,kind:string,at:string,ref?:string,outcome?:string,source?:string,minutes?:number}[]}[]}
export type Risk={source:string,rule:string,title:string,number:string,task_id:string,at:string,updated_at:string,version:number,
 owner:string,dismissed:boolean,basis:string|number|{blocked_until:string,due_date:string}|{minutes:number,capacity:number,tasks:string[]}}
export type Risks={metric_cutoff?:string,historical?:boolean,unknown?:string[],workloads:{owner:string|null,minutes:number,missing:number,capacity:number|null,utilization:number|null,task_ids:string[]}[],week_start:string,day_planned:string[],day_complete:string[],week_planned:string[],week_complete:string[],start:string|null,as_of:string,complete:boolean,paused:boolean,manage:boolean,disabled:string[],rules:string[],
 items:Risk[],tasks:Record<string,string>,accepted:number,missing_estimates:number,
 metrics:Record<string,{value:number|null,n?:number,total:number,sources:string[],matched?:string[],
   hours?:Record<string,number>,batches?:Record<string,{n:number,total:number}>}>}
