<script setup lang="ts">
import {t} from './i18n'
import LanguageSwitch from './components/LanguageSwitch.vue'
import {computed,onMounted,ref,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {ElMessage} from 'element-plus'
import {Grid,List,User,Calendar,DataAnalysis,ChatDotRound,Setting,SwitchButton,Plus,ArrowRight,Connection,Loading,Menu,Close,OfficeBuilding,Share,Operation,Monitor,Document} from '@element-plus/icons-vue'
import {useWorkspace} from './stores/workspace'
import {useAssistantLauncher} from './composables/useAssistantLauncher'
import {isManager,canCreateTasks,today} from './domain'
import AutomationPanel from './components/AutomationPanel.vue'
import DeploymentsPanel from './components/DeploymentsPanel.vue'
import CustomersPanel from './components/CustomersPanel.vue'
import DocumentsPanel from './components/DocumentsPanel.vue'
import Dashboard from './components/Dashboard.vue'
import TasksPanel from './components/TasksPanel.vue'
import TimelinePanel from './components/TimelinePanel.vue'
import ReportsPanel from './components/ReportsPanel.vue'
import OrganizationPanel from './components/OrganizationPanel.vue'
import AssistantPanel from './components/AssistantPanel.vue'
import SettingsPanel from './components/SettingsPanel.vue'
const store=useWorkspace(),route=useRoute(),router=useRouter()
const {assistantOpen,assistantVisited,openAssistant,closeAssistant}=useAssistantLauncher(()=>store.user,()=>route.path,path=>router.replace(path))
const loginForm=ref({identifier:'',password:''}),logging=ref(false),createKey=ref(0)
const menu=ref(false)
const groups=computed(()=>[
 {title:t('工作'),items:[
  {path:'/',label:t('工作总览'),icon:Grid},{path:'/mine',label:t('我的任务'),icon:User},
  {path:'/tasks',label:t('任务中心'),icon:List},{path:'/timeline',label:t('计划与甘特'),icon:Calendar}]},
 {title:t('协作'),items:[
  {path:'/organization',label:t('团队与项目'),icon:Connection,restricted:true},
  {path:'/documents',label:t('文档管理'),icon:Document},
  {path:'/reports',label:t('报告中心'),icon:DataAnalysis},{path:'/automation',label:t('智能订阅'),icon:Operation}]},
 {title:t('管理'),items:[
  {path:'/deployments',label:t('实施管理'),icon:Monitor},
  {path:'/customers',label:t('客户档案'),icon:OfficeBuilding,restricted:true},
  {path:'/branches',label:t('Git 分支'),icon:Share,restricted:true},
  {path:'/settings',label:t('系统设置'),icon:Setting}]}])
const viewer=computed(()=>store.user?.role==='viewer')
const visibleGroups=computed(()=>groups.value.map(group=>({...group,items:group.items.filter(item=>
 viewer.value?item.path!=='/automation':!('restricted' in item)||isManager(store.user!)
)})))
const nav=computed(()=>visibleGroups.value.flatMap(group=>group.items))
const activePath=computed(()=>route.path==='/assistant'?'/':route.path.startsWith('/tasks/')?'/tasks':route.path)
const current=computed(()=>nav.value.find(n=>n.path===activePath.value))
const controls=computed(()=>!['/settings','/assistant','/organization','/reports','/documents'].includes(activePath.value))
const workspaceRole=computed(()=>viewer.value?t('只读成员'):store.user?.role==='admin'?t('组织管理员'):isManager(store.user!)?t('主管工作台'):t('成员工作台'))
watch(()=>route.fullPath,()=>{menu.value=false})
const dateText=today()
async function login(){logging.value=true;try{await store.login(loginForm.value.identifier,loginForm.value.password);loginForm.value.password='';ElMessage.success(t('登录成功'))}catch(e){ElMessage.error((e as Error).message)}finally{logging.value=false}}
async function logout(){try{await store.logout();loginForm.value={identifier:'',password:''};menu.value=false;await router.replace('/')}catch(e){ElMessage.error((e as Error).message)}}
async function newTask(){if(activePath.value!='/tasks')await router.push('/tasks');createKey.value++}
const passwordForm=ref({current:'',next:'',confirm:''}),changingPassword=ref(false)
async function changePassword(){if(!passwordForm.value.next||passwordForm.value.next!==passwordForm.value.confirm){ElMessage.warning(t('请输入一致的新密码'));return}changingPassword.value=true;try{await store.changePassword(passwordForm.value.current,passwordForm.value.next);passwordForm.value={current:'',next:'',confirm:''};ElMessage.success(t('密码已修改'))}catch(e){ElMessage.error((e as Error).message)}finally{changingPassword.value=false}}
watch(()=>store.projectId,()=>{if(store.projectId&&store.customerId&&!store.projectCustomers.some(r=>r.project_id===store.projectId&&r.customer_id===store.customerId))store.customerId=''})
onMounted(()=>store.restore())
</script>
<template>
 <div v-if="!store.ready" class="boot-state"><el-icon class="is-loading" :size="28"><Loading/></el-icon><h3>{{t('正在连接研发任务中心')}}</h3></div>
 <div v-else-if="!store.user" class="login-page">
  <div class="login-story"><div class="brand-mark">D</div><span class="eyebrow light">{{t('DEVFLOW / 研发任务中心')}}</span><h1>{{t('让每一项工作，')}}<br>{{t('都有清晰的下一步。')}}</h1><p>{{t('从需求到交付，从个人执行到团队协作。')}}<br>{{t('统一任务、计划、工时和 Agent 工作流。')}}</p><div class="login-dots"><span></span><span></span><span></span></div><div class="login-footer">{{t('一个团队，一处工作空间。')}}</div></div>
  <div class="login-form-wrap"><div class="login-form"><LanguageSwitch/><span class="eyebrow">WELCOME BACK</span><h2>{{t('登录工作空间')}}</h2><p class="muted">{{t('使用组织账号，继续你的工作。')}}</p><el-form @submit.prevent="login" label-position="top" size="large"><el-form-item :label="t('用户名 / 已绑定邮箱')"><el-input v-model="loginForm.identifier" autocomplete="username" :placeholder="t('请输入用户名或已绑定邮箱')"/></el-form-item><el-form-item :label="t('密码')"><el-input v-model="loginForm.password" type="password" show-password autocomplete="current-password" :placeholder="t('请输入登录密码')"/></el-form-item><el-button native-type="submit" type="primary" :loading="logging" class="login-submit">{{t('登录')}}<el-icon><ArrowRight/></el-icon></el-button></el-form><p class="login-hint">{{t('仅供组织内部使用 · 数据按团队和项目授权')}}</p></div></div>
 </div>
 <div v-else-if="store.user.must_change_password" class="boot-state"><LanguageSwitch/><h2>{{t('首次登录，请修改临时密码')}}</h2><p>{{t('修改后即可进入工作空间。')}}</p><el-form style="width:min(380px,90vw)" label-position="top" @submit.prevent="changePassword"><el-form-item :label="t('当前临时密码')"><el-input v-model="passwordForm.current" type="password" show-password autocomplete="current-password"/></el-form-item><el-form-item :label="t('新密码（至少8位）')"><el-input v-model="passwordForm.next" type="password" show-password autocomplete="new-password"/></el-form-item><el-form-item :label="t('确认新密码')"><el-input v-model="passwordForm.confirm" type="password" show-password autocomplete="new-password"/></el-form-item><el-button native-type="submit" type="primary" :loading="changingPassword">{{t('修改密码并进入')}}</el-button><el-button @click="logout">{{t('退出登录')}}</el-button></el-form></div>
 <div v-else class="app-shell" :class="{'nav-expanded':menu}" @keydown.esc="menu=false">
  <button v-if="menu" class="nav-shade" :aria-label="t('收起导航')" @click="menu=false"/>
  <aside id="workspace-nav" class="sidebar">
   <RouterLink to="/" class="brand" @click="menu=false">
    <svg width="34" height="34" viewBox="0 0 36 36" aria-hidden="true"><rect width="36" height="36" rx="10" fill="#BBF2CA"/><path d="M8 8h10a10 10 0 0 1 0 20H8l5-7h5a3 3 0 0 0 0-6H8z" fill="#104b3b"/><path d="m8 15 5 6-5 7z" fill="#529576"/></svg>
    <div><strong>DevFlow</strong><span>{{t('研发任务中心')}}</span></div>
   </RouterLink>
   <nav :aria-label="t('主导航')">
    <template v-for="group in visibleGroups" :key="group.title">
     <span class="group-name">{{group.title}}</span>
     <RouterLink v-for="item in group.items" :key="item.path" :to="item.path" :title="item.label" :aria-label="item.label" :class="{active:activePath===item.path}" @click="menu=false">
      <el-icon><component :is="item.icon"/></el-icon><span>{{item.label}}</span>
     </RouterLink>
    </template>
   </nav>
   <div class="sidebar-bottom"><div class="profile">
    <div class="avatar">{{store.user.name?.slice(0,1)}}</div><div><b>{{store.user.name}}</b><span>{{workspaceRole}}</span></div>
    <el-button text :icon="SwitchButton" :title="t('退出登录')" :aria-label="t('退出登录')" @click="logout"/>
   </div></div>
  </aside>
  <main class="main">
   <header class="topbar">
    <div class="breadcrumb">
     <el-button class="menu-toggle" text :icon="menu?Close:Menu" :aria-expanded="menu" aria-controls="workspace-nav" :aria-label="t('打开导航')" @click="menu=!menu"/>
     <b>{{current?.label||t('工作空间')}}</b>
     <span class="date-text">{{dateText}}</span>
    </div>
    <div v-if="controls" class="page-controls" :aria-label="t('工作区筛选与操作')">
     <div class="heading-actions">
      <el-select v-model="store.projectId" :aria-label="t('筛选项目')" filterable clearable :placeholder="t('全部项目')">
       <el-option v-for="p in store.projectOptions" :key="p.id" :label="p.name" :value="p.id"/>
      </el-select>
      <el-select v-model="store.customerId" :aria-label="t('筛选客户')" filterable clearable :placeholder="t('全部客户')">
       <el-option v-for="c in store.customerOptions.filter(c=>!store.projectId||store.projectCustomers.some(r=>r.project_id===store.projectId&&r.customer_id===c.id))" :key="c.id" :label="c.name" :value="c.id"/>
      </el-select>
     </div>
    </div>
    <div class="topbar-right">
     <LanguageSwitch/>
     <button v-if="!viewer" class="assistant-trigger" :aria-label="t('打开智能助手')" :aria-expanded="assistantOpen" aria-controls="intelligent-assistant" @click="openAssistant">
      <el-icon><ChatDotRound/></el-icon><span>{{t('智能助手')}}</span>
     </button>
     <el-button v-if="canCreateTasks(store.user,store.projects)&&['/','/tasks','/mine'].includes(activePath)" type="primary" :icon="Plus" @click="newTask">{{t('新建任务')}}</el-button>
    </div>
   </header>
   <section class="page-content" :class="{'task-workspace':['/tasks','/mine'].includes(activePath)}">
    <div class="page-body" :class="{'page-body--list':['/tasks','/mine','/customers','/branches','/deployments','/organization','/settings','/documents'].includes(activePath)}">
    <Dashboard v-if="activePath==='/'"/>
    <TasksPanel v-else-if="activePath==='/tasks'||activePath==='/mine'" :mine="activePath==='/mine'" :create-key="createKey"/>
    <TimelinePanel v-else-if="activePath==='/timeline'"/>
    <DocumentsPanel v-else-if="activePath==='/documents'"/>
    <ReportsPanel v-else-if="activePath==='/reports'" :query="route.query"/>
    <OrganizationPanel v-else-if="current && activePath==='/organization'"/>
    <DeploymentsPanel v-else-if="activePath==='/deployments'"/>
    <CustomersPanel v-else-if="current && (activePath==='/customers'||activePath==='/branches')" :mode="activePath==='/customers'?'customers':'branches'"/>
    <AutomationPanel v-else-if="current&&activePath==='/automation'"/>
    <SettingsPanel v-else-if="activePath==='/settings'" :initial-tab="String(route.query.tab||'')"/>
    <el-empty v-else :description="t('当前账号无权查看此页面')"><RouterLink to="/" class="text-link">{{t('返回工作总览')}}</RouterLink></el-empty>
    </div>
   </section>
  </main>
  <el-dialog v-if="!viewer" v-model="assistantOpen" :title="t('智能助手')" width="min(1100px,96vw)" align-center class="assistant-floating assistant-dialog" :destroy-on-close="false" :close-on-click-modal="false" :close-on-press-escape="true" @close="closeAssistant"><div id="intelligent-assistant" class="assistant-dialog-content"><AssistantPanel v-if="assistantVisited"/></div></el-dialog>
 </div>
</template>
