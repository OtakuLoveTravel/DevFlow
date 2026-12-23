<script setup lang="ts">
import {t,locale} from '../i18n'
import {dispatchLabel} from '../automation'
import {validCredential,executionCredential} from './subscriptionState'
import AgentCredentialPermissions from './AgentCredentialPermissions.vue'
import {agentScopes as scopes,agentScopeNames as scopeNames} from '../agentCredentialScopes'
import {useQuickKeywordPagination} from '../composables/useQuickFilters'
import QuickFilters from './QuickFilters.vue'
import OperationLogs from './OperationLogs.vue'
import BackupSettings from './BackupSettings.vue'
import AccountPanel from './AccountPanel.vue';import WorkspaceSettings from './WorkspaceSettings.vue';import ImportsPanel from './ImportsPanel.vue'
import {computed,onMounted,reactive,ref,watch} from 'vue';import {ElMessage,ElMessageBox} from 'element-plus';import {Plus,Refresh,CopyDocument,Connection} from '@element-plus/icons-vue';import {api,ApiError} from '../api/client';import {useWorkspace} from '../stores/workspace';import {type Row,nameOf,fmtDate,isManager,types,availableModelProviders} from '../domain'
const store=useWorkspace(),tab=ref('account'),loading=ref(false),saving=ref(false),config=reactive<Row>({providers:[],default_provider:'openai',default_model:'',timeout_seconds:60,max_concurrency:3,allowed_hosts:[],allow_sensitive:false,sensitive_grants:[]}),modelHosts=ref(''),mailAccounts=ref<Row[]>([]),notifications=ref<Row[]>([]),credentials=ref<Row[]>([]),mailDialog=ref(false),mailEdit=ref(''),mail=reactive<Row>({}),credentialDialog=ref(false),credential=reactive<Row>({}),token=ref(''),tokenDialog=ref(false),tokenName=ref(''),verificationToken=ref(''),notice=ref<Row|null>(null),routing=ref<Row|null>(null),routeForm=reactive({team_id:'',project_id:''}),routeError=ref('')
const {keyword:mailKeyword,quick:mailQuick,quickOptions:mailQuickOptions,filteredRows:filteredMailAccounts,page:mailPage,pageSize:mailSize,pagedRows:mailRows}=useQuickKeywordPagination(mailAccounts,row=>[row.name,row.email,row.smtp_host,(row.team_ids||[]).map((id:string)=>nameOf(store.teams,id)),row.status==='disabled'?t('已停用'):row.verified_at?t('已验证'):t('待验证')],()=>[{value:'verified',get label(){return t('已验证')},matches:(row:Row)=>row.status!=='disabled'&&!!row.verified_at},{value:'waiting',get label(){return t('待验证')},matches:(row:Row)=>row.status!=='disabled'&&!row.verified_at},{value:'disabled',get label(){return t('已停用')},matches:(row:Row)=>row.status==='disabled'}])
const {keyword:notificationKeyword,quick:notificationQuick,quickOptions:notificationQuickOptions,filteredRows:filteredNotifications,page:notificationPage,pageSize:notificationSize,pagedRows:notificationRows}=useQuickKeywordPagination(notifications,row=>[row.subject,row.recipient,row.to_email,row.recipients,row.error,dispatchLabel(row),({pending:t('待发送'),sent:t('已发送'),failed:t('发送失败'),uncertain:t('待核对'),preview:t('仅预览'),blocked:t('待处理')} as Row)[row.status]||row.status],()=>[{value:'pending',get label(){return t('待发送')},matches:(row:Row)=>['pending','retry','sending'].includes(row.status)},{value:'attention',get label(){return t('待处理')},matches:(row:Row)=>['failed','uncertain','needs_attention','blocked'].includes(row.status)},{value:'sent',get label(){return t('已发送')},matches:(row:Row)=>row.status==='sent'},{value:'preview',get label(){return t('仅预览')},matches:(row:Row)=>row.status==='preview'}])
const props=defineProps<{initialTab?:string;embedded?:boolean;issueFor?:{projectId:string}}>()
const emit=defineEmits(['issued','dismiss'])
watch([credentialDialog,tokenDialog],([creating,showing])=>{
 if(props.issueFor&&!creating&&!showing)emit('dismiss')
})
const canManageAllCredentials=computed(()=>!props.issueFor&&store.user?.role==='admin')
const suggestedProject=computed(()=>{
 if(props.issueFor?.projectId&&!credential.project_ids?.length){
   return store.projects.find(project=>project.id===props.issueFor?.projectId)
 }
})
const credentialAccess=computed(()=>{
 const join=locale.value==='en-US'?', ':'、'
 const actions=credential.scopes?.map((s:string)=>scopeNames[s]||s).join(join)||t('未选择权限')
 const tasks=credential.task_types?.map((key:string)=>types[key]||key).join(join)||t('全部任务类型')
 return [actions,tasks,credential.source_file_ids_text?.trim()&&t('已指定来源文件')].filter(Boolean).join(' · ')
})
const credentialMembers=computed(()=>canManageAllCredentials.value?store.users:store.users.filter(user=>user.id===store.user?.id))
const credentialNow=ref(Date.now())
const week=7*86400000
watch([credentials,credentialNow],([rows],_,cleanup)=>{
  const now=Date.now()
  let next=Infinity
  for(const row of rows){
    const expiry=Date.parse(row.expires_at)
    if(expiry>now)next=Math.min(next,expiry-week>now?expiry-week:expiry)
  }
  if(!Number.isFinite(next))return
  const timer=setTimeout(()=>{credentialNow.value=Date.now()},Math.min(2147483647,next-now))
  cleanup(()=>clearTimeout(timer))
})
const visibleCredentials=computed(()=>credentials.value.filter(row=>
  (canManageAllCredentials.value||row.user_id===store.user?.id)&&validCredential(row,Math.max(credentialNow.value,Date.now()))))
