<script setup lang="ts">
import SpecialChecks from './SpecialChecks.vue'
import {computed,ref} from 'vue'
import {api} from '../api/client'
import {tr} from '../personal'
import {newRequestId} from '../browserCrypto'
import {broadcastChange} from '../workspaceBoundary'
import type {Goal} from './desk'
import PlanningPanel from './PlanningPanel.vue'
import {artifact,roleLabel,type Plan,type PlanNode} from './plan'

const props=defineProps<{goal:Goal;locked:boolean}>()
const emit=defineEmits<{changed:[]}>()
const draft=ref<Plan>(),history=ref<Plan[]>([]),past=ref<Plan>(),busy=ref(false),error=ref('')
const reason=ref(''),adjusted=ref(false),request=ref('')
const scopeReviewed=ref(false),planning=ref(false)
const plan=computed(()=>past.value||draft.value||props.goal.plan)
const endpoint=computed(()=>'/opc/goals/'+props.goal.id)
const allowed=(action:string)=>props.goal.allowed_actions.includes(action)
const dirty=()=>{adjusted.value=true;request.value='';scopeReviewed.value=false}
async function run(fn:()=>Promise<void>){
 if(props.locked||busy.value)return
 error.value='';busy.value=true
 try{await fn()}catch(e){error.value=(e as Error).message}
 finally{busy.value=false}
}
function propose(p:Plan){
 draft.value=p;past.value=undefined;adjusted.value=false;request.value=''
 scopeReviewed.value=false
 reason.value=tr('核对总经理建议','Reviewed GM proposal')
}
function preview(edited=false){
 if(!allowed('preview'))return
 void run(async()=>{
  const body={expected_version:props.goal.version,...edited&&{nodes:draft.value?.nodes},
    ...edited&&draft.value?.check_analysis&&{proposal_id:draft.value.proposal_id}}
  const result:Plan=await api(endpoint.value+'/preview','POST',body)
  draft.value=result;past.value=undefined;adjusted.value=false;request.value=''
  scopeReviewed.value=false
  if(!reason.value&&!props.goal.plan)reason.value=tr('首次确认 G17 步骤','Initial G17 plan')
 })
}
function save(){
 const p=draft.value
 if(!p||planning.value||!allowed('save_plan')||adjusted.value||!reason.value.trim()||past.value||
     (p.check_analysis&&!scopeReviewed.value))return
 void run(async()=>{
  request.value ||= newRequestId()
  await api(endpoint.value+'/plans','POST',{expected_version:p.goal_version,previous_version:p.previous_version,
    fingerprint:p.fingerprint,proposal_id:p.proposal_id,nodes:p.nodes,reason:reason.value,request_id:request.value,
    ...p.check_analysis&&{scope_reviewed:scopeReviewed.value}})
  draft.value=undefined
  emit('changed')
  broadcastChange('personal')
 })
}
function versions(){void run(async()=>{history.value=(await api(endpoint.value+'/plans')).items})}
function link(n:PlanNode,other:string){
 n.requires=n.requires.includes(other)?n.requires.filter(key=>key!==other):[...n.requires,other]
 dirty()
}
function checkName(k:string){
 return ({check_document:tr('核对文件和验收意见','Verify document and notes'),cite_version:tr('核实引用版本','Verify version references'),
 no_customer_version:tr('排除客户版本号','Exclude customer versions'),matching_versions:tr('比对两个文件版本','Compare both files'),
 draft_only:tr('核实仅为草稿','Check draft status'),review_all:tr('逐项核实证据','Review all evidence')} as Record<string,string>)[k]||k
}
function changeText(value:unknown){
 if(value==null)return '—'
 if(Array.isArray(value)&&value.every(v=>v&&typeof v==='object'&&v.subject))return value.map(r=>r.subject).join(' · ')||'—'
 if(Array.isArray(value)&&value.every(v=>v&&typeof v==='object'&&v.name))return value.map(r=>r.name+' v'+r.version).join(' · ')
 return typeof value==='object'?JSON.stringify(value):String(value)
}
</script>

