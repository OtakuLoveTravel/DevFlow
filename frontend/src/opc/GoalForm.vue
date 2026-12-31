<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {api,ApiError,query} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {tr} from '../personal'
import {forFriday,instant,matchCustomer,useDesk,type Customer,type Evidence,type Goal,type Match,type Space} from './desk'

const props=defineProps<{space:Space;customers:Customer[];actions:string[];locked:boolean}>()
const emit=defineEmits<{saved:[g:Goal];open:[id:string];cancel:[];failed:[err:unknown]}>()
const desk=useDesk()
const f=computed(()=>desk.draft)
const message=ref(''),matches=ref<Match[]>([]),files=ref<Evidence[]>([]),busy=ref(false)
const example=computed(()=>tr('按客户甲的资料做升级检查表和回退说明，周五前给我看，不发客户。','Prepare an upgrade checklist and rollback notes for 客户甲 by Friday. Do not send them.'))
const defaults=computed(()=>tr('版本与来源可追溯\n检查表与回退说明一致\n回复只保存为草稿，不外发',
 'Trace each version to its source\nMatch the checklist and rollback notes\nSave the reply as a draft only'))
if(!f.value.criteria)f.value.criteria=defaults.value
const repeated=(customer:Customer)=>props.customers.filter(c=>c.name===customer.name).length>1
const picked=(id:string)=>f.value.selected.find(r=>r.id===id)
function choose(id:string){
 if(f.value.customer===id)return
 f.value.customer=id
 f.value.selected=[];f.value.content='';f.value.materialName=''
}
function suggest(){
 const x=f.value
 const id=matchCustomer(x.title,props.customers)
 if(!x.customer&&id)choose(id)
 if(!x.due&&/周五|星期五|friday/i.test(x.title))x.due=forFriday(props.space.timezone)
}
function selectFile(item:Evidence){
 const x=f.value
 if(picked(item.id))x.selected=x.selected.filter(r=>r.id!==item.id)
 else x.selected.push({id:item.id,version:item.version,location:tr('全文','Full text')})
}
let turn=0
async function list(){
 const customer=f.value.customer,i=++turn
 files.value=[]
 if(!customer)return
 try{
  const r=await api('/opc/materials'+query({customer_id:customer}))
  if(i===turn&&customer===f.value.customer)files.value=r.items
 }catch(e){if(i===turn)emit('failed',e)}
}
watch(()=>f.value.customer,list,{immediate:true})
watch(()=>JSON.stringify(f.value),()=>{matches.value=[];message.value=''})
let last={key:'',request:''}
async function write(path:string,data:object){
 const key=JSON.stringify([path,data])
 if(last.key!==key)last={key,request:newRequestId()}
 return api(path,'POST',{...data,request_id:last.request})
}
async function add(){
 const x=f.value
 if(props.locked||busy.value||!props.actions.includes('add_material')||!x.content.trim()||!x.materialName.trim())return
 busy.value=true;message.value=''
 try{
  const ref=await write('/opc/materials',{space_id:props.space.id,customer_id:x.customer,name:x.materialName,content:x.content})
  if(f.value!==x||ref.customer_id!==x.customer)return
  if(!picked(ref.id))selectFile(ref)
  x.content='';x.materialName=''
  await list()
 }catch(e){emit('failed',e)}finally{busy.value=false}
}
async function loadText(event:Event){
 const input=event.target as HTMLInputElement
 const file=input.files?.[0],x=f.value,id=x.customer
 input.value=''
 if(!file)return
 if(!/\.(txt|md|csv)$/i.test(file.name)||file.size>400000){
  message.value=tr('请选择十万字以内的 UTF-8 文本文件。','Choose a UTF-8 text file up to 100,000 characters.')
  return
 }
 try{
  const body=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer())
  if(!body.trim()||body.length>100000||body.includes('\0'))throw Error()
  if(x===f.value&&x.customer===id){x.content=body;x.materialName=file.name}
 }catch{message.value=tr('无法读取，请检查文本内容和编码。','Check the content and encoding.')}
}
const ready=computed(()=>!!f.value.title.trim()&&!!f.value.criteria.trim()&&!!f.value.due&&!!f.value.customer
 &&!f.value.content&&!f.value.materialName&&f.value.selected.every(r=>r.location.trim()))
async function save(confirm_new=false){
 const x=f.value
 if(!ready.value||props.locked||busy.value||!props.actions.includes('create_goal'))return
 const due=instant(x.due,props.space.timezone)
 if(!due){message.value=tr('该时间不存在或重复，请换一个时刻。','This local time is missing or ambiguous. Choose another.');return}
 busy.value=true;message.value=''
 try{
  const g=await write('/opc/goals',{space_id:props.space.id,customer_id:x.customer,title:x.title,due_at:due,channel:'web',
    source_id:x.source,criteria:x.criteria.split('\n').map(t=>t.trim()).filter(Boolean),materials:x.selected,confirm_new})
  if(g.space_id===props.space.id&&g.owner_id===props.space.owner_id&&f.value===x)emit('saved',g)
 }catch(e){
  if(e instanceof ApiError&&e.code==='GOAL_SIMILAR')matches.value=(e.details as {matches:Match[]}).matches
  else emit('failed',e)
 }finally{busy.value=false}
}
</script>