function credentialKind(row:Row){
  if(row.scopes?.includes('platform:account'))return t('按本人账号使用平台')
  if(executionCredential(row))return t('后台执行')
  if(row.scopes?.includes('workbench:execute')||row.id?.startsWith('pair_'))return t('对话插件')
  if(row.id?.startsWith('oauth_'))return 'OAuth'
  return t('自定义权限')
}
function credentialProjects(row:Row){return row.all_projects?t('全部项目（含后续新增）'):(row.project_ids||[]).map((id:string)=>nameOf(store.projects,id)).join('、')}
const {keyword:credentialKeyword,quick:credentialQuick,quickOptions:credentialQuickOptions,filteredRows:filteredCredentials,page:credentialPage,pageSize:credentialSize,pagedRows:credentialRows,tableSort:credentialSort,onSortChange:onCredentialSortChange}=useQuickKeywordPagination(
 visibleCredentials,row=>[row.name,row.user_name||nameOf(store.users,row.user_id),credentialKind(row),credentialProjects(row),
   (row.scopes||[]).map((scope:string)=>scopeNames[scope]||scope),!row.expires_at?t('永久有效'):fmtDate(row.expires_at)],()=>[
   ...(canManageAllCredentials.value?[{value:'mine',label:t('我的凭证'),matches:(row:Row)=>row.user_id===store.user?.id}]:[]),
   {value:'worker',label:t('后台执行'),matches:executionCredential},
   {value:'soon',label:t('7 天内到期'),matches:(row:Row)=>Date.parse(row.expires_at)<=Math.max(credentialNow.value,Date.now())+week},
   {value:'permanent',label:t('永久有效'),matches:(row:Row)=>!row.expires_at},
 ])
