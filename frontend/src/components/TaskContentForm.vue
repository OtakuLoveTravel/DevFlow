<script setup lang="ts">
import { t as tr } from '../i18n'

import {reactive,watch} from 'vue'
import {ElMessage} from 'element-plus'
import {type Row,types,taskGuides} from '../domain'
import PrioritySelect from './PrioritySelect.vue'
import {useWorkspace} from '../stores/workspace'
const props=defineProps<{initial:Row;busy?:boolean;canAuthorize?:boolean}>(),emit=defineEmits(['save','cancel']),store=useWorkspace()
const form=reactive<Row>({})
watch(()=>props.initial,task=>{Object.assign(form,{allowAgent:false,title:task.title||'',type:task.type||'development',priority:task.priority||'normal',project_id:task.project_id,customer_id:task.customer_id||null,due_date:task.due_date||null,description:task.description||'',deliverable:task.deliverable||'',acceptance_criteria:task.acceptance_criteria||''})},{immediate:true})
function submit(){
 if(props.busy)return
 const {allowAgent,project_id,...data}=form
 if(!String(data.title||'').trim()){ElMessage.warning(tr('请填写任务标题'));return}
 if(props.initial.type==='ticket'&&project_id!==props.initial.project_id)data.project_id=project_id
 if(props.canAuthorize&&allowAgent)data.allowAgent=true
 emit('save',{...data,customer_id:data.customer_id||null,title:String(data.title).trim()})
}
</script>
<template><el-form label-position="top" class="task-content-form" :disabled="busy" @submit.prevent="submit"><el-checkbox v-if="canAuthorize&&initial.fields?.agent_execution_allowed===false" v-model="form.allowAgent">{{ tr('解除智能执行限制，保存后仍需单独确认 AI 执行说明') }}</el-checkbox><el-form-item :label="tr('任务标题 *')"><el-input v-model="form.title" maxlength="200" show-word-limit/></el-form-item><div class="task-content-grid" :class="{ticket:initial.type==='ticket'}">
 <el-form-item :label="tr('任务类型')"><el-select v-model="form.type" filterable><el-option v-for="(label,value) in types" :key="value" :label="label" :value="value"/></el-select></el-form-item><el-form-item :label="tr('优先级')"><PrioritySelect v-model="form.priority" filterable/></el-form-item>
 <el-form-item v-if="initial.type==='ticket'" :label="tr('所属项目 *')">
  <el-select v-model="form.project_id" filterable>
   <el-option v-for="project in store.projectOptions" :key="project.id" :label="project.name" :value="project.id"/>
  </el-select>
 </el-form-item>
 <el-form-item :label="tr('所属客户')"><el-select v-model="form.customer_id" clearable filterable><el-option v-for="customer in store.customerOptions" :key="customer.id" :label="customer.name" :value="customer.id"/></el-select></el-form-item><el-form-item :label="tr('截止时间')"><el-date-picker v-model="form.due_date" format="YYYY-MM-DD" value-format="YYYY-MM-DD" clearable/></el-form-item></div><div class="task-content-notes"><el-form-item :label="tr('工作说明')"><el-input v-model="form.description" type="textarea" :rows="3" :placeholder="taskGuides[form.type]?.input"/></el-form-item><el-form-item :label="tr('完成要求（可选）')"><el-input v-model="form.deliverable" type="textarea" :rows="3" :placeholder="taskGuides[form.type]?.output"/></el-form-item></div><el-form-item :label="tr('验收补充（可选）')"><el-input v-model="form.acceptance_criteria" type="textarea" :rows="2" :placeholder="tr('可补充怎样核对完成结果')"/></el-form-item><p class="muted small">{{ tr('修改任务内容、项目或客户后需重新确认 AI 自主执行。') }}</p><div class="dialog-actions compact-form-footer"><el-button :disabled="busy" @click="emit('cancel')">{{ tr('取消') }}</el-button><el-button native-type="submit" type="primary" :loading="busy">{{ tr('保存修改') }}</el-button></div></el-form></template>

<style scoped>
.task-content-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:0 10px}.task-content-grid.ticket{grid-template-columns:1fr 1fr 1.5fr 1.5fr 1.2fr}.task-content-notes{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 10px}.task-content-form :deep(.el-form-item){margin-bottom:10px}.task-content-form :deep(.el-form-item__label){padding-bottom:4px;line-height:20px}.task-content-form :deep(.el-select),.task-content-form :deep(.el-date-editor){width:100%}.task-content-form .dialog-actions{margin-top:8px;padding-top:10px}@media(max-width:850px){.task-content-grid,.task-content-grid.ticket{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:540px){.task-content-grid,.task-content-grid.ticket,.task-content-notes{grid-template-columns:minmax(0,1fr)}}
</style>
