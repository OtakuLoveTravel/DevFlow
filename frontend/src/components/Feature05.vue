<script setup lang="ts">
import {fmtDate} from '../domain'
import FeatureWorkspace from './FeatureWorkspace.vue'
import { computed,ref,watch,onMounted,onUnmounted } from 'vue'
import { locale } from '../i18n'
import { api } from '../api/client'
import { tr,label,actions,inputStatus } from '../execution05'
import HandoffPanel from './HandoffPanel.vue'
import DeviceManager from './DeviceManager.vue'

function attention(task:Record<string,any>){
  if(task.blocked_reason)return tr('已阻塞','Blocked')
  switch(task.attention_reason){
    case 'changes_requested':return tr('退回修改','Changes requested')
    case 'pending_handoff':return tr('等待交接','Handoff pending')
    case 'failed':return tr('执行失败','Execution failed')
    case 'timeout':return tr('执行超时','Timed out')
    case 'expired':return tr('设备租约已过期','Device lease expired')
    case 'check_stop':return tr('核对停止状态','Check stop status')
    default:return task.exception?tr('需关注','Needs attention'):''
  }
}
const tasks=ref<any[]>([]), selected=ref(''), query=ref(''), exceptions=ref(false)
const view=ref<any>(), ticket=ref<any>(), busy=ref(false), error=ref(''), note=ref(''), devices=ref(false)
const action=ref(''), target=ref(''), reason=ref(''), checked=ref(false)
const current=computed(()=>tasks.value.find(t=>t.id===selected.value))
const filtered=computed(()=>tasks.value.filter(t=>(!exceptions.value || t.blocked_reason || t.status==='paused' || t.exception) &&
  (t.number+' '+t.title).toLowerCase().includes(query.value.toLowerCase())))
const options=computed(()=>view.value?actions(view.value):[])
const choices=computed(()=>action.value==='dispatch'?view.value.agents.map((a:any)=>({id:a.device_id,name:a.client+' · '+a.device_id.slice(-6)})):
  action.value==='instantiate'?view.value.templates.map((a:any)=>({id:a.id,name:a.name+' v'+a.version})):
  action.value==='flow_return'?view.value.returns:action.value==='reassign'?view.value.members.filter((u:any)=>u.id!==current.value?.acceptor_id):[])
const status=computed(()=>view.value?.status)
const verify=computed(()=>['recover','abort_handoff','verify_stop'].includes(action.value)||(view.value?.attempt && ['reassign','pause','resume','cancel','instantiate'].includes(action.value)))
let generation=0
function clearForm(){ ticket.value=null; action.value='';target.value='';reason.value='';checked.value=false }
watch(action,()=>{target.value='';checked.value=false})
function choose(id:string){ if(busy.value)return; clearForm();note.value='';selected.value=id;view.value=null;void load(false) }
async function load(list=true){
  const seq=++generation
  try{
    const rows=list?(await api('/execution')).items:tasks.value
    if(seq!==generation)return
    const id=rows.some((t:any)=>t.id===selected.value)?selected.value:rows[0]?.id||''
    const detail=id?await api('/execution/'+encodeURIComponent(id)):null
    if(seq!==generation)return
    if(id!==selected.value)clearForm()
    tasks.value=rows;selected.value=id;view.value=detail;error.value=''
  }catch(e){
    if(seq!==generation)return
    clearForm();view.value=null;tasks.value=[];error.value=(e as Error).message
  }
}
async function send(confirm=false){
  if(busy.value||!view.value)return
  generation++;busy.value=true;error.value='';note.value=''
  const id=selected.value
  const payload=confirm?{...ticket.value.payload,confirmation:ticket.value.confirmation}:{
    action:action.value,reason:reason.value,target:action.value==='suggest_flow'?locale.value:action.value==='abort_handoff'?view.value.pending_handoff.id:action.value==='cancel_run'?view.value.reservation:target.value,
    stopped_clean_pushed:checked.value,expected_version:status.value.version,
    request_id:Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('')}
  try{
    const result=await api('/execution/'+encodeURIComponent(id),'POST',payload)
    if(!confirm){ticket.value={...result,payload};return}
    const suggested=payload.action==='suggest_flow'
    clearForm();await load()
    if(suggested && view.value){ action.value='instantiate'; await Promise.resolve(); target.value=result.id }
    note.value=result.state==='requested'?'requested':'saved'
  }catch(e){const msg=(e as Error).message;clearForm();await load();error.value=msg}
  finally{busy.value=false}
}
function syncOnReturn(){
  if(!busy.value&&!document.hidden&&!ticket.value&&!action.value)void load()
}
onMounted(()=>{void load();document.addEventListener('visibilitychange',syncOnReturn)})
onUnmounted(()=>{generation++;document.removeEventListener('visibilitychange',syncOnReturn)})
</script>
<template>
<FeatureWorkspace :page="5">