const viewer=computed(()=>store.user?.role==='viewer')
const managed=computed(()=>!viewer.value&&isManager(store.user!))
const connectionConfig=computed(()=>JSON.stringify({mcpServers:{'task-center':{type:'http',url:endpoint(),headers:{Authorization:t('Bearer <从安全存储读取密钥>')}}}},null,2))
const memberProviders=computed(()=>availableModelProviders(config))
async function loadModels(){const data=await api('/model-config');Object.assign(config,data);if(store.user?.role!=='admin')return;config.providers=(data.providers||[]).map((p:Row)=>({...p,models_text:(p.models||[]).join(', '),sensitive_project_ids:(data.sensitive_grants||[]).filter((g:Row)=>g.provider===p.name).map((g:Row)=>g.project_id)}));for(const name of ['openai','anthropic'])if(!config.providers.some((p:Row)=>p.name===name))config.providers.push({name,base_url:name==='openai'?'https://api.openai.com/v1':'https://api.anthropic.com',models:[],models_text:'',api_key_env:name==='openai'?'OPENAI_API_KEY':'ANTHROPIC_API_KEY',api_key_file:'',configured:false,sensitive_project_ids:[]});modelHosts.value=(config.allowed_hosts||[]).join(', ')}
async function requestVerification(){saving.value=true;try{const result=await api('/auth/email-verification/request','POST');ElMessage.success(result.verified?t('邮箱已验证'):t('验证邮件已发送，请查收邮箱'))}catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}}
async function confirmVerification(){saving.value=true;try{await api('/auth/email-verification/confirm','POST',{token:verificationToken.value});verificationToken.value='';await store.refresh();ElMessage.success(t('收件邮箱已验证'))}catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}}
async function load(){loading.value=true;try{if(tab.value==='models')await loadModels();else if(tab.value==='mail')mailAccounts.value=await api('/mail-accounts');else if(tab.value==='notifications')notifications.value=await api('/notifications');else if(tab.value==='mcp')credentials.value=await api('/agent-credentials');}catch(e){ElMessage.error((e as Error).message)}finally{loading.value=false}}
async function saveModels(){if(saving.value)return;saving.value=true;try{const payload={...config,providers:config.providers.map((p:Row)=>{const item:Row={...p,models:String(p.models_text||'').split(/[,，\n]/).map(x=>x.trim()).filter(Boolean)};delete item.models_text;delete item.sensitive_project_ids;return item}),sensitive_grants:config.providers.flatMap((p:Row)=>(p.sensitive_project_ids||[]).map((project_id:string)=>({project_id,provider:p.name}))),allowed_hosts:modelHosts.value.split(/[,，\n]/).map(x=>x.trim()).filter(Boolean)};await api('/model-config','PUT',payload);ElMessage.success(t('模型配置已保存，仅影响后续调用'));await loadModels()}catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}}
async function testModel(p:Row){if(saving.value)return;saving.value=true;try{const result=await api('/model-config/test','POST',{provider:p.name,model:p.models?.[0]||config.default_model});ElMessage.success(result.message||t('连接测试成功'))}catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}}
function openMail(row?:Row){mailDialog.value=true;mailEdit.value=row?.id||'';Object.keys(mail).forEach(k=>delete mail[k]);Object.assign(mail,{name:'',email:store.user?.email||'',smtp_host:'',smtp_port:587,security:'starttls',auth_type:'password',secret:'',secret_env:'',secret_file:'',team_ids:[],active:true,oauth_token_url:'',oauth_client_id:'',oauth_client_secret_env:'',allowed_hosts:[]},row?JSON.parse(JSON.stringify(row)):{});mail.secret='';mail.allowed_hosts_text=(row?.allowed_hosts||[]).join(', ')}
async function saveMail(){if(saving.value)return;if(!String(mail.email||'').includes('@')||!String(mail.smtp_host||'').trim()){ElMessage.warning(t('请填写有效发件邮箱和SMTP服务器'));return}saving.value=true;try{const payload:Row={...mail,allowed_hosts:String(mail.allowed_hosts_text||'').split(/[,，]/).map(x=>x.trim()).filter(Boolean)};delete payload.allowed_hosts_text;delete payload.id;if(store.user?.role!=='admin'){delete payload.secret_env;delete payload.secret_file;delete payload.oauth_client_secret_env}if(!payload.secret)delete payload.secret;await api('/mail-accounts'+(mailEdit.value?'/'+mailEdit.value:''),mailEdit.value?'PATCH':'POST',payload);mail.secret='';mailDialog.value=false;mailAccounts.value=await api('/mail-accounts');ElMessage.success(t('邮箱账号已保存，请发送本人测试邮件后设置路由'))}catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}}
async function testMail(row:Row){if(saving.value)return;saving.value=true;try{const result=await api(`/mail-accounts/${row.id}/test`,'POST');ElMessage.success(result.message||t('测试完成，请查收本人邮箱'));mailAccounts.value=await api('/mail-accounts')}catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}}
function openRoute(row:Row){if(saving.value)return;routing.value=row;routeForm.team_id='';routeForm.project_id='';routeError.value=''}
function closeRoute(){if(saving.value)return;routing.value=null;routeError.value=''}
function beforeCloseRoute(done:()=>void){if(saving.value)return;closeRoute();done()}
async function saveRoute(){
 if(!routing.value||saving.value)return
 const accountId=String(routing.value.id||''),teamId=String(routeForm.team_id||''),projectId=String(routeForm.project_id||'')
 if(!accountId||(!teamId&&!projectId)){ElMessage.warning(t('请选择团队或项目路由'));return}
 // The existing endpoint validates both selections before its single commit.
 const payload:Row={...(teamId?{set_default_team_id:teamId}:{}),...(projectId?{project_id:projectId}:{})}
 const savedLabel=teamId&&projectId?t('团队与项目路由'):teamId?t('团队路由'):t('项目路由')
 saving.value=true;routeError.value=''
 try{
  await api('/mail-accounts/'+accountId,'PATCH',payload)
  if(routing.value?.id===accountId)routing.value=null
  ElMessage.success(savedLabel+t('已保存'))
  try{await store.refresh()}catch{ElMessage.warning(t('路由已保存，但列表刷新失败，请手动刷新后核对'))}
 }catch(e){
  const rejected=e instanceof ApiError&&e.status>=400&&e.status<500
  const message=rejected?(teamId&&projectId?t('团队和项目路由均未保存：'):t('路由未保存：'))+(e as Error).message:t('保存结果未确认，请刷新核对团队和项目路由后再决定是否重试。')
  routeError.value=message;ElMessage.error(message)
 }finally{saving.value=false}
}
async function toggleMail(row:Row){try{await api('/mail-accounts/'+row.id,'PATCH',{status:row.status==='disabled'?'active':'disabled'});mailAccounts.value=await api('/mail-accounts')}catch(e){ElMessage.error((e as Error).message)}}
async function noticeAction(row:Row,action:string,sent?:boolean){try{await api(`/notifications/${row.id}/${action}`,'POST',action==='resolve'?{sent}:{});notifications.value=await api('/notifications');ElMessage.success(t('通知状态已更新'))}catch(e){ElMessage.error((e as Error).message)}}
const accountAccess=ref(false)
function openCredential(){accountAccess.value=false;credentialDialog.value=true;Object.keys(credential).forEach(k=>delete credential[k]);Object.assign(credential,{name:'',user_id:store.user?.id||'',project_ids:[],scopes:['tasks:read','tasks:claim','tasks:write','files:read','files:write','results:submit'],permanent:false,expires_in_days:7,task_types:[],source_file_ids_text:''})}
async function saveCredential(){
 if(saving.value)return
 const useAccount=accountAccess.value&&!props.issueFor&&!viewer.value&&credential.user_id===store.user?.id
 if(!String(credential.name||'').trim()||(!useAccount&&!credential.scopes?.length)){
  ElMessage.warning(t('请填写凭证名称并选择权限'))
  return
 }
 saving.value=true
 try{
  const payload:Row=useAccount
    ? {name:credential.name,user_id:store.user?.id,account_access:true,scopes:['platform:account'],
       project_ids:[],permanent:credential.permanent,expires_in_days:credential.expires_in_days}
    : {...credential,source_file_ids:String(credential.source_file_ids_text||'').split(/[,，\n]/).map(x=>x.trim()).filter(Boolean)}
  delete payload.source_file_ids_text
  if(!canManageAllCredentials.value)payload.user_id=store.user?.id
  if(payload.permanent)delete payload.expires_in_days
  const result=await api('/agent-credentials','POST',payload)
  token.value=result.token;tokenName.value=credential.name;credentialDialog.value=false;tokenDialog.value=true;if(props.issueFor){emit('issued');return}credentials.value=await api('/agent-credentials')}catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}}
