<script setup lang="ts">
import {computed,ref} from 'vue'
import {api} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {tr} from '../personal'
import {broadcastChange} from '../workspaceBoundary'
import {displayTime,type Decision,type Evidence,type Goal,type Choice} from './desk'
import DecisionAnswer from './DecisionAnswer.vue'
import {qualityText} from './quality'

const props=defineProps<{goal:Goal;card:Decision;zone:string;locked:boolean}>()
const emit=defineEmits<{changed:[];proof:[source:Evidence]}>()
const busy=ref(false),problem=ref(''),key=newRequestId()
const labels=computed<Record<Choice,string>>(()=>({
 evidence:tr('补充现场证据，重新核对起始版本','Add on-site evidence and check the starting version'),
 generic:tr('先做通用部分，具体版本继续等待','Prepare a generic outline only'),
 change:tr('改为通用手册，先重新批准计划和授权','Switch to a generic guide and approve the new plan and scope'),
 manual:tr('撤回本轮授权，由本人接手返工','Revoke this grant and take over rework'),
 pause:tr('暂停办理，核实停机后再接管','Pause and confirm the worker stopped before takeover')
}))
const conflict=computed(()=>props.card.kind==='version_conflict')
const open=computed(()=>props.card.state==='open')
async function read(){
 if(busy.value||props.locked||!open.value)return
 busy.value=true;problem.value=''
 try{
  await api('/opc/decisions/'+props.card.id+'/read','POST',{request_id:key,expected_version:props.card.version})
  emit('changed')
  broadcastChange('personal')
 }catch(e){problem.value=(e as Error).message}finally{busy.value=false}
}
</script>

