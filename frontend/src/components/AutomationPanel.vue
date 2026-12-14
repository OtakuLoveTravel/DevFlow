<script setup lang="ts">
import {t} from '../i18n'
import {computed, ref, watch} from 'vue'
import {ElMessage} from 'element-plus'
import {useWorkspace} from '../stores/workspace'
import {query} from '../api/client'
import {fmtDate, types, type Row} from '../domain'
import {agentScopeNames} from '../agentCredentialScopes'
import {clientSummary, phaseNames, subscriptionPrompt, useAutomationData} from '../automation'

const store = useWorkspace()
const path = computed(() => '/automation' + query({
  project_id:store.projectId, customer_id:store.customerId, team_id:store.teamId,
}))
const {value:data, loading, error, refresh} = useAutomationData<{
  subscription_url:string|null, projects:Row[], tasks:Row[]
}>(() => path.value, () => store.user?.id)
const phase = ref('')
const limit = ref(20)
const taskList = ref<HTMLElement>()
const guide = ref(false)
const prompt = computed(() => subscriptionPrompt(data.value?.subscription_url ?? null))
const tasks = computed(() => data.value?.tasks || [])
const filters = computed(() => {
  const counts:Record<string, number> = {'': tasks.value.length}
  for (const task of tasks.value) counts[task.phase] = (counts[task.phase] || 0) + 1
  return Object.entries({'':t('全部'), ...phaseNames}).filter(([key]) => key !== 'peer' || counts[key])
    .map(([key,label]) => ({key,label,count:counts[key] || 0}))
})
const filtered = computed(() => tasks.value.filter(t => !phase.value || t.phase === phase.value))
const newest = computed(() => tasks.value.map(t => t.last_report?.created_at).filter(Boolean).sort().at(-1))
watch([path, () => store.user?.id], () => { phase.value = ''; guide.value = false; limit.value = 20 })
watch(phase, () => {
  limit.value = 20
  if (taskList.value) taskList.value.scrollTop = 0
})
async function copyPrompt() {
  try {
    await navigator.clipboard.writeText(prompt.value)
    ElMessage.success(t('接入说明已复制，请交给本人的 Codex 客户端'))
  } catch {
    ElMessage.warning(t('无法访问剪贴板，请手动复制下方说明'))
  }
}
</script>

