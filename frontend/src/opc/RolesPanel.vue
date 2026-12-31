<script setup lang="ts">
import {computed,ref,onMounted} from 'vue'
import {api} from '../api/client'
import {tr} from '../personal'
import {newRequestId} from '../browserCrypto'
import {levelLabel} from './autonomy'
import AutonomyLevels from './AutonomyLevels.vue'
import {broadcastChange} from '../workspaceBoundary'

type Receiver={id:string;scheme:string;host:string;model:string;provider:string}
type Policy={template:string;work_start:string;work_end:string;max_minutes:number;ceiling:string;planner:string;planning_tokens:number;recipient:Receiver|null}
const receivers=ref<Receiver[]>([]),model=ref('')
type Role={key:string;name:string;version:number;skill:string;skill_version:number;enabled:boolean;limit_minutes:number
 profile:string;read:string[];write:string[];tools:string[];conditions:string[];output:string;policy?:Policy}
const props=defineProps<{locked:boolean;zone:string}>()
const emit=defineEmits<{close:[]}>()
const rows=ref<Role[]>([]),actions=ref<string[]>([]),history=ref<Role[]>([]),edit=ref<Role>()
const same=ref(false),saving=ref(false),error=ref(''),msg=ref(''),demo=ref<{recipient:string;external_calls:number;report:string}>()
const active=computed(()=>edit.value?.key)
const labels=computed<Record<string,string>>(()=>({
 manager:tr('总经理','General manager'),checker:tr('资料核对员','Source checker'),writer:tr('文档员','Writer'),reviewer:tr('复核员','Reviewer'),
 goal:tr('目标','Goal'),approved_summaries:tr('批准的摘要，专项片段需另行同意','Approved summaries, separate consent for check passages'),run_status:tr('执行状态','Run status'),
 output_index:tr('成果索引','Output index'),sources:tr('授权来源','Approved sources'),checked_facts:tr('核对结论','Checked facts'),
 template:tr('模板','Template'),predecessors:tr('前置成果','Predecessor results'),outputs:tr('产物','Outputs'),
 criteria:tr('验收项','Criteria'),necessary_sources:tr('必要来源','Necessary sources'),attempt_outputs:tr('本次尝试的产物区','Current attempt output folder'),
 propose:tr('建议','Propose'),summarize:tr('汇总','Summarize'),read_source:tr('查阅','Read'),cite:tr('引用','Cite'),
 read_input:tr('读输入','Read input'),write_output:tr('写产物','Write output'),compare:tr('比对','Compare'),
 manifest:tr('计划、建议与交付清单','Plan, advice and manifest'),version_table:tr('版本依据表','Version evidence table'),
 editable_files:tr('可编辑文件和清单','Editable files and manifest'),criterion_report:tr('逐项复核意见','Review by criterion')
}))
const label=(values:string[])=>values.map(k=>labels.value[k]||k).join(' · ')||tr('无','None')
function select(row:Role){
 edit.value=JSON.parse(JSON.stringify(row))
 model.value=row.policy?.recipient?.id||''
 history.value=[];msg.value='';error.value=''
}
async function refresh(key='manager'){
 const data=await api('/opc/roles')
 receivers.value=data.planner_options||[]
 rows.value=data.items.map((row:Role)=>row.key==='manager'?{...row,policy:data.policy}:row)
 actions.value=data.allowed_actions;same.value=data.review_disclosure==='same_model_profile'
 select(rows.value.find(r=>r.key===key)!)
}
async function run(fn:()=>Promise<void>){
 if(saving.value||props.locked)return
 error.value='';msg.value='';saving.value=true
 try{await fn()}catch(e){error.value=(e as Error).message}
 finally{saving.value=false}
}
let last={key:'',id:''}
function save(){
 const r=edit.value
 if(!r||!actions.value.includes('revise'))return
 void run(async()=>{
  const fields={enabled:r.enabled,skill_version:r.skill_version,profile:r.profile,limit_minutes:r.limit_minutes,
   ...r.policy&&{template:r.policy.template,work_start:r.policy.work_start,work_end:r.policy.work_end,max_minutes:r.policy.max_minutes,
    planner:r.policy.planner, ceiling:r.policy.ceiling, planning_tokens:r.policy.planning_tokens,
    ...r.policy.planner==='server'&&{model_ref:model.value}}}
  const key=JSON.stringify([r.key,r.version,fields])
  if(key!==last.key)last={key,id:newRequestId()}
  await api('/opc/roles/'+r.key,'PUT',{...fields,expected_version:r.version,request_id:last.id})
  await refresh(r.key)
  msg.value=tr('新版已保存。既有计划仍保留原版。','Saved. Existing plans keep their original revision.')
  broadcastChange('personal')
 })
}
function showHistory(){
 void run(async()=>{history.value=(await api('/opc/roles/'+active.value+'/history')).items})
}
function sample(){
 void run(async()=>{demo.value=await api('/opc/roles/sample','POST',{template:'G17'})})
}
onMounted(()=>void run(()=>refresh()))
</script>

