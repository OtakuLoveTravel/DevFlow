<script setup lang="ts">
import { t as tr } from '../i18n'

import {priorities} from '../domain'
import PriorityBadge from './PriorityBadge.vue'

const priority=defineModel<string>({required:true})
</script>

<template>
 <el-select v-model="priority" :aria-label="tr('优先级')">
  <template #label><PriorityBadge :priority="priority"/></template>
  <el-option v-for="(label,value) in priorities" :key="value" :label="label" :value="value">
   <PriorityBadge :priority="String(value)"/>
  </el-option>
 </el-select>
</template>
