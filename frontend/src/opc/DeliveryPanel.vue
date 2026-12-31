<script setup lang="ts">
import SpecialChecks from './SpecialChecks.vue'
import {computed,ref,watch} from 'vue'
import {tr} from '../personal'
import {useDesk,type Goal} from './desk'
import {artifact} from './plan'
import {useOperation} from './work'

const props=defineProps<{goal:Goal;locked:boolean}>()
const emit=defineEmits<{changed:[]}>()
const {write,getFile,writing,problem}=useOperation(props,()=>emit('changed'))
const desk=useDesk(),marked=ref<string[]>([]),confirmed=ref(false),intent=ref('')
const allowed=(a:string)=>props.goal.allowed_actions.includes(a)
const manifestId=computed(()=>props.goal.execution?.steps.find(s=>s.id==='S6')?.attempt?.id)
const latest=computed(()=>props.goal.submissions[0])
const blocked=computed(()=>!!props.goal.delivery_gaps?.length)
const restore=computed<Record<string,string>>(()=>({
 restore:tr('文件不可用或摘要不符。恢复清单中的原文件后刷新，或退回对应步骤重做。','File unavailable or changed. Restore the original and refresh, or return the step.'),
 source:tr('来源版本发生变化。退回并重新确认材料及计划。','Source changed. Return and reconfirm inputs and plan.'),
 rework:tr('重新办理受影响的步骤并复核，再汇总送验。','Redo and verify the affected steps before submission.'),
 grant:tr('执行范围已失效。先确认停机，再由本人核对计划和本轮授权。','Grant no longer valid. Confirm stop and review this plan and grant.'),
 stop:tr('请先核实原设备是否停止，并核对已有产物和回执。','Check the original device has stopped and reconcile files and receipts.')
}))
const key=computed(()=>allowed('submit')?'summary-'+manifestId.value:'review-'+latest.value?.delivery_id)
const ready=computed(()=>!!intent.value&&(!blocked.value||intent.value==='reject')&&confirmed.value&&!!desk.notes[key.value]?.trim()&&!!marked.value.length
 &&(intent.value==='reject'||marked.value.length===Object.keys(props.goal.criteria_map).length))
const labels=computed<Record<string,string>>(()=>({send:tr('外发','Sending'),implementation:tr('实施','Implementation'),
 deployment:tr('部署','Deployment'),settlement:tr('结算','Settlement')}))
