<script setup lang="ts">
import {computed,ref} from 'vue'
import type {Row} from '../domain'
import {t as tr} from '../i18n'
import {loadPrerequisiteChoices} from '../taskPrerequisites'

const props=defineProps<{task:Row}>()
const emit=defineEmits<{change:[dependencies:string[],strict:string[]]}>()
const options=ref<Row[]>([]),loading=ref(false),failure=ref(''),ready=ref(false)
const selected=computed<string[]>(()=>props.task.dependency_ids||[])
const strict=computed<string[]>(()=>props.task.strict_dependency_ids||[])
const labels=computed(()=>{
 const all:Row[]=[...(props.task.dependency_tasks||[]),...options.value]
 return new Map(all.map(row=>[row.id,[row.number,row.title].filter(Boolean).join(' · ')]))
})
async function load(){
 if(loading.value||ready.value||props.task.has_hidden_dependencies)return
 loading.value=true
 failure.value=''
 try{
  options.value=await loadPrerequisiteChoices(props.task.project_id,props.task.id)
  ready.value=true
 }catch(error){failure.value=(error as Error).message}
 finally{loading.value=false}
}
function choose(ids:string[]){
 if(props.task.has_hidden_dependencies)return
 emit('change',ids,strict.value.filter(id=>ids.includes(id)))
}
function toggleRound(id:string,checked:boolean){
 if(props.task.has_hidden_dependencies||!selected.value.includes(id))return
 const next=strict.value.filter(other=>other!==id)
 if(checked)next.push(id)
 emit('change',selected.value,next)
}
</script>
<template>
 <details class="material-fields" @toggle="($event.target as HTMLDetailsElement).open&&load()">
  <summary>{{tr('前置任务')}}<span v-if="selected.length"> · {{selected.length}}</span>
   <span v-if="strict.length"> · {{tr('跟随本轮验收')}} {{strict.length}}</span>
  </summary>
  <p v-if="task.has_hidden_dependencies" class="muted small">{{tr('部分前置任务不可见，请联系项目负责人核对。')}}</p>
  <template v-else>
   <p class="muted small">{{tr('默认等直接前置验收。须使用同版成果时勾选跟随本轮，由项目主管或管理员确认发布。')}}</p>
   <p v-if="failure" role="alert">{{failure}} <el-button link @click="load">{{tr('重试')}}</el-button></p>
   <el-select v-else :model-value="selected" multiple filterable :loading="loading" :disabled="!ready" :multiple-limit="100"
    :aria-label="tr('前置任务')" :placeholder="tr('选择同项目的前置任务')" @update:model-value="choose">
    <el-option v-for="row in options" :key="row.id" :label="labels.get(row.id)" :value="row.id"/>
   </el-select>
   <div v-for="id in selected" :key="id" class="round-choice">
    <span>{{labels.get(id)||id}}</span>
    <el-checkbox :model-value="strict.includes(id)" :disabled="!ready" @change="toggleRound(id,$event===true)">{{tr('跟随本轮验收')}}</el-checkbox>
   </div>
  </template>
 </details>
</template>
<style scoped>
.round-choice{display:flex;gap:8px;align-items:center;justify-content:space-between;flex-wrap:wrap;overflow-wrap:anywhere}
</style>
