<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref} from 'vue'
import {api,ApiError,query} from '../api/client'
import {tr} from '../personal'
import {useWorkspace} from '../stores/workspace'
import {broadcastChange} from '../workspaceBoundary'
import {agenda,displayTime,forFriday,matchCustomer,useDesk,type Customer,type Entry,type Evidence,type Goal,type Group,type Space} from './desk'
import GoalForm from './GoalForm.vue'
import Connections from './Connections.vue'
import DecisionPanel from './DecisionPanel.vue'
import ControlPanel from './ControlPanel.vue'
import OversightPanel from './OversightPanel.vue'
import type {DecisionBox} from './desk'
import RolesPanel from './RolesPanel.vue'
import PlanPanel from './PlanPanel.vue'
import GrantPanel from './GrantPanel.vue'
import BudgetPanel from './BudgetPanel.vue'
import QualityPanel from './QualityPanel.vue'
import ExecutionPanel from './ExecutionPanel.vue'
import DeliveryPanel from './DeliveryPanel.vue'
import TransferPanel from './TransferPanel.vue'
import type {Business} from './work'
import './desk.css'

const props=defineProps<{space:Space;customers:Customer[]}>()
const store=useWorkspace(),desk=useDesk()
const showRoles=ref(false)
const showOperations=ref(false)
desk.bind(props.space.owner_id,props.space.id,props.space.status)
const offline=ref(!navigator.onLine),busy=ref(false),error=ref(''),stale=ref(true)
const items=ref<Entry[]>([]),actions=ref<string[]>([]),goal=ref<Goal|null>(null)
const proof=ref(''),wall=ref(Date.now()),top=ref<HTMLElement>()
const business=ref<Business>()
const notices=ref<DecisionBox>({items:[],unread:0}),missingDecision=ref(false)
let initialDecision:string|undefined
const locked=computed(()=>offline.value||busy.value||stale.value)
const groups=computed(()=>agenda(items.value,wall.value))
const labels=computed<Record<Group,string>>(()=>({
 decision:tr('待决','Decisions'),review:tr('待验','Review'),active:tr('在办','In progress'),
 waiting:tr('等待条件','Waiting'),closed:tr('已结束','Closed')
}))
const next=(action:string)=>({
 prepare_manual:tr('核对资料，手动办理','Check sources and work manually'),read:tr('查看记录','View record'),
 review:tr('核对交付并验收','Review delivery'),continue:tr('继续办理','Continue work'),
 check_blocker:tr('查看等待条件','Check what is needed'),decide:tr('回答待决问题','Resolve decision')
} as Record<string,string>)[action]||action
const state=(status:string)=>({
 draft:tr('草稿','Draft'),todo:tr('未开始','Published'),in_progress:tr('办理中','In progress'),
 pending_review:tr('待验收','In review'),paused:tr('已暂停','Paused'),accepted:tr('已验收','Accepted'),
 cancelled:tr('已取消','Cancelled'),create:tr('保存草稿','Draft saved'),publish:tr('已发布','Published'),
 start:tr('已开工','Started'),submit:tr('已送验','Submitted'),reject:tr('退回修改','Returned'),accept:tr('已通过','Accepted')
} as Record<string,string>)[status]||status
const date=(value:string)=>displayTime(value,props.space.timezone)
const can=(action:string)=>goal.value?.allowed_actions.includes(action)
const active=computed(()=>items.value.find(item=>item.id===goal.value?.id))
let epoch=0,live=true
function current(){return live&&props.space.id===store.opcHome?.space?.id&&props.space.owner_id===store.user?.id}
function failed(e:unknown){
 if(!current()||(e as Error).name==='AbortError')return
 error.value=(e as Error).message
 if(e instanceof ApiError&&[0,401,403,404,409].includes(e.status)){
  stale.value=true
  if([401,403].includes(e.status))void store.refresh()
 }
}
async function load(){
 if(!current())return
 const token=++epoch
 busy.value=true;error.value='';proof.value=''
 try{
  const result=await api('/opc/goals')
  if(token!==epoch||!current())return
  items.value=result.items;actions.value=result.allowed_actions
  notices.value=result.inbox||{items:[],unread:0}
  if(initialDecision){
   const ident=initialDecision
   initialDecision=undefined
   window.history.replaceState(window.history.state,'',window.location.pathname+window.location.search)
   let goalId=items.value.find(r=>r.decision_id===ident)?.id
   if(!goalId){
    try{goalId=(await api('/opc/decisions/'+ident)).goal_id}
    catch(e){if(!(e instanceof ApiError&&e.status===404))throw e}
   }
   if(token!==epoch||!current())return
   desk.selected=items.value.find(r=>r.id===goalId)?.id||''
   missingDecision.value=!desk.selected
  }
  const id=desk.selected
  if(id){
   const item=await api('/opc/goals/'+encodeURIComponent(id))
   if(token!==epoch||!current()||desk.selected!==id)return
   if(item.owner_id!==props.space.owner_id||item.space_id!==props.space.id)throw Error(tr('归属异常','Owner mismatch'))
   goal.value=item
  }else{
   goal.value=null
   const stats=result.items.length?await api('/opc/business'):undefined
   if(token!==epoch||!current())return
   business.value=stats
  }
  wall.value=Date.now();stale.value=false
 }catch(e){if(token===epoch){stale.value=true;failed(e)}}
 finally{if(token===epoch)busy.value=false}
}
async function open(id:string){
 missingDecision.value=false
 desk.selected=id;desk.editing=false;desk.manual=false;goal.value=null
 await load()
 await nextTick()
 top.value?.focus()
}
function openDecision(id:string){
 const item=items.value.find(r=>r.decision_id===id)
 if(item)void open(item.id)
 else missingDecision.value=true
}
async function saved(g:Goal){
 desk.clearForm()
 await open(g.id)
 broadcastChange('personal')
}
function example(){
 if(!desk.draft.title){
  desk.draft.title=tr('按客户甲的资料做升级检查表和回退说明，周五前给我看，不发客户。','Prepare an upgrade checklist and rollback notes for 客户甲 by Friday. Do not send them.')
  if(!desk.draft.customer)desk.draft.customer=matchCustomer(desk.draft.title,props.customers)
  if(!desk.draft.due)desk.draft.due=forFriday(props.space.timezone)
 }
 desk.editing=true
}
async function showEvidence(ref:Evidence){
 const id=desk.selected,token=epoch
 try{
  const material=await api('/opc/materials/'+encodeURIComponent(ref.id)+query({customer_id:ref.customer_id}))
  if(current()&&id===desk.selected&&epoch===token&&material.sha256===ref.sha256)proof.value=material.content
 }catch(e){failed(e)}
}
function disconnected(){offline.value=true;stale.value=true;epoch++;busy.value=false}
async function reconnect(){
 offline.value=false;stale.value=true
 await store.refresh()
 if(current())await load()
}
onMounted(()=>{
 initialDecision=/^#decision=([a-f0-9]{32})$/.exec(window.location.hash)?.[1]
 window.addEventListener('offline',disconnected)
 window.addEventListener('online',reconnect)
 const linked=!!initialDecision
 void load().then(async()=>{
  if(linked&&current()){await nextTick();top.value?.querySelector('.decision-panel,.decision-fallback')?.scrollIntoView()}
 })
})
onBeforeUnmount(()=>{
 live=false;epoch++
 window.removeEventListener('offline',disconnected)
 window.removeEventListener('online',reconnect)
})
</script>

