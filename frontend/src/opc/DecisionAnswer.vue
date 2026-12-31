<script setup lang="ts">
import SpecialChecks from './SpecialChecks.vue'
import {computed,ref,watch} from 'vue'
import {api,ApiError,query} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {tr} from '../personal'
import {broadcastChange} from '../workspaceBoundary'
import type {Choice,Decision,Evidence,Goal} from './desk'
import type {SpecialCheck} from './plan'

type Terms={special_checks?:SpecialCheck[];title:string;criteria:string[];materials:Evidence[];cost:Decision['cost'];steps:string[]}
type Preview={before:Terms;after:Terms;affected:string[];reapprove:boolean;fingerprint:string;in_flight:boolean}
const props=defineProps<{card:Decision;goal:Goal;locked:boolean;labels:Record<Choice,string>}>()
const emit=defineEmits<{changed:[]}>()
const choice=ref<Choice>(),proof=ref<Evidence[]>([]),include=ref<Record<string,string>>({})
const name=ref(''),content=ref(''),checked=ref(false),busy=ref(false),preview=ref<Preview>()
const problem=ref(''),changed=ref<string[]>([]),id=ref('')
let generation=0,source={key:'',id:''}
const path=computed(()=>'/opc/decisions/'+props.card.id)
const materials=computed(()=>choice.value==='evidence'?proof.value.filter(s=>s.id in include.value)
 .map(s=>({id:s.id,version:s.version,location:include.value[s.id]?.trim()})):[])
const form=computed(()=>({...props.card.revision,option:choice.value,materials:materials.value}))
const locked=computed(()=>props.locked||busy.value||changed.value.length>0)
const candidate=computed(()=>choice.value&&(choice.value!=='evidence'||
 (materials.value.some(m=>!props.goal.materials.some(r=>r.id===m.id))&&materials.value.every(m=>m.location)&&
 !name.value&&!content.value)))
const changes:Record<string,string>={
 expected_version:'问题版本',goal_version:'目标版本',plan_version:'计划版本',task_version:'主单版本',
 fact_digest:'来源或版本',scope_digest:'交付范围',quote_digest:'费用或额度',deadline:'期限',
 option:'可选操作',question:'当前问题',request_id:'请求编号',preview:'确认内容',source_changed:'来源内容'
}
function reset(){
 generation++;preview.value=undefined;checked.value=false;problem.value='';id.value=''
}
watch([form,name,content],reset,{deep:true,flush:'sync'})
watch(()=>props.locked,v=>{if(v)reset()},{flush:'sync'})
function failure(e:unknown){
 if((e as Error).name==='AbortError')return
 problem.value=(e as Error).message
 if(e instanceof ApiError&&(e.status===0||e.status===409)){
  const details=e.details as {changed?:string[]}|undefined
  changed.value=details?.changed||['preview']
  preview.value=undefined;checked.value=false
 }
}
async function select(option:Choice){
 if(locked.value)return
 choice.value=option
 if(option!=='evidence')return
 busy.value=true
 const key=generation
 try{
  const rows=await api('/opc/materials'+query({customer_id:props.goal.customer.id}))
  if(key===generation)proof.value=rows.items
 }catch(e){failure(e)}finally{busy.value=false}
}
function toggle(m:Evidence){
 if(m.id in include.value)delete include.value[m.id]
 else include.value[m.id]=tr('全文','Full text')
}
async function add(){
 if(locked.value||!name.value.trim()||!content.value.trim())return
 busy.value=true
 const key=generation
 try{
  const body={space_id:props.goal.space_id,customer_id:props.goal.customer.id,name:name.value.trim(),content:content.value.trim()}
  const raw=JSON.stringify(body)
  if(source.key!==raw)source={key:raw,id:newRequestId()}
  const row=await api('/opc/materials','POST',{...body,request_id:source.id})
  if(key!==generation)return
  proof.value=[row,...proof.value.filter(r=>r.id!==row.id)]
  include.value[row.id]=tr('全文','Full text')
  name.value='';content.value=''
 }catch(e){failure(e)}finally{busy.value=false}
}
async function inspect(){
 if(locked.value||!candidate.value)return
 reset();busy.value=true
 const key=generation
 try{
  const result=await api(path.value+'/preview','POST',form.value)
  if(key===generation&&!props.locked){preview.value=result;id.value=newRequestId()}
 }catch(e){failure(e)}finally{busy.value=false}
}
async function send(){
 if(locked.value||!checked.value||!preview.value||!id.value)return
 busy.value=true;problem.value=''
 try{
  await api(path.value+'/resolve','POST',{...form.value,request_id:id.value,fingerprint:preview.value.fingerprint,confirmed:true})
  reset();emit('changed');broadcastChange('personal')
 }catch(e){failure(e)}finally{busy.value=false}
}
function reload(){
 changed.value=[];reset();choice.value=undefined
 emit('changed')
}
</script>

