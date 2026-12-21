<script setup lang="ts">
import {computed,onMounted,onScopeDispose,ref} from 'vue'
import {api} from '../api/client'
import {t} from '../i18n'
import {useWorkspace} from '../stores/workspace'
import {knownClient,pluginNames,type PluginClient} from '../pluginInstall'

const props=defineProps<{device:string}>()
const store=useWorkspace()
type Grant={client:PluginClient;user_code:string;status:'pending'|'approved'|'denied'|'expired'|'connected';expires_in:number;native_approval?:boolean;native_approval_fingerprint?:string}
const grant=ref<Grant>()
const projects=ref<string[]>(store.projectId?[store.projectId]:[])
const allAccess=ref(false),canDecide=ref(false),canAuthor=ref(false),canClaim=ref(false)
const canDispatch=ref(false),canWork=ref(false),canReadWorkspace=ref(false)
const canCreate=ref(false),confirmed=ref(false),trustHttp=ref(false),canConfirmNatively=ref(false)
const localFingerprint=ref('')
const nativeHttp=location.protocol==='http:'
const site=location.origin
const http=location.protocol==='http:'&&!['127.0.0.1','localhost','[::1]'].includes(location.hostname)
const busy=ref(false),error=ref(''),remaining=ref(0)
const path='/plugin-pairing/'+encodeURIComponent(props.device)
const projectScope=computed(()=>allAccess.value ? grant.value?.client==='codex' && store.projects.length>0 : projects.value.length>0 && projects.value.every(id=>store.projects.some(p=>p.id===id)))
const pending=computed(()=>grant.value?.status==='pending' && !busy.value && !error.value && remaining.value>0)
const fingerprint=computed(()=>localFingerprint.value.trim().toLowerCase().replace(/[\s-]/g,''))
const nativeMatched=computed(()=>!canConfirmNatively.value||!nativeHttp||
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
  const selection=allAccess.value
    ? {all_projects:true,project_ids:[],can_create:true,can_dispatch:true,can_work:true}
    : {project_ids:[...projects.value],can_create:canCreate.value,can_dispatch:canDispatch.value,can_work:canWork.value}
  const native=grant.value?.native_approval===true&&canConfirmNatively.value
  const codexWork=grant.value?.client==='codex' && selection.can_work
  const payload=action==='approve'?{
    ...selection,
    ...(codexWork&&(allAccess.value||canAuthor.value)?{can_author:true}:{}),
    ...(codexWork&&(allAccess.value||canDecide.value)?{can_decide:true}:{}),
    ...(codexWork&&(allAccess.value||canClaim.value)?{can_claim:true}:{}),
    can_read_workspace:allAccess.value||canReadWorkspace.value,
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
  <RouterLink to="/automation">{{ t('返回智能订阅') }}</RouterLink>
  <h2>{{ t('授权本机插件') }}</h2>
  <p>{{ t('当前账号') }} · {{ store.user?.name }}</p>
  <p v-if="error" role="alert">{{ error }} <button type="button" @click="inspect">{{ t('重试') }}</button></p>
  <p v-else-if="!grant" role="status">{{ t('正在核对配对状态…') }}</p>
  <p v-else-if="grant.status==='expired'" role="alert">{{ t('配对已过期，请在客户端重新发起连接。') }}</p>
  <template v-else>
    <div class="notice">
      <strong>{{ pluginNames[grant.client] }} · {{ t('设备核对码') }}</strong>
      <p v-if="grant.client==='cursor'">{{ t('试验版 · 本地 MCP。仅支持查询与可选的草稿创建。宿主兼容性待验证，无法显示卡片时请打开网页工作台。') }}</p>
      <code>{{ grant.user_code }}</code>
      <p v-if="grant.status==='pending'||grant.status==='approved'">{{ t('剩余 {n} 秒',{n:remaining}) }}</p>
    </div>
    <template v-if="grant.status==='pending'">
      <p role="alert">{{ t('仅授权刚刚由本人发起的设备。核对码不一致或来源不明时，请拒绝。') }}</p>
      <h3>{{ t('允许读取的项目（至少一项）') }}</h3>
      <p>{{ t('仅可读取所选项目内本人获准查看的任务。凭证有效期为 90 天，可在在线 MCP 中吊销。') }}</p>
      <fieldset :disabled="busy">
        <template v-if="grant.client==='codex'">
          <label><input type="checkbox" v-model="allAccess" @change="confirmed=false"><strong>{{ t('全选（全部可委托权限、当前及未来项目）') }}</strong></label>
          <p v-if="allAccess">{{ t('允许读取工作区、建单、编辑、发布、派发、确认 AI 执行、直接领取、批量送验和验收。涵盖以后加入的项目，失去项目权限后立即停止访问。') }}</p>
        </template>
        <div v-if="!allAccess" class="projects">
          <label v-for="project in store.projects" :key="project.id">
            <input type="checkbox" v-model="projects" :value="project.id">{{ project.name }}
          </label>
          <p v-if="!store.projects.length">{{ t('暂无可选项目，请联系项目负责人。') }}</p>
        </div>
        <template v-if="!allAccess">
        <label><input type="checkbox" v-model="canCreate">{{ t('同时允许创建任务草稿（可选）') }}</label>
        <label v-if="grant.client!=='cursor'"><input type="checkbox" v-model="canDispatch">{{ t('允许派发到已授权设备（可选）。仍需本人确认任务 AI 授权，并启用本机执行订阅。') }}</label>
        <label v-if="grant.client!=='cursor'"><input type="checkbox" v-model="canWork" @change="canDecide=false;canAuthor=false;canClaim=false;confirmed=false">{{ t('允许在此对话处理任务（可选）') }}</label>
        </template>
        <label v-if="grant.client==='codex'&&(allAccess||canWork)">
          <input type="checkbox" :checked="allAccess||canAuthor" :disabled="allAccess" @change="canAuthor=!canAuthor;confirmed=false">
          {{ t('允许 Codex 直接发布草稿和修改任务（可选）。仅限本人有权管理的任务，无需逐次确认。') }}
        </label>
        <label v-if="grant.client==='codex'&&(allAccess||canWork)">
          <input type="checkbox" :checked="allAccess||canDecide" :disabled="allAccess" @change="canDecide=!canDecide;confirmed=false">
          {{ t('允许 Codex 直接验收和确认 AI 执行，无需逐次点击或输入。仅限本人有权操作的任务，未提供执行说明时沿用已有说明或按任务要求生成。') }}
        </label>
        <label v-if="grant.client!=='cursor'"><input type="checkbox" :checked="allAccess||canReadWorkspace" :disabled="allAccess" @change="canReadWorkspace=!canReadWorkspace;confirmed=false">{{ t('允许读取工作区摘要（可选）：项目、甘特排期、团队与虚拟办公室、团队报告、文档目录、实施状态、客户和 Git 分支。仅限本人和所选项目权限，不授权修改。') }}</label>
        <template v-if="(allAccess||canWork)&&grant.client==='codex'">
          <label><input type="checkbox" :checked="allAccess||canClaim" :disabled="allAccess" @change="canClaim=!canClaim;confirmed=false">
            <span><strong>{{t('直接领取和批量送验')}}</strong> · {{t('仅限本人已允许 AI 执行的任务。Codex 可按指令领取并送验，无需逐项确认。')}}</span>
          </label>
          <p>{{t('未勾选时，领取任务仍需逐次确认。自动接力需另行授权，不会开启后台调度。')}}</p>
        </template>
        <p v-else-if="canWork">{{ t('仅限本人已授权 AI 执行的任务。每次开始前须在网页确认，插件获得该任务 15 分钟租约，可在对话中读取任务文件、上传产出、回报进度、送验、续期或释放。不会开启后台调度。') }}</p>
        <label v-if="grant.native_approval"><input type="checkbox" v-model="canConfirmNatively" @change="confirmed=false">{{ t('允许使用此 Mac 的系统身份验证在 Codex 插件内确认操作。未委托直接操作的事项仍须逐次验证。') }}</label>
        <div v-if="grant.native_approval&&canConfirmNatively&&nativeHttp" class="notice">
          <p>{{ t('内网 HTTP 不加密。只在可信内网继续，把 Codex 显示的本机公钥指纹输入下方，不要从这个网页复制。') }}</p>
          <label>{{ t('Codex 显示的本机公钥指纹') }}<input v-model="localFingerprint" maxlength="40"
            spellcheck="false" autocomplete="off" @input="confirmed=false"></label>
        </div>
        <label v-if="http" role="alert"><input type="checkbox" v-model="trustHttp">{{ t('我信任当前内网站点 {site}，了解 HTTP 明文传输可能泄露凭证和任务内容。',{site}) }}</label>
        <label><input type="checkbox" v-model="confirmed">{{ t('已核对设备与核对码，确认是我发起的连接。') }}</label>
      </fieldset>
      <button type="button" class="primary" :disabled="!allowed" @click="decide('approve')">{{ allAccess?t('授权已选功能和全部项目'):t('授权所选项目') }}</button>
      <button type="button" :disabled="!pending" @click="decide('deny')">{{ t('拒绝授权') }}</button>
    </template>
    <p v-else-if="grant.status==='approved'" role="status">{{ t('已授权，正在等待本机插件领取凭证。请保持客户端运行。') }}</p>
    <p v-else-if="grant.status==='connected'" role="status">{{ t('本机插件已领取凭证。请返回客户端查询任务，确认连接是否正常。') }}</p>
    <p v-else role="status">{{ t('配对已拒绝，未发放凭证。') }}</p>
  </template>
</section>
</template>
<style scoped>
@import './pluginPanel.css';
code{display:block;font-size:26px;font-weight:650;letter-spacing:3px}
fieldset{min-width:0;padding:0;margin:14px 0;border:0}
.projects{max-height:170px;overflow:auto;border:1px solid #dbe8e2;padding:5px 12px;border-radius:2px}
label{display:flex;align-items:flex-start;gap:8px;margin:9px 0;cursor:pointer}
input{margin:4px 0 0;accent-color:#176955;flex:none}
button{margin:0 8px 6px 0}
</style>
