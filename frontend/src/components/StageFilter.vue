<script setup lang="ts">
import {t} from '../i18n'
defineProps<{filters:{key:string,label:string,count:number}[];modelValue:string}>()
defineEmits<{'update:modelValue':[value:string]}>()
</script>
<template>
  <nav :aria-label="t('按执行阶段筛选')">
    <button v-for="f in filters" :key="f.key" type="button" :aria-pressed="modelValue===f.key" @click="$emit('update:modelValue',f.key)">
      <i v-if="f.key" aria-hidden="true" :class="f.key"></i>{{ f.label }} <b>{{ f.count }}</b>
    </button>
  </nav>
</template>
<style scoped>
button{cursor:pointer;background:white;color:#176955;font:inherit;border-radius:3px;border:1px solid transparent}
nav{display:flex;flex-wrap:wrap;gap:3px;padding:0 0 9px;flex:none}
nav button{padding:5px 9px;font-size:13px;color:#536c62;white-space:nowrap}
nav button[aria-pressed=true],nav button:hover{color:#176955;background:#e3f2ec;border-color:#bddbce}
@media(max-width:600px){nav button{padding:4px 6px}}
nav b{font-variant-numeric:tabular-nums}
.completed,.accepted{--phase-color:#168365}.draft{--phase-color:#9179a8}.todo{--phase-color:#777ea9}
.in_progress{--phase-color:#1d889b}.paused,.dispatchIssue,.stale,.unknown,.missing{--phase-color:#c48431}.cancelled{--phase-color:#a04d46}
.pending_review{--phase-color:#4278b0}
nav i{background:var(--phase-color,#6a827b);border-radius:50%;display:inline-block;width:6px;height:6px;margin-right:5px;vertical-align:1px}
.ready{--phase-color:#178467}.claimed{--phase-color:#8b65b2}
.running{--phase-color:#1d889b}.blocked{--phase-color:#bf493f}.review{--phase-color:#4278b0}
</style>