async function revoke(row:Row){try{await ElMessageBox.confirm(t('吊销后，此 Agent 将立即失去访问权限。历史任务与系统操作日志保留。'),t('吊销 Agent 凭证'),{type:'warning',confirmButtonText:t('确认吊销'),cancelButtonText:t('取消')});await api('/agent-credentials/'+row.id,'DELETE');credentials.value=await api('/agent-credentials');ElMessage.success(t('凭证已吊销'))}catch(e){if(e!=='cancel'&&e!=='close')ElMessage.error((e as Error).message)}}
function canRotate(row:Row){
 return row.active&&validCredential(row)&&!row.scopes?.includes('platform:account')&&!row.scopes?.includes('workbench:execute')&&!row.id?.startsWith('oauth_')
}
async function rotate(row:Row){if(saving.value||!canRotate(row))return;saving.value=true;try{const result=await api('/agent-credentials/'+row.id+'/rotate','POST',{});token.value=result.token;tokenName.value=row.name;tokenDialog.value=true;credentials.value=await api('/agent-credentials')}catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}}
async function copy(value:string){try{await navigator.clipboard.writeText(value);ElMessage.success(t('已复制'))}catch{ElMessage.info(t('请手动选择并复制文本'))}}
function endpoint(){return window.location.origin+'/mcp'}
function selectPanel(value?:string){
 const available=viewer.value?['account']:['account','workspace','models','mcp',...(managed.value?['mail','notifications']:[]),...(store.user?.role==='admin'?['imports','operations','logs']:[])]
 tab.value=value&&available.includes(value)?value:'account'
}
selectPanel(props.initialTab)
watch(()=>props.initialTab,value=>selectPanel(value))
onMounted(()=>{
 if(!props.issueFor)return load()
 if(viewer.value)return
 openCredential()
})
</script>
<template><div v-if="!issueFor" class="panel settings-panel settings-workspace list-workspace"><el-tabs v-model="tab" @tab-change="load"><el-tab-pane :label="t('我的账号')" name="account"/><el-tab-pane v-if="!viewer" :label="t('个人工作区')" name="workspace"/><el-tab-pane v-if="store.user?.role==='admin'" :label="t('Excel 导入')" name="imports"/><el-tab-pane v-if="!viewer" :label="store.user?.role==='admin'?t('LLM 模型'):t('可用模型')" name="models"/><el-tab-pane v-if="managed" :label="t('发信账号')" name="mail"/><el-tab-pane v-if="managed" :label="t('通知队列')" name="notifications"/><el-tab-pane v-if="!viewer" :label="t('订阅凭证')" name="mcp"/><el-tab-pane v-if="store.user?.role==='admin'" :label="t('运行与备份')" name="operations"/><el-tab-pane v-if="store.user?.role==='admin'" :label="t('系统操作日志')" name="logs"/></el-tabs><div v-loading="loading" class="settings-content"><template v-if="tab==='account'"><AccountPanel/></template><template v-else-if="tab==='workspace'"><WorkspaceSettings><RouterLink v-if="!embedded" class="text-link" to="/automation">{{ t('查看任务订阅') }}</RouterLink></WorkspaceSettings></template><template v-else-if="tab==='imports'&&store.user?.role==='admin'"><ImportsPanel/></template>
<section v-else-if="tab==='models'&&store.user?.role!=='admin'" class="member-models">
 <p v-if="!loading&&!memberProviders.length" class="muted">{{t('暂无可用模型，请联系管理员配置。')}}</p>
 <div v-for="p in memberProviders" :key="p.name">
  <b>{{p.name==='openai'?'OpenAI':'Anthropic'}}</b>
  <span v-for="name in p.models" :key="name">{{name}}<el-tag v-if="p.name===config.default_provider&&name===config.default_model" size="small">{{t('默认')}}</el-tag></span>
 </div>
