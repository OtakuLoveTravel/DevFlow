<script setup lang="ts">
import {locale,t} from '../i18n'
import {computed, ref, watch, nextTick, onMounted} from 'vue'
import {copyInstallText} from '../pluginInstall'
import {ElMessage} from 'element-plus'
import {useWorkspace} from '../stores/workspace'
import {api,query} from '../api/client'
import {fmtDate, types, type Row} from '../domain'
import {clients, type Client, clientSummary, isScopeGap, phaseNames, subscriptionPrompt, useAutomationData} from '../automation'

import {matchesTask,backgroundDevice,backgroundMode,executionRows,executionCredential} from './subscriptionState'
import StageFilter from './StageFilter.vue'
import TaskRequirements from './TaskRequirements.vue'
import DeviceManager from './DeviceManager.vue'
import WorkbenchRows from './WorkbenchRows.vue'
import DeliveryReview from './DeliveryReview.vue'
import TaskDetail from './TaskDetail.vue'
import WorkspaceSettings from './WorkspaceSettings.vue'
import SettingsPanel from './SettingsPanel.vue'
const store = useWorkspace()
const props=defineProps<{preview?:string;initialView?:'review'}>()
const view=ref<'execute'|'created'|'review'>(props.initialView??'execute')
const writable=computed(()=>!!store.user && store.user.role!=='viewer')
const readExecution=()=>writable.value&&view.value==='execute'
watch(()=>props.initialView,tab=>{view.value=tab??'execute'})
const path = computed(() => '/automation' + query({
  project_id:store.projectId, customer_id:store.customerId, team_id:store.teamId,
}))
const {value:data, loading, error, refresh} = useAutomationData<{
  as_of?:string, subscription_url:string|null, projects:Row[], tasks:Row[], subscription_credentials?:Row[]
}>(() => readExecution()?path.value:'', () => store.user?.id)
const otherRows=ref<InstanceType<typeof WorkbenchRows>>()
const targetDeviceTask=ref<Row>()
const keyword=ref('')
const phase = ref('')
const limit = ref(20)
const taskList = ref<HTMLElement>()
const guide = ref(false)
const client = ref<Client>('codex')
const {value:localDevices,error:deviceError,refresh:refreshDevices}=useAutomationData<{devices:Row[],requests:Row[]}>(
  ()=>readExecution()?'/devices':'',()=>store.user?.id
)
const {value:relays,error:relayError,refresh:refreshRelays}=useAutomationData<Row[]>(
  ()=>readExecution()?'/workbench/relays':'',()=>store.user?.id
)
const now=ref(Date.now())
const workers=computed(()=>(localDevices.value?.devices||[]).filter(backgroundDevice))
const runners=computed(()=>workers.value.filter(device=>device.client===client.value))
function eligibleWorkers(task:Row){
  return checking.value||unverified.value?[]:workers.value.filter(device=>matchesTask(task,device))
}
function dispatchHint(task:Row){
  const eligible=eligibleWorkers(task)
  if(!eligible.length)return t('没有可领取此任务的在线设备。')
  if(eligible.every(device=>device.mode==='directed'))return t('设备只接收指定任务，请选择执行设备。')
  return t('已授权，等待客户端核查并领取。')
}
const consent=ref(false)
const unverified=computed(()=>deviceError.value||relayError.value)
const checking=computed(()=>readExecution()&&(!localDevices.value||!Array.isArray(relays.value)))
watch(()=>props.preview,value=>{
  guide.value=false
  if(readExecution()&&typeof value==='string'&&Object.hasOwn(clients,value)){
    client.value=value as Client
    guide.value=true
  }
},{immediate:true})
watch([guide,client,data,checking],()=>{consent.value=false},{flush:'sync'})
const canCopy=computed(()=>readExecution()&&guide.value&&!checking.value&&!unverified.value&&!!data.value?.subscription_url)
const prompt=computed(()=>canCopy.value&&consent.value?subscriptionPrompt(data.value!.subscription_url,client.value):'')
const allTasks = computed<Row[]>(() => {
  if(checking.value)return (data.value?.tasks||[]).map(task=>{
    if(task.status==='paused')return {...task,phase:'paused'}
    return ['review','peer','blocked'].includes(task.phase)?task:{...task,phase:'unknown'}
  })
  return executionRows(data.value?.tasks||[],localDevices.value?.devices||[],
    localDevices.value?.requests||[],Array.isArray(relays.value)?relays.value:[],now.value)
})
// 仅在下一条记录到期时更新本页标记，不轮询服务。数据变化或卸载会撤销旧定时器。
onMounted(()=>watch([allTasks,view],([rows],_,cleanup)=>{
  if(!readExecution())return
  let next=Infinity
  for(const row of rows){
    const dates=[row.lease_expires_at,row.relay?.expires_at,row.relay?.signal_valid_until,row.request?.expires_at]
    for(const value of dates){
      const expires=Date.parse(value)
      if(expires>now.value&&expires<next)next=expires
    }
  }
  if(!Number.isFinite(next))return
  const timer=setTimeout(()=>{now.value=Date.now()},Math.min(2147483647,Math.max(0,next-Date.now())))
  cleanup(()=>clearTimeout(timer))
},{immediate:true}))
const stageNames=computed<Record<string,string>>(()=>({...phaseNames,
  personal:t('本人办理'),
  handoff:t('设备交接中'),queued:t('等待指定设备'),dispatchIssue:t('需重新指定'),relay:t('Codex 自动接力'),stale:t('需刷新'),paused:t('已暂停'),
  unknown:unverified.value?t('需刷新'):t('正在核对本人授权和执行记录…')}))
