<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {api} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {tr} from '../personal'
import {displayTime,instant,type Goal,type Scope} from './desk'
import {roleLabel} from './plan'
import {costReason,money,kind} from './budget'
import {levelLabel,fields,reasonLabel} from './autonomy'
import AutonomyHistory from './AutonomyHistory.vue'
import QueuePanel from './QueuePanel.vue'
import EventPanel from './EventPanel.vue'
import {useOperation} from './work'

const props=defineProps<{goal:Goal;locked:boolean;zone:string}>()
const emit=defineEmits<{changed:[]}>()
const {write,problem,writing}=useOperation(props,()=>emit('changed'))
const queuePanel=ref<InstanceType<typeof QueuePanel>>()
const a=computed(()=>props.goal.authorization!)
const plan=computed(()=>props.goal.plan!)
const mode=computed(()=>props.goal.autonomy)
const level=ref('fixed'),reorder=ref(false),repair=ref(false),extra=ref(false),writer=ref<number|null>(null)
const field=ref(''),checked=ref(false)
const bounded=computed(()=>mode.value?.maximum==='bounded'&&plan.value.template==='G17')
const devices=ref<string[]>([]), expiry=ref(displayTime(props.goal.due_at,props.zone).replace(' ','T'))
const minutes=ref(plan.value.policy.max_minutes), attempts=ref(12), note=ref('')
const approved=ref(false),taskOK=ref(false),scopeOK=ref(false),reading=ref(false)
type Preview={choice:Record<string,unknown>;changes:string[];fingerprint:string;grant_version:number;scope:Scope}
const preview=ref<Preview>()
const scope=computed(()=>preview.value?.scope||(a.value.status==='authorized'?a.value.scope:null))
const can=(op:string)=>props.goal.allowed_actions.includes(op)
const visible=computed(()=>can('approve_plan')||can('authorize')||can('revoke')||a.value.history.length>0||!!mode.value?.history.length||mode.value?.maximum==='suggest')
const valid=computed(()=>!!devices.value.length&&!!instant(expiry.value,props.zone))
const label=(key:string)=>({
 approved:tr('计划已批准，尚未授权','Plan approved · No execution grant'),
 dispatch_paused:tr('本空间已暂停自动派发','Dispatch paused in this space'),
 accepted:tr('已验收，调度已关闭','Accepted · Scheduling closed'),cancelled:tr('已终止，调度已关闭','Cancelled · Scheduling closed'),
 authorized:tr('已记录执行授权','Grant recorded'),revoked:tr('已撤回','Revoked'),
 outdated:tr('上轮授权已结束','Previous grant ended'),unapproved:tr('待批准计划','Awaiting plan approval'),
 approval_required:tr('需批准计划与执行范围','Approve the plan and execution scope'),
 expired:tr('授权已过期','Grant expired'), due:tr('交付已到期','Delivery due'),
 evidence_changed:tr('前置证据已变化，请核对原回执和文件','Prior evidence changed. Check receipts and files.'),
 ceiling:tr('超出自治上限','Autonomy limit'),device_unavailable:tr('没有可用的授权设备','No eligible device'),
 relay_busy:tr('原接力尚未结束，请先确认停机','Existing relay still open. Verify it stopped.'),
 role_disabled:tr('岗位已停用','Role disabled'),project_paused:tr('项目暂停','Project paused'),
 task_confirmation:tr('原任务确认失效','Task confirmation invalid'),source_changed:tr('材料已变动','Sources changed'),
 round_changed:tr('本轮已经结束','Round ended'),task_state:tr('主单不可执行','Task unavailable'),
 limit:tr('超出额度','Limit exceeded'),plan_changed:tr('计划已变化','Plan changed')
} as Record<string,string>)[key]||costReason(key)
function describe(key:string){
 return ({
  read_input:tr('读取输入','Read inputs'),write_output:tr('写入产物','Write outputs'),propose:tr('建议','Suggest'),
  summarize:tr('汇总','Summarize'),read_source:tr('查阅来源','Inspect sources'),cite:tr('引用','Cite'),
  compare:tr('对照复核','Compare'),devices:tr('设备','Devices'),expires_at:tr('有效期','Expiry'),
  budget:tr('费用额度','Spending limit'),level:tr('自治范围','Autonomy'),max_minutes:tr('时间','Time'),max_attempts:tr('尝试数','Attempts'),
  bound:tr('计划或轮次','Plan or round'),bindings:tr('设备绑定','Device identity'),materials:tr('来源','Inputs'),
  roles:tr('岗位','Roles'),steps:tr('步骤','Steps'),tools:tr('工具','Tools'),directory:tr('目录','Folder'),
  forbidden:tr('禁止项','Prohibitions'),max_steps:tr('步骤上限','Step cap'),concurrency:tr('并发','Concurrency'),
  max_retries:tr('重试','Retries'),adjustment:tr('限定调整选项','Adjustment options'),reorder:tr('重排','Reorder'),
  quality_rework:tr('一次质量返工','One rework round'),extra_check:tr('只读核对','Cross-check'),alternate_writer:tr('备选文档员','Alternate writer')
 } as Record<string,string>)[key]||key
}
let revision=0
function invalidate(){revision++;preview.value=undefined;taskOK.value=false;scopeOK.value=false}
watch(()=>props.locked,()=>{invalidate();checked.value=false})
async function inspect(){
 if(reading.value||!valid.value||props.locked)return
 reading.value=true;problem.value='';invalidate()
 const g=props.goal,serial=revision
 const opts=bounded.value&&level.value==='bounded'?{level:'bounded',reorder:reorder.value,quality_rework:repair.value,extra_check:extra.value,alternate_writer:writer.value}:{level:'fixed'}
 try{
  const data:Preview=await api('/opc/goals/'+g.id+'/authorization-preview','POST',{
    task_version:g.task.version,plan_version:plan.value.version,expected_version:g.version,request_id:newRequestId(),
    ...opts,devices:devices.value,max_minutes:minutes.value,max_attempts:attempts.value,expires_at:instant(expiry.value,props.zone)})
  if(serial===revision&&!props.locked)preview.value=data
 }catch(e){problem.value=(e as Error).message}
 finally{reading.value=false}
}
function grant(){
 const p=preview.value
 if(p&&taskOK.value&&scopeOK.value)void write('authorize',{...p.choice,fingerprint:p.fingerprint,grant_version:p.grant_version,
  confirm_task:taskOK.value,confirm_scope:scopeOK.value})
}
</script>

