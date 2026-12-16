<script setup lang="ts">
import {computed} from 'vue'
import {locale} from '../i18n'
import {fmtDate} from '../domain'

interface TaskEntry {task_number?:string|null;expires_at?:string|null}
interface Reservation extends TaskEntry {device?:number|null;status:string}
export interface Impact {
 credentials:{delegated:boolean;project_count:number;expires_at?:string|null}[]
 devices:{client:string;mode:string;credential?:number|null}[]
 leases:(TaskEntry & {credential?:number|null})[]
 dispatches:Reservation[]
 relays:Reservation[]
 accounts:{verified:boolean}[]
 subscriptions:{cadence:string;team:boolean;recipients:number}[]
 notifications:{status:string;sender?:number|null;task_number?:string|null;count:number}[]
}
const props=defineProps<{impact:Impact}>()
const tr=(zh:string,en:string)=>locale.value==='en-US'?en:zh
const clients:Record<string,string>={codex:'Codex',claude:'Claude',codebuddy:'CodeBuddy',cursor:'Cursor'}
const labels:Record<string,[string,string]>={
 disabled:['已关闭','Disabled'],paused:['已暂停','Paused'],automatic:['自动领取','Automatic'],
 directed:['只接指定任务','Directed only'],interactive:['对话执行','Conversation'],
 pending:['待处理','Pending'],retry:['待重试','Retry queued'],preview:['预览','Preview'],
 failed:['失败','Failed'],sending:['发送中','Sending'],authorized:['已授权','Authorized'],
 running:['执行中','Running'],frozen:['交接中','In handoff'],ready:['等待接手','Ready to resume'],
 launching:['启动中','Starting'],weekly:['周报','Weekly'],daily:['日报','Daily'],monthly:['月报','Monthly']
}
const label=(key:string)=>Object.hasOwn(labels,key)?tr(...labels[key]):tr('未标明','Unspecified')
const refNo=(zh:string,en:string,no?:number|null)=>no?tr(zh,en)+' '+no:''
const device=(no?:number|null)=>refNo('设备','Device',no)
const keyNo=(no?:number|null)=>refNo('凭证','Credential',no)
const sender=(no?:number|null)=>refNo('发信账号','Sender',no)
const expiry=(v?:string|null)=>v?tr('到期时间 ','Expires ')+fmtDate(v):''
const task=(v:TaskEntry)=>v.task_number||tr('不在本次移交任务中','Outside the transfer list')
const entries=computed(()=>{
 const i=props.impact
 return [
  ...i.devices.map((d,n)=>[device(n+1),clients[d.client]||tr('其他客户端','Other client'),label(d.mode),keyNo(d.credential)]),
  ...i.credentials.map((k,n)=>[keyNo(n+1),k.delegated?tr('为他人签发','Issued for others'):tr('本人使用','Personal'),
   k.project_count?tr('指定项目 ','Specified projects ')+k.project_count:tr('未指定项目','No projects specified'),expiry(k.expires_at)]),
  ...i.leases.map(l=>[tr('任务领取记录','Task claim'),task(l),keyNo(l.credential),expiry(l.expires_at)]),
  ...i.dispatches.map(d=>[tr('派单','Dispatch'),task(d),device(d.device),label(d.status),expiry(d.expires_at)]),
  ...i.relays.map(r=>[tr('自动接力','Relay'),task(r),device(r.device),label(r.status),expiry(r.expires_at)]),
  ...i.accounts.map((a,n)=>[sender(n+1),a.verified?tr('曾通过验证','Previously verified'):tr('未验证','Unverified')]),
  ...i.subscriptions.map(s=>[s.team?tr('团队报告','Team report'):tr('个人报告','Personal report'),label(s.cadence),tr('收件人数 ','Recipients ')+s.recipients]),
  ...i.notifications.map(n=>[tr('邮件','Mail')+' × '+n.count,label(n.status),sender(n.sender),n.task_number])
 ].map(fields=>fields.filter(Boolean).join(' · '))
})
</script>
<template>
 <details v-if="entries.length" class="impact">
  <summary>{{tr('核对设备、授权与邮件明细','Review devices, access and mail')}}</summary>
  <p>{{tr('编号仅用于核对本次预览。停用授权无法停止设备上已经启动的命令。','Numbers refer to this preview only. Revocation cannot stop a command already running on a device.')}}</p>
  <ul><li v-for="(entry,i) in entries" :key="i">{{entry}}</li></ul>
 </details>
</template>
<style scoped>
.impact{border-block:1px solid var(--el-border-color-lighter,#dae4df);padding:10px 0;overflow-wrap:anywhere}
summary{cursor:pointer;font-weight:600}
p{color:var(--el-text-color-regular,#40544f);margin:8px 0}
ul{list-style:none;margin:0;padding:0}
li{padding:4px 0;font-variant-numeric:tabular-nums}
</style>