<template>
 <section class="plan-panel">
  <div class="line">
   <h3>{{tr('办理计划','Work plan')}} <small v-if="goal.plan">v{{goal.plan.version}}</small></h3>
   <div class="tools">
    <button v-if="goal.plan" class="link" :disabled="locked||busy" @click="versions">{{tr('历史版本','History')}}</button>
    <button v-if="allowed('preview')" class="button" :disabled="locked||busy||planning" @click="preview()">{{goal.criteria.length===1?tr('预演文档计划','Preview document'):tr('预演六步计划','Preview six steps')}}</button>
   </div>
  </div>
  <p v-if="!plan">{{tr('本地预演不会开工、预约设备或请求模型。','Local preview uses no model and reserves no device.')}}</p>
  <PlanningPanel v-if="allowed('preview')" :key="goal.id+goal.version" :goal="goal" :locked="locked||busy" @local="preview()" @proposal="propose" @pending="planning=$event"/>
  <div v-if="history.length" class="tools">
   <button v-for="h in history" :key="h.id" class="link" @click="past=h">v{{h.version}} · {{h.reason}}</button>
   <button v-if="past" class="button" @click="past=undefined">{{tr('返回当前','Back to current')}}</button>
  </div>
  <div v-if="plan" class="snapshot">
   <p v-if="past"><b>{{tr('只读历史','Read-only revision')}} v{{past.version}}</b></p>
   <p v-else-if="draft"><b>{{tr('预演 · 尚未保存','Preview · Unsaved')}}</b></p>
   <p>{{plan.template==='single'?tr('单份文档','Single document'):'G17'}} · {{plan.policy.work_start}} – {{plan.policy.work_end}} · {{tr('每单上限','Limit')}} {{plan.policy.max_minutes}} min</p>
   <p>{{tr('禁止外发、业务写入、修改来源和终验。未授权的返工由本人决定。','No sending, business writes, source edits or final approval. Unapproved rework requires the owner.')}}</p>
   <div v-if="plan.gaps[0]?.reason==='version_conflict'" class="warn">{{tr('起始版本不一致，请本人核对。受影响步骤','Starting versions disagree. Affected steps')}}　{{plan.affected?.join(' · ')}}</div>
   <div v-else-if="plan.gaps.length" class="warn">{{tr('S1 缺少版本依据。可先办理 S2，其他步骤等待前置成果。','S1 needs version evidence. S2 can proceed independently.')}}</div>
   <div v-if="plan.review_disclosure==='same_model_profile'" class="warn">{{tr('复核使用相同模型配置，需本人终验。','Review shares the model profile. Owner sign-off is required.')}}</div>
   <p v-if="plan.context_refs?.length" class="warn">{{tr('仅作专项补充，不证明版本','Additional context only, no version evidence')}}　{{plan.context_refs.join(' · ')}}</p>
   <p v-if="plan.source_recheck" class="warn">{{tr('资料已更换，原语义建议已失效。当前仅保留新版资料的本地规则结果，请重新核对。','Sources changed. The previous suggestions expired. Review the local checks for the new sources.')}}</p>
   <SpecialChecks v-if="plan.special_checks?.length||plan.check_analysis" :items="plan.special_checks" :materials="plan.materials" :analysis="plan.check_analysis"/>
   <p v-else-if="plan.template==='G17'&&draft&&!past&&plan.materials.length" class="warn">
    {{tr('未提取到明确的专项范围。请核对资料，可在来源中用“核查范围”列举业务对象。','No explicit customer scope found. Check the source and list the business areas to verify.')}}
   </p>
   <div v-if="plan.authorization_diff" class="scope-diff inset">
    <b>{{plan.proposal_id?tr('总经理建议，待本人核对','GM proposal · Check before saving'):tr('模板规划','Template plan')}}</b>
    <p>{{tr('新增','Added')}} {{plan.authorization_diff.added.join(' · ')||'—'}}　{{tr('移除','Removed')}} {{plan.authorization_diff.removed.join(' · ')||'—'}}　{{tr('变更','Changed')}} {{plan.authorization_diff.changed.join(' · ')||'—'}}</p>
    <p>{{tr('规划调用','Planning calls')}} {{plan.cost.model_calls}}　{{tr('预估用量上限','Estimated token limit')}} {{plan.cost.planning_tokens||0}} Token</p>
    <small>{{tr('输入','Inputs')}}　{{plan.materials.map(m=>m.name+' v'+m.version).join(' · ')||tr('无附件','No attachments')}}</small>
   </div>
   <details>
    <summary>{{tr('验收项与输入版本','Criteria and inputs')}}</summary>
    <p v-for="(item,k) in plan.criteria" :key="k">{{k}} · {{item}}
     <small v-for="v in plan.verification?.[k]" :key="v.step">{{v.step}}　{{v.outputs.map(artifact).join(' + ')}} · {{checkName(v.method)}}</small>
    </p>
    <p v-for="m in plan.materials" :key="m.id">{{m.name}} · v{{m.version}} · {{m.location}}</p>
   </details>
   <ol class="steps" :aria-label="tr('依赖图','Dependency graph')">
    <li v-for="n in plan.nodes" :key="n.id" class="node">
     <div><b>{{n.id}}　{{n.outputs.map(artifact).join(' + ')}}</b>
      <small>{{roleLabel(n.role)}} v{{plan.roles[n.role]?.version}} · {{n.manual?tr('本人','Manual'):tr('待授权','Needs approval')}} · {{n.timeout}} min</small>
     </div>
     <div><strong>{{n.requires.length?tr('等待 ','Needs ')+n.requires.join(' + '):tr('独立开始','Independent')}}</strong>
      <small>{{tr('验收项','Criteria')}} {{n.criteria.join(' / ')}} · {{tr('重试','Retries')}} {{n.retries}}</small>
     </div>
     <details v-if="draft&&!past" class="adjust">
      <summary>{{tr('调整','Adjust')}}</summary>
      <fieldset :disabled="busy||locked||planning" @input="dirty">
       <label>{{tr('限时（分钟）','Timeout (min)')}}<input v-model.number="n.timeout" type="number" min="1" :max="plan.roles[n.role]?.limit_minutes"></label>
       <label>{{tr('重试上限','Retry limit')}}<input v-model.number="n.retries" type="number" min="0" max="2"></label>
       <label v-if="plan.roles[n.role]?.profile==='codex'"><input v-model="n.manual" type="checkbox">{{tr('改由本人办理','Work manually')}}</label>
       <label v-if="n.id==='S4'"><input type="checkbox" :checked="n.requires.includes('S2')" @change="link(n,'S2')">{{tr('也等 S2','Also wait for S2')}}</label>
      </fieldset>
     </details>
    </li>
   </ol>
   <div v-if="plan.changes.length" class="diff">
    <b>{{tr('与前版的差异','Changes since previous version')}}</b>
    <p v-for="d in plan.changes" :key="d.target">{{roleLabel(d.target)}} · {{changeText(d.before)}} → {{changeText(d.after)}}</p>
   </div>
   <div v-if="draft&&!past&&allowed('save_plan')" class="save-plan">
    <label for="plan-reason">{{tr('修订说明','Revision reason')}}</label>
    <input id="plan-reason" v-model="reason" maxlength="500" @input="request=''">
    <label v-if="draft.check_analysis&&!adjusted" class="review-scope">
     <input v-model="scopeReviewed" type="checkbox" :disabled="busy||locked||planning" @change="request=''">
     {{tr('已对照原件核对专项、排除项和未采纳片段','I checked the proposed scope and omitted passages against the sources')}}
    </label>
    <button v-if="adjusted" class="button primary" :disabled="busy||locked||planning" @click="preview(true)">{{tr('核对调整','Validate changes')}}</button>
    <button v-else class="button primary" :disabled="busy||locked||planning||!reason.trim()||Boolean(draft.check_analysis&&!scopeReviewed)" @click="save">{{tr('保存计划版本','Save plan revision')}}</button>
   </div>
  </div>
  <div v-if="error" role="alert" class="warn">{{error}}</div>
 </section>
</template>

<style scoped>
.plan-panel{border-top:1px solid var(--rule);padding:16px 0;margin-top:20px}
.review-scope{display:flex;align-items:flex-start;gap:6px;margin:12px 0}
.scope-diff,details{overflow-wrap:anywhere}
details small{display:block}
.steps{padding:0;margin:10px 0 0}
.node{display:grid;grid-template-columns:1.5fr minmax(115px,1fr) auto;align-items:center;padding:11px 0;list-style:none;border-top:1px solid var(--rule);gap:9px}
.node small{display:block}
.node strong{color:var(--green);font-size:13px}
.adjust{border:0;margin:0}
.adjust summary{text-align:right}
.adjust[open]{grid-column:1/-1}
.adjust[open] summary{text-align:left}
.adjust fieldset{display:flex;flex-wrap:wrap;gap:12px}
.adjust input[type=number]{max-width:100px;margin:0}
.diff{border-left:3px solid #579880;padding-left:12px;overflow-wrap:anywhere}
@media(max-width:600px){.node{grid-template-columns:minmax(0,1fr) auto}.node>div:first-child{grid-column:1/-1}.node{gap:4px}.node summary{padding:6px 0}}
</style>
