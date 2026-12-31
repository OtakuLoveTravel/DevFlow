<script setup lang="ts">
import {locale,t} from './i18n'
import {api} from './api/client'
import {desktop,syncDesktopLanguage,hasUnsavedDraft} from './desktop'
import DevFlowMark from './components/DevFlowMark.vue'
import DeliveryRecovery from './components/DeliveryRecovery.vue'
import ProjectScopeFields from './components/ProjectScopeFields.vue'
import {useNarrowScreen} from './composables/useNarrowScreen'
import LanguageSwitch from './components/LanguageSwitch.vue'
import MobileInstall from './components/MobileInstall.vue'
import {computed,defineAsyncComponent,onBeforeUnmount,onMounted,provide,ref,watch} from 'vue'
import {listenForChange,modeFor,retirePage} from './workspaceBoundary'
import {useRoute,useRouter} from 'vue-router'
import {ElMessage} from 'element-plus'
import {Grid,List,User,Calendar,DataAnalysis,ChatDotRound,Setting,SwitchButton,Plus,Connection,Loading,Menu,Close,OfficeBuilding,Share,Operation,Monitor,Document} from '@element-plus/icons-vue'
import {useWorkspace} from './stores/workspace'
import {useAssistantLauncher} from './composables/useAssistantLauncher'
import {isManager,canCreateTasks,today} from './domain'
import {workspaceSection} from './workspaceNavigation'
const Feature01=defineAsyncComponent(()=>import('./components/Feature01.vue'))
const Feature02=defineAsyncComponent(()=>import('./components/Feature02.vue'))
const Feature03=defineAsyncComponent(()=>import('./components/Feature03.vue'))
const Feature05=defineAsyncComponent(()=>import('./components/Feature05.vue'))
const Feature06=defineAsyncComponent(()=>import('./components/Feature06.vue'))
const VirtualOffice=defineAsyncComponent(()=>import('./components/VirtualOffice.vue'))
const Dashboard=defineAsyncComponent(()=>import('./components/Dashboard.vue'))
const FirstProject=defineAsyncComponent(()=>import('./components/FirstProject.vue'))
const OpcWorkspace=defineAsyncComponent(()=>import('./components/OpcWorkspace.vue'))
const TasksPanel=defineAsyncComponent(()=>import('./components/TasksPanel.vue'))
const SettingsPanel=defineAsyncComponent(()=>import('./components/SettingsPanel.vue'))
const PlatformReview=defineAsyncComponent(()=>import('./components/PlatformReview.vue'))
const PluginPairing=defineAsyncComponent(()=>import('./components/PluginPairing.vue'))
const PluginInstall=defineAsyncComponent(()=>import('./components/PluginInstall.vue'))
const IntentConfirmation=defineAsyncComponent(()=>import('./components/IntentConfirmation.vue'))
const AutomationPanel=defineAsyncComponent(()=>import('./components/AutomationPanel.vue'))
const DeploymentsPanel=defineAsyncComponent(()=>import('./components/DeploymentsPanel.vue'))
const CustomersPanel=defineAsyncComponent(()=>import('./components/CustomersPanel.vue'))
const DocumentsPanel=defineAsyncComponent(()=>import('./components/DocumentsPanel.vue'))
const TimelinePanel=defineAsyncComponent(()=>import('./components/TimelinePanel.vue'))
const ReportsPanel=defineAsyncComponent(()=>import('./components/ReportsPanel.vue'))
const LeavePanel=defineAsyncComponent(()=>import('./components/LeavePanel.vue'))
const OrganizationPanel=defineAsyncComponent(()=>import('./components/OrganizationPanel.vue'))
const AssistantPanel=defineAsyncComponent(()=>import('./components/AssistantPanel.vue'))
const store=useWorkspace(),route=useRoute(),router=useRouter()
watch(locale,syncDesktopLanguage,{immediate:true})
const QuickCaptureHost=defineAsyncComponent(()=>import('./components/QuickCaptureHost.vue'))
const quickHost=ref<InstanceType<typeof QuickCaptureHost>>()
const DesktopHome=defineAsyncComponent(()=>import('./components/DesktopHome.vue'))
const DesktopRelay=defineAsyncComponent(()=>import('./components/DesktopRelay.vue'))
const {assistantOpen,assistantVisited,openAssistant,closeAssistant}=useAssistantLauncher(()=>store.user,()=>route.path,path=>router.replace(path))
const loginForm=ref({identifier:'',password:''}),logging=ref(false),createKey=ref(0)
const demoEnabled=ref(false)
const demoReviewer=computed(()=>demoEnabled.value&&store.user?.id==='admin')
const demoTask='/tasks/demo-task-2'
const demoReview={path:demoTask,query:{delivery:'demo-delivery-filter-v2'}}
provide('devflow.calendar',store)
provide('devflow.assignmentLabel',store.assignmentLabel)
provide('devflow.reviewerDemo',demoReviewer)
const demoText=(zh:string,en:string)=>locale.value==='en-US'?en:zh
async function enterDemo(){
 if(logging.value||!demoEnabled.value)return
 logging.value=true
 try{await store.login('admin@example.local','Admin123!');await router.replace(demoReview)}
 catch(e){ElMessage.error((e as Error).message)}
 finally{logging.value=false}
}
const menu=ref(false)
const groups=computed(()=>[
 {title:t('工作'),items:[
  {path:'/',label:t('工作总览'),icon:Grid},{path:'/mine',label:t('我的任务'),icon:User},
  {path:'/tasks',label:t('任务中心'),icon:List},{path:'/timeline',label:t('计划与甘特'),icon:Calendar}]},
 {title:t('协作'),items:[
  {path:'/office',label:t('虚拟办公室'),icon:OfficeBuilding},
  {path:'/leave',label:t('团队休假'),icon:Calendar},
  {path:'/organization',label:t('团队与项目'),icon:Connection,restricted:true},
  {path:'/documents',label:t('文档管理'),icon:Document},
  {path:'/reports',label:t('报告中心'),icon:DataAnalysis},store.user?.role==='viewer'
   ?{path:'/feature-01',label:t('连接插件'),icon:Connection}
   :{path:'/automation',label:t('插件与订阅'),icon:Operation}]},
 {title:t('管理'),items:[
  {path:'/deployments',label:t('实施管理'),icon:Monitor},
  {path:'/customers',label:t('客户档案'),icon:OfficeBuilding,restricted:true},
  {path:'/branches',label:t('Git 分支'),icon:Share,restricted:true},
  {path:'/settings',label:t('系统设置'),icon:Setting}]}])