</section>
<template v-else-if="tab==='models'"><div class="section-toolbar"><div><h3>{{ t('多模型连接') }}</h3><p class="muted">{{ t('模型凭证只在服务端读取；配置变更不改写历史对话。') }}</p></div><el-button type="primary" :loading="saving" @click="saveModels">{{ t('保存配置') }}</el-button></div><el-form label-position="top"><div class="provider-grid"><section v-for="p in config.providers" :key="p.name" class="provider-card"><div class="section-toolbar"><h3>{{p.name==='openai'?'OpenAI':'Anthropic'}}</h3><el-tag :type="p.configured?'success':'info'" size="small">{{p.configured?t('密钥已配置'):t('尚未配置密钥')}}</el-tag></div><el-form-item v-if="p.name==='openai'" :label="t('API 协议')"><el-select filterable v-model="p.api_mode"><el-option label="Responses API" value="responses"/><el-option :label="t('Chat Completions（兼容网关）')" value="chat_completions"/></el-select></el-form-item><el-form-item :class="{'provider-wide':p.name!=='openai'}" :label="t('API 地址')"><el-input v-model="p.base_url"/></el-form-item><el-form-item class="provider-wide" :label="t('允许使用的模型（逗号分隔）')"><el-input v-model="p.models_text" :placeholder="t('填写服务商支持的模型名')"/></el-form-item><el-form-item :label="t('密钥环境变量名')"><el-input v-model="p.api_key_env" placeholder="OPENAI_API_KEY"/></el-form-item><el-form-item :label="t('密钥文件路径（可选）')"><el-input v-model="p.api_key_file" placeholder="/run/secrets/model_key"/></el-form-item><el-form-item class="provider-wide" :label="t('明确允许向此供应商发送敏感材料的项目')"><el-select filterable v-model="p.sensitive_project_ids" multiple clearable :placeholder="t('默认无项目获准')"><el-option v-for="project in store.projectOptions" :key="project.id" :label="project.name" :value="project.id"/></el-select></el-form-item><el-button :loading="saving" :icon="Connection" @click="testModel(p)">{{ t('测试已保存配置') }}</el-button></section></div><div class="form-grid three settings-form"><el-form-item :label="t('默认供应商')"><el-select filterable v-model="config.default_provider"><el-option label="OpenAI" value="openai"/><el-option label="Anthropic" value="anthropic"/></el-select></el-form-item><el-form-item :label="t('默认模型')"><el-input v-model="config.default_model"/></el-form-item><el-form-item :label="t('超时（秒）')"><el-input-number v-model="config.timeout_seconds" :min="5" :max="300"/></el-form-item><el-form-item :label="t('最大并发')"><el-input-number v-model="config.max_concurrency" :min="1" :max="4"/></el-form-item><el-form-item :label="t('供应商域名允许名单')"><el-input v-model="modelHosts" placeholder="api.openai.com, api.anthropic.com"/></el-form-item><el-form-item :label="t('敏感材料策略')"><el-checkbox v-model="config.allow_sensitive">{{ t('开启敏感材料外发（仍须项目与供应商授权）') }}</el-checkbox></el-form-item></div></el-form><el-alert :title="t('未配置或供应商不可用时，手工创建、派发、验收与导出仍可使用。不同供应商不会静默降级。')" type="info" :closable="false"/></template><template v-else-if="tab==='mail'"><div class="section-toolbar"><div><h3>{{ t('个人发信账号') }}</h3><p class="muted">{{ t('仅请求发信权限，不读取收件箱。无可用账号时保留通知预览。') }}</p></div><el-button :icon="Plus" type="primary" @click="openMail()">{{ t('添加邮箱') }}</el-button></div><div class="list-search-toolbar"><el-input v-model="mailKeyword" clearable :placeholder="t('搜索名称、邮箱、SMTP 或授权团队')" :aria-label="t('搜索名称、邮箱、SMTP 或授权团队')"/><span class="muted small">{{ t('匹配') }} {{filteredMailAccounts.length}} {{ t('条') }}</span><QuickFilters v-model="mailQuick" :options="mailQuickOptions" :label="t('邮箱快捷筛选')"/></div><div class="settings-list-table"><el-table :data="mailRows" :empty-text="!mailAccounts.length&&!mailKeyword.trim()?t('尚未添加邮箱，任务通知保留在队列中'):t('暂无匹配记录')" height="100%"><el-table-column :label="t('发件账号')" min-width="210"><template #default="{row}"><b>{{row.name||row.email}}</b><div class="muted small">{{row.email}}</div></template></el-table-column><el-table-column prop="smtp_host" label="SMTP" min-width="160"/><el-table-column :label="t('授权团队')"><template #default="{row}">{{(row.team_ids||[]).map((id:string)=>nameOf(store.teams,id)).join('、')||t('未指定')}}</template></el-table-column><el-table-column :label="t('状态')" width="120"><template #default="{row}"><el-tag :type="row.status==='disabled'?'danger':row.verified_at?'success':'warning'" size="small">{{row.status==='disabled'?t('已停用'):row.verified_at?t('已验证'):t('待验证')}}</el-tag></template></el-table-column><el-table-column :label="t('操作')" min-width="295"><template #default="{row}"><el-button text type="primary" @click="openMail(row)">{{ t('编辑') }}</el-button><el-button text :loading="saving" @click="testMail(row)">{{ t('测试本人邮箱') }}</el-button><el-button text :disabled="saving" @click="openRoute(row)">{{ t('设置路由') }}</el-button><el-button text type="danger" @click="toggleMail(row)">{{row.status==='disabled'?t('启用'):t('停用')}}</el-button></template></el-table-column></el-table></div><el-pagination class="list-footer" v-model:current-page="mailPage" v-model:page-size="mailSize" :total="filteredMailAccounts.length" :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next, jumper"/></template><template v-else-if="tab==='notifications'"><div class="section-toolbar"><div><h3>{{ t('通知与投递记录') }}</h3><p class="muted">{{ t('发送失败不会回滚工单；不确定是否已发送的记录需人工核对。') }}</p></div><el-button :icon="Refresh" @click="load">{{ t('刷新') }}</el-button></div><div class="list-search-toolbar"><el-input v-model="notificationKeyword" clearable :placeholder="t('搜索通知标题、收件人或状态')" :aria-label="t('搜索通知标题、收件人或状态')"/><span class="muted small">{{ t('匹配') }} {{filteredNotifications.length}} {{ t('条') }}</span><QuickFilters v-model="notificationQuick" :options="notificationQuickOptions" :label="t('通知快捷筛选')"/></div><div class="settings-list-table"><el-table :data="notificationRows" height="100%" :empty-text="t('暂无匹配记录')"><el-table-column prop="subject" :label="t('通知标题')" min-width="220"/><el-table-column :label="t('收件人')" min-width="180"><template #default="{row}">{{row.recipient||row.to_email||(row.recipients||[]).join(', ')}}</template></el-table-column><el-table-column :label="t('状态')" width="120"><template #default="{row}"><el-tag :type="row.status==='sent'?'success':row.status==='failed'||row.status==='uncertain'?'danger':'warning'" size="small">{{dispatchLabel(row)}}</el-tag></template></el-table-column><el-table-column prop="error" :label="t('最近错误')" min-width="160" show-overflow-tooltip/><el-table-column :label="t('操作')" width="240"><template #default="{row}"><el-button text type="primary" @click="notice=row">{{ t('预览') }}</el-button><el-button v-if="['failed','needs_attention','blocked','preview'].includes(row.status)" text @click="noticeAction(row,'retry')">{{ t('重试') }}</el-button><template v-if="row.status==='uncertain'"><el-button text @click="noticeAction(row,'resolve',true)">{{ t('确认已发送') }}</el-button><el-button text @click="noticeAction(row,'resolve',false)">{{ t('确认未发送') }}</el-button></template></template></el-table-column></el-table></div><el-pagination class="list-footer" v-model:current-page="notificationPage" v-model:page-size="notificationSize" :total="filteredNotifications.length" :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next, jumper"/></template>
<section v-else-if="tab==='mcp'" class="mcp-workspace">
 <header class="mcp-heading">
  <h3>{{t('订阅凭证')}}</h3>
  <div class="mcp-actions">
   <RouterLink v-if="!embedded" class="text-link" to="/automation">{{ t('查看任务订阅') }}</RouterLink>
   <el-button :loading="loading" @click="load">{{t('刷新')}}</el-button>
   <el-button type="primary" :icon="Plus" @click="openCredential">{{ t('创建凭证') }}</el-button>
  </div>
 </header>
 <details class="mcp-guide">
  <summary>{{t('手动接入 MCP')}}</summary>
  <div class="mcp-endpoint"><span>Streamable HTTP</span><code>{{endpoint()}}</code><el-button text :icon="CopyDocument" @click="copy(endpoint())">{{ t('复制') }}</el-button></div>
 </details>
 <p v-if="!loading&&!visibleCredentials.length" class="muted" role="status">{{t('暂无有效凭证')}}</p>
 <template v-if="visibleCredentials.length">
 <div class="mcp-filters">
  <el-input v-model="credentialKeyword" clearable :placeholder="t('搜索凭证、成员、项目或权限')" :aria-label="t('搜索凭证、成员、项目或权限')"/><span class="muted small">{{ t('匹配') }} {{filteredCredentials.length}} {{ t('条') }}</span>
  <QuickFilters v-model="credentialQuick" :options="credentialQuickOptions" :label="t('订阅凭证筛选')"/>
 </div>
 <div class="mcp-table">
  <el-table :data="credentialRows" :default-sort="credentialSort" @sort-change="onCredentialSortChange" height="100%" :empty-text="t('暂无匹配记录')">
   <el-table-column prop="name" :label="t('凭证名称')" min-width="150"/>
   <el-table-column :label="t('代表成员')" min-width="120"><template #default="{row}">{{row.user_name||nameOf(store.users,row.user_id)}}</template></el-table-column>
   <el-table-column :label="t('用途')" min-width="115"><template #default="{row}">{{credentialKind(row)}}</template></el-table-column>
   <el-table-column :label="t('授权范围')" min-width="230"><template #default="{row}">
     <details class="credential-scope">
       <summary>{{row.all_projects||row.project_ids?.length<=2?credentialProjects(row):t('{n} 个项目',{n:row.project_ids?.length||0})}}</summary>
       <p v-if="!row.all_projects&&row.project_ids?.length>2">{{credentialProjects(row)}}</p>
       <p v-if="row.task_types?.length">{{row.task_types.map((key:string)=>types[key]||key).join(' · ')}}</p>
       <p class="muted small">{{(row.scopes||[]).map((s:string)=>scopeNames[s]||s).join(' · ')}}</p>
     </details>
   </template></el-table-column>
   <el-table-column prop="expires_at" :label="t('到期时间')" sortable="custom" width="174"><template #default="{row}">{{row.permanent||!row.expires_at?t('永久有效'):fmtDate(row.expires_at)}}</template></el-table-column>
   <el-table-column :label="t('操作')" :width="locale==='en-US'?278:190"><template #default="{row}"><AgentCredentialPermissions v-if="!row.scopes?.includes('platform:account')" :credential="row" @updated="load"/><el-button text type="primary" v-if="canRotate(row)" @click="rotate(row)">{{ t('轮换密钥') }}</el-button><el-button text type="danger" :disabled="!row.active" @click="revoke(row)">{{ t('吊销') }}</el-button></template></el-table-column>
  </el-table>
 </div>
 <el-pagination v-if="filteredCredentials.length>10" class="list-footer" v-model:current-page="credentialPage" v-model:page-size="credentialSize" :total="filteredCredentials.length" :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next, jumper"/>
 </template>
