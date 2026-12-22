<script setup lang="ts">
import {computed} from 'vue'
import { t as tr } from '../i18n'

const props=defineProps<{modelValue:string;options:{value:string;label:string;count?:number}[];label?:string}>()
const emit=defineEmits<{(event:'update:modelValue',value:string):void}>()
const visible=computed(()=>props.options.filter(o=>o.count!==0||o.value===props.modelValue||o.value==='all'))
</script>
<template>
 <div v-if="visible.length>1" class="quick-filters" role="group" :aria-label="label||tr('快捷筛选')">
  <button v-for="option in visible" :key="option.value" type="button" class="quick-filter" :class="{'is-selected':modelValue===option.value}" :aria-pressed="modelValue===option.value" @click="emit('update:modelValue',option.value)">{{option.label}}<small v-if="option.count!==undefined">{{option.count}}</small></button>
 </div>
</template>
<style scoped>
.quick-filters{display:flex;align-items:center;flex-wrap:wrap;gap:5px;padding:5px 0 7px;flex-shrink:0;min-width:0}.quick-filter{border:1px solid #e2e9df;background:#fff;border-radius:5px;padding:3px 8px;font:inherit;font-size:12px;line-height:18px;cursor:pointer;color:#586b57;white-space:nowrap}.quick-filter:hover,.quick-filter.is-selected{border-color:#739d83;background:#edf5ec;color:#205d47}.quick-filter small{margin-left:5px;font-size:10px;opacity:.7}.quick-filter.is-selected small{opacity:1}.quick-filter:focus-visible{outline:2px solid #739d83;outline-offset:2px}
</style>