const viewer=computed(()=>store.user?.role==='viewer')
const showOpc=computed(()=>!viewer.value&&store.user?.opc_available===true)
const firstProject=computed(()=>store.ready&&store.user?.role==='admin'&&!store.user.agent_id&&!store.user.delegated_by&&!store.projects.length)
// 普通成员从登录首页或「我的任务」进入今日计划。保留具体页面的深链接和管理入口。
const startWithPlan=computed(()=>store.mode==='team'&&!desktop&&!viewer.value&&!!store.user&&!isManager(store.user))
watch(()=>store.ready&&!store.user?.must_change_password&&store.user?.id,id=>{
 if(!id||!startWithPlan.value||route.fullPath!=='/')return
 void router.replace('/feature-02')
},{flush:'post'})
const visibleGroups=computed(()=>groups.value.map(group=>({...group,items:group.items.filter(item=>
 viewer.value?item.path!=='/automation':!('restricted' in item)||isManager(store.user!)
)})))
const nav=computed(()=>visibleGroups.value.flatMap(group=>group.items))
const activePath=computed(()=>route.path==='/assistant'?'/':route.path.startsWith('/tasks/')?'/tasks':route.path)
const section=computed(()=>workspaceSection(activePath.value,!!route.query.project,viewer.value))
const current=computed(()=>nav.value.find(n=>n.path===section.value.parent))
const platformReview=computed(()=>route.path.startsWith('/platform-review/')?String(route.params.id):'')
const intent=computed(()=>route.path==='/automation' && 'intent' in route.query ? (typeof route.query.intent==='string'?route.query.intent:'') : null)
const device=computed(()=>route.path==='/automation' && 'device' in route.query ? (typeof route.query.device==='string'?route.query.device:'') : null)
const install=computed(()=>route.path==='/automation' && 'install' in route.query ? (typeof route.query.install==='string'?route.query.install:'') : null)
const relayPage=computed(()=>route.path==='/automation' && route.query.relay==='1' &&
 intent.value===null&&device.value===null&&install.value===null)