<template>
 <section v-if="visible" class="grant-panel">
  <div class="line"><h3>{{tr('计划与执行授权','Plan and execution access')}}</h3><b>{{label(a.status)}}</b></div>
  <p v-if="a.status==='authorized'" role="status">{{a.permitted?tr('双层授权有效。派发仍需核对设备、输入与额度。','Both grants are valid. Dispatch requires a ready device, inputs and budget.'):label(a.reason)}}</p>
  <AutonomyHistory v-if="mode" :mode="mode" :zone="zone" :devices="a.devices"/>
  <QueuePanel ref="queuePanel" v-if="a.status==='authorized'" :goal="goal" :locked="locked||writing" :zone="zone"
    :describe="label" @changed="emit('changed')"/>
  <EventPanel v-if="a.history.length" :goal="goal" @checked="queuePanel?.read()"/>
  <fieldset :disabled="locked||writing||reading">
   <template v-if="can('approve_plan')">
    <p>{{tr('本次只批准办理顺序，设备仍不能领取。','Approve the work plan only. Devices cannot start yet.')}}</p>
    <p>{{plan.nodes.map(n=>n.id+' '+roleLabel(n.role)).join(' · ')}}</p>
    <label><input type="checkbox" v-model="approved">{{tr('已核对计划、输入和验收项','I checked the plan, inputs and criteria')}} v{{plan.version}}</label>
    <button class="button" :disabled="!approved" @click="write('approve-plan',{confirmed:approved,plan_digest:plan.fingerprint})">{{tr('批准本版计划','Approve this plan')}}</button>
   </template>
   <template v-if="can('authorize')">
    <p v-if="plan.nodes.some(n=>n.manual)">{{tr('计划含本人办理步骤，请继续手动办理。','This plan requires manual work. Continue manually.')}}</p>
    <p v-else-if="!a.devices.length&&(plan.context_refs?.length||plan.check_analysis?.context_refs?.length)">{{tr('本单含只作补充的资料。请更新个人执行端，确保能区分版本依据和补充资料，或由本人办理。','This plan includes background material. Update the personal runner to distinguish version evidence from context or continue manually.')}}</p>
    <p v-else-if="!a.devices.length&&plan.special_checks?.length">{{tr('没有支持专项核查的可用设备。请更新个人执行端或由本人办理。','No eligible runner supports customer checks. Update your personal runner or work manually.')}}</p>
    <p v-else-if="!a.devices.length">{{tr('暂无支持个人步骤的获准设备。仍可本人办理。','No eligible step runner. Continue manually.')}}</p>
    <p v-else-if="mode?.maximum==='suggest'">{{tr('仅建议模式不能启动设备。','Suggestions only. Devices cannot start.')}}</p>
    <form v-else @submit.prevent="inspect" @input="invalidate" @change="invalidate">
     <p v-if="plan.special_checks?.length">{{tr('专项核查','Customer checks')}} · {{plan.special_checks.map(c=>c.subject).join('、')}}</p>
     <p v-if="plan.special_checks?.length&&!goal.quality?.used" class="repair-scope">
      {{level==='bounded'&&repair?tr('漏项会退回文档员一次，补齐后复核全部专项。再次失败或额度不足时交本人。','Missing items return to the writer once. All items are rechecked. A further failure or insufficient budget requires the owner.'):tr('漏项会阻止送验，等待本人决定。','Missing items block submission and require your decision.')}}
     </p>
     <template v-if="bounded">
      <label for="goal-level">{{tr('本轮自治上限','Autonomy for this round')}}</label>
      <select id="goal-level" v-model="level">
       <option value="fixed">{{levelLabel('fixed')}}</option>
       <option value="bounded">{{levelLabel('bounded')}}</option>
      </select>
      <div v-if="level==='bounded'" class="inset">
       <small>{{tr('只允许下列选项。仅在有多份来源且无冲突时调整计划。','Only the following options apply. Plan changes require multiple consistent sources.')}}</small>
       <label><input type="checkbox" v-model="reorder">{{tr('允许先准备通用骨架','Allow preparing the generic outline first')}}</label>
       <label v-if="!plan.nodes.some(n=>n.id==='Q1')"><input type="checkbox" v-model="extra">{{tr('增加一次只读核对 Q1','Add a single read-only check Q1')}}</label>
       <label v-if="!goal.quality?.used"><input type="checkbox" v-model="repair">{{tr('允许一次文件质量返工，计入本单额度','Allow one file rework within this budget')}}</label>
       <small v-else>{{tr('本单自动质量返工已用完。','Automated rework has already been used.')}}</small>
       <label for="writer-alt">{{tr('同权备选文档员','Equivalent writer')}}</label>
       <select id="writer-alt" v-model="writer">
        <option :value="null">{{tr('保留原岗位版本','Keep approved revision')}}</option>
        <option v-for="d in mode?.alternates" :key="d.version" :value="d.version">v{{d.version}} · {{d.minutes}} min</option>
       </select>
      </div>
     </template>
     <b>{{tr('可选本人设备','My eligible devices')}}</b>
     <label v-for="d in a.devices" :key="d.id"><input type="checkbox" v-model="devices" :value="d.id">{{d.name}} · {{d.client}} {{d.version}}</label>
     <div class="pair">
      <div><label for="grant-time">{{tr('总分钟数','Minutes')}}</label><input id="grant-time" type="number" v-model.number="minutes" required min="1" :max="plan.policy.max_minutes"></div>
      <div><label for="grant-tries">{{tr('总尝试上限','Attempt limit')}}</label><input id="grant-tries" type="number" v-model.number="attempts" :min="plan.nodes.length" max="12" required></div>
     </div>
     <label for="grant-expiry">{{tr('最晚失效时间','Latest expiry')}} · {{zone}}</label>
     <input type="datetime-local" id="grant-expiry" v-model="expiry" :max="displayTime(goal.due_at,zone).replace(' ','T')" required>
     <button class="button" type="submit" :disabled="!valid">{{tr('核对授权范围','Preview access')}}</button>
    </form>
   </template>
   <div v-if="scope" class="grant-summary inset">
    <b>{{tr('本轮送验或以下时刻，以先到者为准','Ends on submission or at the time below')}}</b>
    <p>{{displayTime(scope.expires_at,zone)}} · {{zone}} · {{scope.max_minutes}} min · {{tr('最多尝试','Attempts')}} {{scope.max_attempts}}</p>
    <p>{{scope.adjustment?tr('原批准计划','Original approval'):tr('按批准计划执行','Approved plan only')}} v{{scope.bound.plan_version}}
     <template v-if="scope.bound.plan_version!==plan.version"> · {{tr('当前计划','Current plan')}} v{{plan.version}}</template>
     · {{tr('第','Round')}} {{scope.bound.round}} {{tr('轮','')}}</p>
    <template v-if="scope.budget">
     <p>{{tr('费用额度','Spending limit')}} v{{scope.budget.version}} · {{kind(scope.budget.mode)}} {{scope.budget.mode==='strict'?money(scope.budget.max_micros,scope.budget.currency):''}}</p>
     <p>{{tr('单次上界','Per-call ceiling')}} · {{kind('execution')}} {{money(scope.budget.execution,scope.budget.currency)}} · {{kind('review')}} {{money(scope.budget.review,scope.budget.currency)}}</p>
    </template>
    <div class="rule-summary" v-if="scope.adjustment">
     <b>{{levelLabel(scope.level)}} · {{tr('不扩权，费用变化未知','No new permissions. Cost change unknown.')}}</b>
     <p v-if="scope.adjustment.affected?.length">{{tr('可能影响步骤','May affect')}}　{{scope.adjustment.affected.join('、')}} · {{scope.adjustment.proposed_digest.slice(0,12)}}</p>
     <p v-if="scope.adjustment.quality_rework">{{tr('仅对可核实的文档差异自动返工一次。再未通过转本人。','One verified file correction only. A second failure requires the owner.')}}</p>
     <p v-if="scope.adjustment.reorder">{{tr('两个步骤均就绪时可先做 S2','Prefer S2 when both steps are ready')}}</p>
     <p v-if="scope.adjustment.read_only_step">{{tr('Q1 只读原材料，最多 5 分钟，计入原额度。','Q1 reads the same sources. Up to 5 minutes within this limit.')}}</p>
     <p v-if="scope.adjustment.writer">{{tr('文档员','Writer')}} v{{scope.roles.writer}} → v{{scope.adjustment.writer.version}} · {{scope.adjustment.writer.limit_minutes}} min</p>
    </div>
    <p>{{tr('限定设备','Devices')}}　{{scope.devices.map(k=>a.devices.find(d=>d.id===k)?.name||k).join(' · ')}}</p>
    <p v-for="r in scope.materials" :key="r.id">{{r.name}} v{{r.version}} · {{r.location}} · {{r.sha256.slice(0,12)}}</p>
    <p v-for="(tools,k) in scope.tools" :key="k">{{roleLabel(k)}} v{{scope.roles[k]}}　{{tools.map(describe).join(' · ')}}</p>
    <p>{{tr('仅写本次产物目录','Attempt output directory')}}　{{scope.directory}}</p>
    <p>{{tr('每次只办理一步。禁止改来源、外发、业务写入、承诺、付款或代替本人终验。','One step at a time. No source edits, sending, business writes, commitments, payments or final approval.')}}</p>
    <small v-if="preview">{{a.history.some(h=>h.action==='authorized')?tr('本次变化','Changes')+'　'+preview.changes.map(describe).join(' · '):tr('首次授权。仅可按上述范围办理，设备用量另行核对。','First grant. Only the scope above is allowed. Review device usage separately.')}}</small>
   </div>
   <template v-if="preview">
    <label><input v-model="taskOK" type="checkbox">{{tr('确认原主单由 AI 执行','Allow AI on the primary task')}}</label>
    <label><input v-model="scopeOK" type="checkbox">{{tr('仅授权本轮计划、设备和材料','Allow only this plan, devices and material')}}</label>
    <button class="button primary" :disabled="!taskOK||!scopeOK" @click="grant">{{tr('确认本轮执行授权','Grant this round')}}</button>
   </template>
   <details v-if="can('revoke')&&['todo','in_progress'].includes(goal.task.status)" class="reconsider">
    <summary>{{tr('变更范围并重新审批','Reconsider the scope')}}</summary>
    <p>{{tr('先撤回当前授权，停止新领取。已有设备须确认停机。此操作不直接变更资料或额度。','Revoke access and stop new claims. Active devices must confirm a stop. This does not change data or budget.')}}</p>
    <label for="scope-reason">{{tr('拟变更项','Proposed change')}}</label>
    <select v-model="field" id="scope-reason" @change="checked=false">
     <option value="">{{tr('请选择','Select one')}}</option>
     <option v-for="v in fields" :key="v" :value="v">{{reasonLabel(v)}}</option>
    </select>
    <label><input type="checkbox" v-model="checked">{{tr('我已核对受影响的步骤','I checked the affected steps')}} · {{plan.nodes.map(n=>n.id).join('、')}}</label>
    <button class="button" :disabled="!checked||!field" @click="write('reconsider',{reason:field,confirmed:true})">{{tr('撤权并重新审批','Revoke and reconsider')}}</button>
   </details>
   <details v-if="can('revoke')">
    <summary>{{tr('撤回批准或执行授权','Withdraw approval or access')}}</summary>
    <label for="withdraw-note">{{tr('撤回原因','Reason')}}</label>
    <input id="withdraw-note" v-model="note" maxlength="500">
    <button class="button" :disabled="!note.trim()" @click="write('revoke',{reason:note,grant_version:a.version})">{{tr('确认撤回','Confirm withdrawal')}}</button>
   </details>
  </fieldset>
  <details v-if="a.history.length">
   <summary>{{tr('授权记录','Access history')}} · {{a.history.length}}</summary>
   <p v-for="h in a.history" :key="h.version">v{{h.version}}　{{label(h.action)}} · {{displayTime(h.at,zone)}} · {{h.fingerprint.slice(0,12)}}</p>
  </details>
  <div v-if="problem" role="alert" class="warn">{{problem}}</div>
 </section>
</template>

<style scoped>
.grant-panel{padding:12px 0;border-top:1px solid var(--rule);overflow-wrap:anywhere}
.grant-panel fieldset{border:0;padding:0;margin:0;min-width:0}
.grant-panel button{margin:8px 0}
.grant-panel button:disabled{opacity:.55;cursor:not-allowed}
.grant-summary{margin:10px 0}
</style>
