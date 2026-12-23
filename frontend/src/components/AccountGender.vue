<script setup lang="ts">
import {t} from '../i18n'
defineProps<{modelValue?:string|null;disabled?:boolean}>()
const emit=defineEmits<{(event:'update:modelValue',value:string|null):void}>()
</script>

<template>
 <el-select :aria-label="t('性别')" :model-value="modelValue||'unset'" :disabled="disabled"
  style="width: 160px" @update:model-value="(value:string)=>emit('update:modelValue',value==='unset'?null:value)">
  <el-option :label="t('未设置')" value="unset"/>
  <el-option :label="t('男')" value="male"/>
  <el-option :label="t('女')" value="female"/>
 </el-select>
</template>
