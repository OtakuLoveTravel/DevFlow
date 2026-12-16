<script setup lang="ts">
import {computed} from 'vue'
import {locale} from '../i18n'
import type {OfficeDesk} from '../office'
import {focusLimit, useOfficeFocus} from '../officeFocus'

const props=defineProps<{desk:OfficeDesk|null, userId:string}>()
const emit=defineEmits<{open:[id:string]}>()
const {ownDesk, selected, available, add, remove, move, openTask}=useOfficeFocus(props,id=>emit('open',id))
const full=computed(()=>selected.value.length>=focusLimit)
const labels=computed(()=>locale.value==='en-US'
  ? {title:"Today’s focus", unavailable:'Your desk is unavailable', empty:'No visible tasks',
     hint:'Choose up to three tasks for this session.', limit:'Remove a task before adding another.',
     tasks:'My tasks', add:'Add', up:'Move up', down:'Move down', remove:'Remove'}
  : {title:'今日重点', unavailable:'我的工位暂不可用', empty:'暂无可见任务',
     hint:'最多选三项，排序仅在本次会话有效。', limit:'已选满三项，先取消一项即可替换。',
     tasks:'我的任务', add:'加入重点', up:'上移', down:'下移', remove:'取消重点'})
</script>

<template>
  <section class="office-focus" :aria-label="labels.title">
    <h3>{{ labels.title }} <small>{{ selected.length }} / {{ focusLimit }}</small></h3>
    <p v-if="!ownDesk">{{ labels.unavailable }}</p>
    <p v-else-if="!selected.length && !available.length">{{ labels.empty }}</p>
    <template v-else>
      <p role="status">{{ full ? labels.limit : labels.hint }}</p>
      <ol v-if="selected.length" aria-live="polite">
        <li v-for="(task,index) in selected" :key="task.id">
          <button type="button" class="task" @click="openTask(task.id)">{{ task.number }} · {{ task.title }}</button>
          <span class="actions">
            <button type="button" :disabled="index===0" :aria-label="labels.up+' '+task.number" @click="move(task.id,-1)">↑</button>
            <button type="button" :disabled="index===selected.length-1" :aria-label="labels.down+' '+task.number" @click="move(task.id,1)">↓</button>
            <button type="button" :aria-label="labels.remove+' '+task.number" @click="remove(task.id)">{{ labels.remove }}</button>
          </span>
        </li>
      </ol>
      <details v-if="available.length" open>
        <summary>{{ labels.tasks }} ({{ available.length }})</summary>
        <div v-for="task in available" :key="task.id" class="candidate">
          <button type="button" class="task" @click="openTask(task.id)">{{ task.number }} · {{ task.title }}</button>
          <button type="button" :disabled="full" :aria-label="labels.add+' '+task.number" @click="add(task.id)">{{ labels.add }}</button>
        </div>
      </details>
    </template>
  </section>
</template>

<style scoped>
.office-focus { min-width:0; padding:16px; border:1px solid var(--el-border-color); border-radius:12px; background:var(--el-bg-color); }
h3, p, ol { margin:0; }
h3, .candidate, .actions { display:flex; align-items:center; flex-wrap:wrap; gap:6px; }
h3, .candidate { justify-content:space-between; }
h3 { font-size:15px; }
p, small { color:#667772; font-size:13px; }
p, details { margin-top:8px; }
ol { padding-left:1.6em; }
li, .candidate { padding:6px 0; border-bottom:1px solid var(--el-border-color-lighter); }
li::marker { font-weight:700; color:var(--el-color-primary); }
summary, button { cursor:pointer; min-height:32px; }
button { border:1px solid var(--el-border-color); border-radius:6px; background:transparent; padding:4px 8px; color:inherit; font:inherit; }
button:disabled { cursor:default; opacity:.5; }
button:enabled:hover { background:var(--el-fill-color-light); }
button:focus-visible, summary:focus-visible { outline:2px solid var(--el-color-primary); }
.task { border:none; text-align:left; overflow-wrap:anywhere; padding-inline:0; flex:1 1 10em; min-width:0; max-width:100%; }
</style>
