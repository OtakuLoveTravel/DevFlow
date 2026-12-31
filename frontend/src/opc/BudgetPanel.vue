<script setup lang="ts">
import {computed,reactive,ref,watch} from 'vue'
import {api} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {tr} from '../personal'
import {broadcastChange} from '../workspaceBoundary'
import {displayTime,type Goal} from './desk'
import {amount,amounts,decimal,money,costReason,currencies,kind,type Mode,type Budget,type Call} from './budget'

const props=defineProps<{goal:Goal;zone:string;locked:boolean}>()
const emit=defineEmits<{changed:[]}>()
const data=ref<Budget>(),problem=ref(''),busy=ref(false),select=ref<Call>(),notice=ref('')
const rates=['planning','execution','review'] as const
const policy=reactive({mode:'package' as Mode,currency:'CNY',limit:'',planning:'',execution:'',review:''})
const bill=reactive({kind:'increment',currency:'CNY',reference:'',sequence:1,raw:'',reverses:'',final:false})
const approved=ref(false),verified=ref(false)
const path=()=>'/opc/goals/'+props.goal.id+'/'
let request={key:'',id:''}
const stale=computed(()=>data.value?.goal_version!==props.goal.version||data.value?.task_version!==props.goal.task.version)
const locked=computed(()=>busy.value||props.locked||stale.value)
const canEdit=computed(()=>['draft','todo','in_progress'].includes(props.goal.task.status))
watch(policy,()=>{approved.value=false})
watch(bill,()=>{verified.value=false})
watch(()=>props.locked,()=>{approved.value=false;verified.value=false})

