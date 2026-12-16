<script setup lang="ts">
import {computed} from 'vue'
import {t} from '../i18n'
const props=defineProps<{filters:{key:string,label:string,count:number}[];modelValue:string}>()
defineEmits<{'update:modelValue':[value:string]}>()
const segments=computed(()=>props.filters.filter(f=>f.key&&f.count))
</script>
<template>
  <div v-if="segments.length" class="distribution" role="group" :aria-label="t('任务阶段分布')">
    <button v-for="f in segments" :key="f.key" type="button"
      :class="f.key" :style="{flexGrow:f.count}" :aria-pressed="modelValue===f.key"
      :aria-label="f.label+' '+f.count" :title="f.label+' '+f.count"
      @click="$emit('update:modelValue',f.key)"></button>
  </div>
  <nav :aria-label="t('按执行阶段筛选')">
    <button v-for="f in filters" :key="f.key" type="button" :aria-pressed="modelValue===f.key" @click="$emit('update:modelValue',f.key)">
      <i v-if="f.key" aria-hidden="true" :class="f.key"></i>{{ f.label }} <b>{{ f.count }}</b>
    </button>
  </nav>
</template>
<style scoped>
button{cursor:pointer;background:white;color:#176955;font:inherit;border-radius:3px;border:1px solid transparent}
nav{display:flex;gap:5px;padding:0 0 10px;overflow:auto;flex:none}
nav button{padding:4px 8px;font-size:12px;color:#536c62;white-space:nowrap}
nav button[aria-pressed=true],nav button:hover{color:#176955;background:#e3f2ec;border-color:#bddbce}
nav b{font-variant-numeric:tabular-nums}
.completed,.accepted{--phase-color:#168365}.draft{--phase-color:#9179a8}.todo{--phase-color:#777ea9}
.in_progress{--phase-color:#1d889b}.paused{--phase-color:#c48431}.cancelled{--phase-color:#a04d46}
.pending_review{--phase-color:#4278b0}
.distribution{display:flex;gap:2px;flex:none;margin:-4px 0 3px}
.distribution button{background:transparent;flex-basis:0;min-width:6px;border:0;padding:9px 0}
.distribution button::before,nav i{display:block;content:'';background:var(--phase-color,#6a827b);border-radius:5px;height:4px}
.distribution button:hover::before,.distribution button[aria-pressed=true]::before{box-shadow:0 0 0 2px white,0 0 0 3px #294c43}
nav i{display:inline-block;width:6px;height:6px;margin-right:5px;vertical-align:1px}
.ready{--phase-color:#178467}.missing{--phase-color:#c48431}.claimed{--phase-color:#8b65b2}
.running{--phase-color:#1d889b}.blocked{--phase-color:#bf493f}.review{--phase-color:#4278b0}
</style>