<template>
 <section class="sheet roles-panel">
  <div class="line">
   <h2>{{tr('AI 总经理与岗位','AI manager and roles')}}</h2>
   <button class="link" @click="emit('close')">{{tr('收起配置','Close settings')}}</button>
  </div>
  <div class="inset line">
   <div><b>{{levelLabel(rows.find(r=>r.key==='manager')?.policy?.ceiling)}}</b>
    <p>{{tr('新配置用于新目标。保存不会发送材料、发布主单或启用设备。','New goals use the new settings. Saving never shares data, publishes tasks or activates devices.')}}</p>
   </div>
   <button v-if="actions.includes('sample')" class="button" :disabled="locked||saving" @click="sample">{{tr('用示例预演','Try a sample')}}</button>
  </div>
  <AutonomyLevels/>
  <div v-if="demo" class="sample">
   <strong>{{tr('合成材料 · 仅本地处理','Synthetic data · Local only')}} · {{tr('外部调用','External calls')}} {{demo.external_calls}}</strong>
   <p>{{tr(demo.report,'Sample G17 has conflicting starting versions. Confirm the source while preparing a version-free checklist.')}}</p>
   <p>{{tr('业务写入、发送客户及终验均被拒绝。这些动作需由本人另行办理。','Business writes, sending and final sign-off require the owner.')}}</p>
  </div>
  <div v-if="same" class="warn">{{tr('文档与复核使用相同模型配置。复核为全新会话，不能视为独立人工验收。','Writing and review share a model profile. A fresh session does not constitute independent human approval.')}}</div>
  <div class="tabs">
   <button v-for="r in rows" :key="r.key" class="button" :class="{primary:r.key===active}" :disabled="saving" :aria-pressed="r.key===active" @click="select(r)">
    {{labels[r.key]}} · v{{r.version}} {{r.enabled?'':tr('停用','Off')}}
   </button>
  </div>
  <form v-if="edit" @submit.prevent="save">
   <dl>
    <dt>{{tr('任务与技能','Task and skill')}}</dt><dd>{{tr('文件','Document')}} · {{edit.skill}} v{{edit.skill_version}}</dd>
    <dt>{{tr('可读','Read')}}</dt><dd>{{label(edit.read)}}</dd>
    <dt>{{tr('可写','Write')}}</dt><dd>{{label(edit.write)}}</dd>
    <dt>{{tr('工具','Tools')}}</dt><dd>{{label(edit.tools)}}</dd>
    <dt>{{tr('产出','Output')}}</dt><dd>{{labels[edit.output]}}</dd>
   </dl>
   <p>{{tr('每次新建会话。无法执行时交还本人，岗位均无终验权。','Fresh session each time. The owner handles fallback and final sign-off.')}}</p>
   <fieldset :disabled="saving||!actions.includes('revise')">
    <div v-if="edit.policy" class="pair">
     <div><label for="business-template">{{tr('业务模板','Business template')}}</label>
      <select id="business-template" v-model="edit.policy.template"><option value="G17">{{tr('G17 客户升级资料包','G17 Customer upgrade kit')}}</option></select>
     </div>
     <div><label for="minutes-total">{{tr('每单限额（分钟）','Minutes per goal')}}</label>
      <input id="minutes-total" v-model.number="edit.policy.max_minutes" type="number" min="1" max="720" required>
     </div>
     <div><label for="work-start">{{tr('开始时间','Start')}} · {{zone}}</label><input id="work-start" v-model="edit.policy.work_start" type="time" required></div>
     <div><label for="work-end">{{tr('结束时间','End')}} · {{zone}}</label><input id="work-end" v-model="edit.policy.work_end" type="time" required></div>
     <div><label for="ceiling">{{tr('空间自治上限','Space autonomy limit')}}</label>
      <select id="ceiling" v-model="edit.policy.ceiling">
       <option value="suggest">{{tr('仅给建议','Suggestions only')}}</option>
       <option value="fixed">{{levelLabel('fixed')}}</option>
       <option value="bounded">{{levelLabel('bounded')}}</option>
      </select>
      <small>{{tr('如需自动执行，请在创建目标前将参与岗位的执行偏好设为本人订阅。降级会拦截已有单的新动作。','Select the subscription for all participating roles before creating an automated goal. Lower limits block new actions immediately.')}}</small>
     </div>
     <div><label for="planner">{{tr('规划方式','Planning method')}}</label>
      <select id="planner" v-model="edit.policy.planner">
       <option value="template">{{tr('本地模板','Local template')}}</option>
       <option value="server">{{tr('服务端模型 · 按单同意','Server model · Per-goal consent')}}</option>
      </select>
      <small>{{tr('仅用本机订阅时可保留模板。执行设备在计划批准后单独授权。','Keep the template to use a local runner. Approve device access separately.')}}</small>
     </div>
     <template v-if="edit.policy.planner==='server'">
      <div><label for="recipient">{{tr('接收方与模型','Recipient and model')}}</label>
       <select id="recipient" v-model="model" required>
        <option value="">{{tr('请选择','Select')}}</option>
        <option v-for="r in receivers" :key="r.id" :value="r.id">{{r.provider==='opc_local'?tr('个人空间专用　','Personal only  '):''}}{{r.scheme}}://{{r.host}} · {{r.model}}</option>
       </select>
       <small v-if="!receivers.length">{{tr('暂无获准模型，可继续使用本地模板。','No approved model. Use the local template.')}}</small>
       <small v-else>{{tr('自由文本分析需本机 127.0.0.1 或 [::1] 的 Chat Completions 服务。可选个人空间专用配置，请确认推理离线运行。','Free-text checks require an offline Chat Completions service at 127.0.0.1 or [::1].')}}</small>
      </div>
      <div><label for="planner-limit">{{tr('每次规划用量上限（Token）','Planning token limit')}}</label>
       <input id="planner-limit" type="number" min="1" max="100000" v-model.number="edit.policy.planning_tokens" required>
      </div>
     </template>
    </div>
    <div class="pair">
     <div><label for="role-version">{{tr('技能版本','Skill version')}}</label>
      <select id="role-version" v-model.number="edit.skill_version"><option value="1">{{tr('v1 基础格式','v1 Standard')}}</option><option value="2">{{tr('v2 附证据索引','v2 Include evidence index')}}</option></select>
     </div>
     <div><label for="minutes-role">{{tr('每次限时（分钟）','Minutes per attempt')}}</label>
      <input id="minutes-role" type="number" min="1" max="180" required v-model.number="edit.limit_minutes">
     </div>
     <div><label for="role-profile">{{tr('执行偏好','Execution preference')}}</label>
      <select id="role-profile" v-model="edit.profile"><option value="manual">{{tr('本人办理','Owner')}}</option><option value="codex">{{tr('本人 Codex 订阅','Owner’s Codex subscription')}}</option></select>
     </div>
     <div><label><input v-model="edit.enabled" type="checkbox">{{tr('启用岗位','Enable role')}}</label>
      <small>{{edit.profile==='codex'?tr('须另行批准计划、授权设备并核对容量。','Requires plan approval, device access and capacity.'):tr('等待本人确认后办理。','Wait for owner confirmation.')}}</small>
     </div>
    </div>
    <button v-if="actions.includes('revise')" type="submit" class="button primary" :disabled="locked">{{tr('保存新版本','Save revision')}}</button>
   </fieldset>
   <button v-if="actions.includes('history')" class="link" :disabled="locked||saving" type="button" @click="showHistory">{{tr('查看岗位历史','Revision history')}}</button>
   <div v-for="r in history" :key="r.version" class="revision">
    v{{r.version}} · {{r.skill}} v{{r.skill_version}} · {{r.profile}} · {{r.limit_minutes}} min · {{r.enabled?tr('启用','On'):tr('停用','Off')}}
    <small v-if="r.policy">{{r.policy.template}} · {{r.policy.work_start}} – {{r.policy.work_end}} · {{r.policy.max_minutes}} min · {{r.policy.recipient?.host||tr('本地模板','Local template')}} {{r.policy.recipient?.model}}</small>
   </div>
  </form>
  <p v-if="msg" role="status">{{msg}}</p>
  <div v-if="error" class="warn" role="alert">{{error}} <button class="link" @click="run(()=>refresh(active))">{{tr('重新读取','Reload')}}</button></div>
 </section>
</template>

<style scoped>
.tabs{display:flex;flex-wrap:wrap;gap:8px;margin:18px 0}
dl{display:grid;grid-template-columns:minmax(75px,auto) 1fr;gap:6px 20px}
dt{color:var(--muted)}
dd{margin:0;overflow-wrap:anywhere}
.revision{padding:8px 0;border-top:1px solid var(--rule)}
fieldset{margin-top:12px}
fieldset .button{margin:10px 0}
</style>
