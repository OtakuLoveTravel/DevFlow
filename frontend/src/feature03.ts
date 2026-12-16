import type {Row} from './domain'
import {ref} from 'vue'
import {locale} from './i18n'
import {api} from './api/client'

export const label = (zh:string, en:string) => locale.value === 'en-US' ? en : zh
export const request = (path:string, method='GET', body?:unknown) => api('/feature-03'+path,method,body)
export function useAction(){
 const error=ref(''), busy=ref(false)
 async function run(action:()=>Promise<void>){
  if(busy.value)return
  busy.value=true
  error.value=''
  try{await action()}catch(e){error.value=(e as Error).message}finally{busy.value=false}
 }
 return {error,busy,run}
}

export type Signal={id:string;seq:number;task_id:string;action:string;at:string;current:{number:string}}
export function mergeEvents(previous:Signal[], page:{items:Signal[];visible_ids:string[]}){
 const visible=new Set(page.visible_ids)
 const items=new Map(previous.map(item=>[item.id,item]))
 for(const item of page.items)if(!items.has(item.id))items.set(item.id,item)
 return [...items.values()].filter(item=>visible.has(item.task_id)).sort((a,b)=>b.seq-a.seq).slice(0,100)
}

export function shiftDays(from:string, to:string){
 const days=(Date.parse(to)-Date.parse(from))/86400000
 return Number.isInteger(days)&&Math.abs(days)<=365 ? days : 0
}

export function shiftedDate(value:string, days:number){
 const stamp=Date.parse(value)+days*86400000
 if(!Number.isInteger(days)||!Number.isFinite(stamp))return ''
 const date=new Date(stamp)
 return date.getUTCFullYear()>=1&&date.getUTCFullYear()<=9999 ? date.toISOString().slice(0,10) : ''
}

const terms:Record<string,[string,string]>={
  inbox:['收件箱','Inbox'], feishu:['飞书','Feishu'], dingtalk:['钉钉','DingTalk'], wecom:['企业微信','WeCom'],
  task:['任务','Task'], channel:['企业消息','Channel'], mail:['邮件','Email'], rule:['规则','Rule'], execution:['执行','Execution'],
  created:['已创建','Created'], deferred:['已延后','Deferred'], paused:['已暂停','Paused'], reminded:['已提醒','Reminded'],
  sending:['发送中','Sending'], sent:['已发送','Sent'], skipped:['已跳过','Skipped'], unknown:['待核对','Unconfirmed'],
  failed:['失败','Failed'], verified:['已核实','Verified'], publish:['发布','Published'], start:['开始','Started'],
  submit:['提交验收','Submitted'], accept:['验收通过','Accepted'], reject:['退回','Returned'], pause:['暂停','Paused'],
  resume:['恢复','Resumed'], edit:['编辑','Edited'], reschedule:['调整排期','Rescheduled'], progress:['更新进度','Progress'],
  cancel:['终止','Cancelled'], reassign:['改派','Reassigned'], create:['创建','Created'], claim:['认领','Claimed'],
  comment:['评论','Comment'], activity:['开发活动','Activity'], return_accepted:['验收后退回','Reopened']
}
export function messageTerm(code:string){
 return Object.hasOwn(terms,code) ? label(...terms[code]) : code
}


// The backend returns the newest notice first. Keep its date even when another notice
// has a more useful task action, and retain every ID for independent read/snooze state.
const order = ['review','returned','failed','blocked','assigned','authorization','due','stale','unknown','reminder','following']
const rank = (kind:string) => order.includes(kind) ? order.indexOf(kind) : order.length
export function groupNotices(items:Row[]){
 const groups=new Map<string,Row[]>()
 for(const item of items){
  const key=item.task_id?'task:'+item.task_id:'message:'+item.id
  const messages=groups.get(key)
  if(messages)messages.push(item)
  else groups.set(key,[item])
 }
 return Array.from(groups,([key,messages])=>{
  const reasons=[...new Set<string>(messages.map(m=>m.kind))].sort((a,b)=>rank(a)-rank(b))
  const primary=messages.find(m=>m.kind===reasons[0])||messages[0]
  return {key,messages,reasons,primary,latest:messages[0],unread:messages.some(m=>!m.read)}
 })
}