<template>
  <div class="automation">
    <section class="intro box">
      <div>
        <h2>{{ t('我的智能订阅') }}</h2>
        <p>{{ t('只跟踪我执行或共同执行的任务。客户端领取后回报进展，送验后由人确认。') }}</p>
      </div>
      <div class="actions">
        <button type="button" :disabled="loading" @click="refresh">{{ t('刷新') }}</button>
        <button type="button" class="primary" :aria-expanded="guide" @click="guide = !guide">{{ guide ? t('收起指引') : t('接入客户端') }}</button>
      </div>
    </section>
    <section v-if="guide" class="box guide" tabindex="0" :aria-label="t('接入客户端指引')">
      <h3>{{ t('在本机接入 Codex') }}</h3>
      <ol>
        <li>{{ t('在') }} <RouterLink to="/settings?tab=workspace">{{ t('个人工作区') }}</RouterLink> {{ t('登记项目目录。核对本机项目、Git 仓库地址和客户分支。') }}</li>
        <li>{{ t('在') }} <RouterLink to="/settings?tab=mcp">{{ t('在线 MCP') }}</RouterLink> {{ t('创建本人凭证，授权项目、类型及读取、领取、更新进度和送验。按需授权文件读取与上传。') }}</li>
        <li>{{ t('把接入说明交给本机客户端。凭证仅保存在本机安全文件中，请勿粘贴到对话里。') }}</li>
        <li>{{ t('首次安装默认暂停。检查项目映射后，在客户端明确启用每 30 分钟一次的扫描，暂停和恢复也在客户端操作。') }}</li>
      </ol>
      <template v-if="prompt">
        <p class="prompt">{{ prompt }}</p>
        <button type="button" @click="copyPrompt">{{ t('复制接入说明') }}</button>
        <a :href="data?.subscription_url || undefined" target="_blank" rel="noopener noreferrer">{{ t('查看订阅清单 ↗') }}</a>
      </template>
      <p v-else-if="data">{{ t('请管理员核对平台公开地址 TASK_CENTER_PUBLIC_URL，配置完成后刷新获取接入说明。') }}</p>
    </section>
    <section v-if="loading" class="box" role="status">{{ t('正在核对本人授权和执行记录…') }}</section>
    <section v-else-if="error" class="box" role="alert">{{ error }} <button type="button" @click="refresh">{{ t('重试') }}</button></section>
    <div v-else-if="data" class="columns">
      <section class="tasks box">
        <nav :aria-label="t('按执行阶段筛选')">
          <button v-for="f in filters" :key="f.key" type="button" :aria-pressed="phase === f.key" @click="phase = f.key">
            {{ f.label }} <b>{{ f.count }}</b>
          </button>
        </nav>
        <div ref="taskList" class="task-list" role="region" tabindex="0" :aria-label="t('订阅任务列表')">
        <p v-if="!filtered.length" class="empty">
          {{ phase ? t('当前阶段没有任务。') : t('当前范围暂无本人执行的在办任务。') }}
          <button v-if="phase" type="button" @click="phase = ''">{{ t('查看全部') }}</button>
          <RouterLink v-else to="/mine">{{ t('查看我的任务 →') }}</RouterLink>
        </p>
        <article v-for="task in filtered.slice(0, limit)" :key="task.id">
          <div class="headline">
            <RouterLink :to="'/tasks/' + task.id">{{ task.title }}</RouterLink>
            <strong :class="task.phase">{{ phaseNames[task.phase] }}</strong>
          </div>
          <p>{{ task.number }} · {{ task.project }}{{ task.customer ? ' / ' + task.customer : '' }} · {{ types[task.type] }} · {{ task.due_date ? task.due_date + t(' 截止') : t('未设期限') }}</p>
          <p v-if="task.blocked_reason" class="warning">{{ t('受阻原因') }}　{{ task.blocked_reason }}</p>
          <p v-if="task.gaps.length" class="warning">{{ task.gaps.join(' · ') }}</p>
          <p v-else-if="task.phase === 'ready'">{{ t('已人工授权，平台条件齐备，等待客户端核查本机环境并领取。') }}</p>
          <p v-else-if="task.phase === 'review'">{{ t('已送验，等待人工验收。') }}</p>
          <p v-if="task.lease_expires_at">{{ t('本人已领取 · 租约截止') }} {{ fmtDate(task.lease_expires_at) }}</p>
          <details v-if="task.last_report || task.delivery" :key="task.id + task.last_report?.created_at">
            <summary>{{ t('执行记录') }}{{ task.last_report ? t(' · 最近回报 ') + fmtDate(task.last_report.created_at) : '' }}{{ task.delivery ? t(' · 交付 v') + task.delivery.version : '' }}</summary>
            <p v-if="task.last_report">{{ t('客户端') }}{{ task.last_report.action === 'submit' ? t('已送验') : t('回报') }}　{{ task.last_report.note }}</p>
            <p v-else>{{ t('暂无本人客户端回报，启停状态未知。') }}</p>
            <template v-if="task.delivery">
              <p>{{ t('最近交付 ·') }} {{ fmtDate(task.delivery.created_at) }} · {{ task.delivery.files }} {{ t('个文件 ·') }} {{ task.delivery.links }} {{ t('条链接') }}</p>
              <p class="evidence">{{ task.delivery.summary }}</p>
              <p class="evidence">{{ t('验证证据') }}　{{ task.delivery.test_evidence || t('未填写') }}</p>
              <RouterLink :to="'/tasks/' + task.id">{{ t('查看完整交付 →') }}</RouterLink>
            </template>
          </details>
          <p v-else-if="task.phase !== 'peer'">{{ t('暂无本人客户端回报') }}</p>
        </article>
        <button v-if="filtered.length > limit" type="button" @click="limit += 20">{{ t('加载更多') }}</button>
        </div>
      </section>
      <aside>
        <section class="box">
          <h3>{{ t('客户端动态') }}</h3>
          <strong class="summary">{{ clientSummary(tasks) }}</strong>
          <p>{{ newest ? t('最近回报 ') + fmtDate(newest) : t('暂无客户端回报') }}</p>
          <p>{{ t('本机启停状态未知，请在客户端核实。这里显示刷新时的记录。') }}</p>
        </section>
        <section class="box scope">
          <h3>{{ t('我的项目授权') }}</h3>
          <p>{{ t('平台只检查配置。实际目录、分支和扫描范围由本机客户端核对。') }}</p>
          <div class="actions">
            <RouterLink to="/settings?tab=workspace">{{ t('个人工作区 →') }}</RouterLink>
            <RouterLink to="/settings?tab=mcp">{{ t('管理凭证 →') }}</RouterLink>
          </div>
          <div class="project-list" role="region" tabindex="0" :aria-label="t('项目授权列表')">
          <p v-if="!data.projects.length">{{ t('请联系项目负责人加入项目。') }}</p>
          <div v-for="project in data.projects" :key="project.id" class="project">
            <b>{{ project.name }}{{ project.paused ? t(' · 已暂停') : '' }}</b>
            <p>{{ project.repository ? t('仓库已登记') : t('未配置仓库') }} · {{ project.workspace ? t('目录已登记') : t('未登记目录') }}</p>
            <p v-if="!project.credentials.length" class="warning">{{ t('缺少该项目的有效凭证') }}</p>
            <details v-for="(key, index) in project.credentials" :key="index">
              <summary>{{ key.name }}</summary>
              <p>{{ key.task_types.length ? key.task_types.map((type:string) => types[type] || type).join('、') : t('全部任务类型') }}</p>
              <p>{{ key.scopes.map((scope:string) => agentScopeNames[scope] || scope).join('、') }}</p>
            </details>
          </div>
          </div>
        </section>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.automation{font-size:13px;line-height:1.6;color:#263e36;overflow-wrap:anywhere}
.automation,aside{display:grid;gap:12px;align-content:start}
.box{padding:16px;border:1px solid #dce6e1;background:white;border-radius:10px;min-width:0}
.intro,.actions,.headline,nav{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.intro,.headline{justify-content:space-between}
h2,h3,p{margin:0}h2{font-size:18px}h3{font-size:15px}
p{margin-top:4px;font-size:12px;color:#60756d}
button{cursor:pointer;background:white;color:#176955;font:inherit;border-radius:7px;padding:5px 11px;border:1px solid #ccdcd4}
button:hover,button[aria-pressed=true]{background:#e3f2ec;border-color:#bddbce}
button.primary{color:white;background:#176955;border-color:#176955}button:disabled{opacity:.6;cursor:wait}
a,summary{color:#176955;text-decoration:none;cursor:pointer}a:hover,summary:hover{text-decoration:underline}
.guide ol{padding-left:20px}.guide li{margin:4px 0}.guide a{margin:0 6px}.prompt,.evidence{background:#f5f8f7;padding:10px;border-radius:6px;white-space:pre-wrap;margin:8px 0;user-select:text}
.columns{display:grid;grid-template-columns:minmax(0,1fr) minmax(252px,28%);align-items:start;gap:12px}
nav{flex-direction:row;justify-content:flex-start;gap:5px;padding:0 0 12px}nav button{padding:4px 8px;font-size:12px;border-color:transparent;color:#536c62}
nav button[aria-pressed=true]{color:#176955;font-weight:600}nav b{font-variant-numeric:tabular-nums}
.empty{padding:32px 4px;text-align:center;border-top:1px solid #e3ece8}
article,.project{border-top:1px solid #e3ece8;padding:13px 0}
article:last-child,.project:last-child{padding-bottom:0}
.headline{flex-wrap:nowrap;align-items:baseline}.headline a{font-size:14px;font-weight:600;color:#213c32}
.headline strong{font-weight:500;border-radius:5px;padding:1px 8px;background:#e9f5ef;color:#176955;white-space:nowrap;font-size:12px}
.headline .missing,.headline .blocked{background:#fff3df;color:#925212}
.headline .review,.headline .peer{background:#edf3f8;color:#3d5a72}
.warning{color:#95571a}.summary{display:block;margin:10px 0 4px;color:#176955;font-size:16px}
details{font-size:12px;margin-top:6px}.scope .actions{margin:9px 0;font-size:12px;gap:10px}
.guide:focus-visible,.task-list:focus-visible,.project-list:focus-visible{outline:2px solid #32967b;outline-offset:-2px}
@media(min-width:941px) and (min-height:610px){
 .automation{flex:1 1 0;min-height:0;display:flex;flex-direction:column}
 .intro,.tasks nav,.scope h3,.scope>p,.scope .actions{flex:none}
 .guide{flex:none;max-height:38%;overflow:auto;overscroll-behavior:contain}
 .columns{flex:1 1 0;min-height:0;grid-template-rows:minmax(0,1fr);container:automation-lists / size}
 .tasks,aside{min-height:0;max-height:100%}
 .tasks{display:flex;flex-direction:column}
 .task-list,aside{min-height:0;overflow:auto;overscroll-behavior:contain}
 aside{grid-template-columns:minmax(0,1fr);grid-auto-rows:max-content}
}
@container automation-lists (min-height:390px){
 aside{display:flex;flex-direction:column;overflow:visible}
 aside>.box:first-child{flex:none}
 .scope{min-height:0;display:flex;flex-direction:column}
 .project-list{min-height:0;overflow:auto;overscroll-behavior:contain}
}
@media(max-width:940px){.columns{grid-template-columns:minmax(0,1fr)}.box{padding:12px}.intro{align-items:start}nav button{padding:3px 6px}}
</style>
