<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref} from 'vue'
import {api,ApiError} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {tr} from '../personal'
import {broadcastChange} from '../workspaceBoundary'
import {displayTime,type Space} from './desk'
import {amounts,money} from './budget'
import {describe,gateAction,metrics,waitingTime,type Gate,type Overview,type Trace} from './oversight'

const props=defineProps<{space:Space;number?:string}>()
const emit=defineEmits<{close:[];changed:[]}>()
const board=ref<Overview>(),history=ref<Trace>(),choice=ref<Gate>()
const query=ref(props.number||''),problem=ref(''),busy=ref(false),alertLimit=ref(10)
const url='/opc/spaces/'+encodeURIComponent(props.space.id)+'/operations'
const channels=['entry','adjustments','dispatch'] as const
const switches=computed(()=>board.value?.switches)
const active=(v:boolean)=>v?tr('开启','On'):tr('关闭','Off')
const date=(v:string)=>displayTime(v,props.space.timezone)
const links=(row:object)=>Object.entries(row).filter(([k,v])=>k.endsWith('_id')&&v)
let serial=0,request=''
function failure(e:unknown){
 if((e as Error).name==='AbortError')return
 if(e instanceof ApiError&&[401,403].includes(e.status))board.value=undefined
 problem.value=(e as Error).message
}
async function read(){
 const id=++serial
 busy.value=true;problem.value='';choice.value=undefined;history.value=undefined;board.value=undefined
 try{
  const data:Overview=await api(url)
  if(id===serial)board.value=data
 }catch(e){if(id===serial)failure(e)}
 finally{if(id===serial)busy.value=false}
}
async function lookup(value:string){
 if(busy.value||!value.trim())return
 const id=++serial
 busy.value=true;choice.value=undefined;problem.value='';history.value=undefined
 query.value=value.trim().toUpperCase()
 try{
  if(!/^TC-[0-9A-F]{10}$/.test(query.value))throw new Error(tr('请填写完整主单号','Enter the full task number'))
  const row:Trace=await api(url+'/audit/'+encodeURIComponent(query.value))
  if(id===serial&&row.number===query.value)history.value=row
 }catch(e){if(id===serial)failure(e)}
 finally{if(id===serial)busy.value=false}
}
function select(channel?:Gate){
 choice.value=channel;request=channel?newRequestId():'';problem.value=''
}
async function apply(){
 const v=board.value,key=choice.value
 if(!key||busy.value||!v||!request)return
 const id=++serial
 busy.value=true;problem.value=''
 try{
  await api(url+'/limits','POST',{request_id:request,channel:key,paused:!v.switches.paused[key],
   expected_version:v.switches.version,fingerprint:v.fingerprint,confirmed:true})
  if(id!==serial)return
  broadcastChange('personal');emit('changed')
 }catch(e){
  if(id!==serial)return
  if(e instanceof ApiError&&e.status===409){board.value=undefined;history.value=undefined;choice.value=undefined}
  failure(e)
 }finally{if(id===serial)busy.value=false}
}
onMounted(async()=>{await read();if(board.value&&props.number)await lookup(props.number)})
onBeforeUnmount(()=>{serial++;board.value=undefined;history.value=undefined;request=''})
</script>

