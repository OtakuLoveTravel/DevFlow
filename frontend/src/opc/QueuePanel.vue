<script setup lang="ts">
import {ref,watch} from 'vue'
import {api} from '../api/client'
import {tr} from '../personal'
import {displayTime,type Goal} from './desk'
import {useOperation} from './work'

type State={reason:string;code:string|null;pinned:boolean;can_pin:boolean;next_at:string|null;attempts:number;seconds:number;disabled:string}
const props=defineProps<{goal:Goal;zone:string;locked:boolean;describe:(key:string)=>string}>()
const emit=defineEmits<{changed:[]}>()
const {write,problem,writing}=useOperation(props,()=>emit('changed'))
const info=ref<State>(),reading=ref(false),error=ref('')
let serial=0
async function read(){
 const request=++serial
 reading.value=true
 error.value=''
 try{
  const state:State=await api('/opc/goals/'+props.goal.id+'/queue')
  if(request===serial)info.value=state
 }catch(e){
  if(request===serial)error.value=(e as Error).message
 }finally{if(request===serial)reading.value=false}
}
defineExpose({read})
watch(()=>[props.goal.id,props.goal.version],()=>{info.value=undefined;void read()},{immediate:true})
const explain=(key:string)=>({
 capacity:tr('设备占用，空闲后再排入','Device busy. Queues when free.'),
 offline:tr('设备离线，等心跳恢复','Offline. Waiting for heartbeat.'),
 workspace:tr('产物目录不可写，请检查执行端','Check write access on the runner.'),
 quality_decision:tr('复核未通过，等本人决定','Review failed. Awaiting owner.'),
 waiting_inputs:tr('等待前置步骤或补充材料','Waiting for steps or input'),
 waiting:tr('等待核对执行条件','Checking dispatch conditions'),
 reserved:tr('已预约，等待设备领取','Reserved. Waiting for device.'),
 reported:tr('平台已收结果，等待原端停机','Reported. Awaiting confirmed stop.'),
 interrupted:tr('本次中断，请核对产物后再办理','Interrupted. Check outputs first.'),
 failed:tr('执行失败，请本人处理','Execution failed. Owner review required.'),
 held_result:tr('已保留结果，待本人核对','Result held for owner review'),
 running:tr('正在办理','Running'),stop_unknown:tr('尚未证实停机，禁止换机','Stop unconfirmed. Device switch blocked.'),
 outside_hours:tr('等待工作时段','Outside working hours'),
 attempt_limit:tr('尝试次数已用完，请本人处理','Attempt limit reached. Owner review required.'),
 step_scope:tr('步骤不在批准范围','Step outside grant'),
 budget:tr('剩余时间不足，请核对额度或手动办理','Insufficient time. Check budget or work manually.'),
 permission:tr('执行权限不足，已停止重试','Access denied. No retries.'),
 retry_exhausted:tr('已达重试上限，请本人处理','Retry limit reached. Owner review required.'),
 retry_wait:tr('瞬时故障，等待重试','Temporary failure. Retry scheduled.'),
 changed:tr('状态已变化，请刷新核对','State changed. Refresh to check.'),
 pending_review:tr('已送验，等待本人决定','Sent for owner review'),
 accepted:tr('本人已验收','Accepted by owner')
} as Record<string,string>)[key]||props.describe(key)
</script>
<template>
 <div class="inset queue-panel">
  <div class="line"><b>{{tr('个人队列','My queue')}}</b>
   <button class="link" :disabled="reading" @click="read">{{tr('刷新队列','Refresh queue')}}</button>
  </div>
  <template v-if="info">
   <p aria-live="polite">{{info.code}} {{explain(info.reason)}}</p>
   <small>{{tr('已尝试','Attempts')}} {{info.attempts}} / {{goal.authorization?.scope?.max_attempts}}
    · {{tr('已用','Used')}} {{info.seconds}} s</small>
   <p v-if="info.next_at">{{tr('最早重试','Earliest retry')}}　{{displayTime(info.next_at,zone)}} {{zone}}</p>
   <div v-if="info.can_pin" class="line">
    <button class="button" :disabled="writing||locked||reading" @click="write('pin',{pinned:!info.pinned})">
     {{info.pinned?tr('取消置顶','Unpin'):tr('在个人队列置顶','Pin in my queue')}}</button>
    <small>{{tr('仅调整等待顺序，不中断在途任务','Reorders waiting work only')}}</small>
   </div>
  </template>
  <p v-if="error||problem" role="alert" class="warn">{{error||problem}}</p>
 </div>
</template>
