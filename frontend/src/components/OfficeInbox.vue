<script setup lang="ts">
import {computed} from 'vue'
import {locale} from '../i18n'
import type {OfficeDesk, OfficeTask} from '../office'
import {useWorkspace} from '../stores/workspace'

const props = defineProps<{desk: OfficeDesk | null}>()
const emit = defineEmits<{open: [id: string]}>()
const store = useWorkspace()
const mine = computed(() => props.desk?.id && props.desk.id === store.user?.id ? props.desk : null)
const labels = computed(() => locale.value === 'en-US' ? {
  title: 'My inbox', review: 'Awaiting my review', assigned: 'Assigned to me',
  blocked: 'Blocked', paused: 'Paused', active: 'In progress',
  empty: 'No pending tasks', partial: 'No pending tasks in this view'
} : {
  title: '我的待办', review: '待验收', assigned: '分派给我',
  blocked: '阻塞', paused: '已暂停', active: '进行中',
  empty: '暂无待办', partial: '当前可见范围内暂无待办'
})

const items = computed(() => {
  const desk = mine.value
  if (!desk) return []

  // 保留工位顺序，先合并最新状态，避免旧分派在处理后重新出现。
  const latest = new Map<string, OfficeTask>()
  for (const task of [desk.current, ...(desk.parallel??[]),...desk.queue, ...desk.waiting]) {
    if (!task) continue
    const previous = latest.get(task.id)
    if (!previous || Date.parse(task.updated_at) > Date.parse(previous.updated_at)) {
      latest.set(task.id, task)
    }
  }
  return [...latest.values()].filter(task => {
    if (task.role === 'review') return ['pending_review', 'paused'].includes(task.status)
    return task.role === 'execute' && ['todo', 'in_progress', 'paused'].includes(task.status)
  })
})
</script>

<template>
  <section v-if="mine" class="office-inbox" :aria-label="labels.title">
    <header>
      <h3>{{ labels.title }} <span aria-live="polite">{{ items.length }}</span></h3>
      <RouterLink class="text-link" to="/feature-02?tab=focus">{{locale==='en-US'?"Today's plan":'今日计划'}}</RouterLink>
    </header>
    <ul v-if="items.length">
      <li v-for="task in items" :key="task.id">
        <button type="button" @click="emit('open', task.id)">
          <span class="meta">
            <strong>{{ task.number }}</strong>
            <span :class="{review: task.role === 'review'}">{{ task.role === 'review' ? labels.review : labels.assigned }}</span>
            <span v-if="task.status === 'paused'">{{ labels.paused }}</span>
            <span v-else-if="task.status === 'in_progress' && !task.blocked">{{ labels.active }}</span>
            <span v-if="task.blocked" class="blocked">{{ labels.blocked }}</span>
          </span>
          {{ task.title }}
        </button>
      </li>
    </ul>
    <p v-else>{{ mine.complete ? labels.empty : labels.partial }}</p>
  </section>
</template>

<style scoped>
.office-inbox { min-width: 0; color: #1d302c; }
header {display:flex;align-items:center;justify-content:space-between;margin:0 0 10px;font-size:13px}
h3 { margin: 0; font-size: 15px; }
h3 span { color: #166553; font-variant-numeric: tabular-nums; }
ul { margin: 0; padding: 0; list-style: none; }
li + li { border-top: 1px solid #dfe7e4; }
button {
  display: block; width: 100%; padding: 10px 8px; border: 0; border-radius: 6px;
  background: transparent; color: inherit; text-align: start; cursor: pointer;
  font: inherit; line-height: 1.5; white-space: normal; overflow-wrap: anywhere;
}
button:hover, button:focus-visible { background: #edf6f2; }
button:focus-visible { outline: 2px solid #246b94; outline-offset: -2px; }
.meta { display: flex; flex-wrap: wrap; gap: 4px 10px; margin-bottom: 3px; font-size: 13px; }
.meta, p { color: #667772; }
.review { color: #2757aa; }
.blocked { color: #a33e14; font-weight: 600; }
</style>
