import {defineStore} from 'pinia'
import {newRequestId} from '../browserCrypto'
import type {Plan} from './plan'
import type {Execution,Submission} from './work'

export type Customer={id:string;name:string}
export type Space={id:string;owner_id:string;name:string;timezone:string;status:'active'|'archived';version:number}
export type Group='decision'|'review'|'active'|'waiting'|'closed'
export type Entry={
 id:string;title:string;due_at:string;customer:Customer;group:Group;waiting_since:string;impact:number;
 next:string;blocker:string;status:string;decision_id?:string
}
export type DecisionBox={unread:number;items:{id:string;read:boolean;created_at:string;href:string}[]}
export type Choice='manual'|'evidence'|'generic'|'change'|'pause'
export type Decision={
 issue?:import('./quality').Issue;reason?:string
 revision:Record<string,string|number>;current_id?:string
 answer?:{id:string;option:Choice;at:string;waiting_stop:boolean;reapprove:boolean;plan_version:number}
 id:string;goal_id:string;version:number;kind:string;state:string;overdue:boolean;due_at:string;read_at?:string
 sources:(Evidence&{value:string|null})[];plan_version:number;plan_digest:string;fact_digest:string
 direct:string[];indirect:string[];independent:string[];ready:string[];recommendation:Choice;options:Choice[]
 cost:{max_minutes:number;amount:number|null}
}
export type Evidence={id:string;name:string;version:number;sha256:string;location:string;customer_id:string}
export type Match={id:string;title:string;status:string}
export type Target={project_id:string;project_name:string;team_id:string;team_name:string}
export type Transfer={
 id:string;version:number;status:'preview'|'confirmed'|'cancelled';draft_number?:string
 target:Target;copy:Record<string,string>;scope:{project_members:number;team_members:number}
 fingerprint:string;created_at:string;decided_at?:string
}
export type Scope={
 budget?:import('./budget').Policy
 adjustment?:{quality_rework?:boolean;affected:string[];proposed_digest:string;read_only_step:string|null;writer:null|{version:number;limit_minutes:number};reorder:boolean}
 level:string;expires_at:string;max_attempts:number;max_minutes:number;devices:string[];directory:string;forbidden:string[]
 materials:Evidence[];tools:Record<string,string[]>;roles:Record<string,number>;bound:{round:number;plan_version:number}
}
export type Authorization={
 status:string;version:number;permitted:boolean;reason:string;scheduler:string;devices:{id:string;name:string;client:string;version:string}[]
 scope:Scope|null;fingerprint:string;history:{action:string;version:number;at:string;fingerprint:string}[]
}
export type ControlAction='pause'|'resume'|'takeover'|'cancel'
export type ControlEntry={
 version:number;action:ControlAction;state:string;created_at:string;applied_at:string|null;stopped_at:string|null;reason:string
 proof:{source:'device'|'no_writer';directory?:string|null;code?:string;generation?:number;epoch?:number;device_id?:string;never_started?:boolean
  registered:{kind:string;sha256:string;id:string}[];local_files:{kind:string;sha256:string}[];receipt_id?:string}
 checks:{plan_version:number;grant_version:number;online_devices?:string[];automatic_limit?:string}
}
export type ControlState={
 waiting:boolean;actions:ControlAction[];latest:ControlEntry|null;history:ControlEntry[];remaining:string[]
 budget:{pending:number;unknown:number;reserved_seconds:number;commitments:Record<string,number>}
}
export type Goal={
 control?:ControlState
 quality?:import('./quality').Quality
 autonomy?:import('./autonomy').Autonomy
 decisions?:Decision[]
 authorization?:Authorization
 plan:Plan|null
 execution:Execution|null;criteria_map:Record<string,string>
 submissions:Submission[];external:Record<string,string>
 delivery_gaps?:{step:string;code:string;filename:string;recovery:string}[]
 transfers:Transfer[]
 id:string;version:number;owner_id:string;space_id:string;title:string;due_at:string;customer:Customer
 criteria:string[];materials:Evidence[];channel:string;source_id:string;similar:Match[];created_at:string
 allowed_actions:string[];history:{action:string;created_at:string}[]
 task:{id:string;number:string;status:string;version:number;blocked_reason:string;ai_execution_confirmed:boolean}
}

function localTime(time:Date,zone:string){
 const parts=new Intl.DateTimeFormat('en-CA',{timeZone:zone,year:'numeric',month:'2-digit',day:'2-digit',
   hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(time)
 const fields=Object.fromEntries(parts.map(p=>[p.type,p.value]))
 return fields.year+'-'+fields.month+'-'+fields.day+'T'+fields.hour+':'+fields.minute
}
export const displayTime=(value:string,zone:string)=>localTime(new Date(value),zone).replace('T',' ')

export function forFriday(zone:string,time=new Date()){
 const current=localTime(time,zone)
 const date=new Date(current.slice(0,10)+'T17:00:00Z')
 date.setUTCDate(date.getUTCDate()+(5-date.getUTCDay()+7)%7)
 if(date.toISOString().slice(0,16)<=current)date.setUTCDate(date.getUTCDate()+7)
 return date.toISOString().slice(0,16)
}

// 使用空间的当地时刻，浏览器所属时区不参与计算。不存在的时间和重复时刻要求另选。
export function instant(input:string,zone:string){
 if(!/^\d{4}-\d\d-\d\dT\d\d:\d\d$/.test(input))return null
 const base=Date.parse(input+'Z')
 if(!Number.isFinite(base))return null
 const matches=new Set<number>()
 for(const offset of [-1,0,1]){
  const probe=base+offset*86400000
  const result=base+probe-Date.parse(localTime(new Date(probe),zone)+'Z')
  if(Number.isFinite(result)&&localTime(new Date(result),zone)===input)matches.add(result)
 }
 return matches.size===1?new Date([...matches][0]!).toISOString():null
}

export function matchCustomer(text:string,customers:Customer[]){
 const matches=customers.filter(c=>text.includes(c.name))
 return matches.length===1?matches[0]!.id:''
}

export function agenda(rows:Entry[],now:number){
 const groups:Record<Group,Entry[]>={decision:[],review:[],active:[],waiting:[],closed:[]}
 for(const row of rows)groups[row.group].push(row)
 for(const group of Object.values(groups))group.sort((a,b)=>
   Number(Date.parse(b.due_at)<now)-Number(Date.parse(a.due_at)<now)||b.impact-a.impact||
   Date.parse(a.waiting_since)-Date.parse(b.waiting_since)||a.id.localeCompare(b.id))
 return groups
}

const empty=()=>({title:'',customer:'',due:'',source:newRequestId(),criteria:'',materialName:'',content:'',
                  selected:[] as {id:string;version:number;location:string}[]})

// 仅在当前标签页内存保留编辑内容。重连后只加载最新记录，不排队重放任何写入。
export const useDesk=defineStore('opcDesk',{
 state:()=>({key:'',draft:empty(),notes:{} as Record<string,string>,selected:'',manual:false,editing:false}),
 actions:{
  bind(owner:string,space:string,status:string){
   const key=JSON.stringify([owner,space,status])
   if(this.key===key)return
   this.$reset()
   this.key=key
  },
  clearForm(){this.draft=empty();this.editing=false}
 }
})
