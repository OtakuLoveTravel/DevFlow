<script setup lang="ts">
import {t} from '../i18n'
import {computed, ref, watch, nextTick} from 'vue'
import {ElMessage} from 'element-plus'
import {useWorkspace} from '../stores/workspace'
import {api,query} from '../api/client'
import {fmtDate, types, type Row} from '../domain'
import {agentScopeNames} from '../agentCredentialScopes'
import {clients, type Client, clientSummary, phaseNames, subscriptionPrompt, useAutomationData} from '../automation'

import TaskDetail from './TaskDetail.vue'
import WorkspaceSettings from './WorkspaceSettings.vue'
import SettingsPanel from './SettingsPanel.vue'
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
const client = ref<Client>('codex')
const prompt = computed(() => subscriptionPrompt(data.value?.subscription_url ?? null, client.value))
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
const selection = ref<{id:string,action:string}>()
const entry = ref<Row>()
const issueFor = ref<{projectId:string}>()
const projectList = ref<HTMLElement>()
const projectEdit = ref<Row>()
const settings = ref('')
const saving = ref(false)
const writable = computed(()=>!!store.user && store.user.role!=='viewer')
const projects = computed(()=>new Map(data.value?.projects.map(p=>[p.id,p])))
watch([path,()=>store.user?.id],()=>{
  selection.value=entry.value=issueFor.value=projectEdit.value=undefined
  settings.value=''
})
async function reload(){
  const scope=path.value, user=store.user?.id
  const top=taskList.value?.scrollTop, side=projectList.value?.scrollTop
  await refresh()
  await nextTick()
  if(scope!==path.value || user!==store.user?.id)return
  if(taskList.value)taskList.value.scrollTop=top||0
  if(projectList.value)projectList.value.scrollTop=side||0
}
function showTask(id:string,action='detail'){
  selection.value={id,action}
}
function repair(action:string,task?:Row){
  const projectId=task?.project_id || store.projectId || ''
  const customerId=task?.customer_id || ''
  if(!writable.value&&['credential','workspace'].includes(action)){ElMessage.info(t('当前权限或任务状态不允许此操作'));return}
  if(action==='credential'){
    if(writable.value)issueFor.value={projectId}
  }else if(action==='workspace'){
    if(!writable.value)return
    const existing=store.workspaces.find(w=>w.project_id===projectId && (w.customer_id||'')===customerId)
    entry.value=existing||{project_id:projectId,customer_id:customerId}
  }else if(['repository','branch','activate'].includes(action)){
    const project=projects.value.get(projectId)
    if(!project?.can_manage){ElMessage.info(t('请联系项目负责人维护此配置'));return}
    const link=store.projectCustomers.find(r=>r.project_id===projectId&&r.customer_id===customerId)
    projectEdit.value={action,projectId,customerId,name:project.name,customer:task?.customer,
      value:action==='branch'?link?.git_branch||'':store.projects.find(p=>p.id===projectId)?.git_url||''}
  }else if(task)showTask(task.id,action)
}
async function saveProject(){
  const edit=projectEdit.value
  if(!edit||saving.value||!projects.value.get(edit.projectId)?.can_manage)return
  const value=edit.value.trim()
  if(!value&&edit.action!=='activate'){ElMessage.warning(t('请填写配置内容'));return}
  saving.value=true
  try{
    const url='/projects/'+edit.projectId
    if(edit.action==='branch'){
      if(!edit.customerId)return
      const exists=store.projectCustomers.some(r=>r.project_id===edit.projectId&&r.customer_id===edit.customerId)
      await api(url+'/customers'+(exists?'/'+edit.customerId:''),exists?'PATCH':'POST',{customer_id:edit.customerId,git_branch:value})
    }else await api(url,'PATCH',edit.action==='activate'?{status:'active'}:{git_url:value})
    if(projectEdit.value!==edit)return
    projectEdit.value=undefined
    await Promise.all([store.refresh(),reload()])
    ElMessage.success(t('配置已保存'))
  }catch(e){ElMessage.error((e as Error).message)}
  finally{saving.value=false}
}
async function copyPrompt() {
  try {
    await navigator.clipboard.writeText(prompt.value)
    ElMessage.success(t('接入说明已复制，请交给本人的智能体客户端'))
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
        <p>{{ t('每位执行人都需单独确认 AI 权限。确认和撤销仅影响本人的订阅，送验后由人验收。') }}</p>
      </div>
      <div class="actions">
        <button type="button" :disabled="loading" @click="refresh">{{ t('刷新') }}</button>
        <button type="button" class="primary" :aria-expanded="guide" @click="guide = !guide">{{ guide ? t('收起指引') : t('各 Agent 订阅方式') }}</button>
      </div>
    </section>
    <section v-if="guide" class="box guide" tabindex="0" :aria-label="t('接入客户端指引')">
      <h3>{{ t('在本机接入 Codex、Claude Code 或 CodeBuddy') }}</h3>
      <div class="actions choices">
        <button v-for="(label, id) in clients" :key="id" type="button" :aria-pressed="client === id"
          :class="{primary: client === id}" @click="client = id">{{ label }}</button>
      </div>
      <p v-if="client === 'codex'">{{ t('登录 Codex 桌面端并打开本机仓库。按绝对路径匹配 Codex 项目 ID，确认客户端可以创建项目会话和定时任务。') }}</p>
      <p v-else-if="client === 'claude'">{{ t('安装并登录 Claude Code，在项目目录运行 claude --help，确认支持 --print、--append-system-prompt、--session-id 和 --name。每项任务使用独立会话。') }}</p>
      <p v-else>{{ t('安装并登录 CodeBuddy Code 命令行工具，在项目目录运行 codebuddy --help，确认支持 --print 和 --append-system-prompt。仅安装 IDE 插件无法启动任务。') }}</p>
      <ol>
        <li>{{ t('在') }} <button type="button" class="link" @click="repair('workspace')">{{ t('个人工作区') }}</button> {{ t('登记项目目录。核对本机项目、Git 仓库地址和客户分支。') }}</li>
        <li>{{ t('在') }} <button type="button" class="link" @click="repair('credential')">{{ t('在线 MCP') }}</button> {{ t('创建本人凭证，授权项目、类型及读取、领取、更新进度和送验。按需授权文件读取与上传。') }}</li>
        <li>{{ t('授权项目留空会包含签发时本人可用的全部项目，新增项目需重新签发。') }}</li>
        <li>{{ t('把接入说明交给本机客户端。凭证仅保存在本机安全文件中，请勿粘贴到对话里。') }}</li>
        <li>{{ t('首次订阅自动启用并立即扫描，以后每 30 分钟一次。重新订阅会保留原启停状态。') }}</li>
      </ol>
      <p v-if="client === 'codex'">{{ t('保持桌面端在线，检查固定心跳和每分钟监督服务。扫描会话放在项目外，开发会话在对应项目下。') }}</p>
      <p v-else>{{ t('安装器自动注册 macOS 登录服务或 Windows 计划任务。请确认运行账户能找到 CLI，并具备开发、测试和提交权限。') }}</p>
      <template v-if="prompt">
        <p class="prompt">{{ prompt }}</p>
        <button type="button" @click="copyPrompt">{{ t('复制接入说明') }}</button>

      </template>
      <p v-else-if="data">{{ t('请管理员核对平台公开地址 TASK_CENTER_PUBLIC_URL，配置完成后刷新获取接入说明。') }}</p>
      <details>
        <summary>{{ t('如何验证、更新和排查启动失败？') }}</summary>
        <p>{{ t('运行 scripts/check_client.py 自检。STARTUP_OK 表示最近扫描成功，SCAN_PENDING 表示仍在等待首轮扫描。若没有派发，检查执行人、AI 授权、执行说明和本地分支。') }}</p>
        <p>{{ t('启用后每 30 分钟扫描和回填进度，同仓库可并行处理多份文档和 1 个其他任务，总计最多 6 项。退回任务优先，各组按优先级从高到低、交付日期从早到晚领取。退回后由原会话按最新意见修改并重新送验。') }}</p>
        <p>{{ t('等待运行中的任务结束，再复制上方说明重新订阅。用原目录和 --update 保留启停状态。内网 HTTP 来源需本人明确确认。') }}</p>
        <p v-if="client === 'codex'">{{ t('更新原心跳并重启监督服务。若无法打开项目，请重新核对项目 ID 和本机绝对路径。') }}</p>
        <p v-else>{{ t('先停止旧监督进程，更新后只启动一个实例。CLI_NOT_INSTALLED 请检查运行环境的 PATH，CLI_VERSION_UNSUPPORTED 请升级命令行工具。') }}</p>
      </details>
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

        </p>
        <article v-for="task in filtered.slice(0, limit)" :key="task.id">
          <div class="headline">
            <button type="button" class="link title" @click="showTask(task.id)">{{ task.title }}</button>
            <strong :class="task.phase">{{ phaseNames[task.phase] }}</strong>
          </div>
          <p>{{ task.number }} · {{ task.project }}{{ task.customer ? ' / ' + task.customer : '' }} · {{ types[task.type] }} · {{ task.due_date ? task.due_date + t(' 截止') : t('未设期限') }}</p>
          <p v-if="task.blocked_reason" class="warning">{{ t('受阻原因') }}　{{ task.blocked_reason }}</p>
          <div v-if="task.gaps.length" class="actions gaps">
            <button v-for="item in task.remedies || task.gaps.map((label:string)=>({action:'detail',label}))"
              :key="item.action" type="button" @click="repair(item.action,task)">{{ t(item.label) }} <span aria-hidden="true">›</span></button>
          </div>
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
              <button type="button" class="link" @click="showTask(task.id,'deliveries')">{{ t('查看完整交付') }}</button>
            </template>
          </details>
          <p v-else-if="task.phase !== 'peer'">{{ t('暂无本人客户端回报') }}</p>
          <div class="actions task-actions">
            <button class="link" type="button" @click="showTask(task.id)">{{ t('任务操作') }}</button>
            <button v-if="writable && task.confirmed" class="link" type="button" @click="showTask(task.id,'set_ai_execution')">{{ t('本人已确认 · 管理 AI 授权') }}</button>
            <button v-if="task.can_edit" class="link" type="button" @click="showTask(task.id,'edit')">{{ t('编辑任务') }}</button>
          </div>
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
          <div v-if="writable" class="actions">
            <button type="button" class="link" @click="settings='workspace'">{{ t('个人工作区') }}</button>
            <button type="button" class="link" @click="settings='mcp'">{{ t('管理凭证') }}</button>
          </div>
          <div ref="projectList" class="project-list" role="region" tabindex="0" :aria-label="t('项目授权列表')">
          <p v-if="!data.projects.length">{{ t('请联系项目负责人加入项目。') }}</p>
          <div v-for="project in data.projects" :key="project.id" class="project">
            <b>{{ project.name }}{{ project.paused ? t(' · 已暂停') : '' }}</b>
            <p>{{ project.repository ? t('仓库已登记') : t('未配置仓库') }} · {{ project.workspace ? t('目录已登记') : t('未登记目录') }}</p>
            <div class="actions" v-if="writable">
              <button v-if="!project.repository" type="button" class="link" @click="repair('repository',{project_id:project.id})">{{ t('维护 Git 地址') }}</button>
              <button v-if="!project.workspace" type="button" class="link" @click="repair('workspace',{project_id:project.id,customer_id:store.customerId})">{{ t('新增本人目录') }}</button>
              <button v-if="!project.credentials.length" type="button" class="link" @click="repair('credential',{project_id:project.id})">{{ t('创建 Agent 凭证') }}</button>
            </div>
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
  <TaskDetail v-if="selection" :key="selection.id" :id="selection.id" inline
    :initial-edit="selection.action==='edit'" :initial-action="selection.action"
    @close="selection=undefined" @changed="reload" @related="showTask($event)" @settings="settings=$event"/>
  <WorkspaceSettings v-if="entry" :entry="entry" @dismiss="entry=undefined" @saved="entry=undefined;reload()"/>
  <SettingsPanel v-if="issueFor" :issue-for="issueFor" @dismiss="issueFor=undefined" @issued="reload"/>
  <el-dialog :model-value="!!settings" append-to-body destroy-on-close width="min(1120px,96vw)"
    :title="t('系统设置')" @close="settings='';reload()">
    <div style="height:70vh;overflow:auto"><SettingsPanel v-if="settings" embedded :initial-tab="settings"/></div>
  </el-dialog>
  <el-dialog v-if="projectEdit" :model-value="true" append-to-body width="min(510px,94vw)"
    :title="projectEdit.action==='branch'?t('客户 Git 分支'):projectEdit.action==='activate'?t('恢复项目'):t('维护 Git 地址')"
    :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @close="projectEdit=undefined">
    <p>{{ projectEdit.name }} {{ projectEdit.customer ? ' / '+projectEdit.customer : '' }}</p>
    <el-form @submit.prevent="saveProject" :disabled="saving" label-position="top">
      <p v-if="projectEdit.action==='activate'">{{ t('恢复后，项目内所有成员的任务将按原权限继续执行。') }}</p>
      <el-form-item v-else :label="projectEdit.action==='branch'?t('客户 Git 分支'):t('Git 仓库地址')" required>
        <el-input v-model="projectEdit.value" :placeholder="projectEdit.action==='branch'?'master':'https://… / git@host:group/repo.git'"/>
      </el-form-item>
      <div class="dialog-actions"><el-button @click="projectEdit=undefined">{{ t('取消') }}</el-button><el-button type="primary" native-type="submit" :loading="saving">{{ t('保存') }}</el-button></div>
    </el-form>
  </el-dialog>
</template>

<style scoped>
.automation{font-size:13px;line-height:1.6;color:#263e36;overflow-wrap:anywhere}
.automation,aside{display:grid;gap:8px;align-content:start}
.box{padding:10px 12px;border:1px solid #dce6e1;background:white;border-radius:10px;min-width:0}
.intro,.actions,.headline,nav{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.intro,.headline{justify-content:space-between}
h2,h3,p{margin:0}h2{font-size:18px}h3{font-size:15px}
p{margin-top:4px;font-size:12px;color:#60756d}
button{cursor:pointer;background:white;color:#176955;font:inherit;border-radius:7px;padding:5px 11px;border:1px solid #ccdcd4}
button:hover,button[aria-pressed=true]{background:#e3f2ec;border-color:#bddbce}
button.primary{color:white;background:#176955;border-color:#176955}button:disabled{opacity:.6;cursor:wait}
a,summary{color:#176955;text-decoration:none;cursor:pointer}a:hover,summary:hover{text-decoration:underline}
.choices,.guide details{margin:12px 0}.guide summary{cursor:pointer;font-weight:600}.guide{overflow-wrap:anywhere}.guide ol{padding-left:20px}.guide li{margin:4px 0}.guide a{margin:0 6px}.prompt,.evidence{background:#f5f8f7;padding:10px;border-radius:6px;white-space:pre-wrap;margin:8px 0;user-select:text}
.columns{display:grid;grid-template-columns:minmax(0,1fr) minmax(252px,28%);align-items:start;gap:8px}
nav{flex-direction:row;justify-content:flex-start;gap:5px;padding:0 0 12px}nav button{padding:4px 8px;font-size:12px;border-color:transparent;color:#536c62}
nav button[aria-pressed=true]{color:#176955;font-weight:600}nav b{font-variant-numeric:tabular-nums}
.empty{padding:32px 4px;text-align:center;border-top:1px solid #e3ece8}
article,.project{border-top:1px solid #e3ece8;padding:13px 0}
article:last-child,.project:last-child{padding-bottom:0}
.headline{flex-wrap:nowrap;align-items:baseline}.automation .link{background:none;border:0;padding:0;text-align:left;overflow-wrap:anywhere}
.link:hover{text-decoration:underline}.gaps,.task-actions{margin-top:9px}.gaps button{color:#914408;border:1px solid #f3d5af;background:#fff8ee;padding:3px 8px;font-size:12px}.gaps button:hover{background:#ffecd2}.task-actions{font-size:12px;gap:16px}
.headline .title{font-size:14px;font-weight:600;color:#213c32}
.headline strong{font-weight:500;border-radius:5px;padding:1px 8px;background:#e9f5ef;color:#176955;white-space:nowrap;font-size:12px}
.headline .missing,.headline .blocked{background:#fff3df;color:#925212}
.headline .review,.headline .peer{background:#edf3f8;color:#3d5a72}
.warning{color:#95571a}.summary{display:block;margin:10px 0 4px;color:#176955;font-size:16px}
details{font-size:12px;margin-top:6px}.scope .actions{margin:9px 0;font-size:12px;gap:10px}
.guide:focus-visible,.task-list:focus-visible,.project-list:focus-visible{outline:2px solid #32967b;outline-offset:-2px}
@media(min-width:941px) and (min-height:610px){
 .automation{flex:1 1 0;min-height:0;display:flex;flex-direction:column}
 .intro,.tasks nav,.scope h3,.scope>p,.scope .actions{flex:none}
 .guide{flex:none;max-height:55%;overflow:auto;overscroll-behavior:contain}
 .columns{flex:1 1 0;min-height:0;grid-template-rows:minmax(0,1fr);container:automation-lists / size}
 .tasks,aside{min-height:0;max-height:100%}
 .tasks{display:flex;flex-direction:column;align-self:stretch}
 .task-list{flex:1}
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
