<script setup lang="ts">
import {computed,onMounted,onScopeDispose,ref,watch} from 'vue'
import {api} from '../api/client'
import {t} from '../i18n'
import {useWorkspace} from '../stores/workspace'
import {knownClient,pluginNames,type PluginClient} from '../pluginInstall'
import {agentScopeNames} from '../agentCredentialScopes'

const props=defineProps<{device:string}>()
const store=useWorkspace()
type Grant={client:PluginClient;user_code:string;status:'pending'|'approved'|'denied'|'expired'|'connected';expires_in:number;native_approval?:boolean;native_approval_fingerprint?:string}
const grant=ref<Grant>()
const projects=ref<string[]>(store.projectId?[store.projectId]:[])
const canPlatform=ref(false)
const viewer=computed(()=>store.user?.role==='viewer')
const allAccess=ref(false),canDecide=ref(false),canAuthor=ref(false),canClaim=ref(false)
const canDispatch=ref(false),canWork=ref(false),canReadWorkspace=ref(false)
const canCreate=ref(false),confirmed=ref(false),trustHttp=ref(false),canConfirmNatively=ref(false)
const localFingerprint=ref('')
const nativeHttp=location.protocol==='http:'
const site=location.origin
const http=location.protocol==='http:'&&!['127.0.0.1','localhost','[::1]'].includes(location.hostname)
const busy=ref(false),error=ref(''),remaining=ref(0)
const path='/plugin-pairing/'+encodeURIComponent(props.device)
const currentIds=computed(()=>new Set(store.projects.map(p=>p.id)))
const canUseTasks=computed(()=>!viewer.value&&currentIds.value.size>0)
const accountOnly=computed(()=>canPlatform.value&&!(allAccess.value&&canUseTasks.value&&grant.value?.client==='codex'))
const projectScope=computed(()=>accountOnly.value||canUseTasks.value&&(allAccess.value
  ? grant.value?.client==='codex' && currentIds.value.size>0
  : projects.value.length>0 && projects.value.length<=500 && projects.value.every(id=>currentIds.value.has(id))))
const selectedAll=computed(()=>projectScope.value&&projects.value.length===currentIds.value.size)
function toggleProjects(){
  projects.value=selectedAll.value?[]:[...currentIds.value]
}
watch(canWork,enabled=>{
  if(!enabled)canDecide.value=canAuthor.value=canClaim.value=false
},{flush:'sync'})
watch([projects,canPlatform,viewer,allAccess,canCreate,canDispatch,canReadWorkspace,canWork,canDecide,canAuthor,canClaim,canConfirmNatively,localFingerprint],
  ()=>{confirmed.value=false},{flush:'sync'})
const pending=computed(()=>grant.value?.status==='pending' && !busy.value && !error.value && remaining.value>0)
const fingerprint=computed(()=>localFingerprint.value.trim().toLowerCase().replace(/[\s-]/g,''))
const nativeMatched=computed(()=>accountOnly.value||!canConfirmNatively.value||!nativeHttp||
  /^[a-f0-9]{24}$/.test(fingerprint.value)&&fingerprint.value===grant.value?.native_approval_fingerprint)
