<script setup lang="ts">
import { t as tr } from '../i18n'

import {computed} from 'vue'
import {priorities} from '../domain'

const props=defineProps<{priority?:string|null}>()
const bars:Record<string,number>={urgent:4,high:3,normal:2,low:1}
const level=computed(()=>props.priority&&Object.hasOwn(bars,props.priority)?props.priority:'')
const label=computed(()=>priorities[level.value]||tr('未设置'))
</script>

<template>
 <span class="priority-badge" :data-priority="level||'unknown'" role="img"
       :aria-label="tr('优先级 ')+label" :title="tr('优先级 ')+label">
  <svg v-if="level" width="15" height="12" viewBox="0 0 15 12" fill="currentColor" aria-hidden="true">
   <rect v-for="n in 4" :key="n" :x="(n-1)*4" :y="10-2*n" width="3" :height="2+n*2"
         rx=".8" :fill-opacity="n <= (bars[level] ?? 0) ? 1 : 0.2"/>
  </svg>
  {{label}}
 </span>
</template>

<style scoped>
.priority-badge{
 display:inline-flex;align-items:center;gap:4px;flex:none;
 white-space:nowrap;font-size:12px;line-height:16px;font-weight:400;color:#5d6965;
 font-variant-numeric:tabular-nums;
}
.priority-badge[data-priority="urgent"]{color:#ad3428;font-weight:600}
.priority-badge[data-priority="high"]{color:#8e5314}
.priority-badge[data-priority="normal"]{color:#526661}
.priority-badge[data-priority="low"]{color:#63726e}
</style>