function submit(){
 if(allowed('submit')&&manifestId.value&&desk.notes[key.value]?.trim())
  void write('submit',{manifest_id:manifestId.value,summary:desk.notes[key.value]})
}
function review(){
 if(!allowed('review')||!ready.value||!latest.value)return
 const {delivery_id,delivery_version,round,fingerprint}=latest.value
 void write('review',{delivery_id,delivery_version,round,fingerprint,decision:intent.value,
  criteria:marked.value,opinion:desk.notes[key.value],confirmed:confirmed.value})
}
function reset(){marked.value=[];confirmed.value=false}
watch([key,blocked],()=>{reset();intent.value=''})
</script>
<template>
 <section class="delivery">
  <h3>{{tr('交付与本人终验','Delivery and sign-off')}}</h3>
  <div class="external"><small v-for="(v,k) in goal.external" :key="k">{{labels[k]}} · {{v==='not_recorded'?tr('无记录','No record'):tr('待核实','Unverified')}}</small></div>
  <div v-if="problem" role="alert" class="warn">{{problem}}</div>
  <div v-if="blocked" class="inset gap-list" role="status">
   <b>{{tr('送验或通过前需处理','Resolve before submission or acceptance')}}</b>
   <p v-for="(gap,i) in goal.delivery_gaps" :key="i">
    <b>{{gap.step}} {{gap.filename}}</b>　{{restore[gap.recovery]}} <small>{{gap.code}}</small>
   </p>
  </div>
  <form v-if="allowed('submit')" class="inset" @submit.prevent="submit">
   <label for="delivery-summary">{{tr('本轮交付说明','Delivery summary')}}</label>
   <textarea id="delivery-summary" v-model="desk.notes[key]" rows="3" maxlength="5000" required/>
   <p>{{tr('请先核对下方 S6 清单。送验后需本人另行确认。','Check the S6 manifest below. Sign-off is a separate decision.')}}</p>
   <button type="submit" class="button primary" :disabled="blocked||locked||writing||!desk.notes[key]?.trim()">{{tr('提交本轮验收','Submit for review')}}</button>
  </form>
  <details v-for="(d,index) in goal.submissions" :key="d.delivery_id" class="release" :open="index===0">
   <summary>{{tr('交付','Delivery')}} v{{d.delivery_version}} · {{tr('计划','Plan')}} v{{d.plan_version}} ·
    {{d.decision==='accept'?tr('本人已验收','Accepted'):d.decision==='reject'?tr('已退回','Returned'):tr('待本人确认','Your decision needed')}}
   </summary>
   <small>{{tr('交付编号','Delivery ID')}} {{d.delivery_id}} · {{tr('清单指纹','Digest')}} {{d.fingerprint.slice(0,12)}}</small>
   <p v-if="d.origin==='auto'" class="round-proof">
    {{tr('由总经理汇总送验','Submitted by the GM')}} · {{tr('轮次','Round')}} {{d.round}}
    · {{tr('授权','Grant')}} v{{d.authorization_version}}
   </p>
   <p>{{d.summary}}</p>
   <p v-if="d.manifest.versions.version_from">{{tr('版本依据','Versions')}} {{d.manifest.versions.version_from}} → {{d.manifest.versions.version_to}}</p>
   <p v-for="m in d.manifest.materials" :key="m.id">{{m.name}} v{{m.version}} · {{m.location}} · {{m.sha256.slice(0,12)}}</p>
   <SpecialChecks :items="d.manifest.special_checks" :materials="d.manifest.materials"
    :reviews="d.manifest.special_review" :sha="d.manifest.files.find(f=>f.kind==='checklist')?.sha256"/>
   <div v-for="(line,k) in d.manifest.criteria" :key="k" class="criterion">
    <b>{{k}}　{{d.criteria_map[k]}}</b>
    <p>{{line.passed?tr('复核通过','Check passed'):tr('未通过','Failed')}} · {{line.evidence}}</p>
    <small v-if="d.evidence_index?.[k]" class="evidence-route">
     {{d.evidence_index[k]!.steps.join(' → ')}}
     <span v-if="d.evidence_index[k]!.sources"> · {{tr('上列来源','Sources above')}}</span>
     <span v-for="kind in d.evidence_index[k]!.kinds" :key="kind"> · {{artifact(kind)}}</span>
    </small>
   </div>
   <button v-for="file in d.manifest.files" :key="file.id" class="row" @click="getFile(file)">
    <span>{{artifact(file.kind)}} · {{file.filename}}</span>
    <small>{{d.changed_files.includes(file.kind)?tr('本版新增或变更','New or changed'):tr('沿用','Retained')}} · {{file.sha256.slice(0,12)}}</small>
   </button>
   <p v-if="d.opinion" class="opinion">{{d.criteria?.join(' / ')}}　{{d.opinion}}</p>
   <form v-if="index===0&&allowed('review')" class="inset" @submit.prevent="review">
    <fieldset :disabled="locked||writing">
     <legend>{{tr('仅核对本版交付','Review this version only')}}</legend>
     <div class="tools">
      <label><input type="radio" v-model="intent" value="accept" :disabled="blocked" @change="reset">{{tr('通过本版','Accept this version')}}</label>
      <label><input type="radio" v-model="intent" value="reject" @change="reset">{{tr('退回本版','Return this version')}}</label>
     </div>
     <template v-if="intent">
      <p>{{intent==='accept'?tr('请逐项核对全部标准。','Check every criterion.'):tr('请指定需要修正的验收项。','Select the criteria to correct.')}}</p>
      <label v-for="(item,k) in d.criteria_map" :key="k">
       <input type="checkbox" v-model="marked" :value="k" @change="confirmed=false">{{k}} · {{item}}
      </label>
      <label for="final-opinion">{{tr('本人终验意见','Owner review notes')}}</label>
      <textarea id="final-opinion" v-model="desk.notes[key]" @input="confirmed=false" rows="2" maxlength="2000" required/>
      <label><input v-model="confirmed" type="checkbox">{{tr('我已核对本轮清单和文件','I checked this manifest and its files')}} v{{d.delivery_version}}</label>
      <button type="submit" class="button primary" :disabled="!ready">{{intent==='accept'?tr('确认验收通过','Confirm acceptance'):tr('确认退回','Confirm return')}}</button>
     </template>
    </fieldset>
   </form>
  </details>
 </section>
</template>
<style scoped>
.delivery{margin-top:20px;border-top:1px solid var(--rule);padding-top:18px}
.external{display:flex;flex-wrap:wrap;gap:5px 16px}
.criterion{padding:10px 0}
.criterion b{font-weight:600}
.gap-list{border-left:3px solid #ad7316}
.round-proof,.evidence-route{color:var(--green);font-weight:600}
.delivery{overflow-wrap:anywhere}
.release .opinion{padding:10px;background:#f4f8f6;border-radius:6px}
.delivery form button{margin-top:10px}
.delivery .tools{display:flex;flex-wrap:wrap;justify-content:flex-start;gap:8px 24px}
.delivery .tools label{display:inline-flex;align-items:center;white-space:nowrap;gap:5px}
.delivery .tools input{width:auto;min-width:0;margin:0}
</style>
