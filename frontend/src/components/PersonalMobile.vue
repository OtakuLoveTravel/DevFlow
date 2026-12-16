<script setup lang="ts">
import {ref,onBeforeUnmount,onMounted} from 'vue'
import {useRouter} from 'vue-router'
import {api} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {tr,recognize} from '../personal'
import {locale} from '../i18n'
import type {Row} from '../domain'
import TaskDetail from './TaskDetail.vue'
const props=defineProps<{task:Row}>()
const emit=defineEmits<{close:[],changed:[]}>()
const router=useRouter()
const message=ref(''),error=ref(''),busy=ref(false),replies=ref<Row[]>([]),file=ref<File>(),detail=ref(false)
let mic:Row|undefined,request='',last=''
function dictate(){
  mic?.abort()
  mic=recognize(window,locale.value,text=>message.value+=text,()=>error.value=tr('本地语音不可用，请键入或使用系统听写','On-device speech unavailable. Type or use keyboard dictation.'))
}
onBeforeUnmount(()=>mic?.abort())
async function load(){
  const events:Row[]=await api('/tasks/'+props.task.id+'/events')
  replies.value=events.filter(e=>e.action==='reply')
}
onMounted(()=>load().catch(e=>error.value=e.message))
async function send(photo=false){
  if(!navigator.onLine||busy.value)return
  busy.value=true
  error.value=''
  try {
    if(photo && file.value){
      const body=new FormData()
      body.append('file',file.value)
      body.append('kind','output')
      body.append('task_id',props.task.id)
      await api('/files','POST',body)
      file.value=undefined
      detail.value=true
    }else if(!photo){
      if(last!==message.value){request=newRequestId();last=message.value}
      await api('/today/reply/'+props.task.id,'POST',{request_id:request,text:message.value,expected_version:props.task.version})
      message.value=last=''
      await load()
    }
    emit('changed')
  }catch(e){error.value=(e as Error).message}finally{busy.value=false}
}
</script>
<template>
<section class="paper">
  <div class="bar"><h3>{{task.number}} · {{task.title}}</h3><button @click="emit('close')">{{tr('收起','Close')}}</button></div>
  <p role="alert" v-if="error">{{error}}</p>
  <p v-for="r in replies" :key="r.id">{{r.actor_id}} · {{r.details.note}}</p>
  <fieldset :disabled="busy">
    <textarea v-model="message" maxlength="2000" :placeholder="tr('回复任务参与人，内容进入任务活动记录','Reply in task activity')"/>
    <div class="bar"><button @click="dictate">{{tr('语音输入','Dictate')}}</button><button :disabled="!message.trim()" @click="send()">{{tr('发送回复','Send reply')}}</button></div>
    <label>{{tr('拍照或选取照片，拒绝相机后可从相册选择','Take a photo or choose an existing picture')}}
      <input type="file" accept="image/jpeg,image/png" capture="environment" @change="file=($event.target as HTMLInputElement).files?.[0]">
    </label>
    <input type="file" accept="image/jpeg,image/png" :aria-label="tr('相册','Gallery')" @change="file=($event.target as HTMLInputElement).files?.[0]">
    <button v-if="file" @click="send(true)">{{tr('确认上传任务产出','Upload task output')}} · {{file.name}}</button>
  </fieldset>
  <button class="primary" @click="detail=true">{{tr('查看详情与验收','Details and review')}}</button>
  <TaskDetail v-if="detail" inline :id="task.id" @changed="emit('changed')" @close="detail=false" @related="id=>router.push('/tasks/'+id)"/>
</section>
</template>