<template>
 <details class="answer-options">
  <summary>{{tr('处理选项与影响','Options and impact')}}</summary>
  <fieldset :disabled="locked">
   <legend>{{tr('选择处理方式，先比较再确认','Choose an option to compare before confirming')}}</legend>
   <label v-for="k in card.options" :key="k" class="answer-radio">
    <input type="radio" :name="'answer-'+card.id" :value="k" :checked="choice===k" @change="select(k)">
    <span>{{labels[k]}}</span>
   </label>
   <div v-if="choice==='evidence'" class="new-sources">
    <p>{{tr('只把勾选的材料纳入新版。请至少选择一份新依据。原记录保留在历史中。','Only selected evidence will be used. Add a new source. Original records stay in history.')}}</p>
    <div v-for="m in proof" :key="m.id">
     <label class="answer-radio"><input type="checkbox" :checked="m.id in include" @change="toggle(m)">{{m.name}} · v{{m.version}}</label>
     <input v-if="m.id in include" v-model="include[m.id]" :aria-label="tr('引用位置','Source location')" maxlength="200">
    </div>
    <input v-model="name" :aria-label="tr('证据名称','Evidence name')" :placeholder="tr('现场证据名称','On-site evidence name')" maxlength="160">
    <textarea v-model="content" :aria-label="tr('现场证据正文','Evidence text')" :placeholder="tr('经核对的当前版本及位置','Confirmed version and location')" rows="2" maxlength="100000"/>
    <button type="button" class="button" :disabled="!name.trim()||!content.trim()" @click="add">{{tr('存入个人资料并选中','Save privately and select')}}</button>
   </div>
   <button type="button" class="button" :disabled="!candidate" @click="inspect">{{tr('核对本次影响','Compare changes')}}</button>
   <section v-if="preview" class="answer-compare">
    <div class="answer-columns">
     <div v-for="(side,i) in [preview.before,preview.after]" :key="i">
      <strong>{{i===0?tr('当前','Current'):tr('确认后','After confirmation')}}</strong>
      <div>{{side.title}}</div>
      <p>{{side.criteria.join(' · ')}}</p>
      <p v-for="m in side.materials" :key="m.id">{{m.name}} · v{{m.version}} · {{m.location}} · {{m.sha256.slice(0,10)}}</p>
      <SpecialChecks v-if="preview.reapprove" :items="side.special_checks" :materials="side.materials"/>
      <p v-if="!side.materials.length">{{tr('不读取原始材料','No source access')}}</p>
      <small>{{side.steps.join('、')}} · {{side.cost.max_minutes}} {{tr('分钟','min')}} · {{side.cost.amount??tr('费用未知','Cost unknown')}}</small>
     </div>
    </div>
    <p>{{tr('影响步骤','Affected steps')}} · {{preview.affected.join('、')}}</p>
    <p v-if="preview.reapprove&&goal.plan?.check_analysis" class="warn">{{tr('原语义建议不会转入新版，请核对新版专项范围。','Model suggestions do not carry over. Review the scope in the new plan.')}}</p>
    <p v-if="preview.reapprove">{{tr('原授权失效。新版须重新批准，自动办理还需单独授权。','The previous grant ends. Approve the new plan and authorize automation separately.')}}</p>
    <p v-else-if="choice==='manual'">{{tr('撤回本轮执行授权，由本人修改指定步骤。保留有效成果，自动执行须重新批准。','This revokes the current grant. Fix the named steps manually. Existing valid work stays available.')}}</p>
    <p v-else-if="choice==='generic'">{{tr('保留问题，只准备通用骨架。S3 和 S4 继续等待。','The question stays open. S3 and S4 still wait.')}}</p>
    <p v-else>{{preview.in_flight?tr('先停止新派发，等原端核实停机后暂停。','Freeze new work and wait for a verified stop.'):tr('暂停本目标并撤销本轮执行授权。','Pause this goal and revoke its current grant.')}}</p>
    <label class="answer-radio"><input type="checkbox" v-model="checked">{{tr('已核对依据、可读范围和费用','I checked the evidence, access and cost')}}</label>
    <button type="button" class="button primary" :disabled="!checked" @click="send">{{tr('确认本次答复','Confirm answer')}}</button>
   </section>
  </fieldset>
  <div v-if="problem" role="alert" class="warn">
   {{problem}}
   <template v-if="changed.length">
    <p>{{tr('需重新核对','Recheck')}} · {{changed.map(k=>changes[k]||k).join('、')}}</p>
    <button type="button" class="link" :disabled="busy||props.locked" @click="reload">{{tr('读取新版','Load current version')}}</button>
   </template>
  </div>
 </details>
</template>

<style scoped>
.answer-options{border-block:1px solid var(--rule);font-size:14px;line-height:1.6;overflow-wrap:anywhere}
.answer-options summary{cursor:pointer;color:var(--green);font-weight:600;padding:10px 0}
.answer-options fieldset{margin:6px 0 16px}
.answer-options legend{font-weight:650;margin-bottom:4px}
.answer-radio{display:flex;gap:8px;align-items:baseline;min-height:36px;cursor:pointer;padding:6px 0}
.answer-radio input{accent-color:var(--green);flex:0 0 16px;width:16px;height:16px;margin:0}
.answer-columns{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(235px,100%),1fr));gap:10px;margin:12px 0}
.answer-columns>div,.new-sources{background:#f2f6f4;border-radius:8px;padding:12px;min-width:0}
.new-sources{margin:10px 0}
.new-sources>input,.new-sources textarea,.new-sources>div>input{display:block;width:100%;padding:8px;margin:8px 0;background:white;border:1px solid var(--rule);border-radius:6px;font:inherit}
.answer-columns>div p,.answer-compare>p{margin:6px 0}
.answer-compare button:disabled{opacity:.55;cursor:not-allowed}
</style>