<main class="execution">
  <header><h2>{{tr('任务执行与设备交接','Task execution and device handoffs')}}</h2>
    <input type="search" v-model="query" :aria-label="tr('搜索任务号或标题','Find a task')" :placeholder="tr('搜索任务号或标题','Find a task')" />
    <label><input type="checkbox" v-model="exceptions"/> {{tr('只看需关注的任务','Needs attention only')}}</label>
    <button :disabled="busy" @click="clearForm();load()">{{tr('刷新','Refresh')}}</button>
    <button @click="devices=true">{{tr('管理设备','Manage devices')}}</button>
  </header>
  <p role="alert" v-if="error">{{error}}</p><p role="status" v-if="note">{{note==='requested'?tr('已发出请求，仍需本人处理。','Request recorded. The executor must respond.'):tr('操作已保存。','Saved.')}}</p>
  <div class="layout">
    <aside>
      <button v-for="t in filtered" :key="t.id" :aria-current="t.id===selected" :disabled="busy" @click="choose(t.id)">
        <small>{{t.number}} · {{label(t.status)}}</small>
        <small v-if="attention(t)" class="attention">{{attention(t)}}</small><br>{{t.title}}
      </button><p v-if="!filtered.length">{{tr('没有可见任务','No visible tasks')}}</p>
    </aside>
    <article v-if="view && current">
      <h3>{{current.number}} · {{current.title}} · v{{status.version}}</h3>
      <nav>
        <a :href="'/tasks/'+encodeURIComponent(current.id)">{{tr('原任务、交付与人工验收','Task, deliveries and review')}}</a>
        <a href="/automation">{{tr('当前会话与自动订阅','Interactive and automatic execution')}}</a>
        <a v-if="view.can_plan" href="/feature-06">{{tr('编辑流程模板','Edit templates')}}</a>
      </nav>
      <strong>{{label(status.phase)}} · {{tr('本人执行记录','My execution record')}} · {{label(status.state)}}</strong>
      <p v-if="current.blocked_reason">{{current.blocked_reason}}</p>
      <p v-if="status.device">{{status.device.client}} · {{label(status.device.mode)}} · {{tr('设备心跳','Device heartbeat')}} {{fmtDate(status.device.last_seen_at)}}</p>
      <p v-if="status.failure">{{status.failure}}</p>
      <p v-if="status.policy.timeout_minutes">{{tr('并发上限','Concurrency')}} {{status.policy.concurrency}} · {{tr('超时分钟','Timeout in minutes')}} {{status.policy.timeout_minutes}} · {{tr('重试次数','Retries')}} {{status.policy.retries}} / {{status.policy.retry_limit}} · {{fmtDate(status.policy.deadline)}}</p>
      <p role="alert" v-if="status.policy.route">{{label(status.policy.fault||'stop')}} · {{label(status.policy.route)}} · {{status.policy.acknowledged?tr('停机已核实','Shutdown verified'):tr('等待停机回执','Awaiting stop receipt')}}</p>
      <p v-if="status.since">{{fmtDate(status.since)}} → {{fmtDate(status.expires_at)}}</p>
      <p v-if="status.delivery">{{tr('交付版本','Delivery')}} {{status.delivery.version}} · {{fmtDate(status.delivery.at)}}</p>
      <p v-if="status.cost!=null">{{tr('本次执行费用（执行端上报）','Attempt cost reported by executor')}} · {{status.cost.currency}} {{status.cost.amount_micros / 1000000}} · {{status.cost.source}}</p>
      <p>{{tr('设备在线或持有租约不能证明正在工作。请求停止后，原端仍可能运行。','Connectivity and leases do not prove activity. Work may continue after a stop request.')}}</p>
      <section>
        <h3>{{tr('会话与步骤','Sessions and steps')}}</h3>
        <p v-if="!status.sessions.length">{{tr('无会话上报','No session signals')}}</p>
        <ol class="session-steps" v-if="status.sessions.length">
          <li v-for="s in status.sessions" :key="s.cursor">
            <div class="step-meta">
              <strong>{{s.step_id}}</strong>
              <span :class="{failed:s.state==='failed'}">{{label(s.state)}}</span>
              <small>{{s.session_alias}}</small>
              <time :datetime="s.occurred_at">{{fmtDate(s.occurred_at)}}</time>
            </div>
            <p v-if="s.summary">{{s.summary}}</p>
          </li>
        </ol>
        <p v-for="r in status.requests" :key="r.at">{{label(r.action)}} · {{r.reason}} · {{fmtDate(r.at)}}</p>
      </section>
      <details v-if="view.own && (view.agents.length || view.conflicts?.length)">
        <summary>{{tr('本人设备推荐与冲突','My device matches and conflicts')}} · {{view.agents.length}} {{tr('可用','available')}}</summary>
        <p v-for="d in [...view.agents,...(view.conflicts||[])]" :key="d.device_id">
          {{d.client}} · {{d.device_id.slice(-6)}} · {{label(d.reason)}}
        </p>
      </details>
      <section v-if="view.flow">
        <h3>{{tr('流程与交付','Flow and deliveries')}}</h3>
        <p v-for="n in view.flow.nodes" :key="n.id">
          <button :disabled="busy || n.status==='draft'" @click="choose(n.id)">{{n.number}} · {{n.title}}</button>
          {{label(n.mode)}} · {{label(n.status)}} · {{n.ready?tr('依赖就绪','Ready'):tr('等待前置','Waiting')}}
          {{n.delivery_version?' · v'+n.delivery_version:''}}
          <strong v-if="n.needs_review">{{tr('前置成果已变化，原交付待复核','Inputs changed. Review prior delivery.')}}</strong>
          <span v-if="n.after.length && n.received"><br>{{inputStatus(n,view.flow.nodes)}}</span>
          <strong v-if="n.policy?.route">{{label(n.policy.fault||'stop')}} · {{label(n.policy.route)}}</strong>
        </p>
      </section>
      <section v-if="options.length">
        <h3>{{tr('执行操作','Actions')}}</h3>
        <form v-if="!ticket" @submit.prevent="send()">
          <select v-model="action" :aria-label="tr('操作','Action')" required><option value="">{{tr('选择操作','Choose an action')}}</option>
            <option v-for="k in options" :key="k" :value="k">{{label(k)}}</option></select>
          <select v-if="['dispatch','instantiate','reassign','flow_return'].includes(action)" v-model="target" :aria-label="tr('目标','Target')" required>
            <option value="">{{tr('选择目标','Select target')}}</option>
            <option v-for="a in choices" :value="a.id" :key="a.id">{{a.name}}</option>
          </select>
          <p v-if="view.pending_handoff">{{tr('交接版本','Handoff version')}} v{{view.pending_handoff.version}} → v{{status.version}} · {{label(view.pending_handoff.state)}}</p>
          <p v-if="action==='abort_handoff'">{{tr('终止后原交接不可接收，保留证据并允许重新领取。','Aborting keeps the evidence and allows a new claim. The old transfer cannot be received.')}}</p>
          <p v-if="action==='recover'">{{tr('核对新任务要求与原证据一致后，按当前版本重新开放接收。','Verify the evidence against current requirements before reopening the transfer.')}}</p>
          <input v-if="action==='recover'" v-model="target" required :placeholder="tr('已核对的提交哈希','Verified commit hash')">
          <input v-if="action && !['suggest_flow','dispatch','instantiate','advance','cancel_run'].includes(action)" v-model="reason" required maxlength="300" :placeholder="tr('填写公开原因','Public reason')">
          <label v-if="verify"><input v-model="checked" type="checkbox" required>{{tr('已人工核实停机、工作区干净且提交已推送','I verified shutdown, clean workspace and pushed commit')}}</label>
          <button :disabled="busy||!action">{{tr('核对影响','Review impact')}}</button>
        </form>
        <div v-else>
          <p v-if="ticket.payload.action==='suggest_flow'">{{tr('仅保存可编辑模板。确认实际派发前可在流程编辑器调整分工。','This saves an editable template. Adjust assignments before dispatch.')}}</p>
          <strong>{{label(ticket.payload.action)}} · {{ticket.payload.target}} · {{ticket.payload.reason}}</strong>
          <p>{{tr('批准人','Approver')}} {{ticket.impact.approver}} · {{tr('执行人','Executor')}} {{ticket.impact.executor}} · {{tr('尝试','Attempt')}} {{ticket.impact.attempt||'—'}}</p>
          <p>{{ticket.impact.manager?tr('可管理任务','Task manager'):tr('本人执行权限','Executor')}} · {{tr('任务版本','Task version')}} {{ticket.impact.version}}</p>
          <p v-if="ticket.impact.delivery">{{tr('交付版本','Delivery')}} {{ticket.impact.delivery.version}}</p>
          <p v-for="n in ticket.impact.skipped" :key="'skip-'+n.id">{{tr('条件分支未选中，不创建任务','Unselected branch, no task created')}} · {{n.title}} <span v-if="n.condition">({{n.condition.field}} = {{n.condition.value}})</span></p>
          <p v-for="n in ticket.impact.affected" :key="n.id">{{n.title}} · {{view.members.find((u:any)=>u.id===n.owner_id)?.name||n.owner_id}} · {{label(n.mode)}} · {{n.after.join(', ')}}</p>
          <button :disabled="busy" @click="send(true)">{{tr('确认执行','Confirm')}}</button>
          <button :disabled="busy" @click="clearForm()">{{tr('取消','Cancel')}}</button>
        </div>
      </section>
      <HandoffPanel v-if="view.handoff" :handoff="view.handoff" :accepted="current.status==='accepted'"/>
    </article>
  </div>
  <DeviceManager v-if="devices" :tasks="tasks" @close="devices=false" @changed="load()"/>