<template>
 <section ref="top" class="opc-desk" tabindex="-1" :aria-label="tr('今日经营','Today')">
  <div class="line toolbar">
   <button v-if="desk.selected" class="link" @click="open('')">← {{tr('今日经营','Today')}}</button>
   <h2 v-else>{{tr('今日经营','Today')}}</h2>
   <div class="tools">
    <button class="link" :aria-expanded="showOperations" :disabled="locked" @click="showOperations=!showOperations">{{tr('开关与审计','Controls and audit')}}</button>
    <button v-if="!desk.selected" class="link" :aria-expanded="showRoles" :disabled="locked" @click="showRoles=!showRoles">{{tr('AI 总经理','AI manager')}}</button>
    <button class="link" :disabled="busy||offline" @click="load">{{tr('刷新','Refresh')}}</button>
    <button v-if="!desk.selected&&!desk.editing&&actions.includes('create_goal')" class="button primary" @click="desk.editing=true">{{desk.draft.title?tr('继续编辑','Resume draft'):tr('新建目标','New goal')}}</button>
   </div>
  </div>
  <div v-if="offline" role="status" class="warn">{{tr('网络已断开。输入暂存在本页，恢复后请核对版本再提交。','Offline. Keep this tab open and check versions when reconnected.')}}</div>
  <div v-else-if="stale&&!error&&goal" role="status" class="warn">{{tr('已恢复联网，正在重读当前版本…','Reconnected. Checking the current version…')}}</div>
  <div v-if="error" role="alert" class="warn">{{error}} <button v-if="stale&&!offline" class="link" @click="reconnect">{{tr('重新核对','Recheck')}}</button></div>
  <OversightPanel v-if="showOperations&&!locked" :key="space.id+'-'+(goal?.id||'home')" :space="space" :number="goal?.task.number" @changed="load" @close="showOperations=false"/>
  <template v-if="!desk.selected">
   <p v-if="missingDecision" role="status" class="warn decision-fallback">{{tr('问题已变化或当前账号不可查看，请回到待决列表重新核对。','This question changed or is unavailable. Review the current list.')}}</p>
   <details v-if="notices.items.length" class="decision-inbox">
    <summary>{{tr('个人收件箱','Personal inbox')}} · {{tr('未读','Unread')}} {{notices.unread}}</summary>
    <a v-for="note in notices.items" :key="note.id" class="row" :href="note.href" @click.prevent="openDecision(note.id)">
     <span>{{tr('个人目标有待决事项，请回本人页面核对','A decision needs your attention. Open your private workspace.')}}</span>
     <small>{{note.read?tr('已读','Read'):tr('未读','Unread')}} · {{date(note.created_at)}}</small>
    </a>
   </details>
   <RolesPanel v-if="showRoles" :locked="locked" :zone="space.timezone" @close="showRoles=false"/>
   <Connections :space="space" :locked="locked"/>
   <details v-if="business" class="business">
    <summary>{{tr('经营统计','Business totals')}} · {{tr('已验收主单','Accepted goals')}} {{business.accepted}} / {{business.goals}} · {{tr('交付版本','Deliveries')}} {{business.deliveries}}</summary>
    <p>{{tr('每张已验收主单只计一笔，不以内部步骤或交付次数累计。','Each accepted task counts once across all steps and versions.')}}</p>
    <button v-for="item in business.items" :key="item.goal_id" class="row" @click="open(item.goal_id)">{{item.title}} · v{{item.round}}</button>
   </details>
   <GoalForm v-if="desk.editing&&actions.includes('create_goal')" :space="space" :customers="customers" :actions="actions" :locked="locked"
    @saved="saved" @open="open" @cancel="desk.editing=false" @failed="failed"/>
   <div v-if="!busy&&!items.length&&!desk.editing&&!error" class="sheet welcome">
    <div><strong>{{tr('今天还没有目标','No goals yet')}}</strong><p>{{tr('从客户的一句话开始，确认期限和交付要求。','Start with a request and confirm the deadline and criteria.')}}</p></div>
    <button v-if="actions.includes('create_goal')" class="button" @click="example">{{desk.draft.title?tr('打开草稿','Open draft'):tr('编辑示例','Try an example')}}</button>
   </div>
   <template v-for="(label,k) in labels" :key="k">
    <section v-if="groups[k].length" class="sheet bucket">
     <h3>{{label}} <small>{{groups[k].length}}</small></h3>
     <button v-for="r in groups[k]" :key="r.id" class="row goal-row" @click="open(r.id)">
      <span><strong>{{r.title}}</strong><small>{{r.customer.name}} · {{state(r.status)}}</small></span>
      <span>{{next(r.next)}}<small v-if="r.blocker">{{r.blocker}}</small><small v-if="r.impact">{{tr('影响步骤','Affected steps')}} · {{r.impact}}</small></span>
      <time :class="{late:k!=='closed'&&Date.parse(r.due_at)<wall}">{{date(r.due_at)}}</time>
     </button>
    </section>
   </template>
  </template>
  <article v-if="goal" :key="goal.id" class="sheet detail">
   <div class="line"><small>{{goal.task.number}} · v{{goal.task.version}}</small><span class="tag">{{state(goal.task.status)}}</span></div>
   <h2>{{goal.title}}</h2>
   <p>{{goal.customer.name}} · {{date(goal.due_at)}} {{space.timezone}}</p>
   <div v-if="active&&!goal.control?.waiting" class="inset line">
    <div><strong>{{next(active.next)}}</strong><p v-if="active.blocker">{{active.blocker}}</p>
     <p v-else-if="!goal.materials.length">{{tr('尚未关联材料，生成交付前需要核对依据。','No sources attached. Check evidence before delivery.')}}</p>
    </div>
    <button v-if="can('prepare_manual')&&!desk.manual" class="button primary" :disabled="locked" @click="desk.manual=true">{{tr('手动办理','Work manually')}}</button>
   </div>
   <ControlPanel v-if="goal.control&&(goal.control.latest||goal.control.actions.length)" :key="goal.id+'-control-'+goal.version"
    :goal="goal" :control="goal.control" :zone="space.timezone" :locked="locked" @changed="load"/>
   <DecisionPanel v-for="card in goal.decisions" :key="card.id+'-'+card.version" :card="card" :goal="goal" :zone="space.timezone"
    :locked="locked||space.status!=='active'||!!goal.control?.waiting" @changed="load" @proof="showEvidence"/>
   <div v-if="goal.materials.length" class="sources">
    <h3>{{tr('来源与证据','Sources and evidence')}}</h3>
    <button v-for="r in goal.materials" :key="r.id" class="row" @click="showEvidence(r)">{{r.name}} · v{{r.version}} · {{r.location}} <small>SHA-256 · {{r.sha256.slice(0,12)}}</small></button>
    <pre v-if="proof">{{proof}}</pre>
   </div>
   <section v-if="desk.manual&&can('prepare_manual')" class="manual">
    <h3>{{tr('手动办理','Manual work')}}</h3>
    <p>{{tr('逐项核对要求。无需连接模型或执行设备。','Check each criterion without a model or device.')}}</p>
    <ol><li v-for="item in goal.criteria" :key="item">{{item}}</li></ol>
    <label for="working-notes">{{tr('核对意见','Working notes')}}</label>
    <textarea id="working-notes" v-model="desk.notes[goal.id]" maxlength="4000" rows="3"/>
    <small>{{tr('仅暂存在本页，关闭或重新载入后清空。','Kept in this tab until you close or reload it.')}}</small>
   </section>
   <DeliveryPanel v-if="goal.submissions.length||can('submit')" :key="goal.id+'-delivery-'+goal.version" :goal="goal" :locked="locked" @changed="load"/>
   <QualityPanel v-if="goal.quality?.history.length" :goal="goal" :quality="goal.quality" :locked="locked" :zone="space.timezone"/>
   <BudgetPanel :key="goal.id+'-budget-'+goal.version" :goal="goal" :locked="locked" :zone="space.timezone" @changed="load"/>
   <GrantPanel v-if="goal.plan&&goal.authorization" :key="goal.id+'-grant-'+goal.version" :goal="goal" :locked="locked" :zone="space.timezone" @changed="load"/>
   <ExecutionPanel v-if="goal.plan&&goal.execution" :goal="goal" :locked="locked" @changed="load"/>
   <details v-if="goal.plan&&goal.task.status!=='draft'">
    <summary>{{tr('已保存计划与版本','Saved plans and revisions')}}</summary>
    <PlanPanel :goal="goal" :locked="locked" @changed="load"/>
   </details>
   <PlanPanel v-else-if="goal.plan||can('preview')" :key="goal.id+'-'+goal.version" :goal="goal" :locked="locked" @changed="load"/>
   <details>
    <summary>{{tr('目标来源与验收要求','Origin and criteria')}}</summary>
    <p>{{goal.channel}} · {{goal.source_id}}</p>
    <ol><li v-for="item in goal.criteria" :key="item">{{item}}</li></ol>
   </details>
   <details v-if="goal.similar.length">
    <summary>{{tr('相似未结单','Similar open goals')}} · {{goal.similar.length}}</summary>
    <button v-for="m in goal.similar" :key="m.id" class="row" @click="open(m.id)">{{m.title}} · {{state(m.status)}}</button>
   </details>
   <details><summary>{{tr('操作历史','History')}} · {{goal.history.length}}</summary>
    <p v-for="(h,index) in goal.history" :key="index">{{date(h.created_at)}} · {{state(h.action)}}</p>
   </details>
   <TransferPanel v-if="can('transfer')||goal.transfers.length" :goal="goal" :locked="locked" @changed="load"/>
  </article>
  <small v-if="busy" role="status">{{tr('正在核对最新版本…','Checking versions…')}}</small>
 </section>
</template>
