<script setup lang="ts">
import { t as tr } from '../i18n'

import {onUnmounted,ref} from 'vue'
import {ElMessage} from 'element-plus'
import {api} from '../api/client'
import {relatedDraft,type Row} from '../domain'
import {uploadDraftAttachments,type PendingAttachment} from '../composables/useDraftAttachments'
import {useWorkspace} from '../stores/workspace'
import TaskForm from './TaskForm.vue'

const props=defineProps<{task:Row}>()
const emit=defineEmits(['close','changed'])
const store=useWorkspace()
const initial=relatedDraft(props.task)
const busy=ref(false),saved=ref<Row|null>(null),attachments=ref<PendingAttachment[]>([])
let disposed=false
onUnmounted(()=>{disposed=true})
function close(){
 if(busy.value||disposed)return
 if(saved.value)emit('changed')
 emit('close')
}
async function save(data?:Row,queue:PendingAttachment[]=[]){
 if(busy.value||disposed)return
 busy.value=true
 try{
  if(!saved.value){
   const draft=await api('/tasks','POST',data)
   if(disposed)return
   store.rememberTask(draft)
   saved.value=draft
   attachments.value=queue
  }
  const result=await uploadDraftAttachments(saved.value!.id,attachments.value)
  if(disposed)return
  if(result.failed){ElMessage.warning(tr('草稿已保存，请重试失败的附件'));return}
  ElMessage.success(tr('已创建关联草稿，可在关联任务中查看和发布'))
  busy.value=false
  close()
 }catch(error){if(!disposed)ElMessage.error((error as Error).message)}
 finally{busy.value=false}
}
</script>
<template>
 <el-dialog :model-value="true" :title="tr('从 {number} 创建关联草稿',{number:task.number})" class="compact-editor-dialog"
  width="min(1000px,96vw)" align-center :show-close="!busy" :close-on-click-modal="false"
  :close-on-press-escape="!busy" @close="close" append-to-body>
  <TaskForm v-if="!saved" :initial="initial" :busy="busy" @save="save" @cancel="close"/>
  <template v-else>
   <p>{{ tr('关联草稿') }} {{saved.number}} {{ tr('已保存。关闭后仍可在新任务详情中补充附件。') }}</p>
   <p v-for="item in attachments" :key="item.uid" class="file-status">
    {{item.file.name}} · {{item.error||({uploaded:tr('已上传'),uploading:tr('上传中'),failed:tr('上传失败'),pending:tr('待上传')})[item.status]}}
   </p>
   <div class="dialog-actions">
    <el-button :disabled="busy" @click="close">{{ tr('关闭') }}</el-button>
    <el-button type="primary" :loading="busy" @click="save()">{{ tr('重试失败附件') }}</el-button>
   </div>
  </template>
 </el-dialog>
</template>
<style scoped>.file-status{overflow-wrap:anywhere}</style>