const relayReview=computed(()=>relayPage.value&&typeof route.query.review==='string'?route.query.review:'')
const activeSection=computed(()=>relayPage.value?'/automation?relay=1':activePath.value)
const pageName=computed(()=>{
 if(relayPage.value)return relayReview.value?t('核对任务操作'):t('自动接力')
 if(platformReview.value)return t('确认插件操作')
 if(install.value!==null)return t('安装插件')
 if(intent.value!==null)return t('核对任务操作')
 if(device.value!==null)return t('设备配对')
 if(desktop){
  if(activePath.value==='/feature-01')return t('连接插件')
  if(activePath.value==='/')return t('个人工作台')
 }
 return current.value?.label||t('工作空间')
})
const narrow=useNarrowScreen()
const taskList=computed(()=>['/tasks','/mine'].includes(activePath.value))
const controls=computed(()=>!platformReview.value && intent.value===null && device.value===null && install.value===null && !activePath.value.startsWith('/feature-') && !['/office','/leave','/settings','/assistant','/organization','/reports','/documents'].includes(activePath.value))
const workspaceRole=computed(()=>viewer.value?t('只读成员'):store.user?.role==='admin'?t('组织管理员'):isManager(store.user!)?t('主管工作台'):t('成员工作台'))
watch(()=>route.fullPath,()=>{menu.value=false})
const dateText=today()
async function login(){logging.value=true;try{await store.login(loginForm.value.identifier,loginForm.value.password);loginForm.value.password=''}catch(e){ElMessage.error((e as Error).message)}finally{logging.value=false}}
const signingOut=ref(false)
async function logout(){
 if(signingOut.value)return
 if(hasUnsavedDraft()&&!window.confirm(locale.value==='en-US'
  ?'Sign out and discard your unsaved changes?':'退出登录会丢失未保存的内容。确定退出吗？'))return
 signingOut.value=true
 try{
  await store.logout()
  loginForm.value={identifier:'',password:''}
  menu.value=false
  await router.replace('/')
 }catch(e){ElMessage.error((e as Error).message)}
 finally{signingOut.value=false}
}
async function newTask(){
 if(firstProject.value){await router.push('/');return}
 if(!['/tasks','/mine'].includes(activePath.value))await router.push('/tasks')
 createKey.value++
}
const passwordForm=ref({current:'',next:'',confirm:''}),changingPassword=ref(false)
watch(()=>store.user?.id,()=>{
 passwordForm.value={current:'',next:'',confirm:''}
 loginForm.value.password=''
},{flush:'sync'})
async function changePassword(){if(!passwordForm.value.next||passwordForm.value.next!==passwordForm.value.confirm){ElMessage.warning(t('请输入一致的新密码'));return}changingPassword.value=true;try{await store.changePassword(passwordForm.value.current,passwordForm.value.next);passwordForm.value={current:'',next:'',confirm:''};ElMessage.success(t('密码已修改'))}catch(e){ElMessage.error((e as Error).message)}finally{changingPassword.value=false}}
watch(()=>store.projectId,()=>{if(store.projectId&&store.customerId&&!store.projectCustomers.some(r=>r.project_id===store.projectId&&r.customer_id===store.customerId))store.customerId=''})
let stopListening:(()=>void)|undefined
let verification=0
const checkingSpace=ref(false)
async function verifyPage(reason:'focus'|'account'|'access'|'personal'){
 if(!store.ready||!store.user||store.user.must_change_password||signingOut.value)return
 if(store.mode==='opc'){
  const current=++verification
  checkingSpace.value=true
  try{await store.refresh()}finally{if(current===verification)checkingSpace.value=false}
  return
 }
 if(reason==='personal'||(reason==='focus'&&store.user.opc_available===undefined))return
 const user=store.user
 try{
  const me=await api('/auth/me')
  if(store.user!==user)return
  if(me.id!==user.id||me.role!==user.role){window.location.reload();return}
  user.opc_available=me.opc_available
  user.opc_admin=me.opc_admin
 }catch(e){
  if((e as {status?:number}).status===401)window.location.reload()
  else if(store.user===user)user.opc_available=false
 }
}
function focusPage(){if(!document.hidden)void verifyPage('focus')}
function leavePage(event:PageTransitionEvent){
 retirePage()
 if(event.persisted)document.documentElement.style.visibility='hidden'
}
function resumePage(event:PageTransitionEvent){
 if(event.persisted)window.location.reload()
}
watch(()=>store.opcError,code=>{
 if(code==='unavailable'&&store.mode==='opc'&&typeof window!=='undefined')window.location.replace('/')
})
onMounted(async()=>{
 const mode=modeFor(window.location.pathname)
 // 重置当前页面的状态。团队页主动保存的便笺密文只由原页面和退出流程管理。
 const restoring=store.restore(mode)
 stopListening=listenForChange(verifyPage)
 window.addEventListener('focus',focusPage)
 window.addEventListener('pagehide',leavePage)
 window.addEventListener('pageshow',resumePage)
 // 恢复账号和回到匿名登录页都会更新请求边界。待本页身份稳定后才读取演示开关。
 await restoring
 if(mode==='team'&&store.mode===mode&&store.ready){
  try{demoEnabled.value=(await api('/demo/availability'))?.enabled===true}
  catch{demoEnabled.value=false}
 }
})
onBeforeUnmount(()=>{
 stopListening?.()
 window.removeEventListener('focus',focusPage)
 window.removeEventListener('pagehide',leavePage)
 window.removeEventListener('pageshow',resumePage)
})
</script>
<template>
 <div v-if="!store.ready" class="boot-state"><el-icon class="is-loading" :size="28"><Loading/></el-icon><h3>{{t('正在连接研发任务中心')}}</h3></div>
 <div v-else-if="!store.user" class="login-page">
  <section class="login-form" aria-labelledby="signin-heading">
   <div class="signin-brand"><DevFlowMark/><b>DevFlow</b><LanguageSwitch/></div>
   <h1 id="signin-heading">{{t('研发任务中心')}}</h1>
   <el-form @submit.prevent="login" label-position="top" size="large">
    <el-form-item :label="t('用户名 / 已绑定邮箱')">
     <el-input v-model="loginForm.identifier" autocomplete="username" :placeholder="t('请输入用户名或已绑定邮箱')"/>
    </el-form-item>
    <el-form-item :label="t('密码')">
     <el-input v-model="loginForm.password" type="password" show-password autocomplete="current-password" :placeholder="t('请输入登录密码')"/>
    </el-form-item>
    <el-button native-type="submit" type="primary" :loading="logging" class="login-submit">{{t('登录')}}</el-button>
   </el-form>
   <el-button v-if="demoEnabled" :disabled="logging" @click="enterDemo">{{demoText('直接体验示例验收','Try the sample review')}}</el-button>
   <p class="login-hint">{{t('仅供组织内部使用 · 数据按团队和项目授权')}}</p>
  </section>
 </div>
 <div v-else-if="store.user.must_change_password" class="boot-state"><LanguageSwitch/><h2>{{t('首次登录，请修改临时密码')}}</h2><p>{{t('修改后即可进入工作空间。')}}</p><el-form style="width:min(380px,90vw)" label-position="top" @submit.prevent="changePassword"><el-form-item :label="t('当前临时密码')"><el-input v-model="passwordForm.current" type="password" show-password autocomplete="current-password"/></el-form-item><el-form-item :label="t('新密码（至少8位）')"><el-input v-model="passwordForm.next" type="password" show-password autocomplete="new-password"/></el-form-item><el-form-item :label="t('确认新密码')"><el-input v-model="passwordForm.confirm" type="password" show-password autocomplete="new-password"/></el-form-item><el-button native-type="submit" type="primary" :loading="changingPassword">{{t('修改密码并进入')}}</el-button><el-button @click="logout">{{t('退出登录')}}</el-button></el-form></div>
 <OpcWorkspace v-else-if="store.mode==='opc'" :key="store.user.id" :checking="checkingSpace" @logout="logout"/>
 <div v-else class="app-shell" :class="{'nav-expanded':menu,'desktop-shell':desktop}" @keydown.esc="menu=false">
  <button v-if="menu" class="nav-shade" :aria-label="t('收起导航')" @click="menu=false"/>
  <aside v-if="!desktop" id="workspace-nav" class="sidebar">
   <RouterLink to="/" class="brand" @click="menu=false">
    <DevFlowMark/>
    <div><strong>DevFlow</strong><span>{{t('研发任务中心')}}</span></div>
   </RouterLink>
   <nav :aria-label="t('主导航')">
    <template v-for="group in visibleGroups" :key="group.title">
     <span class="group-name">{{group.title}}</span>
     <RouterLink v-for="item in group.items" :key="item.path" :to="item.path==='/mine'&&startWithPlan?'/feature-02':item.path" :title="item.label" :aria-label="item.label" :class="{active:section.parent===item.path}" @click="menu=false">
      <el-icon><component :is="item.icon"/></el-icon><span>{{item.label}}</span>
     </RouterLink>
    </template>
    <MobileInstall/>
   </nav>
   <div class="sidebar-bottom"><div class="profile">
    <div class="avatar" aria-hidden="true">{{store.user.name?.slice(0,1)}}</div><div><b>{{store.user.name}}</b><span v-if="workspaceRole!==store.user.name">{{workspaceRole}}</span></div>
    <el-button text :icon="SwitchButton" :title="t('退出登录')" :aria-label="t('退出登录')" @click="logout"/>
   </div></div>
  </aside>
  <main class="main">
   <header class="topbar" :class="{'task-list-header':taskList}">
    <div class="breadcrumb">
     <el-button v-if="!desktop" class="menu-toggle" text :icon="menu?Close:Menu" :aria-expanded="menu" aria-controls="workspace-nav" :aria-label="t('打开导航')" @click="menu=!menu"/>
     <b>{{pageName}}</b>
     <span v-if="!desktop" class="date-text">{{dateText}}</span>
    </div>
    <div v-if="controls&&!(taskList&&narrow)&&!relayPage&&(!desktop||activePath!=='/'||store.projectId||store.customerId||store.teamId)" class="page-controls" :aria-label="t('工作区筛选与操作')">
     <div class="heading-actions">
      <ProjectScopeFields/>
     </div>
    </div>
    <div class="topbar-right">
     <a v-if="showOpc" class="opc-entry" href="/opc" :aria-label="demoText('一人公司','Solo workspace')" :title="demoText('一人公司','Solo workspace')">
      <el-icon><OfficeBuilding/></el-icon><span>{{demoText('一人公司','Solo workspace')}}</span>
     </a>
     <template v-if="desktop">
      <span>{{store.user.name}}</span>
      <el-button text :icon="SwitchButton" :title="t('退出登录')" :aria-label="t('退出登录')" @click="logout"/>
     </template>
     <LanguageSwitch/>
     <button v-if="!viewer" class="assistant-trigger" :aria-label="t('打开任务助手')" :aria-expanded="assistantOpen" aria-controls="intelligent-assistant" @click="openAssistant">
      <el-icon><ChatDotRound/></el-icon><span>{{t('任务助手')}}</span>
     </button>
     <el-button v-if="!firstProject&&desktop&&activePath==='/'&&!viewer&&canCreateTasks(store.user,store.projects)" type="primary" :icon="Plus" aria-keyshortcuts="Alt+N" :title="t('快速建单')+' (Alt+N)'" @click="quickHost?.open()">{{t('快速建单')}}</el-button>
     <el-button v-else-if="!(firstProject&&activePath==='/')&&!relayPage&&intent===null && device===null && install===null && canCreateTasks(store.user,store.projects)&&['/','/tasks','/mine','/automation'].includes(activePath)" type="primary" :icon="Plus" :aria-label="t('新建任务')" @click="newTask">{{taskList&&narrow?t('新建'):t('新建任务')}}</el-button>
    </div>
   </header>
   <section v-if="demoReviewer && route.path==='/'" class="demo-tour" :aria-label="demoText('体验一张任务','Try one task')">
    <strong>{{demoText('本地演示：验收一张日期筛选缺陷','Local demo: review a date-filter fix')}}</strong>
    <p>{{demoText('先查看 v1 的退回理由，再对照 v2 的验证证据。用任务内的「验收通过」手动结束，然后到团队周报查看记录。','Read why v1 was returned, then compare the v2 test evidence. Use Accept in the task to review it yourself, then find the record in the team weekly report.')}}</p>
    <RouterLink :to="demoReview">{{demoText('打开示例交付','Open the sample delivery')}}</RouterLink>
   </section>
   <section class="page-content" :class="{'task-workspace':['/tasks','/mine'].includes(activePath)}">
    <DeliveryRecovery v-if="store.recoveredText.length" :key="store.user.id"/>
    <nav v-if="current && section.links.length && route.path===activePath && !relayReview && intent===null && install===null && device===null" class="workspace-links" :aria-label="current.label">
     <RouterLink v-for="[url,zh,en] in section.links" :key="url" :to="url" :aria-current="activeSection===url?'page':undefined">{{locale==='en-US'?en:zh}}</RouterLink>
    </nav>
    <div class="page-body" :class="{'page-body--list':['/tasks','/mine','/leave','/customers','/branches','/deployments','/organization','/settings','/documents'].includes(activePath)}">
    <FirstProject v-if="firstProject&&activePath==='/'" :key="store.user.id" @ready="router.push('/feature-02')"/>
    <DesktopHome v-else-if="desktop&&activePath==='/'" :key="JSON.stringify([store.user.id,store.projectId,store.customerId,store.teamId])"/>
    <Dashboard v-else-if="activePath==='/'"/>
    <PlatformReview v-else-if="platformReview" :key="store.user.id+':'+platformReview" :id="platformReview"/>
    <PluginPairing v-else-if="device!==null" :key="store.user.id+':'+device" :device="device"/>
    <PluginInstall v-else-if="install!==null" :key="store.user.id+':'+install" :client="install"/>
    <section v-else-if="viewer && activePath==='/automation'" class="viewer-notice">
     <p>{{locale==='en-US'?'Task subscriptions require a member account.':'只读账号无法订阅执行任务。'}}</p>
     <RouterLink to="/feature-05">{{locale==='en-US'?'Check execution progress':'查看执行进度'}}</RouterLink>
    </section>
    <section v-else-if="viewer && activePath==='/feature-06'" class="viewer-notice">
     <p>{{locale==='en-US'?'A read-only account cannot turn notes into drafts. You can still browse tasks in this project.':'只读账号无法从材料批量建单。你可以查看项目已有的任务。'}}</p>
     <RouterLink to="/tasks">{{locale==='en-US'?'View tasks':'查看任务列表'}}</RouterLink>
    </section>
    <Feature01 v-else-if="current && activePath==='/feature-01'" :key="store.user.id"/>
    <Feature02 v-else-if="current && activePath==='/feature-02'" :key="store.user.id"/>
    <Feature03 v-else-if="current && activePath==='/feature-03'" :key="store.user.id+route.fullPath"/>
    <Feature05 v-else-if="current && activePath==='/feature-05'" :key="store.user.id"/>
    <Feature06 v-else-if="current && activePath==='/feature-06'" :key="store.user.id"/>
    <VirtualOffice v-else-if="activePath==='/office'" :key="store.user.id"/>
    <TasksPanel v-else-if="activePath==='/tasks'||activePath==='/mine'" :mine="activePath==='/mine'" :create-key="createKey" @create-handled="createKey=0"/>
    <TimelinePanel v-else-if="activePath==='/timeline'"/>
    <DocumentsPanel v-else-if="activePath==='/documents'"/>
    <ReportsPanel v-else-if="activePath==='/reports'" :query="route.query" @navigate="query=>router.replace({path:'/reports',query})"/>
    <LeavePanel v-else-if="current && activePath==='/leave'" :key="store.user.id"/>
    <OrganizationPanel v-else-if="current && activePath==='/organization'" :initial-tab="typeof route.query.tab==='string'?route.query.tab:undefined"/>
    <DeploymentsPanel v-else-if="activePath==='/deployments'"/>
    <CustomersPanel v-else-if="current && (activePath==='/customers'||activePath==='/branches')" :mode="activePath==='/customers'?'customers':'branches'"/>
    <IntentConfirmation v-else-if="current && intent!==null" :key="store.user.id+':'+intent" :intent="intent"/>
    <IntentConfirmation v-else-if="current&&relayPage&&relayReview" :key="store.user.id+':relay:'+relayReview" :intent="relayReview" relay-review/>
    <DesktopRelay v-else-if="current&&relayPage" :key="store.user.id"/>
    <AutomationPanel v-else-if="current&&activePath==='/automation'" :key="store.user.id" :initial-view="route.query.view==='review'?'review':undefined" :preview="typeof route.query.preview==='string'?route.query.preview:undefined"/>
    <SettingsPanel v-else-if="activePath==='/settings'" :initial-tab="String(route.query.tab||'')"/>
    <el-empty v-else :description="t('当前账号无权查看此页面')"><RouterLink to="/" class="text-link">{{t('返回工作总览')}}</RouterLink></el-empty>
    </div>
   </section>
  </main>
  <QuickCaptureHost v-if="!viewer&&canCreateTasks(store.user,store.projects)" ref="quickHost" :key="store.user.id"/>
  <el-dialog v-if="!viewer" v-model="assistantOpen" :title="t('任务助手')" width="min(1100px,96vw)" align-center class="assistant-floating assistant-dialog" :destroy-on-close="false" :close-on-click-modal="false" :close-on-press-escape="true" @close="closeAssistant">
   <template #header="{titleId,titleClass}">
    <span :id="titleId" :class="titleClass">{{t('任务助手')}}</span>
    <RouterLink v-if="canCreateTasks(store.user,store.projects)" class="batch-link" to="/feature-06" @click="closeAssistant">{{locale==='en-US'?'Batch drafts from notes':'从材料批量建单'}}</RouterLink>
   </template>
   <div id="intelligent-assistant" class="assistant-dialog-content"><AssistantPanel v-if="assistantVisited" :active="assistantOpen" @open-task="closeAssistant();router.push('/tasks/'+$event)" @create="closeAssistant();newTask()" @configure="closeAssistant();router.push('/settings?tab=models')"/></div></el-dialog>
 </div>