const summary=computed(()=>clientSummary(allTasks.value))
watch(view,tab=>{
  if(tab==='execute')now.value=Date.now()
  else guide.value=false
})
const tasks = computed(() => allTasks.value.filter(task=>!keyword.value.trim()||
  (task.number+' '+task.title).toLowerCase().includes(keyword.value.trim().toLowerCase())))
const filters = computed(() => {
  const counts:Record<string, number> = {'': tasks.value.length}
  for (const task of tasks.value) counts[task.phase] = (counts[task.phase] || 0) + 1
  return Object.entries({'':t('全部'), ...stageNames.value}).filter(([key]) => !key || counts[key] || key===phase.value)
    .map(([key,label]) => ({key,label,count:counts[key] || 0}))
})
const filtered = computed(() => tasks.value.filter(t => !phase.value || t.phase === phase.value))
const newest = computed(() => allTasks.value.map(t => t.last_report?.created_at).filter(Boolean).sort().at(-1))
watch([phase,keyword], () => {
  limit.value = 20
  if (taskList.value) taskList.value.scrollTop = 0
})
const selection = ref<{id:string,action:string}>()
const entry = ref<Row>()
const issueFor = ref<{projectId:string}>()
const projectList = ref<HTMLElement>()
watch(guide,()=>{if(projectList.value)projectList.value.scrollTop=0},{flush:'post'})
const projectEdit = ref<Row>()
const settings = ref('')
const saving = ref(false)
const projects = computed(()=>new Map(data.value?.projects?.map(p=>[p.id,p])))
const projectSearch=ref('')
const currentProjects=computed(()=>new Set(allTasks.value.filter(row=>!['review','paused','peer'].includes(row.phase)).map(row=>row.project_id)))
const visibleProjects=computed(()=>{
  const search=projectSearch.value.trim().toLowerCase()
  return (data.value?.projects||[]).filter(p=>!p.paused&&
    (guide.value?p.name.toLowerCase().includes(search):currentProjects.value.has(p.id)))
})
const executionKeys=computed(()=>data.value?.subscription_credentials?.filter(executionCredential)||[])
watch(guide,()=>{projectSearch.value=''})
watch([path,()=>store.user?.id,writable],()=>{
  phase.value=keyword.value=''
  guide.value=false
  limit.value=20
  targetDeviceTask.value=undefined
  selection.value=entry.value=issueFor.value=projectEdit.value=undefined
  settings.value=''
})
async function reload(){
  if(!readExecution())return otherRows.value?.refresh()
  const scope=path.value, user=store.user?.id
  const top=taskList.value?.scrollTop, side=projectList.value?.scrollTop
  now.value=Date.now()
  await Promise.all([refresh(),refreshDevices(),refreshRelays()])
  await nextTick()
  if(scope!==path.value || user!==store.user?.id)return
  if(targetDeviceTask.value&&data.value){
    targetDeviceTask.value=allTasks.value.find(row=>row.id===targetDeviceTask.value?.id)
  }
  if(taskList.value)taskList.value.scrollTop=top||0
  if(projectList.value)projectList.value.scrollTop=side||0
}
function showTask(id:string,action='detail'){
  selection.value={id,action}
}
function repair(action:string,task?:Row){
  const projectId=task?.project_id || store.projectId || ''
  const customerId=task?(task.customer_id||''):store.customerId
  if(!writable.value)return
  if(action==='credential'){
    if(task?.gaps?.some((gap:string)=>isScopeGap(gap)||gap.startsWith('凭证未授权')))settings.value='mcp'
    else issueFor.value={projectId}
  }else if(action==='workspace'){
    entry.value={project_id:projectId,customer_id:customerId}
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
const copying=ref(false)
const previewText=ref<HTMLDetailsElement>()
async function copyPrompt(){
  const text=prompt.value
  if(!text || copying.value)return
  copying.value=true
  try{
    const copied=await copyInstallText(text)
    if(text!==prompt.value)return
    if(copied)ElMessage.success(t('已复制，粘贴到 {client} 并发送后才会配置订阅。',{client:clients[client.value]}))
    else{
      if(previewText.value)previewText.value.open=true
      ElMessage.warning(t('无法自动复制，请选中下方内容手动复制。'))
    }
  }finally{copying.value=false}
}
</script>

<template>
  <div class="automation">
    <section class="intro box">
      <div class="actions tabs">
        <button v-for="item in (['execute','created','review'] as const)" :key="item" type="button"
          :aria-pressed="view===item" @click="view=item">{{item==='execute'?t('我执行'):item==='created'?t('我创建'):t('我验收')}}</button>
      </div>
      <div v-if="view==='execute'" class="actions views">
        <input v-model="keyword" type="search" :aria-label="t('搜索编号或标题')" :placeholder="t('搜索编号或标题')" @input="phase=''">
        <small v-if="data?.as_of">{{t('数据时间')}} · {{fmtDate(data.as_of)}}</small>
      </div>
      <div class="actions controls">
        <button type="button" :disabled="loading" @click="reload">{{t('刷新')}}</button>
        <button v-if="readExecution()" class="primary" type="button" :aria-expanded="guide" @click="guide=!guide">
          {{guide?t('收起设置'):t('订阅设置')}}
        </button>
      </div>
    </section>
    <WorkbenchRows v-if="view!=='execute'" ref="otherRows" :key="view+path+store.user?.id" :view="view" @open="showTask"/>
    <section v-else-if="loading" class="box" role="status">{{ t('正在核对本人授权和执行记录…') }}</section>
    <section v-else-if="error" class="box" role="alert">{{ error }} <button type="button" @click="reload">{{ t('重试') }}</button></section>
    <div v-else-if="data" class="columns">
      <section class="tasks box">
        <p v-if="unverified&&!guide" role="alert" class="warning">{{t('未能核对设备指定或接力状态，请刷新后查看。')}}</p>
        <StageFilter v-model="phase" :filters="filters"/>
        <div ref="taskList" class="task-list" role="region" tabindex="0" :aria-label="t('订阅任务列表')">
        <p v-if="!filtered.length" class="empty">
          {{ phase ? t('当前阶段没有任务。') : t('当前范围暂无本人执行的在办任务。') }}
          <button v-if="phase" type="button" @click="phase = ''">{{ t('查看全部') }}</button>
        </p>
        <article v-for="task in filtered.slice(0, limit)" :key="task.id">
          <div class="headline">
            <button type="button" class="link title" @click="showTask(task.id)">{{ task.title }}</button>
            <strong :class="task.phase">{{ stageNames[task.phase] }}</strong>
          </div>
          <p>{{ task.number }} · {{ task.project }}{{ task.customer ? ' / ' + task.customer : '' }} · {{ types[task.type] }} · {{ task.due_date ? t('{date} 截止',{date:task.due_date}) : t('未设期限') }}</p>
          <p v-if="task.status==='paused'" class="warning">{{task.pause_reason||t('未填写')}}</p>
          <p v-if="task.blocked_reason" class="warning">{{ t('受阻原因') }}　{{ task.blocked_reason }}</p>
          <p v-if="task.request" :class="{warning:task.phase==='dispatchIssue'}">
            {{task.deviceName||t('指定执行设备')}} · {{task.phase==='queued'?t('设备尚未领取'):task.timedOut?t('请求超时'):t('指定未生效')}}
            · {{task.phase==='queued'?fmtDate(task.request.expires_at)+' '+t('到期'):task.request.reason?t(task.request.reason):t('可重新指定设备，或取消指定后恢复自动领取。')}}
            <span v-if="task.phase==='queued'&&task.request.reason" class="warning">{{t(task.request.reason)}} · {{t('到期前由原设备自动重试。')}}</span>
          </p>
          <p v-else-if="task.relay">{{task.relayLabel}} · {{fmtDate(task.relay.expires_at)}} {{t('到期')}}</p>
          <p v-else-if="task.phase==='handoff'">
            {{task.handoff_state==='frozen'?t('等待原设备停止并同步。'):t('原设备已停止，等待新设备接手。')}}
            <RouterLink class="link" :to="{path:'/feature-05',query:{task:task.id}}">{{t('查看交接进度')}}</RouterLink>
          </p>
          <p v-else-if="task.phase==='stale'" class="warning">{{t('上次记录已到期，请刷新确认最新进展。')}}</p>
          <p v-else-if="task.phase === 'ready'">{{dispatchHint(task)}}
            <RouterLink v-if="!eligibleWorkers(task).length" class="link" to="/feature-01">{{t('我的设备')}}</RouterLink>
          </p>
          <p v-else-if="task.phase === 'claimed'">{{t('已领取，等待首次进展。')}}</p>
          <p v-else-if="task.phase === 'running'">{{t('最近回报 ')}}{{fmtDate(task.last_report?.created_at)}} · {{task.progress}}%</p>
          <p v-else-if="task.phase === 'review'">{{ t('已送验，等待人工验收。') }}</p>
          <p v-if="task.return_reason" class="evidence"><b>{{ t('退回原因') }}</b>　{{ task.return_reason }}</p>
          <p v-if="task.lease_expires_at&&task.phase!=='stale'&&task.phase!=='unknown'">{{ t('领取有效期至') }} {{ fmtDate(task.lease_expires_at) }}</p>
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
            <button v-if="task.phase==='personal'&&task.status==='todo'&&task.allowed_actions?.includes('submit_own')" class="link" type="button" @click="showTask(task.id,'submit_own')">{{t('我已做完')}}</button>
            <button v-if="task.phase==='personal'&&task.remedies?.some((r:Row)=>r.action==='set_ai_execution')&&task.allowed_actions?.includes('set_ai_execution')"
              class="link" type="button" @click="showTask(task.id,'set_ai_execution')">{{t('交给 AI')}}</button>
            <TaskRequirements v-if="['missing','dispatchIssue'].includes(task.phase)&&task.gaps?.length" :task="task"
              :can-manage="projects.get(task.project_id)?.can_manage" @repair="repair($event,task)"/>
            <button v-if="task.phase==='paused'&&task.allowed_actions?.includes('resume')" class="link" type="button" @click="showTask(task.id,'resume')">{{t('恢复任务')}}</button>
            <button v-if="!task.handoff_state&&task.allowed_actions?.includes('progress')" class="link" type="button" @click="showTask(task.id,'progress')">{{t('更新进展')}}</button>
            <button v-if="!task.handoff_state&&task.allowed_actions?.includes('submit')" class="link" type="button" @click="showTask(task.id,'submit')">{{t('提交验收')}}</button>
            <button v-if="writable&&task.request" class="link" type="button" @click="targetDeviceTask=task">{{t('管理指定设备')}}</button>
            <button v-if="task.phase==='ready'&&task.confirmed&&eligibleWorkers(task).length" class="link" type="button" @click="targetDeviceTask=task">{{t('指定执行设备')}}</button>
            <button v-if="writable && task.confirmed && task.allowed_actions?.includes('set_ai_execution')" class="link" type="button" @click="showTask(task.id,'set_ai_execution')">{{t('管理执行授权')}}</button>
            <button v-if="task.can_edit&&!(task.phase==='missing'&&task.remedies?.some((item:Row)=>item.action==='edit'))" class="link" type="button" @click="showTask(task.id,'edit')">{{ t('编辑任务') }}</button>
          </div>
        </article>
        <button v-if="filtered.length > limit" type="button" @click="limit += 20">{{ t('加载更多') }}</button>
        </div>
      </section>
      <aside ref="projectList" :class="{configuring:guide}">
        <section v-if="guide" class="box guide" :aria-label="t('订阅设置')">
          <div class="headline">
            <h3>{{t('后台自动领取')}}</h3>
            <RouterLink to="/feature-01">{{t('我的设备')}}</RouterLink>
          </div>
          <p>{{t('每 30 分钟检查一次，送验后继续领取。只处理你已授权的任务。')}}</p>
          <div class="actions choices">
            <button v-for="(label,id) in clients" :key="id" type="button" :aria-pressed="client===id" @click="client=id">{{label}}</button>
          </div>
          <p v-if="unverified" role="alert" class="warning">{{t('未能核对设备指定或接力状态，请刷新后查看。')}}</p>
          <p v-else-if="checking" role="status">{{t('正在核对本人授权和执行记录…')}}</p>
          <template v-else>
            <p v-if="!runners.length">{{t('尚未连接 {client} 后台设备。',{client:clients[client]})}}</p>
            <p v-for="runner in runners" :key="runner.id">{{runner.name}} · {{runner.online?t('在线'):t('离线')}} · {{backgroundMode(runner)}}</p>
            <p>{{t('订阅跟随账号，在凭证允许的所有项目中领取已授权任务。')}}</p>
            <p>{{t('使用独立的个人凭证。密钥存入本机文件，不要发到对话里。')}}</p>
            <details>
              <summary>{{t('本机要求与排查')}}</summary>
              <p v-if="client==='codex'">{{t('登录 Codex 桌面端。订阅按个人工作区匹配项目，缺少项目时会尝试自动导入。')}}</p>
              <p v-else-if="client==='claude'">{{t('安装并登录 Claude Code，在项目目录运行 claude --help，确认支持 --print、--append-system-prompt、--session-id 和 --name。每项任务使用独立会话。')}}</p>
              <p v-else>{{t('安装并登录 CodeBuddy Code 命令行工具，在项目目录运行 codebuddy --help，确认支持 --print 和 --append-system-prompt。仅安装 IDE 插件无法启动任务。')}}</p>
              <p>{{t('凭证需允许读取、领取、更新进度和送验。项目留空会覆盖当前和后续有权限的项目。')}}</p>
              <p>{{t('运行 scripts/check_client.py 自检。未派发时检查设备、目录和任务授权。')}}</p>
              <p>{{t('更新前等在办任务结束，使用原目录和 --update。内网 HTTP 来源需本人确认。')}}</p>
            </details>
            <template v-if="canCopy">
              <p>{{t('执行可能消耗第三方额度，未上报费用不代表免费。')}}</p>
              <label><input type="checkbox" v-model="consent">{{t('我了解 {client} 首次安装会注册定时任务并立即扫描，更新时保留启停状态。',{client:clients[client]})}}</label>
              <button type="button" class="primary" :disabled="!prompt||copying" @click="copyPrompt">{{t('复制订阅指令')}}</button>
              <p>{{t('复制后在 {client} 中核对并发送。仅复制不会启动任务。',{client:clients[client]})}}</p>
              <details v-if="prompt" ref="previewText">
                <summary>{{t('查看订阅指令')}}</summary>
                <p class="prompt">{{prompt}}</p>
              </details>
            </template>
            <p v-else role="alert">{{t('请管理员核对平台公开地址 TASK_CENTER_PUBLIC_URL，配置完成后刷新获取接入说明。')}}</p>
          </template>
        </section>
        <section v-else class="box">
          <div class="headline">
            <h3>{{t('后台设备')}}</h3>
            <RouterLink to="/feature-01">{{t('我的设备')}}</RouterLink>
          </div>
          <p v-if="deviceError" role="alert">{{deviceError}}</p>
          <p v-else-if="!localDevices" role="status">{{t('正在核对本人授权和执行记录…')}}</p>
          <p v-else-if="!workers.length">{{t('尚未连接后台设备。')}}</p>
          <p v-for="runner in workers" :key="runner.id">{{runner.name}} · {{runner.online?t('在线'):t('离线')}} · {{backgroundMode(runner)}}</p>
          <p v-if="allTasks.some(row=>['running','claimed'].includes(row.phase))" class="summary">{{summary}}</p>
          <p v-if="newest">{{t('最近回报 ')}}{{fmtDate(newest)}}</p>
        </section>
        <section class="box scope">
          <div class="headline">
            <h3>{{t('订阅凭证')}}</h3>
            <button v-if="writable" type="button" class="link" @click="settings='mcp'">{{t('管理凭证')}}</button>
          </div>
          <p v-for="(key,index) in executionKeys" :key="index" class="credential">
            {{key.name}} · {{key.all_projects?t('全部项目（含后续新增）'):t('{n} 个项目',{n:key.project_count})}}
            <span v-if="key.task_types?.length"> · {{key.task_types.map((type:string)=>types[type]||type).join('、')}}</span>
          </p>
          <div v-if="writable&&!executionKeys.length" class="actions">
            <span v-if="data.subscription_credentials?.length">{{t('凭证缺少执行权限')}}</span>
            <button v-else type="button" class="link" @click="repair('credential')">{{t('创建凭证')}}</button>
          </div>
        </section>
        <section class="box scope">
          <div class="headline">
            <h3>{{t('项目目录')}}</h3>
            <button v-if="writable" type="button" class="link" @click="settings='workspace'">{{t('个人工作区')}}</button>
          </div>
          <p v-if="guide">{{t('优先使用客户目录，没有时使用项目目录。')}}</p>
          <input v-if="guide" v-model="projectSearch" type="search" :aria-label="t('搜索项目')" :placeholder="t('搜索项目')">
          <div class="project-list" role="region" :aria-label="t('项目目录')">
            <p v-if="!data.projects.length">{{t('请联系项目负责人加入项目。')}}</p>
            <p v-else-if="guide&&!visibleProjects.length">{{t('暂无匹配记录')}}</p>
            <div v-for="project in visibleProjects" :key="project.id" class="project">
              <span>{{project.name}}</span>
              <button type="button" class="link" @click="repair('workspace',{project_id:project.id,customer_id:store.customerId})">
                {{project.workspace?t('修改目录'):t('登记本机目录')}}
              </button>
            </div>
            <button v-if="!guide&&data.projects.some(p=>!p.paused&&!currentProjects.has(p.id))" type="button" class="link" @click="guide=true">{{t('全部在用项目')}}</button>
          </div>
        </section>
      </aside>
    </div>
  </div>
  <DeviceManager v-if="targetDeviceTask" :target="targetDeviceTask" :tasks="allTasks" @close="targetDeviceTask=undefined" @changed="reload"/>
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
.automation{font-size:14px;line-height:1.6;color:#1d302c;overflow-wrap:anywhere;background:white;min-width:0}
.automation,aside{display:grid;gap:0;align-content:start}
.box{padding:10px 16px;min-width:0}
.intro,.actions,.headline{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.views input{width:215px;padding:7px 10px;border:1px solid #ccdcd4;border-radius:6px;max-width:100%;box-sizing:border-box}
.views{flex:1 1 auto;min-width:0}.views small{font-size:12px;color:#667772}
.intro{border-bottom:1px solid #dfe7e4;gap:10px 26px}
.controls{margin-inline-start:auto}
.tabs{gap:20px}
.tabs button{padding:5px 0;border:0;border-radius:0;color:#415e52;border-bottom:2px solid transparent}
.tabs button[aria-pressed=true]{border-color:#166553;background:white;font-weight:600;color:#166553}
aside{border-left:1px solid #dfe7e4}
.scope{border-top:1px solid #dfe7e4}
.scope input{box-sizing:border-box;width:100%;border:1px solid #ceded8;border-radius:5px;padding:7px 10px;color:inherit;background:white}
.intro,.headline{justify-content:space-between}
h2,h3,p{margin:0}h2{font-size:18px}h3{font-size:15px}
p{margin-top:4px;font-size:13px;color:#667772}
button{cursor:pointer;background:white;color:#166553;font:inherit;border-radius:6px;padding:5px 11px;border:1px solid #ccdcd4}
button:hover,button[aria-pressed=true]{background:#e3f2ec;border-color:#bddbce}
button.primary{color:white;background:#166553;border-color:#166553}button:disabled{opacity:.6;cursor:wait}
a,summary{color:#166553;text-decoration:none;cursor:pointer}a:hover,summary:hover{text-decoration:underline}
.choices,.guide details{margin:10px 0}
.guide label{display:flex;align-items:baseline;gap:6px;margin:10px 0;font-size:13px}
.guide input{accent-color:#166553}
.guide button:disabled{cursor:not-allowed}
.prompt,.evidence{background:#f5f8f7;padding:10px;border-radius:6px;white-space:pre-wrap;margin:8px 0;user-select:text}
.columns{display:grid;grid-template-columns:minmax(0,1fr) minmax(302px,30%);align-items:start;gap:8px}
.empty{padding:32px 4px;text-align:center;border-top:1px solid #e3ece8}
article,.project{border-top:1px solid #e3ece8;padding:12px 0}
.project{display:flex;justify-content:space-between;align-items:baseline;gap:10px;padding:9px 0;font-size:13px}
.project button{flex:none}
.project-list{margin-top:10px}
.credential{margin:10px 0 4px 15px}
article:last-child,.project:last-child{padding-bottom:0}
.headline{align-items:baseline}.headline .title{flex:1 1 170px;min-width:0}.automation .link{background:none;border:0;padding:0;text-align:left;overflow-wrap:anywhere}
.link:hover{text-decoration:underline}.task-actions{margin-top:8px;font-size:13px;gap:16px}.task-actions:empty{display:none}
.headline .title{font-size:14px;font-weight:600;color:#213c32}
.headline strong{font-weight:500;border-radius:5px;padding:1px 8px;background:#e9f5ef;color:#166553;white-space:nowrap;font-size:13px}
.headline .unknown,.headline .stale,.headline .dispatchIssue,.headline .paused,.headline .missing,.headline .blocked{background:#fff3df;color:#925212}
.headline .queued,.headline .ready,.headline .review,.headline .peer{background:#edf3f8;color:#3d5a72}
.warning{color:#95571a}.summary{display:block;margin:10px 0 4px;color:#166553;font-size:16px}
details{font-size:13px;margin-top:6px}.scope .actions{margin:9px 0;font-size:13px;gap:10px}
.task-list:focus-visible,.project-list:focus-visible{outline:2px solid #32967b;outline-offset:-2px}
@media(min-width:941px) and (min-height:610px){
 .automation{flex:1 1 0;min-height:0;display:flex;flex-direction:column}
 .intro{flex:none}
 .columns{flex:1 1 0;min-height:0;grid-template-rows:minmax(0,1fr)}
 .columns:has(.configuring){grid-template-columns:minmax(0,1fr) minmax(350px,36%)}
 .tasks{display:flex;flex-direction:column;align-self:stretch;min-height:0}
 .task-list{flex:1}
 .task-list,aside{min-height:0;overflow:auto;overscroll-behavior:contain}
 aside{grid-template-columns:minmax(0,1fr);grid-auto-rows:max-content;max-height:100%}
}
@media(max-width:1100px){
 .intro{gap:8px 12px}.views small{display:none}
}
@media(max-width:940px){
 .configuring{grid-row:1}.columns{grid-template-columns:minmax(0,1fr)}.box{padding:10px 8px}
 .automation:has(.configuring) .views{display:none}
 .tabs{gap:14px}.controls button{padding:5px 8px}
 aside{border-left:0;border-top:1px solid #dfe7e4}
}
@media(max-width:720px){
 .views{order:1;flex-basis:100%}.views input{width:100%}
 .tabs{font-size:13px;gap:12px}
 .controls{font-size:13px;margin:0}
 .intro{gap:6px}
}
</style>
