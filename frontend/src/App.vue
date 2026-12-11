<script setup lang="ts">
import {computed,onMounted,ref,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {ElMessage} from 'element-plus'
import {Grid,List,User,Calendar,DataAnalysis,ChatDotRound,Setting,SwitchButton,Plus,ArrowRight,Search,Connection,Loading} from '@element-plus/icons-vue'
import {useWorkspace} from './stores/workspace'
import {useAssistantLauncher} from './composables/useAssistantLauncher'
import {isManager,canCreateTasks,workspaceChecklist,today} from './domain'
import DeploymentsPanel from './components/DeploymentsPanel.vue'
import CustomersPanel from './components/CustomersPanel.vue'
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
const nav=[{path:'/',label:'工作总览',icon:Grid},{path:'/tasks',label:'任务中心',icon:List},{path:'/mine',label:'我的任务',icon:User},{path:'/timeline',label:'计划与甘特',icon:Calendar},{path:'/reports',label:'报表与周报',icon:DataAnalysis},{path:'/organization',label:'团队与项目',icon:Connection},{path:'/deployments',label:'实施管理',icon:Connection},{path:'/customers',label:'客户档案',icon:Connection},{path:'/branches',label:'Git 分支',icon:Connection},{path:'/settings',label:'系统设置',icon:Setting}]
const missingWorkspaces=computed(()=>workspaceChecklist(store.projects,store.workspaces).filter(p=>!p.configured).length)
const activePath=computed(()=>route.path==='/assistant'?'/':route.path.startsWith('/tasks/')?'/tasks':route.path)
const current=computed(()=>nav.find(n=>n.path===activePath.value)||nav[0]!)
const dateText=today()
async function login(){logging.value=true;try{await store.login(loginForm.value.identifier,loginForm.value.password);ElMessage.success('登录成功')}catch(e){ElMessage.error((e as Error).message)}finally{logging.value=false}}
async function logout(){try{await store.logout()}catch(e){ElMessage.error((e as Error).message)}}
async function newTask(){if(activePath.value!='/tasks')await router.push('/tasks');createKey.value++}
const passwordForm=ref({current:'',next:'',confirm:''}),changingPassword=ref(false)
async function changePassword(){if(!passwordForm.value.next||passwordForm.value.next!==passwordForm.value.confirm){ElMessage.warning('请输入一致的新密码');return}changingPassword.value=true;try{await store.changePassword(passwordForm.value.current,passwordForm.value.next);passwordForm.value={current:'',next:'',confirm:''};ElMessage.success('密码已修改')}catch(e){ElMessage.error((e as Error).message)}finally{changingPassword.value=false}}
watch(()=>store.projectId,()=>{if(store.projectId&&store.customerId&&!store.projectCustomers.some(r=>r.project_id===store.projectId&&r.customer_id===store.customerId))store.customerId=''})
onMounted(()=>store.restore())
</script>
<template>
 <div v-if="!store.ready" class="boot-state"><el-icon class="is-loading" :size="28"><Loading/></el-icon><h3>正在连接研发任务中心</h3></div>
 <div v-else-if="!store.user" class="login-page">
  <div class="login-story"><div class="brand-mark">D</div><span class="eyebrow light">DEVFLOW / 研发任务中心</span><h1>让每一项工作，<br>都有清晰的下一步。</h1><p>从需求到交付，从个人执行到团队协作。<br>统一任务、计划、工时和 Agent 工作流。</p><div class="login-dots"><span></span><span></span><span></span></div><div class="login-footer">一个团队，一处工作空间。</div></div>
  <div class="login-form-wrap"><div class="login-form"><span class="eyebrow">WELCOME BACK</span><h2>登录工作空间</h2><p class="muted">使用组织账号，继续你的工作。</p><el-form @submit.prevent="login" label-position="top" size="large"><el-form-item label="用户名 / 已绑定邮箱"><el-input v-model="loginForm.identifier" autocomplete="username" placeholder="请输入用户名或已绑定邮箱"/></el-form-item><el-form-item label="密码"><el-input v-model="loginForm.password" type="password" show-password autocomplete="current-password" placeholder="请输入登录密码"/></el-form-item><el-button native-type="submit" type="primary" :loading="logging" class="login-submit">登录 <el-icon><ArrowRight/></el-icon></el-button></el-form><p class="login-hint">仅供组织内部使用 · 数据按团队和项目授权</p></div></div>
 </div>
 <div v-else-if="store.user.must_change_password" class="boot-state"><h2>首次登录，请修改临时密码</h2><p>修改后即可进入工作空间。</p><el-form style="width:min(380px,90vw)" label-position="top" @submit.prevent="changePassword"><el-form-item label="当前临时密码"><el-input v-model="passwordForm.current" type="password" show-password autocomplete="current-password"/></el-form-item><el-form-item label="新密码（至少8位）"><el-input v-model="passwordForm.next" type="password" show-password autocomplete="new-password"/></el-form-item><el-form-item label="确认新密码"><el-input v-model="passwordForm.confirm" type="password" show-password autocomplete="new-password"/></el-form-item><el-button native-type="submit" type="primary" :loading="changingPassword">修改密码并进入</el-button><el-button @click="logout">退出登录</el-button></el-form></div>
 <div v-else class="app-shell">
  <aside class="sidebar"><RouterLink to="/" class="brand"><div class="brand-mark">D</div><div><strong>DevFlow</strong><span>研发任务中心</span></div></RouterLink><nav><RouterLink v-for="item in nav.filter(n=>!['/organization','/customers','/branches'].includes(n.path)||isManager(store.user!))" :key="item.path" :to="item.path" :title="item.label" :aria-label="item.label" :class="{active:activePath===item.path}"><el-icon><component :is="item.icon"/></el-icon><span>{{item.label}}</span><span v-if="item.path==='/assistant'" class="ai-tag">AI</span></RouterLink></nav><div class="sidebar-bottom"><div class="profile"><div class="avatar">{{store.user.name?.slice(0,1)}}</div><div><b>{{store.user.name}}</b><span>{{isManager(store.user)?'主管工作台':'成员工作台'}}</span></div><el-button text :icon="SwitchButton" title="退出登录" aria-label="退出登录" @click="logout"/></div></div></aside>
  <main class="main"><header class="topbar"><div class="breadcrumb">工作空间 <span>/</span><b>{{current.label}}</b></div><div class="topbar-right"><span class="date-text">{{dateText}}</span><el-tag type="success" effect="plain" round size="small">在线</el-tag><div class="mini-avatar">{{store.user.name?.slice(0,1)}}</div></div></header>
   <section class="page-content" :class="{'task-workspace':['/tasks','/mine'].includes(activePath)}"><el-alert v-if="missingWorkspaces" type="warning" :closable="false"><template #title>本人还有 {{missingWorkspaces}} 个项目未配置本地目录 <RouterLink to="/settings" class="text-link">前往系统设置 → 个人工作区</RouterLink></template></el-alert><div v-if="!['/settings','/assistant','/organization'].includes(activePath)" class="page-controls" aria-label="工作区筛选与操作"><div class="heading-actions"><el-select filterable v-if="!['/settings','/assistant','/organization'].includes(activePath)" v-model="store.projectId" placeholder="全部项目" clearable style="width:180px"><el-option v-for="p in store.projects" :key="p.id" :label="p.name" :value="p.id"/></el-select><el-select filterable v-if="!['/settings','/assistant','/organization'].includes(activePath)" v-model="store.customerId" placeholder="全部客户" clearable style="width:150px"><el-option v-for="c in store.customers.filter(c=>!store.projectId||store.projectCustomers.some(r=>r.project_id===store.projectId&amp;&amp;r.customer_id===c.id))" :key="c.id" :label="c.name" :value="c.id"/></el-select><el-button v-if="canCreateTasks(store.user,store.projects)&&['/','/tasks','/mine'].includes(activePath)" type="primary" :icon="Plus" @click="newTask">新建任务</el-button></div></div>
    <div class="page-body" :class="{'page-body--list':['/tasks','/mine','/customers','/branches','/deployments','/organization','/settings'].includes(activePath)}">
    <Dashboard v-if="activePath==='/'" @open-task="id=>router.push('/tasks/'+id)"/>
    <TasksPanel v-else-if="activePath==='/tasks'||activePath==='/mine'" :mine="activePath==='/mine'" :create-key="createKey"/>
    <TimelinePanel v-else-if="activePath==='/timeline'"/>
    <ReportsPanel v-else-if="activePath==='/reports'"/>
    <OrganizationPanel v-else-if="activePath==='/organization'"/>
    <DeploymentsPanel v-else-if="activePath==='/deployments'"/>
    <CustomersPanel v-else-if="activePath==='/customers'||activePath==='/branches'" :mode="activePath==='/customers'?'customers':'branches'"/>
    <SettingsPanel v-else-if="activePath==='/settings'"/>
    </div>
   </section>
  </main>
  <button class="assistant-launcher" aria-label="打开智能助手" :aria-expanded="assistantOpen" aria-controls="intelligent-assistant" @click="openAssistant"><el-icon><ChatDotRound/></el-icon><span>智能助手</span></button>
  <el-dialog v-model="assistantOpen" title="智能助手" width="min(1100px,96vw)" align-center class="assistant-floating assistant-dialog" :destroy-on-close="false" :close-on-click-modal="false" :close-on-press-escape="true" @close="closeAssistant"><div id="intelligent-assistant" class="assistant-dialog-content"><AssistantPanel v-if="assistantVisited"/></div></el-dialog>
 </div>
</template>