async function read(){
 if(busy.value||props.locked)return
 busy.value=true;problem.value='';approved.value=false;verified.value=false;select.value=undefined
 try{
  const result:Budget=await api(path()+'budget')
  data.value=result
  const p=result.policy
  Object.assign(policy,{mode:p.mode,currency:p.currency,limit:decimal(p.max_micros),
   planning:decimal(p.planning),execution:decimal(p.execution),review:decimal(p.review)})
 }catch(e){data.value=undefined;problem.value=(e as Error).message}
 finally{busy.value=false}
}
function load(event:Event){
 if((event.target as HTMLDetailsElement).open)void read()
}
function choose(call:Call){
 select.value=call;verified.value=false;notice.value=''
 Object.assign(bill,{kind:'increment',currency:call.currency,reference:'',raw:'',reverses:'',final:false,
  sequence:1+Math.max(0,...call.records.map(r=>r.sequence))})
}
async function save(isPolicy:boolean){
 if(!data.value||locked.value||(isPolicy?!approved.value:!verified.value||!select.value))return
 busy.value=true;problem.value='';notice.value=''
 try{
  const body=isPolicy?{expected_version:props.goal.version,task_version:props.goal.task.version,mode:policy.mode,
    currency:policy.currency,max_micros:policy.mode==='strict'?amount(policy.limit):null,
    planning:amount(policy.planning),execution:amount(policy.execution),review:amount(policy.review)}:
   {ledger_version:data.value.ledger_version,call_id:select.value!.id,source:select.value!.source,kind:bill.kind,
    reference:bill.reference.trim(),sequence:bill.sequence,currency:bill.currency,final:bill.final,
    micros:bill.kind==='reverse'?null:amount(bill.raw),reverses:bill.kind==='reverse'?bill.reverses:null}
  const key=JSON.stringify(body)
  if(request.key!==key)request={key,id:newRequestId()}
  await api(path()+(isPolicy?'budget':'bills'),'POST',{...body,confirmed:true,request_id:request.id})
  broadcastChange('personal')
  if(isPolicy)emit('changed')
  else{
   notice.value=tr('已登记。账单不触发支付。','Recorded. No payment was made.')
   busy.value=false
   await read()
  }
 }catch(e){problem.value=(e as Error).message}
 finally{busy.value=false;approved.value=false;verified.value=false}
}
</script>
<template>
 <details class="budget-panel" @toggle="load">
  <summary>{{tr('额度与账单','Budget and reconciliation')}}</summary>
  <div class="line"><small>{{tr('仅限本单，不计入团队开支和工时。','This goal only. Excluded from team costs and time.')}}</small>
   <button class="link" :disabled="busy||props.locked" @click="read">{{tr('刷新额度','Refresh budget')}}</button></div>
  <p v-if="notice" role="status">{{notice}}</p>
  <template v-if="data">
   <div class="inset overview">
    <div class="line"><b>{{kind(data.policy.mode)}} · v{{data.policy.version}}</b>
     <span v-if="data.policy.mode==='strict'">{{tr('总上限','Cap')}} {{money(data.policy.max_micros,data.policy.currency)}}</span>
    </div>
    <p>{{tr('岗位尝试','Attempts')}} {{data.attempts}} / {{data.max_attempts}} · {{tr('已预约','Reserved')}} {{data.reserved_attempts}}　{{tr('规划调用','Planner calls')}} {{data.model_calls}} / {{data.max_model_calls}}</p>
    <p>{{tr('已用','Used')}} {{data.seconds}} s · {{tr('在途预留','Held')}} {{data.reserved_seconds}} s · {{tr('上限','Limit')}} {{data.max_minutes}} min</p>
    <p v-if="data.model_calls">Token · {{tr('已报','Reported')}} {{data.used_tokens}} · {{tr('已预留','Held')}} {{data.reserved_tokens}} · {{tr('缺回执按预估扣留','Unreported estimate')}} {{data.unmeasured_tokens}}</p>
    <p>{{tr('预估上界合计','Estimated ceilings')}}　{{amounts(data.estimates,data.unknown?tr('未知','Unknown'):tr('暂无','None'))}}</p>
    <p>{{tr('金额占用','Funds held')}}　{{amounts(data.commitments)}}</p>
    <p><b>{{tr('实际账单','Actual charges')}}　{{amounts(data.actual,data.pending?tr('未知','Unknown'):tr('暂无','None'))}}</b></p>
    <p>{{tr('待对账','Unsettled')}} {{data.pending}} · {{tr('其中缺报价','Unpriced')}} {{data.unknown}}</p>
    <small>{{tr('单机并发 1，每单最多','One at a time. Per goal')}} {{data.max_steps}} {{tr('步，自动质量返工','steps. Automatic rework')}} {{data.max_quality_rounds}} {{tr('轮','round')}}</small>
    <div v-if="data.next_code||data.reason" class="needs">
     <p v-if="data.next_code">{{tr('当前步骤','Current step')}} {{data.next_code}} · {{data.next_seconds}} s</p>
     <b v-if="data.reason" class="warn">{{costReason(data.reason)}}</b>
     <p v-if="data.needed_micros">{{tr('至少还需','Additional funds required')}} {{money(data.needed_micros,data.policy.currency)}}</p>
     <p v-if="data.needed_seconds">{{tr('还需时间','Time shortfall')}} {{data.needed_seconds}} s</p>
     <p v-if="data.needed_attempts">{{tr('还需尝试次数','Additional attempts')}} {{data.needed_attempts}}</p>
    </div>
   </div>
   <p class="warn" v-if="stale">{{tr('主单已更新，请刷新当前目标。','Task changed. Refresh this goal.')}}</p>
   <details v-if="canEdit" class="edit-budget">
    <summary>{{tr('调整本单额度','Revise this budget')}}</summary>
    <form @submit.prevent="save(true)">
     <fieldset :disabled="locked">
      <div class="pair">
       <div><label for="budget-mode">{{tr('计费方式','Billing mode')}}</label>
        <select id="budget-mode" v-model="policy.mode"><option value="package">{{kind('package')}}</option><option value="strict">{{kind('strict')}}</option></select></div>
       <div><label for="budget-currency">{{tr('币种','Currency')}}</label>
        <select id="budget-currency" v-model="policy.currency"><option v-for="c in currencies" :key="c">{{c}}</option></select></div>
      </div>
      <label v-if="policy.mode==='strict'">{{tr('本单金额上限','Goal cap')}}<input v-model="policy.limit" inputmode="decimal" required></label>
      <p>{{tr('仅填有依据的单次最高价，留空表示未知。严格金额下缺报价会暂停。套餐按时间和次数控制。','Enter verified price ceilings only. Blank means unknown and pauses strict mode. Allowance uses time and counts.')}}</p>
      <label v-for="k in rates" :key="k">{{kind(k)}} · {{tr('单次上界','Per-call ceiling')}}<input :id="'rate-'+k" v-model="policy[k]" inputmode="decimal" :placeholder="tr('未知','Unknown')"></label>
      <label><input type="checkbox" v-model="approved">{{tr('已核对单价依据、币种和总额。保存后撤回已有批准和执行授权。','I verified the rates, currency and cap. Saving revokes existing approvals and execution access.')}}</label>
      <button class="button" :disabled="!approved">{{tr('保存本单额度','Save goal budget')}}</button>
     </fieldset>
    </form>
   </details>
   <details v-if="data.revisions.length">
    <summary>{{tr('额度历史','Budget history')}} · {{data.revisions.length}}</summary>
    <p v-for="p in data.revisions" :key="p.version">v{{p.version}} · {{displayTime(p.at,zone)}} · {{kind(p.mode)}} {{p.mode==='strict'?money(p.max_micros,p.currency):''}}
     <small v-for="k in rates" :key="k"> · {{kind(k)}} {{money(p[k],p.currency)}}</small>
    </p>
   </details>
   <p v-if="!data.calls.length">{{tr('暂无自动调用，手动操作不生成机器账单。','No automated calls. Manual work creates no machine bill.')}}</p>
   <details v-else class="calls">
    <summary>{{tr('调用与对账明细','Calls and bills')}} · {{data.calls.length}}</summary>
    <div class="inset call" v-for="row in data.calls" :key="row.id">
     <div class="line"><b>{{row.code}} · {{kind(row.kind)}} · {{kind(row.status)}}</b><small>{{displayTime(row.created_at,zone)}} · v{{row.policy_version}}</small></div>
     <small>{{row.source}} · {{row.id}}</small>
     <p>{{tr('重试序号','Retry')}} {{row.retry}}　{{tr('用时','Elapsed')}} {{row.elapsed}} s / {{row.seconds}} s</p>
     <p>{{tr('预估上界','Ceiling')}} {{money(row.quote_micros,row.currency)}} · {{tr('实账','Billed')}} {{amounts(row.actual,row.status==='withdrawn'?tr('暂无','None'):tr('未知','Unknown'))}}</p>
     <p v-for="r in row.records" :key="r.reference">#{{r.sequence}} {{kind(r.kind)}} · {{r.reference}} · {{r.kind==='reverse'?r.reverses:money(r.micros,r.currency)}} {{r.final?tr('最终','Final'):''}}</p>
     <button v-if="row.status!=='reserved'&&select?.id!==row.id" class="link" :disabled="locked" @click="choose(row)">{{tr('登记或冲正账单','Record or reverse a bill')}}</button>
     <form v-if="select?.id===row.id" class="bill" @submit.prevent="save(false)">
      <fieldset :disabled="locked">
       <p>{{tr('按原来源的计量顺序填写。累计数包含之前的增量，冲正只撤销指定原记录。','Use source order. Totals cover earlier deltas. Reversals void one entry.')}}</p>
       <div class="pair">
        <label>{{tr('计量方式','Measurement')}}<select v-model="bill.kind"><option v-for="k in ['increment','cumulative','reverse']" :value="k" :key="k">{{kind(k)}}</option></select></label>
        <label>{{tr('原账单币种','Billed currency')}}<select v-model="bill.currency"><option v-for="c in currencies" :key="c">{{c}}</option></select></label>
       </div>
       <label>{{tr('本条账单编号','Entry reference')}}<input v-model="bill.reference" required maxlength="96" pattern="[A-Za-z0-9_.\-]+"></label>
       <label>{{tr('来源序号','Source sequence')}}<input type="number" v-model.number="bill.sequence" min="1" required></label>
       <label v-if="bill.kind==='reverse'">{{tr('被冲正的账单编号','Reversed entry')}}<input v-model="bill.reverses" required></label>
       <label v-else>{{tr('实际金额','Actual amount')}}<input v-model="bill.raw" inputmode="decimal" required></label>
       <label><input type="checkbox" v-model="bill.final">{{tr('该币种费用已结清','Final statement in this currency')}}</label>
       <label><input type="checkbox" v-model="verified">{{tr('已核对原调用和账单凭据','I matched the original call and bill')}}</label>
       <button class="button" :disabled="!verified">{{tr('登记本条记录','Record entry')}}</button>
      </fieldset>
     </form>
    </div>
   </details>
  </template>
  <p v-if="problem" role="alert" class="warn">{{problem}}</p>
 </details>
</template>
<style scoped>
.budget-panel{overflow-wrap:anywhere;margin:12px 0;border-top:1px solid var(--rule);padding:10px 0}
.budget-panel fieldset{border:0;padding:0;margin:0;min-width:0}
.overview,.call{margin:10px 0}
.overview p,.call p{margin:5px 0}
.needs{border-top:1px solid var(--rule);margin-top:10px;padding-top:4px}
.budget-panel button:disabled{opacity:.55}
.budget-panel details{padding:6px 0}
</style>