<template>
 <section class="sheet opc-operations" :aria-busy="busy">
  <div class="line">
   <h3>{{tr('本空间的开关与审计','Workspace controls and audit')}}</h3>
   <div class="tools">
    <button class="link" :disabled="busy" @click="read">{{tr('更新状态','Refresh status')}}</button>
    <button class="link" @click="emit('close')">{{tr('关闭审计','Close audit')}}</button>
   </div>
  </div>
  <p v-if="problem" class="warn" role="alert">{{problem}}</p>
  <template v-if="board&&switches">
   <p>{{tr('实例配置决定可用范围。这里的暂停只影响本人空间，已撤回的授权须逐单重批。','Instance settings set the upper limit. Pauses affect this space only. Withdrawn grants require approval again.')}}</p>
   <p v-if="!switches.scheduler" class="warn">{{tr('实例调度已停用，保留手工办理。','Instance scheduler off. Manual work remains available.')}}</p>
   <div class="switch-grid">
    <div v-for="key in channels" :key="key">
     <div class="line"><strong>{{describe(key)}}</strong><span :class="switches.effective[key]?'on':'off'">{{active(switches.effective[key])}}</span></div>
     <small>{{tr('实例','Instance')}} · {{active(switches.configured[key])}}</small>
     <p v-if="key==='entry'">{{tr('管理员按账号开放','Admin grants by account')}}</p>
     <button v-else-if="space.status==='active'&&(switches.configured[key]||switches.paused[key]||board.impact[key])" class="link" :disabled="busy" @click="select(key)">{{gateAction(key,switches.paused[key])}}</button>
     <p v-else>{{tr('当前不可用','Unavailable')}}</p>
    </div>
   </div>
   <div v-if="choice" class="warn">
    <b>{{gateAction(choice,switches.paused[choice])}}</b>
    <p v-if="!switches.paused[choice]">{{tr('影响','Affects')}} {{board.impact[choice]}} {{tr('个目标。撤回涉及的执行许可，原端停机后转本人办理。','goals. Withdraw their grants, wait for stop proof and return to manual work.')}}</p>
    <p v-else>{{tr('仅解除本人的暂停。仍以实例开关、停机核对和本轮审批为准。','Only lift your pause. Instance settings, stop checks and current approvals still apply.')}}</p>
    <div class="tools">
     <button class="button" :disabled="busy" @click="apply">{{tr('确认','Confirm ')}}{{gateAction(choice,switches.paused[choice])}}</button>
     <button class="link" :disabled="busy" @click="select()">{{tr('返回','Back')}}</button>
    </div>
   </div>
   <div class="gauges">
    <div v-for="k in metrics" :key="k"><small>{{describe(k)}}</small><strong>{{k==='oldest_seconds'?waitingTime(board.metrics[k]):board.metrics[k]}}</strong></div>
   </div>
   <div class="opc-alerts">
    <h3>{{tr('核对事项','Items to check')}} · {{board.alerts.length}}</h3>
    <button v-for="a in board.alerts.slice(0,alertLimit)" :key="a.number+a.reason" class="row" :disabled="busy" @click="lookup(a.number)">
     <b>{{a.number}}</b><span>{{describe(a.reason)}}</span>
    </button>
    <button v-if="board.alerts.length>alertLimit" class="link" @click="alertLimit+=10">{{tr('显示更多','Show more')}}</button>
   </div>
   <form class="audit-search" @submit.prevent="lookup(query)">
    <label for="opc-audit-number">{{tr('按主单号追溯','Task number')}}</label>
    <input id="opc-audit-number" v-model="query" maxlength="32" autocomplete="off" placeholder="TC-…" :disabled="busy" @input="history=undefined"/>
    <button class="button primary" :disabled="busy||!query.trim()">{{tr('查询记录','Find history')}}</button>
   </form>
   <section v-if="history" class="opc-trace">
    <div class="line">
     <h3>{{history.number}} · {{describe(history.status)}}</h3>
     <button class="link" @click="history=undefined">{{tr('收起记录','Hide history')}}</button>
    </div>
    <p>{{tr('重复请求','Replays')}} {{history.metrics.duplicates}} · {{tr('费用待结','Unsettled')}} {{history.metrics.pending_costs}} · {{tr('失效回报','Denied writes')}} {{history.metrics.denied}}</p>
    <details v-for="(r,i) in history.timeline" :key="i">
     <summary>
      <time>{{date(r.at)}}</time>
      <span>{{describe(r.kind)}} {{r.code||''}} · {{describe(r.status)}}<template v-if="r.count"> × {{r.count}}</template></span>
     </summary>
     <p>{{tr('编号','ID')}}　{{r.id}}</p>
     <p v-if="r.reason">{{tr('原因','Reason')}}　{{describe(r.reason)}}</p>
     <p v-if="r.calls!==undefined">{{tr('调用次数','Calls')}} {{r.calls}}　{{r.errors?.join(' · ')}}</p>
     <p v-if="r.round">{{tr('轮次','Round')}} {{r.round}}</p>
     <p v-if="r.version">v{{r.version}}</p>
     <p v-if="r.generation">{{tr('代次','Generation')}} {{r.generation}}</p>
     <p v-for="n in r.steps" :key="n.code">{{n.code}}　{{tr('前置','Depends on')}} {{n.requires.join(' + ')||'—'}}</p>
     <p v-if="r.currency&&r.kind==='cost'">
      {{tr('报价','Quote')}} {{money(r.quote_micros??null,r.currency)}} · {{tr('占用','Held')}} {{money(r.reserved_micros??0,r.currency)}} ·
      {{tr('实记','Actual')}} {{amounts(r.actual||{},tr('未知','Unknown'))}} · {{r.settled?tr('已结算','Settled'):tr('待核对','Check statement')}}
     </p>
     <p v-if="r.currency&&r.kind==='bill'">{{money(r.micros??null,r.currency)}}</p>
     <p v-for="[k,v] in links(r)" :key="k">{{describe(k.slice(0,-3))}}　{{v}}</p>
    </details>
   </section>
   <details v-if="board.history.length">
    <summary>{{tr('空间暂停与恢复记录','Pause and resume history')}}</summary>
    <p v-for="r in board.history" :key="r.version">{{date(r.at)}} · {{gateAction(r.channel,!r.paused)}} · {{tr('转手工','Manual')}} {{r.interrupted}} · {{tr('当时待停','Awaiting stop then')}} {{r.waiting}}</p>
   </details>
  </template>
 </section>
</template>
<style scoped>
.opc-operations{overflow-wrap:anywhere}
.switch-grid,.gauges{display:grid;gap:12px;grid-template-columns:repeat(3,minmax(0,1fr));margin:16px 0 20px}
.switch-grid>div{border:1px solid var(--rule);border-radius:9px;padding:12px 15px}
.switch-grid small,.gauges strong{display:block}
.on,.off{font-size:13px;color:var(--green);border-radius:4px;background:#e6f1eb;padding:1px 9px}
.off{background:#eff1f0;color:#656e68}
.gauges{grid-template-columns:repeat(5,minmax(0,1fr));gap:14px;padding:14px;background:#f3f7f5;border-radius:9px}
.gauges strong{font-size:18px;font-weight:600;font-variant-numeric:tabular-nums}
.audit-search{display:grid;gap:10px;align-items:center;grid-template-columns:auto minmax(0,1fr) auto;margin-top:14px}
.audit-search input#opc-audit-number{margin:0}
.opc-trace{margin-top:16px}
.opc-trace details{margin-top:3px}
.opc-trace summary time{display:inline-block;min-width:170px;font-weight:400}
@media(max-width:720px){
 .switch-grid,.audit-search{grid-template-columns:minmax(0,1fr);gap:6px}
 .switch-grid>div{padding:9px 12px}
 .switch-grid .link{float:right;min-height:30px}
 .switch-grid small{display:inline-block;line-height:30px}
 .gauges{grid-template-columns:repeat(2,minmax(0,1fr));gap:6px 12px}
 .opc-trace summary time{display:inline-block;min-width:0}
 .opc-trace summary span{display:block;margin-left:18px}
}
</style>
