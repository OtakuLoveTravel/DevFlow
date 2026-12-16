<script setup lang="ts">
import {onBeforeUnmount,ref,watch} from 'vue'
import {api} from '../api/client'
import {statusLabel,type Row} from '../domain'
import {tr} from '../content06'

const props=defineProps<{item:Row;project:string}>()
const task=ref<Row>(),loading=ref(false),failure=ref<'unavailable'|'retry'>()
const panel=ref<HTMLDetailsElement>()
let pending:AbortController|undefined
function clear(){
  pending?.abort()
  pending=undefined
  task.value=undefined
  loading.value=false
  failure.value=undefined
}
watch([()=>props.item.id,()=>props.project],()=>{
  clear()
  if(panel.value)panel.value.open=false
})
onBeforeUnmount(clear)
async function toggle(event:Event){
  clear()
  if(!(event.currentTarget as HTMLDetailsElement).open)return
  const request=pending=new AbortController()
  loading.value=true
  try{
    const data=await api('/tasks/'+encodeURIComponent(props.item.id),'GET',undefined,{signal:request.signal})
    if(request.signal.aborted)return
    if(data?.id!==props.item.id||data.project_id!==props.project)failure.value='unavailable'
    else task.value=data
  }catch(e){
    if(!request.signal.aborted)failure.value=[401,403,404].includes((e as {status:number}).status)?'unavailable':'retry'
  }finally{
    if(!request.signal.aborted)loading.value=false
  }
}
</script>
<template>
 <details ref="panel" class="similar-preview" @toggle="toggle">
  <summary>{{item.number}} · {{item.title}}</summary>
  <p v-if="loading" role="status">{{tr('正在读取任务…','Loading task…')}}</p>
  <p v-else-if="failure" role="alert">{{failure==='retry'
    ?tr('读取失败，请收起后重新展开。','Could not load this task. Collapse and reopen to retry.')
    :tr('任务已不可用或无权查看。','This task is unavailable or access has changed.')}}</p>
  <div v-else-if="task">
   <strong>{{statusLabel(task.status)}} · {{task.title}}</strong>
   <p v-if="task.due_date">{{tr('截止日期','Due date')}} {{task.due_date}}</p>
   <p>{{task.description||tr('暂无说明','No description')}}</p>
   <p v-if="task.acceptance_criteria">{{tr('验收标准','Acceptance criteria')}} · {{task.acceptance_criteria}}</p>
  </div>
 </details>
</template>
<style scoped>
.similar-preview{min-width:0;max-width:100%;overflow-wrap:anywhere;font-size:14px;line-height:1.6}
.similar-preview summary{cursor:pointer;color:var(--accent);padding-block:5px}
.similar-preview div{padding-inline-start:14px;border-inline-start:2px solid var(--line);color:var(--ink)}
.similar-preview p{margin:4px 0;white-space:pre-wrap}
</style>
