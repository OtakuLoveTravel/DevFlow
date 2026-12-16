<script setup lang="ts">
import {locale,t} from '../i18n'
import {computed, ref, watch, nextTick} from 'vue'
import {copyInstallText} from '../pluginInstall'
import {ElMessage} from 'element-plus'
import {useWorkspace} from '../stores/workspace'
import {api,query} from '../api/client'
import {fmtDate, types, type Row} from '../domain'
import {agentScopeNames} from '../agentCredentialScopes'
import {clients, type Client, clientSummary, gapLabel, phaseNames, subscriptionPrompt, useAutomationData} from '../automation'

import StageFilter from './StageFilter.vue'
import CodexRelayPanel from './CodexRelayPanel.vue'
import DeviceManager from './DeviceManager.vue'
import WorkbenchRows from './WorkbenchRows.vue'
import DeliveryReview from './DeliveryReview.vue'
import TaskDetail from './TaskDetail.vue'
import WorkspaceSettings from './WorkspaceSettings.vue'
import SettingsPanel from './SettingsPanel.vue'
const store = useWorkspace()
const path = computed(() => '/automation' + query({
  project_id:store.projectId, customer_id:store.customerId, team_id:store.teamId,
}))
const {value:data, loading, error, refresh} = useAutomationData<{
  as_of?:string, subscription_url:string|null, projects:Row[], tasks:Row[]
}>(() => path.value, () => store.user?.id)
const view=ref<'execute'|'created'|'review'>('execute')
const otherRows=ref<InstanceType<typeof WorkbenchRows>>()
const devices=ref<{target?:Row}>()
const keyword=ref('')
const phase = ref('')
const limit = ref(20)
const taskList = ref<HTMLElement>()
const guide = ref(false)
const client = ref<Client>('codex')
const props=defineProps<{preview?:string}>()
const consent=ref(false)
const generated=ref(false)
const {value:localDevices,error:deviceError}=useAutomationData<{devices:Row[]}>(
  ()=>guide.value?'/devices':'',()=>store.user?.id
)
const runners=computed(()=>(localDevices.value?.devices||[]).filter(d=>
  !d.revoked&&d.client===client.value&&d.capabilities.includes('execute')))
const previewTasks=computed(()=>allTasks.value.filter(task=>task.phase==='ready'||task.phase==='missing'))
watch(()=>props.preview,value=>{
  if(typeof value==='string'&&Object.hasOwn(clients,value)){
    client.value=value as Client
    guide.value=true
  }
},{immediate:true})
watch([guide,client,data],()=>{consent.value=false;generated.value=false},{flush:'sync'})
watch(consent,()=>{generated.value=false},{flush:'sync'})
const prompt=computed(()=>consent.value&&generated.value&&guide.value&&writable.value?
  subscriptionPrompt(data.value?.subscription_url??null,client.value):'')
const allTasks = computed(() => data.value?.tasks || [])
const tasks = computed(() => allTasks.value.filter(task=>!keyword.value.trim()||
  (task.number+' '+task.title).toLowerCase().includes(keyword.value.trim().toLowerCase())))
const filters = computed(() => {
  const counts:Record<string, number> = {'': tasks.value.length}
  for (const task of tasks.value) counts[task.phase] = (counts[task.phase] || 0) + 1
  return Object.entries({'':t('全部'), ...phaseNames}).filter(([key]) => key !== 'peer' || counts[key])
    .map(([key,label]) => ({key,label,count:counts[key] || 0}))
})
const filtered = computed(() => tasks.value.filter(t => !phase.value || t.phase === phase.value))
const newest = computed(() => allTasks.value.map(t => t.last_report?.created_at).filter(Boolean).sort().at(-1))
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
  keyword.value=''
  devices.value=undefined
  selection.value=entry.value=issueFor.value=projectEdit.value=undefined
  settings.value=''
})
async function reload(){
  const scope=path.value, user=store.user?.id
  const top=taskList.value?.scrollTop, side=projectList.value?.scrollTop
  await Promise.all([refresh(),otherRows.value?.refresh()])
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
  if(!prompt.value)return
  if(await copyInstallText(prompt.value)){
    ElMessage.success(t('接入说明已复制，请交给本人的智能体客户端'))
  } else {
    ElMessage.warning(t('无法访问剪贴板，请手动复制下方说明'))
  }
}
</script>