<template>
 <form class="sheet editor" @submit.prevent="save()">
  <fieldset :disabled="busy">
   <div class="line">
    <label for="goal-title">{{tr('想完成什么？','What would you like to get done?')}}</label>
    <button v-if="!f.title" class="link" type="button" @click="f.title=example;suggest()">{{tr('填入示例','Use example')}}</button>
   </div>
   <textarea id="goal-title" v-model="f.title" rows="2" maxlength="300" required :placeholder="example" @input="suggest" @blur="suggest"/>
   <div class="pair">
    <div>
     <label for="goal-customer">{{tr('所属客户','Customer')}}</label>
     <select id="goal-customer" :value="f.customer" required @change="choose(($event.target as HTMLSelectElement).value)">
      <option value="">{{tr('请选择客户','Select customer')}}</option>
      <option v-for="c in customers" :key="c.id" :value="c.id">{{c.name}}{{repeated(c)?' · '+c.id.slice(-6):''}}</option>
     </select>
     <a v-if="!customers.length" href="#solo-customers">{{tr('先添加客户','Add a customer first')}}</a>
     <small v-else-if="customers.some(c=>repeated(c)&&f.title.includes(c.name))">{{tr('存在同名客户，请核对编号。','Check the ID for customers with the same name.')}}</small>
    </div>
    <div>
     <div class="line">
      <label for="goal-due">{{tr('截止时间','Due')}}</label>
      <button type="button" class="link" @click="f.due=forFriday(space.timezone)">{{tr('周五 17:00','Friday 17:00')}}</button>
     </div>
     <input id="goal-due" v-model="f.due" type="datetime-local" required>
     <small>{{f.due.replace('T',' ')}} {{space.timezone}}</small>
    </div>
   </div>
   <details :open="!!f.content">
    <summary>{{tr('材料与验收要求','Sources and criteria')}} · {{f.selected.length}} {{tr('份材料','sources')}}</summary>
    <label for="criteria">{{tr('每行一项验收要求','One criterion per line')}}</label>
    <textarea id="criteria" v-model="f.criteria" rows="3" required/>
    <template v-if="f.customer">
     <div v-for="item in files" :key="item.id" class="evidence">
      <label><input type="checkbox" :checked="!!picked(item.id)" @change="selectFile(item)"> {{item.name}} · v{{item.version}}</label>
      <input v-if="picked(item.id)" v-model="picked(item.id)!.location" required maxlength="200" :aria-label="tr('引用位置','Source location')">
     </div>
     <div v-if="actions.includes('add_material')" class="inset">
      <label for="source-name">{{tr('登记文字材料','Register text source')}}</label>
      <input type="file" accept=".txt,.md,.csv" :aria-label="tr('读取文本','Read text file')" @change="loadText">
      <input id="source-name" v-model="f.materialName" maxlength="160" :placeholder="tr('材料名称','Source name')">
      <textarea v-model="f.content" rows="2" maxlength="100000" :aria-label="tr('材料正文','Source text')" :placeholder="tr('可直接粘贴资料','Paste text here')"/>
      <button class="button" type="button" :disabled="locked||!f.content.trim()||!f.materialName.trim()" @click="add">{{tr('保存并引用此版本','Save and select this version')}}</button>
      <button v-if="f.materialName||f.content" type="button" class="link" @click="f.materialName='';f.content=''">{{tr('清空材料输入','Clear input')}}</button>
     </div>
    </template>
   </details>
   <p v-if="f.content||f.materialName" role="status">{{tr('请先保存材料版本或清空材料输入。','Save or clear the source before continuing.')}}</p>
   <p v-if="message" role="alert">{{message}}</p>
   <div v-if="matches.length" class="inset">
    <b>{{tr('有相似未结单','Similar open goals')}}</b>
    <button v-for="m in matches" :key="m.id" class="row" type="button" @click="emit('open',m.id)">{{tr('打开原单','Open existing')}} · {{m.title}}</button>
    <button type="button" class="button primary" :disabled="locked" @click="save(true)">{{tr('另存为新目标','Save as a new goal')}}</button>
   </div>
   <div v-else class="line footer">
    <small>{{tr('仅保存草稿，不发布、不派发。','Save a draft without publishing or dispatching.')}}</small>
    <button type="button" class="link" @click="emit('cancel')">{{tr('收起','Close')}}</button>
    <button class="button primary" type="submit" :disabled="locked||!ready">{{tr('保存目标','Save goal')}}</button>
   </div>
  </fieldset>
 </form>
</template>