<template>
 <details class="decision-panel" :id="'decision-'+card.id" :open="open">
  <summary>
   {{open?tr('待决','Decision needed'):tr('历史问题','Earlier question')}} · {{card.issue?tr('复核未通过，需本人决定','Review failed. Owner decision needed'):conflict?tr('升级起始版本以哪份记录为准？','Which starting version applies?'):tr('缺少起始版本依据','Starting version evidence is missing')}}
  </summary>
  <p v-if="card.state==='cancelled'||card.state==='accepted'" class="deadline">{{tr('目标已结束，待决已关闭','Goal and decision closed')}} · {{tr('计划','Plan')}} v{{card.plan_version}}</p>
  <p v-else class="deadline">{{tr('最迟答复','Answer by')}} {{displayTime(card.due_at,zone)}} · {{tr('计划','Plan')}} v{{card.plan_version}}</p>
  <p v-if="open&&card.overdue" role="status" class="warn">{{tr('已到期，未自动同意。请核对新的期限和计划。','Overdue. No approval was given. Review the deadline and plan.')}}</p>
  <div v-if="card.sources.length" class="decision-proof">
   <button v-for="r in card.sources" :key="r.id" type="button" :disabled="locked" @click="emit('proof',r)">
    <strong>{{r.value||tr('版本不明','Unknown')}}</strong>
    <span>{{r.name}} · v{{r.version}}</span><small>{{r.location}} · {{r.sha256.slice(0,10)}}</small>
   </button>
  </div>
  <div v-if="card.issue" class="advice">
   <strong>{{qualityText(card.reason||'quality_decision')}} · {{card.issue.target}} · {{card.issue.criterion}}</strong>
   <p>{{card.issue.filename}} · {{card.issue.location}} · {{card.issue.sha256.slice(0,12)}}</p>
   <p>{{tr('预期','Expected')}}　{{card.issue.expected}}</p>
   <p>{{tr('已停止自动派发。请在返工与版本对照中核对原件，再决定接手或暂停。','Dispatch paused. Compare the files before taking over or pausing.')}}</p>
  </div>
  <div v-else class="advice">
   <strong>{{tr('建议补充现场证据','Obtain current evidence')}}</strong>
   <p>{{conflict?tr('两份记录的起始版本不同。选错会影响检查表、回退说明和回复草稿。','The versions disagree. This affects the checklist, rollback notes and reply draft.'):tr('缺少来源，无法确认升级路径。','The upgrade path needs a source.')}}</p>
  </div>
  <dl class="impact">
   <dt>{{tr('直接受阻','Directly blocked')}}</dt><dd>{{card.direct.join('、')}}</dd>
   <dt>{{tr('间接受阻','Downstream')}}</dt><dd>{{card.indirect.join('、')||'—'}}</dd>
   <dt>{{tr('可继续','Ready')}}</dt>
   <dd>{{card.ready.length?card.ready.join('、')+tr(' 通用骨架，不引用争议版本',' Generic outline only'):tr('无就绪步骤','None ready')}}</dd>
   <dt>{{tr('时间与费用','Time and cost')}}</dt>
   <dd>{{tr('最多','Up to')}} {{card.cost.max_minutes}} {{tr('分钟','min')}} · {{card.cost.amount==null?tr('费用未知','Cost unknown'):card.cost.amount}}</dd>
  </dl>
  <p v-if="card.answer" role="status" class="answer-receipt">
   {{tr('已记录','Recorded')}} · {{displayTime(card.answer.at,zone)}} · {{labels[card.answer.option]}}
   <span v-if="card.answer.reapprove">{{tr('此次变更要求重新批准计划','This change required reapproval of plan')}} v{{card.answer.plan_version}}</span>
   <span v-else-if="card.answer.waiting_stop&&goal.task.ai_execution_confirmed">{{tr('等待原端核实停机','Waiting for stop confirmation')}}</span>
  </p>
  <DecisionAnswer v-if="open&&card.options.length" :card="card" :goal="goal" :locked="locked" :labels="labels" @changed="emit('changed')"/>
  <p v-else-if="open&&!card.overdue">{{tr('请先核对在途办理或暂停状态，完成后刷新。','Review any active work or pause before refreshing.')}}</p>
  <a v-if="card.current_id" :href="'#decision-'+card.current_id">{{tr('查看新版问题','Open the latest question')}}</a>
  <div v-if="open" class="line notice-action">
   <small>{{card.read_at?tr('已读，仍待决定','Read, still pending'):tr('已读不会批准计划或放行步骤','Reading never approves the plan or releases work')}}</small>
   <button v-if="!card.read_at" type="button" class="link" :disabled="busy||locked" @click="read">{{tr('标为已读','Mark read')}}</button>
  </div>
  <p v-else>{{tr('保留原依据，不能再次答复。','This record is read-only.')}}</p>
  <p v-if="problem" class="warn" role="alert">{{problem}}</p>
 </details>
</template>

<style scoped>
.decision-panel{border:1px solid #d6dfdb;border-left:4px solid #aa6c1f;border-radius:10px;padding:clamp(12px,2vw,20px);margin:14px 0;scroll-margin:12px;color:#153b31;overflow-wrap:anywhere}
.decision-panel>summary{font-size:17px;line-height:1.5;font-weight:650;cursor:pointer}
.decision-panel .deadline{margin-top:5px}
.decision-proof{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(170px,100%),1fr));gap:10px;margin:14px 0}
.decision-proof button{background:#f4f8f6;color:#14503e;border:1px solid #d8e7df;border-radius:8px;padding:10px 13px;font:inherit;text-align:left;min-width:0;overflow-wrap:anywhere;cursor:pointer}
.decision-proof button:hover{border-color:var(--green)}
.decision-proof strong,.decision-proof small{display:block}
.decision-proof strong{font-size:22px;margin-bottom:4px;font-variant-numeric:tabular-nums}
.advice{margin-top:12px}
.advice p{margin-top:4px}
.impact{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:5px 18px;font-size:14px;line-height:1.55}
.impact dt{color:var(--muted)}
.impact dd{margin:0;font-weight:550}
.decision-panel .answer-receipt{padding:10px;background:#eef6f1;border-radius:6px;color:#17553e;margin-bottom:10px}
.answer-receipt span{display:block;font-weight:600}
.notice-action{margin-top:8px}
</style>
