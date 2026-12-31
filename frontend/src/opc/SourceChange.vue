<script setup lang="ts">
import {computed,ref} from 'vue'
import {api,query} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {tr} from '../personal'
import type {Evidence,Goal} from './desk'
import {useOperation} from './work'

const props=defineProps<{goal:Goal;locked:boolean}>()
const emit=defineEmits<{changed:[]}>()
const {write,writing,problem}=useOperation(props,()=>emit('changed'))
const options=ref<Evidence[]>([]),chosen=ref<Record<string,string>>({}),saving=ref(false)
const name=ref(''),content=ref(''),panel=ref<HTMLDetailsElement>()
let last={key:'',id:''}
const selected=computed(()=>options.value.filter(o=>o.id in chosen.value).map(m=>({
 id:m.id,version:m.version,location:chosen.value[m.id]?.trim()
})))
async function list(){
 if(!panel.value?.open)return
 try{
  options.value=(await api('/opc/materials'+query({customer_id:props.goal.customer.id}))).items
  chosen.value=Object.fromEntries(props.goal.materials.map(m=>[m.id,m.location]))
 }catch(e){problem.value=(e as Error).message}
}
function toggle(id:string){
 if(id in chosen.value)delete chosen.value[id]
 else chosen.value[id]=tr('全文','Full text')
}
async function add(){
 if(saving.value||props.locked||!name.value.trim()||!content.value.trim())return
 saving.value=true
 try{
  const body={space_id:props.goal.space_id,customer_id:props.goal.customer.id,name:name.value,content:content.value}
  const key=JSON.stringify(body)
  if(last.key!==key)last={key,id:newRequestId()}
  const item=await api('/opc/materials','POST',{...body,request_id:last.id})
  const old={...chosen.value}
  await list()
  chosen.value={...old,[item.id]:tr('全文','Full text')}
  name.value='';content.value=''
 }catch(e){problem.value=(e as Error).message}finally{saving.value=false}
}
async function replace(){
 if(await write('sources',{materials:selected.value})&&panel.value)panel.value.open=false
}
</script>
<template>
 <details ref="panel" @toggle="list">
  <summary>{{tr('补充或更换依据','Add or replace sources')}}</summary>
  <p v-if="goal.plan?.check_analysis" class="warn">{{tr('换版会清除旧版语义建议，按新版资料重新应用本地规则。仅草稿可以再次申请语义分析。','Changing sources discards prior suggestions and runs local rules. Only drafts can request new analysis.')}}</p>
  <fieldset :disabled="locked||writing||saving">
   <small>{{tr('仅选中项进入新版。旧版保留，已改变输入的步骤需要重做。','Only selected sources enter the new revision. Steps with changed inputs will need another attempt.')}}</small>
   <div v-for="o in options" :key="o.id">
    <label><input type="checkbox" :checked="o.id in chosen" @change="toggle(o.id)"> {{o.name}} · v{{o.version}}</label>
    <input v-if="o.id in chosen" v-model="chosen[o.id]" :aria-label="tr('引用位置','Source location')" maxlength="200">
   </div>
   <div class="inset">
    <input v-model="name" :aria-label="tr('新增依据名称','New source name')" maxlength="160" :placeholder="tr('材料名称','Name')">
    <textarea v-model="content" :aria-label="tr('新增依据正文','New source text')" rows="2" maxlength="100000" :placeholder="tr('粘贴经核对的文字','Paste verified text')"/>
    <button class="button" :disabled="!name.trim()||!content.trim()" @click="add">{{tr('保存材料并选中','Save and select')}}</button>
   </div>
   <button class="button primary" :disabled="!selected.length||selected.some(r=>!r.location)||!!name||!!content" @click="replace">{{tr('确认更新计划材料','Confirm updated sources')}}</button>
  </fieldset>
  <div v-if="problem" role="alert" class="warn">{{problem}}</div>
 </details>
</template>