const allowed=computed(()=>pending.value && projectScope.value && confirmed.value && (!http||trustHttp.value) && nativeMatched.value)
let poll:ReturnType<typeof setTimeout>,clock:ReturnType<typeof setTimeout>
let deadline=0
const controller=new AbortController()
onScopeDispose(()=>{controller.abort();clearTimeout(poll);clearTimeout(clock)})
function tick(){
  remaining.value=Math.max(0,Math.ceil((deadline-Date.now())/1000))
  if(!remaining.value){
    if(grant.value?.status==='pending')grant.value.status='expired'
  }else clock=setTimeout(tick,Math.min(1000,deadline-Date.now()))
}
function apply(next:Grant){
  if(controller.signal.aborted)return
  clearTimeout(clock)
  clearTimeout(poll)
  if(!['pending','approved','denied','expired','connected'].includes(next.status) ||
    (next.status!=='expired' && (!knownClient(next.client)||!next.user_code||!Number.isFinite(next.expires_in))))throw Error()
  if(grant.value && grant.value.user_code!==next.user_code)confirmed.value=false
  grant.value=next
  if(['pending','approved'].includes(next.status)){
    deadline=Date.now()+next.expires_in*1000
    tick()
    if(next.status==='approved')poll=setTimeout(inspect,3000)
  }
}
async function inspect(){
  if(busy.value||controller.signal.aborted)return
  busy.value=true
  error.value=''
  try{
    if(!/^[a-zA-Z0-9_-]{1,128}$/.test(props.device))throw Error()
    apply(await api(path,'GET',undefined,{signal:controller.signal}))
  }catch{error.value=t('无法核对配对状态，请重试或重新发起连接。')}
  finally{busy.value=false}
}
async function decide(action:'approve'|'deny'){
  if(!pending.value || Date.now()>=deadline || (action==='approve'&&!allowed.value))return
  busy.value=true
  clearTimeout(clock)
  const selection=accountOnly.value
    ? {all_projects:true,project_ids:[],can_create:false,can_dispatch:false,can_work:false}
    : allAccess.value
    ? {all_projects:true,project_ids:[],can_create:true,can_dispatch:true,can_work:true}
    : {project_ids:[...projects.value],can_create:canCreate.value,can_dispatch:canDispatch.value,can_work:canWork.value}
  const native=!accountOnly.value&&grant.value?.native_approval===true&&canConfirmNatively.value
  const codexWork=grant.value?.client==='codex' && selection.can_work
  const payload=action==='approve'?{
    ...selection,
    ...(canPlatform.value?{can_platform:true}:{}),
    ...(codexWork&&(allAccess.value||canAuthor.value)?{can_author:true}:{}),
    ...(codexWork&&(allAccess.value||canDecide.value)?{can_decide:true}:{}),
    ...(codexWork&&(allAccess.value||canClaim.value)?{can_claim:true}:{}),
    can_read_workspace:!accountOnly.value&&(allAccess.value||canReadWorkspace.value),
    can_confirm_natively:native,
    trust_http:http?trustHttp.value:native&&nativeHttp,
    ...(native&&nativeHttp?{native_approval_fingerprint:fingerprint.value}:{})}:{}
  try{
    const response=await api(path+'/'+action,'POST',payload)
    if(response.status!==(action==='approve'?'approved':'denied'))throw Error()
    apply({...grant.value!,status:response.status,expires_in:remaining.value})
  }catch(e){
    confirmed.value=false
    error.value=(e as Error).message||t('操作结果未知，请重新核对配对状态。')
  }finally{busy.value=false}
}
onMounted(inspect)
</script>
<template>
<section class="plugin-panel">
  <RouterLink to="/feature-01">{{t('返回插件与设备')}}</RouterLink>
  <p v-if="error" role="alert">{{ error }} <button type="button" @click="inspect">{{ t('重试') }}</button></p>
  <p v-else-if="!grant" role="status">{{ t('正在核对配对状态…') }}</p>
  <p v-else-if="grant.status==='expired'" role="alert">{{ t('配对已过期，请在客户端重新发起连接。') }}</p>
  <template v-else>
    <header>
      <h2>{{pluginNames[grant.client]}} · {{t('授权本机插件')}}</h2>
      <p>{{t('当前账号')}} · {{store.user?.name}}</p>
    </header>
    <div class="notice code-row">
      <strong>{{t('设备核对码')}}</strong>
      <code>{{ grant.user_code }}</code>
      <p v-if="grant.status==='pending'||grant.status==='approved'">{{ t('剩余 {n} 秒',{n:remaining}) }}</p>
    </div>
    <template v-if="grant.status==='pending'">
      <p role="alert">{{ t('核对码不一致或不是你发起的连接，请拒绝。') }}</p>
      <fieldset :disabled="busy">
        <div class="notice">
          <label><input type="checkbox" v-model="canPlatform"><strong>{{agentScopeNames['platform:account']}}</strong></label>
          <p v-if="canPlatform">{{t('插件可以按你的当前权限查看和修改平台数据，范围随账号变化。密码和验证码由本人填写。')}}</p>
        </div>
        <template v-if="!canPlatform&&!allAccess&&!viewer">
          <div class="project-heading">
            <h3>{{t('授权项目')}} · {{projects.length}} / {{store.projects.length}}</h3>
            <button v-if="currentIds.size>1&&currentIds.size<=500" type="button" @click="toggleProjects">
              {{selectedAll?t('清空选择'):t('全选当前项目')}}
            </button>
          </div>
          <div class="projects">
            <label v-for="project in store.projects" :key="project.id">
              <input type="checkbox" v-model="projects" :value="project.id"
                :disabled="projects.length>=500&&!projects.includes(project.id)">{{project.name}}
            </label>
            <p v-if="!store.projects.length">{{t('暂无可选项目，请联系项目负责人。')}}</p>
          </div>
          <p v-if="currentIds.size>500">{{t('一次最多选择 500 个项目。')}}</p>
          <h3>{{t('允许操作')}}</h3>
          <p>{{t('默认只读，仅限所选项目。插件不会自动领取任务。')}}</p>
          <div class="permissions">
            <label><input type="checkbox" v-model="canCreate">{{agentScopeNames['tasks:create']}}</label>
            <template v-if="grant.client!=='cursor'">
              <label><input type="checkbox" v-model="canReadWorkspace">{{agentScopeNames['workspace:read']}}</label>
              <label><input type="checkbox" v-model="canDispatch">{{agentScopeNames['tasks:dispatch']}}</label>
              <label><input type="checkbox" v-model="canWork">{{agentScopeNames['workbench:execute']}}</label>
            </template>
          </div>
          <p v-if="grant.client==='cursor'">{{t('Cursor 项目授权支持查询和新增草稿。')}}</p>
          <p v-if="canReadWorkspace">{{t('可查看项目排期、团队、虚拟办公室、报告、文档目录、实施状态、客户和 Git 分支。')}}</p>
          <p v-if="canDispatch">{{t('派发前需授权任务，并在目标设备上启用后台订阅。')}}</p>
          <template v-if="canWork">
            <p>{{t('领取后可读写任务文件、回报进度、送验和续期。每次领取有效期为 15 分钟。')}}</p>
            <template v-if="grant.client==='codex'">
              <h3>{{t('委托 Codex 直接操作')}}</h3>
              <p>{{t('勾选的操作无需逐项确认。自动接力需单独授权。')}}</p>
              <div class="permissions">
                <label><input type="checkbox" v-model="canClaim">{{agentScopeNames['workbench:claim']}}</label>
                <label><input type="checkbox" v-model="canAuthor">{{agentScopeNames['workbench:author']}}</label>
                <label><input type="checkbox" v-model="canDecide">{{agentScopeNames['workbench:decide']}}</label>
              </div>
            </template>
            <p v-if="canDecide">{{ t('未填写执行说明时，沿用原说明或根据任务要求生成。') }}</p>
            <p v-if="canClaim">{{t('仅限本人已允许 AI 执行的任务。Codex 可按指令领取并送验，无需逐项确认。')}}</p>
            <p v-else>{{t('每次领取任务前需本人确认。')}}</p>
          </template>
        </template>
        <div v-if="canUseTasks&&grant.client==='codex'" class="notice">
          <label><input type="checkbox" v-model="allAccess"><strong>{{t('委托 Codex 处理全部项目的任务')}}</strong></label>
          <p v-if="allAccess" role="alert">{{t('可直接建单、编辑、发布、派发、授权执行、领取、送验和验收，含以后加入的项目。')}}</p>
          <p v-if="allAccess">{{t('勾选的操作无需逐项确认。自动接力需单独授权。')}}</p>
        </div>
        <label v-if="!accountOnly&&grant.native_approval"><input type="checkbox" v-model="canConfirmNatively">{{t('允许使用此 Mac 的系统身份验证在 Codex 插件内确认操作。未委托直接操作的事项仍须逐次验证。')}}</label>
        <div v-if="!accountOnly&&grant.native_approval&&canConfirmNatively&&nativeHttp" class="notice">
          <p>{{ t('内网 HTTP 不加密。只在可信内网继续，把 Codex 显示的本机公钥指纹输入下方，不要从这个网页复制。') }}</p>
          <label>{{ t('Codex 显示的本机公钥指纹') }}<input v-model="localFingerprint" maxlength="40"
            spellcheck="false" autocomplete="off"></label>
        </div>
        <label v-if="http" role="alert"><input type="checkbox" v-model="trustHttp">{{ t('我信任当前内网站点 {site}，了解 HTTP 明文传输可能泄露凭证和任务内容。',{site}) }}</label>
        <p>{{viewer?t('有效期 90 天，可在「我的连接」断开。'):t('凭证有效期为 90 天，可在「在线 MCP」中吊销。')}}</p>
        <label><input type="checkbox" v-model="confirmed">{{ t('已核对设备与核对码，确认是我发起的连接。') }}</label>
      </fieldset>
      <button type="button" class="primary" :disabled="!allowed" @click="decide('approve')">{{canPlatform?t('授权本人账号'):allAccess?t('确认全部委托'):t('授权所选项目')}}</button>
      <button type="button" :disabled="!pending" @click="decide('deny')">{{ t('拒绝授权') }}</button>
    </template>
    <p v-else-if="grant.status==='approved'" role="status">{{ t('等待客户端连接…') }}</p>
    <p v-else-if="grant.status==='connected'" role="status">{{ t('已连接，可返回客户端。') }}</p>
    <p v-else role="status">{{ t('配对已拒绝，未发放凭证。') }}</p>
  </template>
</section>
</template>
<style scoped>
@import './pluginPanel.css';
code{display:block;font-size:26px;font-weight:650;letter-spacing:3px}
fieldset{min-width:0;padding:0;margin:14px 0;border:0}
header,.code-row,.project-heading,.permissions{display:flex;align-items:center;flex-wrap:wrap;gap:0 20px}
.project-heading{justify-content:space-between;margin:8px 0}
.project-heading h3,.project-heading button{margin:0}
.plugin-panel .code-row{margin:0 0 6px;padding:5px 0}
.plugin-panel h3{margin-top:10px}
.plugin-panel fieldset{margin:10px 0}
.projects{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(220px,100%),1fr));column-gap:16px;max-height:164px;overflow:auto;border:1px solid #dbe8e2;padding:4px 12px;border-radius:6px}
.notice{margin:10px 0;padding-top:4px}
label{min-width:0;display:flex;align-items:flex-start;gap:8px;margin:9px 0;cursor:pointer}
input{margin:4px 0 0;accent-color:#176955;flex:none}
button{margin:0 8px 6px 0}
</style>
