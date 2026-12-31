<script setup lang="ts">
import {onBeforeUnmount,ref,watch} from 'vue'
import {api} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {tr} from '../personal'
import {displayTime,type Space} from './desk'

type Link={id:string;name:string;scopes:string[];expires_at:string;active:boolean;device?:{client:string;version:string;last_seen_at:string}}
const props=defineProps<{space:Space;locked:boolean}>()
const items=ref<Link[]>([]),working=ref(false),error=ref(''),open=ref(false)
const name=ref(''),mode=ref('read'),days=ref(7),confirmed=ref(false)
const secret=ref(''),reveal=ref(false),revokeId=ref(''),notice=ref('')
const path=()=>'/opc/spaces/'+props.space.id+'/connections'
const label=(scope:string)=>({
 'opc:read':tr('查询进度','Read progress'),'opc:draft':tr('保存草稿','Save drafts'),
 'opc:execute':tr('执行指定步骤','Run approved steps')
} as Record<string,string>)[scope]||scope
let request='',last='',epoch=0
let timer:ReturnType<typeof setTimeout>|undefined
function clear(){
 secret.value='';reveal.value=false;clearTimeout(timer)
}
function close(){
 epoch++;clear();items.value=[];working.value=false;notice.value='';confirmed.value=false;revokeId.value=''
}
onBeforeUnmount(close)
watch(()=>props.space.id,close)
watch(()=>[mode.value,days.value,name.value],()=>{confirmed.value=false})
watch(()=>props.locked,value=>{if(value)clear()})
async function load(action:'view'|'issue'|'revoke'='view'){
 if(working.value||!open.value||action!=='view'&&props.locked)return
 const n=++epoch
 error.value='';notice.value='';working.value=true
 try{
  if(action!=='view'){
   const create=action==='issue'
   const options=create?{name:name.value.trim(),mode:mode.value,expires_in_days:days.value,confirmed:confirmed.value}:{}
   const url=path()+(create?'':'/'+revokeId.value+'/revoke')
   const key=JSON.stringify([url,options,props.space.version])
   if(key!==last){request=newRequestId();last=key}
   const data=await api(url,'POST',{...options,request_id:request,expected_version:props.space.version})
   if(n!==epoch)return
   clear();last='';confirmed.value=false;revokeId.value=''
   if(create&&data.token&&!props.locked){
    secret.value=data.token
    timer=setTimeout(clear,60000)
    name.value=''
   }else notice.value=create?tr('连接已签发。若未保存凭证，请撤销并重新创建。','Already issued. Revoke and recreate if needed.'):tr('已撤销连接。','Connection revoked.')
  }
  const result=await api(path())
  if(n===epoch)items.value=result.items
 }catch(e){if(n===epoch)error.value=(e as Error).message}
 finally{if(n===epoch)working.value=false}
}
function toggle(event:Event){
 open.value=(event.target as HTMLDetailsElement).open
 if(open.value)void load()
 else close()
}
</script>
<template>
 <details class="personal-links" @toggle="toggle">
  <summary>{{tr('个人连接与执行端','Personal connections and runners')}}</summary>
  <p>{{tr('连接只用于本空间。安装插件不会开启订阅。每笔业务仍须本人批准计划并单独授权。','Connections only cover this space. Installation does not start a subscription. Approve each plan and grant separately.')}}</p>
  <div v-if="secret" class="inset">
   <label for="opc-once">{{tr('仅显示一次，60 秒后清除。只填入本人执行端，勿发到对话。','Shown once for 60 seconds. Enter on your runner only. Keep it out of chat.')}}</label>
   <input id="opc-once" :type="reveal?'text':'password'" readonly autocomplete="off" :value="secret" @focus="($event.target as HTMLInputElement).select()">
   <div class="line">
    <button class="link" @click="reveal=!reveal">{{reveal?tr('隐藏','Hide'):tr('临时显示','Reveal')}}</button>
    <button class="button" @click="clear">{{tr('已保存，清除','Saved, clear')}}</button>
   </div>
  </div>
  <form v-else-if="space.status==='active'" @submit.prevent="load('issue')">
   <fieldset :disabled="working||locked">
    <div class="pair">
     <div><label for="opc-name">{{tr('连接名称','Connection name')}}</label>
      <input id="opc-name" v-model="name" maxlength="80" required></div>
     <div><label for="opc-days">{{tr('有效天数','Valid days')}}</label>
      <input id="opc-days" type="number" min="1" max="30" required v-model.number="days"></div>
    </div>
    <label for="opc-level">{{tr('连接用途','Purpose')}}</label>
    <select id="opc-level" v-model="mode">
     <option value="read">{{tr('只查目标进度','Progress only')}}</option>
     <option value="draft">{{tr('查进度和建草稿','Progress and drafts')}}</option>
     <option value="execute">{{tr('Codex 试点执行端','Codex pilot runner')}}</option>
    </select>
    <p v-if="mode==='execute'">{{tr('仅允许当前授权步骤所需的材料和产物。禁止代答、终验、外发或部署。','Only files required by each approved step. No decisions, acceptance, sending or deployment.')}}</p>
    <label><input type="checkbox" v-model="confirmed">{{tr('已核对连接用途和有效期','I checked the purpose and expiry')}}</label>
    <button class="button" type="submit" :disabled="!confirmed||!name.trim()">{{tr('签发个人连接','Issue connection')}}</button>
   </fieldset>
  </form>
  <p v-if="error" role="alert" class="warn">{{error}}</p>
  <p role="status">{{notice}}</p>
  <button class="link" :disabled="working" @click="load()">{{tr('刷新连接','Refresh connections')}}</button>
  <div v-for="k in items" :key="k.id" class="inset">
   <div class="line"><b>{{k.name}}</b><small>{{k.scopes.map(label).join(' · ')}}</small></div>
   <p>{{k.active?tr('有效至','Until'):tr('已失效','Inactive')}}　{{displayTime(k.expires_at,space.timezone)}} {{space.timezone}}</p>
   <details v-if="k.active">
    <summary>{{tr('配置所需编号','Setup IDs')}}</summary>
    <p>credential_id　{{k.id}}</p>
    <p>user_id　{{space.owner_id}}</p>
   </details>
   <p v-if="k.device">{{k.device.client}} {{k.device.version}} · {{tr('上次心跳','Last seen')}} {{displayTime(k.device.last_seen_at,space.timezone)}}</p>
   <div v-if="k.active" class="line">
    <button v-if="revokeId!==k.id" class="link" :disabled="locked||working" @click="revokeId=k.id">{{tr('撤销连接','Revoke')}}</button>
    <template v-else>
     <small>{{tr('撤销后无法再回报。请先确认设备已停机。','Check the runner has stopped. Revocation blocks reporting.')}}</small>
     <button class="button" :disabled="locked||working" @click="load('revoke')">{{tr('确认撤销连接','Confirm revocation')}}</button>
     <button class="link" @click="revokeId=''">{{tr('取消','Cancel')}}</button>
    </template>
   </div>
  </div>
 </details>
</template>
<style scoped>
.personal-links{margin:10px 0;overflow-wrap:anywhere}
.personal-links summary{color:var(--green);cursor:pointer;padding:6px 0}
.personal-links form{margin:12px 0}
.personal-links button:disabled{opacity:.55}
</style>
