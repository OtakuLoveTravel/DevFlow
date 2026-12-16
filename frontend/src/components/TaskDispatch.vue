<script setup lang="ts">
import { t as tr } from '../i18n'

import {computed, ref, watch} from 'vue'
import {useWorkspace} from '../stores/workspace'
import {fmtDate, type Row} from '../domain'
import {dispatchLabel, useAutomationData} from '../automation'

const props = defineProps<{task:Row;inline?:boolean}>()
defineEmits<{navigate:[];settings:[string]}>()
const store = useWorkspace()
const expanded = ref(false)
const {value:notes, loading, error, refresh} = useAutomationData<Row[]>(
  () => props.task.id && props.task.status !== 'draft' ? `/tasks/${props.task.id}/dispatch` : '',
  () => store.user?.id && `${store.user.id}:${props.task.version}`,
)
const visible = computed(() => expanded.value ? notes.value : notes.value?.slice(0, 2))
const managed = computed(() => ['admin', 'manager'].includes(store.user?.role))
watch(() => props.task.id, () => { expanded.value = false })
</script>

<template>
  <section class="dispatch">
    <header>
      <strong>{{ tr('任务邮件') }}</strong>
      <button v-if="task.status !== 'draft'" type="button" :disabled="loading" @click="refresh">{{ tr('刷新') }}</button>
      <button type="button" v-if="inline&&managed" @click="$emit('settings','notifications')">{{ tr('通知队列') }}</button>
      <RouterLink v-if="!inline&&managed" to="/settings?tab=notifications" @click="$emit('navigate')">{{ tr('通知队列') }}</RouterLink>
      <RouterLink v-if="!inline&&store.user?.role!=='viewer'" to="/automation" @click="$emit('navigate')">{{ tr('智能订阅 →') }}</RouterLink>
    </header>
    <div v-if="task.status === 'draft'">{{ tr('草稿不发信，发布后通知执行人。待认领任务不群发。') }}</div>
    <div v-else-if="loading" role="status">{{ tr('正在读取投递记录…') }}</div>
    <div v-else-if="error" role="alert">{{ error }} <button type="button" @click="refresh">{{ tr('重试') }}</button></div>
    <div v-else-if="!notes?.length">{{ !task.assignee_id ? tr('待认领，未发送派发邮件') : tr('暂无投递记录') }}</div>
    <template v-else>
      <article v-for="note in visible" :key="note.created_at + note.recipient">
        <div>
          <span>{{ note.action }} · {{ note.recipient }}</span>
          <b :class="note.status">{{ dispatchLabel(note) }}</b>
          <time>{{ fmtDate(note.sent_at || note.created_at) }}</time>
        </div>
        <div v-if="note.error || note.attempts">
          <span v-if="note.attempts">{{ tr('已尝试') }} {{ note.attempts }} {{ tr('次') }}</span>
          <span v-if="note.error">{{ note.error }}</span>
          <span v-if="note.next_attempt_at">{{ tr('下次重试') }} {{ fmtDate(note.next_attempt_at) }}</span>
          <button type="button" v-if="inline&&note.mine && note.status !== 'sent' && note.error?.includes('收件')" @click="$emit('settings','account')">{{ tr('检查本人邮箱') }}</button>
          <RouterLink v-if="!inline&&note.mine && note.status !== 'sent' && note.error?.includes('收件')" to="/settings?tab=account" @click="$emit('navigate')">{{ tr('检查本人邮箱') }}</RouterLink>
        </div>
      </article>
      <button v-if="notes.length > 2" type="button" :aria-expanded="expanded" @click="expanded = !expanded">
        {{ expanded ? tr('收起记录') : tr('全部 ') + notes.length + tr(' 条记录') }}
      </button>
    </template>
  </section>
</template>

<style scoped>
.dispatch{margin:6px 0 12px;padding:8px 0;color:var(--text-muted);background:white;border-bottom:1px solid var(--line-color);font-size:13px;line-height:1.65;overflow-wrap:anywhere}
header,article>div{display:flex;align-items:center;flex-wrap:wrap;gap:2px 10px}
header{margin-bottom:5px}strong{color:#223e35;margin-right:auto;font-size:13px}
article{padding:4px 0;border-top:1px solid #e3ebe8}time{margin-left:auto;font-size:11px}
a,button{color:#176955;text-decoration:none;background:none;border:0;padding:0;font:inherit;cursor:pointer}
button:disabled{opacity:.5;cursor:wait}a:hover,button:hover{text-decoration:underline}
b{color:#945510}b.sent{color:#176955}b.pending,b.sending{color:#4c6c8a}
@media(max-width:520px){time{margin-left:0}}
</style>
