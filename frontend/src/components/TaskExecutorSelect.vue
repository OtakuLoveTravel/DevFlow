<script setup lang="ts">
import {computed} from 'vue'
import {type Row,primaryAssignmentWarning} from '../domain'
import {useWorkspace} from '../stores/workspace'
import {t} from '../i18n'

const props=defineProps<{users:Row[],task:Row,modelValue:string[],primaryId?:string|null,allowUnassigned?:boolean}>()
const emit=defineEmits<{'update:modelValue':[ids:string[]],primary:[id:string]}>()
const store=useWorkspace()
const candidates=computed(()=>props.users.filter(u=>u.role!=='viewer'&&props.modelValue.includes(u.id)))
const warning=computed(()=>primaryAssignmentWarning(props.users,props.primaryId,props.modelValue))
function choosePrimary(id:string){
 if(!candidates.value.some(u=>u.id===id))return
 emit('primary',id)
 emit('update:modelValue',[id,...props.modelValue.filter(value=>value!==id)])
}
</script>
<template>
 <el-select :model-value="modelValue" multiple filterable :clearable="allowUnassigned"
  :placeholder="allowUnassigned?t('留空待认领'):t('请选择至少一位执行人')" @update:model-value="(ids:string[])=>emit('update:modelValue',ids)">
  <el-option v-for="u in users" :key="u.id" :value="u.id"
   :label="store.assignmentLabel(u,task)+(u.role==='viewer'?' · '+t('只读'):'')"/>
 </el-select>
 <span v-if="warning" class="small" role="status">{{warning}}</span>
 <el-select v-if="candidates.length&&(!primaryId||warning||modelValue.length>1)" :model-value="warning?'':primaryId"
  :aria-label="t('主执行人')" :placeholder="allowUnassigned&&!warning?t('留空待认领'):t('请选择主执行人')" size="small" @update:model-value="choosePrimary">
  <el-option v-for="u in candidates" :key="u.id" :value="u.id" :label="t('主执行人')+' · '+u.name"/>
 </el-select>
</template>