</section>
<OperationLogs v-else-if="tab==='logs'&&store.user?.role==='admin'" :key="store.user.id"/>
<BackupSettings @logs="tab='logs'" v-else-if="tab==='operations'&&store.user?.role==='admin'" :key="store.user.id"/>
</div></div>
<el-dialog class="compact-editor-dialog" align-center v-model="mailDialog" :close-on-press-escape="!saving" :show-close="!saving" :title="mailEdit?t('编辑发信账号'):t('添加发信账号')" width="min(880px,96vw)" :close-on-click-modal="false"><el-form label-position="top" :disabled="saving" @submit.prevent="saveMail"><div class="form-grid"><el-form-item :label="t('显示名称')"><el-input v-model="mail.name"/></el-form-item><el-form-item :label="t('发件邮箱')"><el-input v-model="mail.email" type="email"/></el-form-item><el-form-item :label="t('SMTP 主机')"><el-input v-model="mail.smtp_host" placeholder="smtp.example.com"/></el-form-item><el-form-item :label="t('端口')"><el-input-number v-model="mail.smtp_port" :min="1" :max="65535"/></el-form-item><el-form-item :label="t('连接加密')"><el-select filterable v-model="mail.security"><el-option label="STARTTLS" value="starttls"/><el-option label="TLS" value="tls"/></el-select></el-form-item><el-form-item :label="t('认证方式')"><el-select filterable v-model="mail.auth_type"><el-option :label="t('授权码 / 应用密码')" value="password"/><el-option label="OAuth2" value="oauth2"/></el-select></el-form-item></div><el-form-item :label="t('授权团队')"><el-select filterable v-model="mail.team_ids" multiple><el-option v-for="t in store.teams" :key="t.id" :label="t.name" :value="t.id"/></el-select></el-form-item><el-form-item v-if="store.user?.role==='admin'" :label="t('凭证环境变量名')"><el-input v-model="mail.secret_env" :placeholder="t('推荐：SMTP_AUTH_CODE')"/></el-form-item><el-form-item v-if="store.user?.role==='admin'" :label="t('凭证文件路径')"><el-input v-model="mail.secret_file" :placeholder="t('可选：/run/secrets/smtp_code')"/></el-form-item><el-form-item :label="t('直接保存授权码（服务端加密，留空不改）')"><el-input v-model="mail.secret" type="password" show-password autocomplete="new-password" :placeholder="t('授权码，不是邮箱登录密码')"/></el-form-item><template v-if="mail.auth_type==='oauth2'"><el-form-item label="OAuth Token URL"><el-input v-model="mail.oauth_token_url"/></el-form-item><div class="form-grid"><el-form-item label="Client ID"><el-input v-model="mail.oauth_client_id"/></el-form-item><el-form-item v-if="store.user?.role==='admin'" :label="t('Client Secret 环境变量')"><el-input v-model="mail.oauth_client_secret_env"/></el-form-item></div></template><p class="muted small">{{ t('SMTP 主机须在服务端出口允许名单中；授权码经服务端加密保存。') }}</p><div class="dialog-actions"><el-button @click="mailDialog=false">{{ t('取消') }}</el-button><el-button native-type="submit" type="primary" :loading="saving">{{ t('保存账号') }}</el-button></div></el-form></el-dialog>
<el-dialog class="compact-editor-dialog" align-center :model-value="!!routing" :title="t('配置发信路由')" width="min(620px,96vw)" :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" :before-close="beforeCloseRoute" @close="closeRoute"><el-alert v-if="routeError" :title="routeError" type="error" :closable="false"/><el-form label-position="top" :disabled="saving" @submit.prevent="saveRoute"><p>{{routing?.email}}</p><div class="form-grid"><el-form-item :label="t('设为团队默认账号')"><el-select filterable v-model="routeForm.team_id" clearable><el-option v-for="t in store.teams" :key="t.id" :label="t.name" :value="t.id"/></el-select></el-form-item><el-form-item :label="t('指定项目发件账号')"><el-select filterable v-model="routeForm.project_id" clearable><el-option v-for="p in store.projectOptions" :key="p.id" :label="p.name" :value="p.id"/></el-select></el-form-item></div><p class="muted small">{{ t('所选团队与项目将一并保存；任一项校验失败，两项均不会修改。') }}</p><div class="dialog-actions"><el-button :disabled="saving" @click="closeRoute">{{ t('取消') }}</el-button><el-button native-type="submit" type="primary" :loading="saving" :disabled="saving">{{ t('保存路由') }}</el-button></div></el-form></el-dialog>
<el-dialog v-model="credentialDialog" :close-on-press-escape="!saving" :show-close="!saving"
  :title="issueFor?t('创建个人凭证 · {name}',{name:store.user?.name||nameOf(store.users,store.user?.id)}):t('创建凭证')"
  :width="issueFor?'min(660px,96vw)':'min(920px,96vw)'" class="compact-editor-dialog" align-center :close-on-click-modal="false">
  <el-form label-position="top" :disabled="saving" @submit.prevent="saveCredential">
    <div :class="{'form-grid':!issueFor}">
      <el-form-item :label="t('凭证名称')">
        <el-input v-model="credential.name" :placeholder="t('例如：办公电脑')"/>
      </el-form-item>
      <el-form-item v-if="!issueFor" :label="t('代表成员')">
        <el-select v-model="credential.user_id" filterable :disabled="!canManageAllCredentials" @change="accountAccess=false">
          <el-option v-for="u in credentialMembers" :key="u.id" :label="u.name" :value="u.id"/>
        </el-select>
      </el-form-item>
    </div>
    <template v-if="!issueFor&&credential.user_id===store.user?.id">
      <el-checkbox v-model="accountAccess">{{scopeNames['platform:account']}}</el-checkbox>
      <p v-if="accountAccess" class="muted">{{t('插件可以按你的当前权限查看和修改平台数据，范围随账号变化。密码和验证码由本人填写。')}}</p>
    </template>
    <el-form-item v-if="!accountAccess" :label="t('授权项目')">
      <el-select filterable v-model="credential.project_ids" multiple clearable
        :placeholder="issueFor?t('全部项目（含后续新增）'):t('留空授权代表成员的全部项目，包括后续新增的可用项目')">
        <el-option v-for="p in store.projectOptions" :key="p.id" :label="p.name" :value="p.id"/>
      </el-select>
      <div v-if="issueFor" class="credential-projects">
        <span>{{credential.project_ids?.length?t('只授权所选项目。'):t('留空会授权你当前和以后有权访问的全部项目。')}}</span>
        <button v-if="suggestedProject" type="button" :disabled="saving" @click="credential.project_ids=[suggestedProject.id]">
          {{t('只选「{name}」',{name:suggestedProject.name})}}
        </button>
      </div>
    </el-form-item>
    <component v-if="!accountAccess" :is="issueFor?'details':'div'" class="credential-options">
      <summary v-if="issueFor">{{t('权限与任务类型')}}<span>{{credentialAccess}}</span></summary>
      <el-form-item :label="t('允许操作')">
        <el-checkbox-group v-model="credential.scopes">
          <el-checkbox v-for="s in scopes" :key="s" :value="s">{{scopeNames[s]}}</el-checkbox>
        </el-checkbox-group>
      </el-form-item>
      <el-form-item :label="t('允许任务类型（留空表示全部）')">
        <el-select filterable v-model="credential.task_types" multiple>
          <el-option v-for="(label,value) in types" :key="value" :label="label" :value="value"/>
        </el-select>
      </el-form-item>
      <el-form-item :label="t('明确授权读取的来源文件 ID（逗号分隔）')">
        <el-input v-model="credential.source_file_ids_text" :placeholder="t('仅规划类 Agent 需要；不会向普通成员分享来源')"/>
      </el-form-item>
    </component>
    <div class="form-grid">
      <el-form-item :label="t('有效期')">
        <el-checkbox v-model="credential.permanent">{{ t('永久有效') }}</el-checkbox>
      </el-form-item>
      <el-form-item v-if="!credential.permanent" :label="t('有效期（天）')">
        <el-input-number v-model="credential.expires_in_days" :min="1" :max="90"/>
      </el-form-item>
    </div>
    <p class="muted small">{{ t('停用网页登录后，已授权的令牌仍可使用。可随时吊销令牌，撤回项目权限会立即生效，执行租约仍按时到期。') }}</p>
    <div class="dialog-actions">
      <el-button @click="credentialDialog=false">{{ t('取消') }}</el-button>
      <el-button native-type="submit" type="primary" :loading="saving">{{ t('创建凭证') }}</el-button>
    </div>
  </el-form>
