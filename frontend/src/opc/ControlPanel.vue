<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {tr} from '../personal'
import {displayTime,type ControlAction,type ControlState,type Goal} from './desk'
import {money,costReason} from './budget'
import {useOperation} from './work'

const props=defineProps<{goal:Goal;control:ControlState;locked:boolean;zone:string}>()
const emit=defineEmits<{changed:[]}>()
const {writing,problem,write,getFile}=useOperation(props,()=>emit('changed'))
const action=ref<ControlAction>(),reason=ref('')
const last=computed(()=>props.control.latest)
const files=computed(()=>props.goal.execution?.steps.flatMap(n=>[n.attempt,...n.history]
 .flatMap(a=>a?.files||[])).filter(f=>last.value?.proof.registered.some(r=>r.id===f.id&&r.sha256===f.sha256))||[])
const label=(k:ControlAction)=>({
 pause:tr('暂停目标','Pause goal'),takeover:tr('本人接管','Take over'),
 resume:tr('恢复办理','Resume work'),cancel:tr('终止目标','End goal')
})[k]
const effect=(k:ControlAction)=>({
 pause:tr('立即停止派发。原端停机得到核实后，主单才会暂停。','Stop dispatch now and pause after the device confirms it stopped.'),
 takeover:tr('收回本单授权。确认停机后保留原有文件，未通过的步骤交由本人重新办理。','Withdraw access. Keep files and redo unverified steps after the device stops.'),
 resume:tr('重新核对计划、岗位、期限、设备和在途费用。恢复后由本人办理，自动执行须重新授权。','Recheck the plan, roles, due time, devices and budget. Resume manually and approve any automation again.'),
 cancel:tr('停机核实后终止本单，关闭待决和调度，保留历史。终止后不能恢复。','After stop verification, close this goal, decisions and dispatch. History stays available. This cannot be undone.')
})[k]
const result=(k:ControlAction)=>({
 pause:tr('目标已暂停','Paused'),takeover:tr('已交由本人接管','Taken over'),
 resume:tr('已恢复本人办理','Resumed manually'),cancel:tr('目标已终止','Ended')
})[k]
const date=(s:string)=>displayTime(s,props.zone)
function select(k?:ControlAction){ action.value=k;reason.value='';problem.value='' }
watch(()=>props.locked,locked=>{if(locked&&!writing.value)select()})
function confirm(){
 if(action.value&&reason.value.trim()&&props.control.actions.includes(action.value)){
  void write('control',{action:action.value,reason:reason.value.trim(),confirmed:true})
 }
}
</script>
<template>
 <section class="goal-control" aria-live="polite">
  <div v-if="last" :class="control.waiting?'warn':'inset'">
   <div class="line">
    <strong v-if="control.waiting">{{label(last.action)}} · {{tr('请求已收，等待原端停机','Request received. Waiting for stop proof.')}}</strong>
    <strong v-else>{{tr('最近操作','Last action')}} · {{result(last.action)}}</strong>
    <small>{{date(last.created_at)}}</small>
   </div>
   <p v-if="control.waiting">{{tr('已冻结新派发。原目录仍受保护，可以下载已收文件。请让原设备联网并核对停机状态。','Dispatch is frozen. Keep the original folder locked. Download received files or reconnect the device to verify its stop.')}}</p>
   <p v-else-if="last.proof.never_started&&last.stopped_at">{{tr('原端已核实，执行进程未启动','Device verified that work never started')}} · {{date(last.stopped_at)}}</p>
   <p v-else-if="last.stopped_at">{{tr('原端已停止','Device stopped')}} · {{date(last.stopped_at)}}</p>
   <p v-else>{{tr('核对时无在途设备写入','No device was writing at the time of the check.')}}</p>
   <p v-if="last.proof.code">{{last.proof.code}} · {{tr('尝试','Attempt')}} {{last.proof.generation}} · {{tr('本地已登记','Local records')}} {{last.proof.local_files.length}} · {{tr('平台已收','Received')}} {{last.proof.registered.length}}</p>
   <p v-if="control.remaining.length">{{tr('尚未办理完','Remaining')}}　{{control.remaining.join('、')}}</p>
   <p>{{tr('在途预留','Reserved')}} {{control.budget.reserved_seconds}} {{tr('秒','sec')}} · {{tr('待结算','Unsettled')}} {{control.budget.pending}} · {{tr('报价未知','Unpriced')}} {{control.budget.unknown}}
    <span v-for="(v,k) in control.budget.commitments" :key="k"> · {{money(v,k)}}</span>
   </p>
   <p v-if="last.checks.online_devices">{{tr('恢复时可用设备','Devices available on resume')}} {{last.checks.online_devices.length}} · {{tr('自动执行须重新授权','New approval required for automation')}}
    <span v-if="last.checks.automatic_limit"> · {{costReason(last.checks.automatic_limit)}}</span>
   </p>
   <button v-for="f in files" :key="f.id" class="row" :disabled="locked" @click="getFile(f)">{{f.filename}} · {{f.sha256.slice(0,12)}}</button>
   <button v-if="control.waiting" class="button" :disabled="locked||writing" @click="emit('changed')">{{tr('核对停机状态','Check stop status')}}</button>
   <details>
    <summary>{{tr('操作记录与停机证明','History and stop proof')}} · {{control.history.length}}</summary>
    <div v-for="entry in control.history" :key="entry.version" class="record">
     <b>{{label(entry.action)}} · {{date(entry.created_at)}}</b>
     <p>{{entry.reason}}</p>
     <p v-if="entry.state==='superseded'">{{tr('已改为终止请求','Replaced by an end request')}}</p>
     <p v-if="entry.applied_at">{{tr('生效时间','Applied')}} {{date(entry.applied_at)}} · {{tr('计划','Plan')}} v{{entry.checks.plan_version}}</p>
     <p v-if="entry.proof.device_id">{{tr('设备','Device')}} {{entry.proof.device_id}} · {{tr('代次','Epoch')}} {{entry.proof.epoch}}</p>
     <p v-if="entry.stopped_at">{{entry.proof.never_started?tr('原端确认未启动','Verified no worker started'):tr('原端已停止','Device stopped')}} {{date(entry.stopped_at)}}</p>
     <p v-if="entry.proof.receipt_id">{{tr('结果回执','Result receipt')}} {{entry.proof.receipt_id}}</p>
     <p v-if="entry.proof.directory">{{tr('原端目录','Device folder')}}　{{entry.proof.directory}}</p>
     <p v-for="f in entry.proof.local_files" :key="f.kind">{{f.kind}} · {{f.sha256}} ·
      {{entry.proof.registered.some(r=>r.kind===f.kind&&r.sha256===f.sha256)?tr('平台已收','Received'):tr('仅保留在原端','Only on original device')}}</p>
    </div>
   </details>
  </div>
  <div v-if="!action" class="control-actions">
   <button v-for="key in control.actions" :key="key" class="link" :class="{late:key==='cancel'}" :disabled="locked||writing" @click="select(key)">{{label(key)}}</button>
  </div>
  <fieldset v-else class="inset" :disabled="locked||writing">
   <b>{{label(action)}} · {{goal.task.number}}</b>
   <p>{{effect(action)}} {{tr('仅作用于当前目标。','Only this goal is affected.')}}</p>
   <label for="control-reason">{{tr('操作原因','Reason')}}</label>
   <textarea id="control-reason" v-model="reason" maxlength="500" rows="2"/>
   <div class="control-actions">
    <button class="button primary" :disabled="!reason.trim()" @click="confirm">{{tr('确认','Confirm ')}}{{label(action)}}</button>
    <button class="link" @click="select()">{{tr('返回','Back')}}</button>
   </div>
  </fieldset>
  <p v-if="problem" role="alert" class="warn">{{problem}}</p>
 </section>
</template>
<style scoped>
.goal-control{margin:8px 0 14px;overflow-wrap:anywhere}
.control-actions{display:flex;gap:6px 20px;flex-wrap:wrap}
.goal-control .late{color:#974121}
.goal-control .record{border-top:1px solid var(--rule);padding:10px 0}
.goal-control .button{margin-top:6px}
.goal-control p{margin-top:5px}
</style>
