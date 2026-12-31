<script setup lang="ts">
import {computed,ref} from 'vue'
import {api} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {tr} from '../personal'
import {broadcastChange} from '../workspaceBoundary'
import type {Goal,Target,Transfer} from './desk'

const props=defineProps<{goal:Goal;locked:boolean}>()
const emit=defineEmits<{changed:[]}>()
const options=ref<Target[]>([]),chosen=ref<number|null>(null),fields=ref<string[]>([]),allowed=ref<string[]>([])
const preparing=ref(false),confirmed=ref(false),notice=ref(''),error=ref(''),pending=ref<Transfer>(),busy=ref(false)
const labels=computed<Record<string,string>>(()=>({
 title:tr('标题','Title'),due_date:tr('截止日期','Due date'),acceptance_criteria:tr('验收要求','Acceptance criteria')
}))
const open=computed(()=>props.goal.allowed_actions.includes('transfer'))
const path=computed(()=>'/opc/goals/'+props.goal.id+'/')
let last={key:'',id:''}
function request(data:object){
 const key=JSON.stringify(data)
 if(key!==last.key)last={key,id:newRequestId()}
 return last.id
}
async function run(fn:()=>Promise<void>){
 if(busy.value||props.locked||!open.value)return
 busy.value=true;error.value='';notice.value=''
 try{await fn()}catch(e){error.value=(e as Error).message}
 finally{busy.value=false}
}
function begin(){
 void run(async()=>{
  const data=await api(path.value+'transfer-targets')
  options.value=data.items;allowed.value=data.fields
  fields.value=[];chosen.value=null;preparing.value=true;pending.value=undefined;confirmed.value=false
 })
}
function preview(){
 if(chosen.value===null||!fields.value.length)return
 const t=options.value[chosen.value]
 if(!t)return
 void run(async()=>{
  const body={project_id:t.project_id,team_id:t.team_id,expected_version:props.goal.version,fields:fields.value}
  pending.value=await api(path.value+'transfers/preview','POST',{...body,request_id:request(body)})
  preparing.value=false;confirmed.value=false
 })
}
function finish(yes:boolean){
 const p=pending.value
 if(!p||p.status!=='preview'||(yes&&!confirmed.value))return
 void run(async()=>{
  const body={expected_version:p.version,fingerprint:p.fingerprint,confirmed:yes}
  const result=await api(path.value+'transfers/'+p.id+(yes?'/confirm':'/cancel'),'POST',
    {...body,request_id:request([p.id,body])})
  notice.value=yes?tr('团队草稿已保存','Team draft saved')+' · '+result.draft_number:tr('已取消，未创建草稿。','Cancelled. No draft created.')
  pending.value=undefined;confirmed.value=false
  emit('changed');broadcastChange('personal')
 })
}
</script>
<template>
 <details class="transfer">
  <summary>{{tr('移交给团队','Handoff to a team')}} · {{goal.transfers.length}}</summary>
  <p>{{tr('只复制选中的字段。不会关联原单、客户、文件或执行授权。','Only selected fields are copied. No original task, customer, file or grant is linked.')}}</p>
  <p v-if="notice" role="status">{{notice}}</p>
  <div v-if="error" role="alert" class="warn">{{error}}</div>
  <fieldset v-if="open" :disabled="locked||busy">
   <div v-if="pending" class="inset">
    <b>{{pending.target.project_name}} / {{pending.target.team_name}}</b>
    <p>{{tr('项目成员','Project members')}} {{pending.scope.project_members}} · {{tr('团队成员','Team members')}} {{pending.scope.team_members}}</p>
    <p>{{tr('可见范围沿用团队草稿权限，包括有权访问的管理人员和只读成员。人数仅表示当前成员规模。','Normal draft permissions apply, including authorized managers and viewers. Counts describe current membership.')}}</p>
    <h3>{{tr('将写入团队草稿的内容','Content for the team draft')}}</h3>
    <p v-if="!pending.copy.title">{{tr('通用标题','Generic title')}} · 待补充的文档任务</p>
    <div v-for="(v,k) in pending.copy" :key="k"><strong>{{labels[k]}}</strong><p class="value">{{v}}</p></div>
    <label><input v-model="confirmed" type="checkbox">{{tr('我已核对接收范围及以上内容，允许复制','I checked the audience and approve the selected content')}}</label>
    <div class="tools">
     <button class="button primary" :disabled="!confirmed" @click="finish(true)">{{tr('确认创建团队草稿','Create team draft')}}</button>
     <button class="link" @click="finish(false)">{{tr('取消移交','Cancel handoff')}}</button>
    </div>
   </div>
   <template v-else-if="preparing">
    <p v-if="!options.length">{{tr('没有可以创建草稿的团队项目。','No eligible team project.')}}</p>
    <template v-else>
     <label for="transfer-dest">{{tr('接收项目与主责团队','Receiving project and team')}}</label>
     <select id="transfer-dest" v-model="chosen">
      <option :value="null">{{tr('请选择接收范围','Choose a destination')}}</option>
      <option v-for="(t,i) in options" :key="t.project_id+t.team_id" :value="i">{{t.project_name}} / {{t.team_name}}</option>
     </select>
     <div class="tools">
      <label v-for="key in allowed" :key="key"><input v-model="fields" type="checkbox" :value="key">{{labels[key]}}</label>
     </div>
     <button class="button primary" :disabled="chosen===null||!fields.length" @click="preview">{{tr('预览移交内容','Preview handoff')}}</button>
    </template>
    <button class="link" @click="preparing=false">{{tr('返回','Back')}}</button>
   </template>
   <button v-else class="button" @click="begin">{{tr('选择分享内容','Choose fields')}}</button>
  </fieldset>
  <div v-for="r in goal.transfers" :key="r.id" class="line entry">
   <span>{{r.target.project_name}} / {{r.target.team_name}} · {{Object.keys(r.copy).map(k=>labels[k]).join(' / ')}}</span>
   <strong v-if="r.draft_number">{{tr('草稿','Draft')}} {{r.draft_number}}</strong>
   <span v-else-if="r.status==='cancelled'">{{tr('已取消','Cancelled')}}</span>
   <button v-else-if="open&&!pending" class="link" @click="preparing=false;pending=r;confirmed=false">{{tr('重看预览','Revisit preview')}}</button>
  </div>
 </details>
</template>
<style scoped>
.transfer p,.transfer h3{margin:8px 0}
.transfer .value{white-space:pre-wrap}
.transfer .entry{border-top:1px solid var(--rule);padding:10px 0;margin-top:10px}
.transfer .button{margin-right:12px}
</style>
