<script setup lang="ts">
import {computed,ref} from 'vue'
import {gapLabel} from '../automation'
import type {Row} from '../domain'
import {t} from '../i18n'

const props=defineProps<{task:Row;canManage?:boolean}>()
defineEmits<{repair:[action:string]}>()
const expanded=ref(false)
const steps=computed(()=>{
  const task=props.task
  const remedies:{action:string,label:string}[]=task.remedies?.length?task.remedies:
    task.gaps.map((label:string)=>({action:'detail',label}))
  return remedies.map(({action,label})=>{
    if(!props.canManage){
      if(action==='repository')return {label:t('请项目负责人填写 Git 地址')}
      if(action==='branch')return {label:t('请项目负责人填写客户分支')}
      if(action==='activate')return {label:t('请项目负责人恢复项目')}
    }
    if(['set_ai_execution','edit','set_execution_mode'].includes(action)&&!task.allowed_actions?.includes(action)){
      return {label:gapLabel(label)}
    }
    if(action==='set_ai_execution')return {action,label:t('确认 AI 执行')}
    if(action==='workspace')return {action,label:t('登记本机目录')}
    if(label==='缺少有效的本人凭证')return {action,label:t('创建凭证')}
    return {action,label:gapLabel(label)}
  })
})
</script>
<template>
  <div class="requirements">
    <template v-for="step in expanded?steps:steps.slice(0,1)" :key="step.label">
      <button v-if="step.action" type="button" @click="$emit('repair',step.action)">{{step.label}}</button>
      <span v-else>{{step.label}}</span>
    </template>
    <button v-if="steps.length>1" type="button" :aria-expanded="expanded" @click="expanded=!expanded">
      {{expanded?t('收起'):t('还有 {n} 项',{n:steps.length-1})}}
    </button>
  </div>
</template>
<style scoped>
.requirements{display:flex;align-items:baseline;flex-wrap:wrap;gap:4px 14px;color:#80511f;font-size:13px}
button{font:inherit;padding:2px 0;background:none;border:0;cursor:pointer;color:#166553;text-align:left;overflow-wrap:anywhere}
button[aria-expanded]{color:#52675e}
button:hover{text-decoration:underline}
</style>