</template>
<style>
.topbar .opc-entry{display:inline-flex;align-items:center;gap:6px;flex-shrink:0;min-height:32px;color:#11674f;font-size:13px;font-weight:600;text-decoration:none;padding:0 6px;border-radius:5px}
.topbar .opc-entry:hover{background:#e8f3ee}
@media(max-width:1060px){.topbar .opc-entry span{display:none}.topbar .opc-entry{justify-content:center;min-width:32px;font-size:18px}}
.workspace-links{display:flex;flex:none;flex-wrap:wrap;gap:0 20px;border-bottom:1px solid #dce8e2}
.viewer-notice{max-width:42em;padding:12px 0;line-height:1.6;overflow-wrap:anywhere}
.viewer-notice p{margin:0 0 8px}
.viewer-notice a{color:var(--accent)}
.workspace-links a,.batch-link{color:#48645a;font-size:14px;text-decoration:none}
.workspace-links a{padding:6px 0 10px;border-bottom:2px solid transparent}
.workspace-links a[aria-current],.workspace-links a:hover,.batch-link{color:var(--accent);border-color:currentColor;font-weight:600}
.batch-link{margin-left:14px;font-size:13px}

.app-shell.desktop-shell .main{margin-left:0;width:100%}
.app-shell.desktop-shell .main .topbar{padding:10px 22px;min-height:56px;gap:12px}
.app-shell.desktop-shell .main .page-content{padding:16px 15px 20px 22px}
.app-shell.desktop-shell .main .breadcrumb b{font-size:18px;letter-spacing:0;color:#1d302c}
.app-shell.desktop-shell .main .topbar-right{gap:8px}
.app-shell.desktop-shell .main .page-body:not(.page-body--list){padding-right:18px}
.app-shell.desktop-shell .main .page-content:not(.task-workspace){padding-right:4px}
@media (max-width:850px){
 .app-shell.desktop-shell .main .topbar{padding:9px 14px}
 .app-shell.desktop-shell .main .page-content{padding:12px 7px 16px 14px}
}
</style>


<style scoped>
@media(max-width:850px){
 .app-shell .main .task-list-header{gap:6px;padding-block:7px}
 .app-shell .main .task-list-header :is(.topbar-right,.breadcrumb){gap:4px;flex-wrap:nowrap}
 .app-shell .main .task-list-header .topbar-right{flex:none}
 .task-list-header .topbar-right .el-button{padding-inline:10px;min-height:36px}
}
@media(max-width:420px){
 .app-shell .main .topbar{padding-inline:9px;gap:5px}
 .app-shell .main .topbar .breadcrumb{flex-wrap:nowrap;gap:3px}
 .app-shell .main .topbar .topbar-right{gap:4px;flex-wrap:nowrap}
}
.demo-tour{margin:12px 20px 0;padding:12px 16px;border:1px solid #9ac9ba;border-radius:10px;background:#edf8f4;color:#174739}
.demo-tour p{margin:6px 0}
.demo-tour a{color:#075c47;text-decoration:underline;text-underline-offset:3px}
</style>
