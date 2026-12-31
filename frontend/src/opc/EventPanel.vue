<script setup lang="ts">
import {ref,watch} from 'vue'
import {api} from '../api/client'
import {tr} from '../personal'
import type {Goal} from './desk'
import {artifact} from './plan'

type Recovery={
 local:null|{local_digest:string;round:number;elapsed_ms:number;saved_at:string;observed_at:string}
 received:string[];missing:string[];action:string
 delivery:null|{id:string;version:number;round:number;at:string}
 decision:null|'accept'|'reject';decided_at:string|null
}

type Progress={
 leases:{code:string;epoch:number;version:number;generation:number;status:string;receipt_id?:string;stopped_at?:string;recovery?:Recovery
    denials:{reason:string;operation:string;generation:number;version:number}[]}[]
 disabled:string;pending:number;events:{kind:string;sequence:number;result:string|null;due_at:string}[]
 cursor:null|{sequence:number;ready:string[];state:string;reason:string;checked_at:string;next_at?:string
   proof:{lease_active:boolean;lease_version:number;delivery_version:number;attempts:number;outputs:number}}
}
const props=defineProps<{goal:Goal}>()
const emit=defineEmits<{checked:[]}>()
const info=ref<Progress>(),error=ref(''),busy=ref(false)
let epoch=0
watch(()=>props.goal.id,()=>{epoch++;busy.value=false;error.value='';info.value=undefined})
const time=(value:string)=>new Date(value).toLocaleString()
const label=(value:string)=>({
 scheduler_off:tr('服务调度已停用，只读进度仍可查看。','Scheduler off. Progress remains available.'),
 dispatch_paused:tr('本人已暂停本空间自动派发。','Dispatch paused for this space.'),
 automation_off:tr('个人自动派发未开放。可查看记录或撤回后手动办理。','Automatic dispatch is off. View the log or withdraw and work manually.'),
 pilot_off:tr('试点已关闭','Pilot closed'),applied:tr('已核对','Applied'),superseded:tr('已过时','Superseded'),
 ready:tr('已就绪','Ready'),held:tr('等待条件','Waiting'),stop_unknown:tr('旧端停机未确认','Previous runner stop unconfirmed'),
 in_flight:tr('有步骤在途','Step in progress'),revoked:tr('已撤回','Revoked'),pending_review:tr('等待本人验收','Awaiting owner review'),
 approval_required:tr('等待双层确认','Awaiting approval'),device_returned:tr('设备恢复','Device returned'),
 authorize:tr('本轮执行授权','Execution grant'),approve_plan:tr('本人批准计划','Owner approved'),publish:tr('发布','Published'),
 quality_decision:tr('复核未通过，等本人决定','Review failed. Awaiting owner.'),
 evidence_changed:tr('前置回执或文件已变化','Predecessor receipt or file changed'),
 held_result:tr('已保留结果，待本人核对','Result held for owner review'),
 reported:tr('已回报，待确认停机','Reported, stop pending'),
 local_check:tr('等待原端核对本机文件与进程。不能据此换机。','Check the original device and files before switching.'),
 complete_upload:tr('原设备确认授权和租约仍有效后，只补传缺少的文件。','After grant and lease checks, upload only missing files on the original device.'),
 confirm_stop:tr('已有平台回执，原端仅需核对停机。','Receipt found. Confirm stop on the original device.'),
 check:tr('暂停续办。核实原端停机和产物，交本人处理。','On hold. Check the original process and files with the owner.'),
 closed:tr('本次已关闭，不重复执行。','Attempt closed. Do not rerun.'),
 await_owner:tr('已送验，不再派发，等待本人。','Submitted. Waiting for owner.'),
 reviewed:tr('本轮已有本人决定。','Owner decision recorded.'),
 accept:tr('本人已验收','Owner accepted'),reject:tr('本人已退回','Owner returned'),
 running:tr('办理中','Running'),stopped:tr('停机已确认','Stopped'),failed:tr('本次办理未完成','Attempt failed'),
 step_stopped:tr('核实停机并释放','Released after stop'),step_claimed:tr('设备领取','Claimed by runner'),
 step_reported:tr('平台已收结果','Platform received'),device_revoked:tr('撤销连接','Connection revoked'),
 STOP_REQUIRED:tr('需原端确认停止','Stop required'),GRANT_CHANGED:tr('授权变化','Grant changed'),
 LEASE_CONFLICT:tr('租约或尝试已变更','Lease or attempt changed'),INVENTORY_REQUIRED:tr('需核对产物','Check outputs'),
 RECEIPT_REQUIRED:tr('需核对平台回执','Check receipt'),
 pin:tr('更改置顶','Pin changed'),attempt_failed:tr('本次办理失败','Attempt failed'),
 budget_changed:tr('预算变更','Budget changed'),bill_recorded:tr('账单已记入','Statement recorded'),
 plan_adjusted:tr('已按授权调整计划','Plan adjusted'),decision_answered:tr('已答复','Answered'),
 reconsider:tr('范围变更待批准','Scope needs approval'),sources:tr('材料换版','Sources changed'),retry_due:tr('到期重试','Retry due'),revoke:tr('撤回授权','Access withdrawn'),
 waiting_inputs:tr('等待所需输入','Waiting for inputs'),reconcile:tr('恢复核对','Reconciliation'),
 report:tr('步骤回报','Step report'),upload:tr('已上传','Uploaded'),start:tr('开始步骤','Started'),verify:tr('核实','Verified'),
 review:tr('本人决定','Owner decision'),submit:tr('送验','Submitted'),pending:tr('待处理','Pending')
} as Record<string,string>)[value]||value
function kind(value:string){
 const [name,...keys]=value.split(':')
 return [label(name||value),...keys].join(' ')
}
async function load(){
 if(busy.value)return
 busy.value=true;error.value=''
 const request=++epoch
 const id=props.goal.id
 try{
  const data=await api('/opc/goals/'+id+'/events')
  if(request===epoch&&id===props.goal.id){info.value=data;emit('checked')}
 }
 catch(e){if(request===epoch){info.value=undefined;error.value=(e as Error).message}}
 finally{if(request===epoch)busy.value=false}
}
</script>
<template>
 <div class="schedule">
  <p class="warn" v-if="info?.disabled??goal.authorization?.scheduler">{{label(info?.disabled??goal.authorization?.scheduler??'')}}</p>
  <details @toggle="($event.target as HTMLDetailsElement).open&&load()">
   <summary>{{tr('调度进度与恢复依据','Scheduling and recovery')}}</summary>
   <button class="link" :disabled="busy" @click="load">{{tr('刷新进度','Refresh progress')}}</button>
   <p v-if="!info&&!busy&&!error">{{tr('暂无核对记录。','No reconciliation records yet.')}}</p>
   <p v-if="error" role="alert">{{error}}</p>
   <div v-if="info">
    <b>{{tr('待处理事件','Pending events')}} {{info.pending}}</b>
    <template v-if="info.cursor">
     <p v-if="info.pending">{{tr('还有事件待处理。以下是上次调度快照，请以下方最新回执为准。','Updates pending. Check the latest receipts below the scheduler snapshot.')}}</p>
     <p>{{tr('上次调度核对','Last scheduler check')}}　{{new Date(info.cursor.checked_at).toLocaleString()}}</p>
     <p>#{{info.cursor.sequence}} · {{label(info.cursor.reason||info.cursor.state)}}　{{info.cursor.ready.join(' · ')}}</p>
     <p>{{tr('尝试','Attempts')}} {{info.cursor.proof.attempts}} · {{tr('产物','Files')}} {{info.cursor.proof.outputs}} · {{tr('已送验版本','Submission')}} {{info.cursor.proof.delivery_version}}</p>
     <p v-if="info.cursor.proof.lease_active">{{tr('写租约尚未释放','Write lease still held')}} v{{info.cursor.proof.lease_version}}</p>
     <p v-if="info.cursor.next_at">{{tr('下次核对','Next check')}}　{{new Date(info.cursor.next_at).toLocaleString()}}</p>
    </template>
    <p v-if="!info.leases.length">{{tr('还没有设备领取记录。','No device claims yet.')}}</p>
    <div v-else class="inset">
     <b>{{tr('设备领取与停机记录','Claims and stops')}}</b>
     <div v-for="(record,index) in info.leases" :key="record.epoch" class="attempt-record">
      <p><b>#{{record.epoch}} · {{record.code}}</b> · {{tr('尝试','Attempt')}} {{record.generation}}
       · {{tr('租约','Lease')}} v{{record.version}} · {{label(record.status)}}</p>
      <div v-if="record.recovery&&(index===0||record.recovery.delivery)" class="recovery" role="status">
       <strong>{{tr('恢复依据','Recovery evidence')}}</strong>
       <p v-if="record.recovery.local">
        {{tr('执行端已登记本机保存','Local save reported')}} · {{time(record.recovery.local.saved_at)}}
        · {{record.recovery.local.local_digest.slice(0,12)}}
       </p>
       <p v-else>{{tr('本机是否已保存待核实','Local save unverified')}}</p>
       <p v-if="record.recovery.received.length">{{tr('平台已有文件','Files received')}} · {{record.recovery.received.map(artifact).join(' / ')}}</p>
       <p v-if="record.recovery.missing.length" class="warn">{{tr('待补文件','Missing files')}} · {{record.recovery.missing.map(artifact).join(' / ')}}</p>
       <p>{{record.receipt_id?tr('平台已收步骤结果','Step received'):tr('尚无步骤回执','No step receipt')}}</p>
       <p v-if="record.recovery.delivery">{{tr('正式交付','Submission')}} v{{record.recovery.delivery.version}} · {{record.recovery.delivery.id}}</p>
       <p v-else-if="record.code==='S6'">{{tr('本次尚未送验','This attempt has no submission')}}</p>
       <p v-if="record.recovery.decision&&record.recovery.decided_at">{{label(record.recovery.decision)}} · {{time(record.recovery.decided_at)}}</p>
       <b>{{record.recovery.action==='report'?tr('本机已存，平台尚未收齐结果。核对原端后补回报。','Local save reported. Verify and finish reporting.'):label(record.recovery.action)}}</b>
      </div>
      <p v-if="record.receipt_id">{{tr('步骤回执','Step receipt')}}　{{record.receipt_id}}</p>
      <p v-if="record.stopped_at">{{tr('已停机','Stopped')}}　{{new Date(record.stopped_at).toLocaleString()}}</p>
      <p v-for="(n,i) in record.denials" :key="i">{{tr('拒绝','Rejected')}} v{{n.version}} · {{label(n.reason)}}</p>
     </div>
    </div>
    <p v-for="e in info.events" :key="e.sequence">#{{e.sequence}}　{{kind(e.kind)}} · {{label(e.result||'pending')}} · {{new Date(e.due_at).toLocaleString()}}</p>
   </div>
  </details>
 </div>
</template>
<style scoped>
.attempt-record{overflow-wrap:anywhere;padding:8px 0;border-top:1px solid var(--rule)}
.recovery{padding:10px 12px;border-left:3px solid var(--green);background:#f1f7f5}
.recovery p{margin:5px 0}
.recovery b{color:var(--green)}
</style>