</main>
</FeatureWorkspace>
</template>
<style scoped>

aside button .attention{color:#995517;font-weight:600;margin-left:6px}
nav{margin-bottom:12px}nav a{color:#176955}header,form,nav{display:flex;flex-wrap:wrap;align-items:center;gap:10px}h2{margin-right:auto}
.layout{display:grid;grid-template-columns:minmax(215px,28%) minmax(0,1fr);gap:14px}
aside{display:flex;flex-direction:column;gap:8px;max-height:74vh;overflow:auto}
article,aside{min-width:0;padding:0}
aside{gap:0;border-top:1px solid var(--line)}
header label{margin-right:auto}
aside>*{flex-shrink:0}
.session-steps{padding:0;margin:0;list-style:none}
.session-steps li{padding:9px 0;border-bottom:1px solid var(--line)}
.step-meta{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px}
.step-meta span{color:var(--accent);font-size:13px}
.step-meta span.failed{color:#9f3217}
.step-meta time{margin-left:auto;font-size:13px;color:var(--muted);font-variant-numeric:tabular-nums}
.session-steps li p{margin:4px 0 0;white-space:pre-wrap}
@container (max-width:560px){.step-meta time{width:100%}}
.execution .layout aside button{border:0;border-bottom:1px solid var(--line);border-radius:0;display:block;text-align:left;flex-shrink:0;height:auto;white-space:normal;overflow-wrap:anywhere;line-height:1.55;padding:10px 9px}
.execution .layout aside button[aria-current=true]{box-shadow:inset 3px 0 var(--accent);background:#eff7f4;color:var(--accent)}
article p{margin:7px 0}
@container (max-width:680px){.layout{grid-template-columns:minmax(0,1fr)}aside{max-height:200px}}
button,input,select{border:1px solid #bdcfce;border-radius:6px;background:#fff;padding:8px;color:inherit;max-width:100%}
button{cursor:pointer;text-align:left}button:disabled{opacity:.55}
section{margin-top:18px;border-top:1px solid #d6e4df}p,small{font-size:14px}p[role=alert]{color:#9f3217}
@media(max-width:740px){.layout{grid-template-columns:1fr}aside{max-height:220px}.execution{padding:8px}}
</style>
