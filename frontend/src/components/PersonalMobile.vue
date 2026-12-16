<script setup lang="ts">
import {ref,onBeforeUnmount,onMounted,watch} from 'vue'
import {useRouter} from 'vue-router'
import {api} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {tr,recognize} from '../personal'
import {locale} from '../i18n'
import type {Row} from '../domain'
import TaskDetail from './TaskDetail.vue'
const props=defineProps<{task:Row,online:boolean}>()
const emit=defineEmits<{close:[],changed:[]}>()
const router=useRouter()
const message=ref(''),error=ref(''),busy=ref(false),replies=ref<Row[]>([]),file=ref<File>(),detail=ref(false)
const pending=ref<{id:string,version:number,text:string,photo?:File}>()
let mic:Row|undefined,request='',last=''
const controller=new AbortController()
const options={signal:controller.signal,cache:'no-store'} as const
function dictate(){
  mic?.abort()
  mic=recognize(window,locale.value,text=>{message.value=(message.value+text).slice(0,2000)},()=>error.value=tr('本地语音不可用，请键入或使用系统听写','On-device speech unavailable. Type or use keyboard dictation.'))
}
onBeforeUnmount(()=>{mic?.abort();controller.abort()})
async function load(){
  if(!props.online)return
  const events:Row[]=await api('/tasks/'+props.task.id+'/events','GET',undefined,options)
  replies.value=events.filter(e=>e.action==='reply')
}
function refresh(){load().catch(e=>error.value=e.message)}
onMounted(refresh)
watch(()=>props.online,online=>{
  if(online){refresh();return}
  mic?.abort()
  pending.value=file.value=undefined
  detail.value=false
})
watch(()=>props.task.version,()=>{pending.value=undefined;refresh()})
function review(photo=false){
  if(!props.online||busy.value||!navigator.onLine)return
  mic?.abort()
  error.value=''
  if(photo&&!file.value||!photo&&!message.value.trim())return
  if(photo&&file.value&&!['image/png','image/jpeg'].includes(file.value.type)){
    error.value=tr('请选择 JPEG 或 PNG 照片','Choose a JPEG or PNG photo')
    return
  }
  pending.value={id:props.task.id,version:props.task.version,text:photo?'':message.value.trim(),photo:photo?file.value:undefined}
}
async function send(){
  const draft=pending.value
  if(!draft||!props.online||!navigator.onLine||busy.value)return
  busy.value=true
  error.value=''
  try {
    const current=await api('/tasks/'+draft.id,'GET',undefined,options)
    if(controller.signal.aborted||pending.value!==draft||!props.online||!navigator.onLine)return
    if(current.id!==draft.id||current.version!==draft.version){
      pending.value=undefined
      error.value=tr('任务已更新，请重新核对','The task changed. Review it again.')
      emit('changed')
      return
    }
    if(draft.photo){
      const body=new FormData()
      body.append('file',draft.photo)
      body.append('kind','output')
      body.append('task_id',draft.id)
      await api('/files','POST',body,options)
      file.value=undefined
      detail.value=props.online
    }else{
      const key=JSON.stringify(draft)
      if(last!==key){request=newRequestId();last=key}
      await api('/today/reply/'+draft.id,'POST',{request_id:request,text:draft.text,expected_version:draft.version},options)
      message.value=last=''
      refresh()
    }
    pending.value=undefined
    emit('changed')
  }catch(e){error.value=(e as Error).message}finally{busy.value=false}
}
</script>
<template>
<section class="paper">
  <div class="bar"><h3>{{task.number}} · {{task.title}}</h3><button :disabled="busy" @click="emit('close')">{{tr('收起','Close')}}</button></div>
  <p role="alert" v-if="error">{{error}}</p>
  <p v-for="r in replies" :key="r.id">{{r.actor_id}} · {{r.details.note}}</p>
  <fieldset v-if="pending" :disabled="busy||!online">
    <p>{{tr('有权查看此任务的成员可见','Visible to members with access to this task')}}</p>
    <p style="white-space:pre-wrap;overflow-wrap:anywhere">{{pending.photo?.name||pending.text}}</p>
    <div class="bar">
      <button @click="pending=undefined">{{tr('返回修改','Edit')}}</button>
      <button class="primary" @click="send">{{pending.photo?tr('确认上传任务产出','Upload task output'):tr('确认发送回复','Confirm reply')}}</button>
    </div>
  </fieldset>
  <fieldset v-else :disabled="busy||!online">
    <textarea v-model="message" maxlength="2000" :placeholder="tr('回复任务参与人，内容进入任务活动记录','Reply in task activity')"/>
    <div class="bar"><button @click="dictate">{{tr('语音输入','Dictate')}}</button><button :disabled="!message.trim()" @click="review()">{{tr('核对回复','Review reply')}}</button></div>
    <template v-if="online">
      <label>{{tr('拍照或选取照片，拒绝相机后可从相册选择','Take a photo or choose an existing picture')}}
        <input type="file" accept="image/jpeg,image/png" capture="environment" @change="file=($event.target as HTMLInputElement).files?.[0]">
      </label>
      <input type="file" accept="image/jpeg,image/png" :aria-label="tr('相册','Gallery')" @change="file=($event.target as HTMLInputElement).files?.[0]">
      <button v-if="file" @click="review(true)">{{tr('核对照片','Review photo')}} · {{file.name}}</button>
    </template>
    <p v-else>{{tr('离线期间回复仅保留在当前页面，联网后请重新选择照片。','Your reply stays on this page only. Select photos again after reconnecting.')}}</p>
  </fieldset>
  <button v-if="!pending" class="primary" :disabled="!online||busy" @click="detail=true">{{tr('查看详情与验收','Details and review')}}</button>
  <TaskDetail v-if="detail&&online" inline :id="task.id" @changed="emit('changed')" @close="detail=false" @related="id=>router.push('/tasks/'+id)"/>
</section>
</template>