</el-dialog>
<el-dialog v-model="tokenDialog" :title="tokenName+t(' · 一次性密钥')" width="min(880px,96vw)" :close-on-click-modal="false" @closed="token=''">
  <el-alert :title="t('密钥仅在此显示一次，请妥善保存。关闭后无法再次查看，可重新轮换。')" type="warning" :closable="false"/>
  <el-input :model-value="token" type="textarea" readonly :rows="3" class="spaced-input"/>
  <el-button type="primary" :icon="CopyDocument" @click="copy(token)">{{ t('复制密钥') }}</el-button>
  <p v-if="issueFor">{{t('将密钥保存到仓库外、仅本人可读的本机文件。订阅时只提供文件路径，不要把密钥发到对话里。')}}</p>
  <template v-else>
    <h4>{{ t('连接配置示例') }}</h4>
    <pre class="connection-code">{{connectionConfig}}</pre>
    <p class="muted small">{{ t('将密钥放入客户端安全配置，不提交到代码仓库。') }}</p>
  </template>
</el-dialog>
<el-dialog :model-value="!!notice" :title="t('通知预览')" width="min(900px,96vw)" @close="notice=null"><h3>{{notice?.subject}}</h3><p class="muted">{{ t('收件人：') }}{{notice?.recipient||notice?.to_email}}</p><pre class="file-preview">{{notice?.body||notice?.content||notice?.text||JSON.stringify(notice,null,2)}}</pre></el-dialog></template>