<template>
  <div class="automation">
    <section class="intro box">
      <div class="actions tabs">
      <button v-for="item in (['execute','created','review'] as const)" :key="item" type="button"
        :aria-pressed="view===item" @click="view=item">{{item==='execute'?t('我执行'):item==='created'?t('我创建'):t('我验收')}}</button>
      </div>
      <div class="actions">
        <button type="button" @click="devices={}">{{t('我的设备')}}</button>
        <button type="button" :disabled="loading"  @click="reload">{{ t('刷新') }}</button>
        <button type="button" :aria-expanded="guide" @click="guide = !guide">{{ guide ? t('收起指引') : t('后台自动执行') }}</button>
        <RouterLink class="install-link" to="/automation?install=codex">{{ t('订阅安装插件') }}</RouterLink>
      </div>
    </section>
    <CodexRelayPanel/>
    <section v-if="guide" class="box guide" tabindex="0" :aria-label="t('接入客户端指引')">
      <h3>{{ t('可选 · 配置本机自动执行') }}</h3>
      <div class="actions choices">
        <button v-for="(label, id) in clients" :key="id" type="button" :aria-pressed="client === id"
          :class="{primary: client === id}" @click="client = id">{{ id === 'codebuddy' ? 'CodeBuddy Code CLI' : label }}</button>
      </div>
      <div class="preview" v-if="data">
        <strong>{{t('1 · 只读预览')}}</strong>
        <p>{{t('本页不创建调度，也不领取任务。列表按当前筛选显示，实际扫描范围由本机项目映射和执行凭证决定。')}}</p>
        <p v-if="deviceError" role="alert">{{deviceError}}</p>
        <p v-else-if="localDevices&&!runners.length">{{t('此客户端尚无执行器记录。安装工作台插件不会自动启用执行器。')}}</p>
        <p v-for="runner in runners" :key="runner.id">{{runner.name}} · {{runner.online?t('在线'):t('离线')}} · {{runner.paused?t('已暂停'):runner.enabled?t('具备执行能力'):t('未启用执行')}}</p>
        <div class="preview-list" v-if="previewTasks.length">
          <p v-for="row in previewTasks" :key="row.id">
            <b>{{phaseNames[row.phase]}}</b>　{{row.number}} · {{row.title}} · {{row.project}}
            <span v-if="row.gaps?.length" class="warning"> · {{row.gaps.map(gapLabel).join(' / ')}}</span>
          </p>
        </div>
        <p v-else>{{t('当前范围内暂无待检查的执行候选。')}}</p>
      </div>
      <h3>{{t('2 · 核对本机执行条件')}}</h3>
      <p>{{t('执行器使用独立的个人凭证。请勿复用工作台插件的只读凭证。')}}</p>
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
      <h3>{{t('3 · 由本人决定是否启用')}}</h3>
      <template v-if="writable&&data?.subscription_url">
        <label><input type="checkbox" v-model="consent">{{t('我选择在本机配置 {client} 执行器，已了解首次安装会注册调度并立即扫描。',{client:clients[client]})}}</label>
        <button type="button" :disabled="!consent" @click="generated=true">{{t('生成启用指引')}}</button>
        <p>{{t('生成和复制指引不会启动执行。请核对后再交给本机客户端运行。')}}</p>
      </template>
      <template v-if="prompt">
        <p class="prompt">{{ prompt }}</p>
        <button type="button" @click="copyPrompt">{{ t('复制接入说明') }}</button>

      </template>
      <p v-else-if="data&&!data.subscription_url">{{ t('请管理员核对平台公开地址 TASK_CENTER_PUBLIC_URL，配置完成后刷新获取接入说明。') }}</p>
      <details>
        <summary>{{ t('如何验证、更新和排查启动失败？') }}</summary>
        <p>{{ t('运行 scripts/check_client.py 自检。STARTUP_OK 表示最近扫描成功，SCAN_PENDING 表示仍在等待首轮扫描。若没有派发，检查执行人、AI 授权、执行说明和本地分支。') }}</p>
        <p>{{ t('启用后每 30 分钟扫描和回填进度，同仓库可并行处理多份文档和 1 个其他任务，总计最多 6 项。退回任务优先，各组按优先级从高到低、交付日期从早到晚领取。退回后由原会话按最新意见修改并重新送验。') }}</p>
        <p>{{ t('等待运行中的任务结束，再复制上方说明重新订阅。用原目录和 --update 保留启停状态。内网 HTTP 来源需本人明确确认。') }}</p>
        <p v-if="client === 'codex'">{{ t('更新原心跳并重启监督服务。若无法打开项目，请重新核对项目 ID 和本机绝对路径。') }}</p>
        <p v-else>{{ t('先停止旧监督进程，更新后只启动一个实例。CLI_NOT_INSTALLED 请检查运行环境的 PATH，CLI_VERSION_UNSUPPORTED 请升级命令行工具。') }}</p>
      </details>
    </section>
    <div v-if="view==='execute'" class="actions views">
      <input v-model="keyword" type="search" :aria-label="t('搜索编号或标题')" :placeholder="t('搜索编号或标题')" @input="phase='';limit=20">
      <small v-if="data?.as_of">{{t('数据时间')}} · {{fmtDate(data.as_of)}}</small>
    </div>
    <WorkbenchRows v-if="view!=='execute'" ref="otherRows" :key="view+path+store.user?.id" :view="view" @open="showTask"/>
    <section v-else-if="loading" class="box" role="status">{{ t('正在核对本人授权和执行记录…') }}</section>
    <section v-else-if="error" class="box" role="alert">{{ error }} <button type="button" @click="refresh">{{ t('重试') }}</button></section>
    <div v-else-if="data" class="columns">
      <section class="tasks box">
        <StageFilter v-model="phase" :filters="filters"/>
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
          <p>{{ task.number }} · {{ task.project }}{{ task.customer ? ' / ' + task.customer : '' }} · {{ types[task.type] }} · {{ task.due_date ? t('{date} 截止',{date:task.due_date}) : t('未设期限') }}</p>
          <p v-if="task.status==='paused'" class="warning">{{t('已暂停')}} · {{task.pause_reason||t('未填写')}}</p>
          <p v-if="task.blocked_reason" class="warning">{{ t('受阻原因') }}　{{ task.blocked_reason }}</p>
          <div v-if="task.gaps.length" class="actions gaps">
            <button v-for="item in task.remedies || task.gaps.map((label:string)=>({action:'detail',label}))"
              :key="item.action" type="button" @click="repair(item.action,task)">{{ gapLabel(item.label) }}</button>
          </div>
          <p v-else-if="task.phase === 'ready'">{{ t('已授权，等待客户端核查并领取。') }}</p>
          <p v-else-if="task.phase === 'review'">{{ t('已送验，等待人工验收。') }}</p>
          <p v-if="task.return_reason" class="evidence"><b>{{ t('退回原因') }}</b>　{{ task.return_reason }}</p>
          <p v-if="task.lease_expires_at">{{ t('本人已领取 · 租约截止') }} {{ fmtDate(task.lease_expires_at) }}</p>
          <details v-if="task.last_report || task.delivery" :key="task.id + task.last_report?.created_at">
            <summary>{{ t('执行记录') }}{{ task.last_report ? t(' · 最近回报 ') + fmtDate(task.last_report.created_at) : '' }}{{ task.delivery ? t(' · 交付 v') + task.delivery.version : '' }}</summary>
            <p v-if="task.last_report">{{ task.last_report.action === 'submit' ? t('客户端已送验') : t('客户端回报') }}　{{ task.last_report.note }}</p>
            <p v-else>{{ t('暂无本人客户端回报，启停状态未知。') }}</p>
            <template v-if="task.delivery">
              <p>{{ t('最近交付 ·') }} {{ fmtDate(task.delivery.created_at) }} · {{ task.delivery.files }} {{ t('个文件 ·') }} {{ task.delivery.links }} {{ t('条链接') }}</p>
              <p class="evidence">{{ task.delivery.summary }}</p>
              <p class="evidence">{{ t('验证证据') }}　{{ task.delivery.test_evidence || t('未填写') }}</p>
              <DeliveryReview :delivery="task.delivery"/>
              <button type="button" class="link" @click="showTask(task.id,'deliveries')">{{ t('查看完整交付') }}</button>
            </template>
          </details>

          <div class="actions task-actions">
            <button class="link" type="button" @click="showTask(task.id)">{{ t('任务操作') }}</button>
            <button v-if="task.allowed_actions?.includes('progress')" class="link" type="button" @click="showTask(task.id,'progress')">{{t('更新进展')}}</button>
            <button v-if="task.allowed_actions?.includes('submit')" class="link" type="button" @click="showTask(task.id,'submit')">{{t('提交验收')}}</button>
            <button v-if="writable&&task.phase==='ready'&&task.confirmed" class="link" type="button" @click="devices={target:task}">{{t('指定执行设备')}}</button>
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
          <strong v-if="newest" class="summary">{{ clientSummary(allTasks) }}</strong>
          <p>{{ newest ? t('最近回报 ') + fmtDate(newest) : t('暂无客户端回报') }}</p>
          <p>{{ t('AI 授权仅对本人有效，交付由人验收。') }}</p>
        </section>
        <section class="box scope">
          <h3>{{ t('我的项目授权') }}</h3>
          <p>{{ t('本机客户端核对目录、分支和扫描范围。') }}</p>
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
              <p>{{ key.task_types.length ? key.task_types.map((type:string) => types[type] || type).join(locale==='en-US'?', ':'、') : t('全部任务类型') }}</p>
              <p>{{ key.scopes.map((scope:string) => agentScopeNames[scope] || scope).join(locale==='en-US'?', ':'、') }}</p>
            </details>
          </div>
          </div>
        </section>
      </aside>
    </div>
  </div>
  <DeviceManager v-if="devices" :target="devices.target" :tasks="allTasks" @close="devices=undefined" @changed="reload"/>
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
.automation{font-size:13px;line-height:1.6;color:#263e36;overflow-wrap:anywhere;background:white;min-width:0}
.automation,aside{display:grid;gap:0;align-content:start}
.box{padding:10px 16px;min-width:0}
.intro,.actions,.headline{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.views input{padding:7px 10px;border:1px solid #ccdcd4;border-radius:3px;max-width:100%}
.views{flex:none;padding:12px 16px 0}.views small{font-size:12px;color:#60756d}
.intro{border-bottom:1px solid #dce6e1}
.tabs{gap:20px}
.tabs button{padding:5px 0;border:0;border-radius:0;color:#415e52;border-bottom:2px solid transparent}
.tabs button[aria-pressed=true]{border-color:#176955;background:white;font-weight:600;color:#176955}
aside{border-left:1px solid #dce6e1}
.scope{border-top:1px solid #dce6e1}
.intro,.headline{justify-content:space-between}
h2,h3,p{margin:0}h2{font-size:18px}h3{font-size:15px}
p{margin-top:4px;font-size:12px;color:#60756d}
button{cursor:pointer;background:white;color:#176955;font:inherit;border-radius:3px;padding:5px 11px;border:1px solid #ccdcd4}
button:hover,button[aria-pressed=true]{background:#e3f2ec;border-color:#bddbce}
button.primary{color:white;background:#176955;border-color:#176955}button:disabled{opacity:.6;cursor:wait}
a,summary{color:#176955;text-decoration:none;cursor:pointer}a:hover,summary:hover{text-decoration:underline}
.automation .install-link{background:#176955;color:#fff;border-radius:3px;padding:6px 12px;font-weight:600}
.choices,.guide details{margin:12px 0}.guide summary{cursor:pointer;font-weight:600}.guide{overflow-wrap:anywhere;border-bottom:1px solid #dce6e1}.guide ol{padding-left:20px}.guide li{margin:4px 0}.guide a{margin:0 6px}.prompt,.evidence{background:#f5f8f7;padding:10px;border-radius:3px;white-space:pre-wrap;margin:8px 0;user-select:text}
.columns{display:grid;grid-template-columns:minmax(0,1fr) minmax(252px,28%);align-items:start;gap:8px}
.empty{padding:32px 4px;text-align:center;border-top:1px solid #e3ece8}
article,.project{border-top:1px solid #e3ece8;padding:13px 0}
article:last-child,.project:last-child{padding-bottom:0}
.headline{flex-wrap:nowrap;align-items:baseline}.automation .link{background:none;border:0;padding:0;text-align:left;overflow-wrap:anywhere}
.link:hover{text-decoration:underline}.gaps,.task-actions{margin-top:9px}.gaps button{color:#80511f;border:0;border-right:1px solid #deded7;border-radius:0;background:none;padding:0 9px 0 0;font-size:12px}.gaps button:last-child{border:0}.gaps button:hover{text-decoration:underline}.task-actions{font-size:12px;gap:16px}
.headline .title{font-size:14px;font-weight:600;color:#213c32}
.headline strong{font-weight:500;border-radius:5px;padding:1px 8px;background:#e9f5ef;color:#176955;white-space:nowrap;font-size:12px}
.headline .missing,.headline .blocked{background:#fff3df;color:#925212}
.headline .review,.headline .peer{background:#edf3f8;color:#3d5a72}
.warning{color:#95571a}.summary{display:block;margin:10px 0 4px;color:#176955;font-size:16px}
details{font-size:12px;margin-top:6px}.scope .actions{margin:9px 0;font-size:12px;gap:10px}
.preview{padding:10px 0;border-top:1px solid #dce6e1;border-bottom:1px solid #dce6e1;margin:10px 0}
.preview-list{max-height:150px;overflow:auto;margin-top:6px}
.guide h3{margin-top:12px}.guide label{display:block;margin:9px 0}
.guide button:disabled{cursor:not-allowed}
.guide:focus-visible,.task-list:focus-visible,.project-list:focus-visible{outline:2px solid #32967b;outline-offset:-2px}
@media(min-width:941px) and (min-height:610px){
 .automation{flex:1 1 0;min-height:0;display:flex;flex-direction:column}
 .intro,.scope h3,.scope>p,.scope .actions{flex:none}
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
@media(max-width:940px){.columns{grid-template-columns:minmax(0,1fr)}.box{padding:12px}.intro{align-items:start}.views{padding:10px 12px 0}aside{border-left:0;border-top:1px solid #dce6e1}}
</style>
