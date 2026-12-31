<script setup lang="ts">
import {ref,computed} from 'vue'
import {api} from '../api/client'
import {tr} from '../personal'
import {newRequestId} from '../browserCrypto'
import type {Plan} from './plan'
import CheckPassages from './CheckPassages.vue'
import type {Goal} from './desk'
import {costReason,kind,money,type Policy} from './budget'

type Info={
 budget?:Policy
 purpose:'plan_only'|'special_checks';withheld?:number;gap?:string;lines?:Record<string, number>
 goal_version:number;manager_version:number;fingerprint:string;estimated_tokens:number;effective_limit:number;max_calls:number
 recipient:null|{scheme:string;host:string;model:string;provider?:string};can_send:boolean;blocked:string;ask:boolean
 sources:{ref:string;name:string;version:number;location?:string}[]
 summary:{materials?:{ref:string;versions:string[]}[];gap?:string;fragments?:Record<string,string>;known?:string[]}
}
type Response={status:string;budget_reason?:string;mode:string;calls:number;new_question:boolean;proposal?:Plan;errors:string[]}
const props=defineProps<{goal:Goal;locked:boolean}>()
const emit=defineEmits<{local:[];proposal:[plan:Plan];pending:[value:boolean]}>()
const data=ref<Info>(),result=ref<Response>(),consent=ref(false),busy=ref(false),error=ref('')
const semantic=computed(()=>data.value?.purpose==='special_checks')
const path=(checks:boolean)=>'/opc/goals/'+props.goal.id+'/planning'+(checks?'/checks':'')
let attempt={key:'',id:''}
const reason=(key:string)=>({
 local_only:tr('请在总经理设置中选择本机的兼容模型，再创建目标。当前单可用本地规则。','Choose a local compatible model for new goals. Use local rules for this goal.'),
 no_excerpts:tr('没有适合模型读取的片段。请核对资料，使用本地规则。','No eligible passages. Review the sources and use local rules.'),
 too_long:tr('资料过长，未截取或发送。请拆分资料，或用本地规则。','Too much text. Nothing was sent or truncated. Split the sources or use local rules.'),
 too_many:tr('合并后超过 20 项，模型结果未采纳。请拆单核对。','Over 20 checks after merging. The proposal was discarded. Split the scope.'),
 template:tr('总经理当前使用本地模板，未连接模型。','The GM uses the local template. No model connection.'),
 budget:tr('已暂停新调用，可保留模板。','New calls paused. The template is available.'),
 limit:tr('规划用量不足，只使用模板。','Insufficient budget. Using the template.'),
 unavailable:tr('所选服务不可用，保留本地模板。','The selected service is unavailable. Local planning is available.'),
 withdrawn:tr('已撤回建议，可使用模板。','Proposal withdrawn. Use the template.'),
 invalid:tr('模型建议未通过核验，已回到模板，请核对缺口。','Invalid proposal. Check the template and missing inputs.'),
 declined:tr('已选择本地规划。','Local planning selected.'),
 requesting:tr('请求尚未返回，请勿重复发送。','Request in progress. Do not resend.'),
 stale:tr('输入或权限有变化，已忽略迟到建议。','Inputs or permissions changed. The late suggestion was ignored.'),
 received:tr('已收到模型响应，未发布或启动执行。','Response received. No task was published or started.')
} as Record<string,string>)[key]||tr('使用本地模板，不发送资料。','Local template. No data is sent.')
async function apply(allow?:boolean,checks=semantic.value){
 if(busy.value||props.locked)return
 error.value='';busy.value=true;emit('pending',true)
 try{
  if(allow===undefined){
   consent.value=false;result.value=undefined;data.value=undefined
   data.value=await api(path(checks))
   return
  }
  const info=data.value
  if(!info||(allow&&(!consent.value||!info.can_send)))return
  const key=info.fingerprint+allow
  if(attempt.key!==key)attempt={key,id:newRequestId()}
  const response:Response=await api(path(checks),'POST',{consent:allow,expected_version:info.goal_version,
   fingerprint:info.fingerprint,request_id:attempt.id})
  result.value=response;consent.value=false;info.ask=false
  if(response.mode==='server'&&response.proposal)emit('proposal',response.proposal)
  else if(response.mode==='template'&&!['requesting','stale'].includes(response.status))emit('local')
 }catch(e){error.value=(e as Error).message}
 finally{busy.value=false;emit('pending',false)}
}
</script>
<template>
 <div class="planning" :aria-busy="busy">
  <button class="link" :disabled="busy||locked" @click="apply(undefined,false)">{{tr('核对规划材料','Check planning data')}}</button>
  <button v-if="goal.materials.length" class="link" :disabled="busy||locked" @click="apply(undefined,true)">{{tr('预览专项分析片段','Preview passages for AI checks')}}</button>
  <small v-if="busy">{{tr('正在核对，请稍候…','Checking, please wait…')}}</small>
  <div v-if="data" class="inset">
   <b>{{tr('总经理','GM')}} v{{data.manager_version}} · {{semantic?tr('专项语义分析','Semantic checks'):tr('仅用于提出办理计划','Planning suggestions only')}}</b>
   <template v-if="data.recipient">
    <p>{{data.recipient.scheme}}://{{data.recipient.host}} · {{data.recipient.model}}</p>
    <small v-if="data.recipient.provider==='opc_local'">{{tr('个人空间专用，未使用团队模型。','Personal space only. Team models are not used.')}}</small>
    <small>{{tr('预估上限 / 可用额度','Estimated upper bound / limit')}}　{{data.estimated_tokens}} / {{data.effective_limit}} Token</small>
    <p v-if="data.budget">{{kind(data.budget.mode)}} · {{tr('单次规划上界','Planning ceiling per call')}} {{money(data.budget.planning,data.budget.currency)}}</p>
    <p>{{tr('最多调用','Call limit')}} {{data.max_calls}} · {{tr('仅在建议不合规且余量充足时修正一次','One correction if invalid and within budget')}}</p>
   </template>
   <p v-if="!data.can_send">{{reason(data.blocked)}}</p>
   <p v-if="data.ask" class="warn">{{(data.gap||data.summary.gap)==='version_conflict'?tr('版本记录不一致，需本人判断。','Conflicting versions need your decision.'):tr('缺少版本依据。请补充材料，可先准备通用骨架。','Version evidence is missing. Add a source or start with the outline.')}}</p>
   <p v-for="r in data.sources" :key="r.ref">{{r.ref}}　{{r.name}} v{{r.version}} {{r.location}}
    <b>{{data.summary.materials?.find(m=>m.ref===r.ref)?.versions.join(' · ')}}</b>
   </p>
   <template v-if="semantic">
    <p v-if="data.summary.known?.length">{{tr('已有核查对象','Existing checks')}}　{{data.summary.known.join(' · ')}}</p>
    <p v-if="data.withheld" class="warn">{{tr('已在本地略过 '+data.withheld+' 段，请对照原件核实。',data.withheld+' passages withheld. Check the originals.')}}</p>
    <CheckPassages v-if="data.summary.fragments&&Object.keys(data.summary.fragments).length" :fragments="data.summary.fragments"
     :lines="data.lines" :analysis="result?.proposal?.check_analysis"/>
    <p v-if="data.can_send">{{tr('仅向上方本机服务提供这些片段和已有核查对象。自动过滤可能遗漏敏感内容，请确认服务离线且片段适合使用。','Only the passages and existing topics above go to this local service. Check it is offline and review the text for sensitive data.')}}</p>
   </template>
   <template v-else>
    <details><summary>{{tr('查看将使用的全部业务摘要','Review the exact business summary')}}</summary>
     <pre>{{JSON.stringify(data.summary,null,2)}}</pre>
    </details>
    <p>{{tr('来源名称和位置仅供本人核对。只发送上述结构化摘要，不发送附件原文。','Names and locations stay here. Only the structured summary is sent.')}}</p>
   </template>
   <div v-if="data.can_send">
    <label><input v-model="consent" type="checkbox" :disabled="busy||locked">{{semantic?tr('同意本机模型分析本次片段','Allow the local model to analyze these passages'):tr('同意向此接收方发送本次摘要','Send this summary to this recipient')}}</label>
    <button class="button primary" :disabled="busy||locked||!consent" @click="apply(true)">{{semantic?tr('生成专项建议','Suggest checks'):tr('请求规划建议','Request a proposal')}}</button>
   </div>
   <button class="link" :disabled="locked||busy" @click="apply(false)">{{result?.proposal?tr('撤回建议，使用模板','Withdraw and use template'):tr('不发送，使用模板','Keep local and use template')}}</button>
   <p v-if="result" role="status">{{reason(result.status)}} · {{tr('本次调用','Calls')}} {{result.calls}}</p>
   <small v-if="semantic&&result?.mode==='template'&&!['requesting','stale'].includes(result.status)">{{tr('使用本地规则。请对照资料补查自由文本中的要求。','Using local rules. Check free text for additional requirements.')}}</small>
   <p v-if="result?.budget_reason" class="warn">{{costReason(result.budget_reason)}}</p>
   <small v-if="result?.errors.length">{{tr('核验记录','Validation')}}　{{result.errors.join(' · ')}}</small>
  </div>
  <div v-if="error" role="alert" class="warn">{{error}}</div>
 </div>
</template>
<style scoped>
.planning{overflow-wrap:anywhere;margin-bottom:14px}
.planning pre{white-space:pre-wrap;max-height:270px;overflow:auto;font-size:13px}
.planning button{margin:4px 8px 4px 0}
.planning button:disabled{opacity:.6;cursor:not-allowed}
.planning :deep(.passages){margin:12px 0}
</style>