<style scoped>
.member-models>div,.member-models span{display:flex;align-items:center;flex-wrap:wrap;gap:8px 18px}
.member-models>div{padding:12px 0;border-bottom:1px solid var(--line-color);font-size:14px}
.member-models span{gap:6px;overflow-wrap:anywhere}
.credential-projects{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:baseline;line-height:1.6;margin-top:6px;font-size:13px;color:#674920}
.credential-projects button,.credential-options summary{font:inherit;cursor:pointer;color:#166553}
.credential-projects button{border:0;background:none;padding:0;text-align:left;overflow-wrap:anywhere}
.credential-projects button:hover{text-decoration:underline}
.credential-options summary{margin-bottom:14px;font-weight:600;line-height:1.6}
.credential-options summary span{display:block;color:#455b52;font-weight:400;font-size:13px;margin-top:4px}
.credential-options[open] summary span{display:none}
.settings-panel > .el-tabs :deep(.el-tabs__item){padding-inline:12px}
.settings-panel > .el-tabs :deep(.el-tabs__item:nth-child(2)){padding-left:0}
.settings-content{display:flex;flex-direction:column;flex:1;min-height:0;overflow:auto;gap:8px}
.list-search-toolbar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;flex-shrink:0}.list-search-toolbar .el-input{flex:1 1 240px;max-width:380px}.list-search-toolbar span{white-space:nowrap}.list-footer{flex-shrink:0}
@media screen and (min-width:1280px){
 .provider-card{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));column-gap:12px;align-content:start}
 .provider-card>.section-toolbar,.provider-card>.provider-wide,.provider-card>.el-button{grid-column:1/-1}
 .provider-card>.el-button{justify-self:start}
}
.mcp-workspace{display:flex;flex-direction:column;flex:1 0 auto;min-height:0;gap:10px}
.mcp-workspace>*{flex-shrink:0}
.mcp-heading,.mcp-actions,.mcp-filters{display:flex;align-items:center;flex-wrap:wrap;gap:8px 14px}
.credential-scope summary{cursor:pointer;color:#166553}
.credential-scope p{margin:6px 0}
.mcp-heading{justify-content:space-between}
.mcp-heading h3{margin:0;font-size:15px}
.mcp-heading p{margin:3px 0 0;font-size:12px}
.mcp-actions .text-link{font-size:12px}
.mcp-endpoint{flex:1 1 auto;min-width:0;display:flex;align-items:center;gap:10px}
.mcp-endpoint>span{font-size:11px;color:#506e61;letter-spacing:0}
.mcp-endpoint code{font-size:12px;color:#205d47;overflow-wrap:anywhere}
.mcp-endpoint .el-button{margin-left:0}
.mcp-guide{flex:none;color:#246c59;font-size:12px;overflow-wrap:anywhere}
.mcp-guide summary{cursor:pointer;width:fit-content;line-height:26px}
.mcp-workspace .el-alert{margin:0;padding:5px 10px;height:auto}
.mcp-workspace :deep(.el-alert__title){line-height:18px;font-size:12px}
.mcp-filters .el-input{width:min(340px,100%)}
.mcp-filters .quick-filters{padding:0;max-width:100%;flex-wrap:wrap}
.mcp-table{flex:1 0 220px;min-height:220px;position:relative}
.mcp-table>.el-table{position:absolute;inset:0}
.mcp-table :deep(td.el-table__cell){padding:5px 0}
.mcp-table :deep(.cell .el-button.is-text){padding-inline:6px;margin:0}
.mcp-table :deep(.cell .muted){line-height:1.4}
.mcp-workspace .list-footer{margin:0;padding:4px 0 0;border-top:1px solid #edf0e8}
@media(max-width:760px){
 .mcp-workspace .list-footer{width:100%;flex-wrap:wrap;row-gap:4px}
 .mcp-workspace :deep(.el-pagination__jump){display:none}
 .mcp-filters .quick-filters{width:100%;white-space:normal}
 .mcp-actions{width:100%;justify-content:space-between}
 .mcp-endpoint{flex-wrap:wrap;gap:4px 8px}
 .mcp-endpoint code{flex:1 1 160px}
 .mcp-filters .el-input{flex:1 1 190px}
}
</style>
