<script setup lang="ts">
import {computed,onMounted,ref} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {ElMessage} from 'element-plus'
import {Grid,List,User,Calendar,DataAnalysis,ChatDotRound,Setting,SwitchButton,Plus,ArrowRight,Search,Connection,Loading} from '@element-plus/icons-vue'
import {useWorkspace} from './stores/workspace'
import {isManager} from './domain'
import Dashboard from './components/Dashboard.vue'
import TasksPanel from './components/TasksPanel.vue'
import TimelinePanel from './components/TimelinePanel.vue'
import ReportsPanel from './components/ReportsPanel.vue'
import OrganizationPanel from './components/OrganizationPanel.vue'
import AssistantPanel from './components/AssistantPanel.vue'
import SettingsPanel from './components/SettingsPanel.vue'
const store=useWorkspace(),route=useRoute(),router=useRouter()
const loginForm=ref({email:'admin@example.local',password:''}),logging=ref(false),createKey=ref(0)
const nav=[{path:'/',label:'工作总览',icon:Grid},{path:'/tasks',label:'任务中心',icon:List},{path:'/mine',label:'我的任务',icon:User},{path:'/timeline',label:'计划与甘特',icon:Calendar},{path:'/reports',label:'报表与周报',icon:DataAnalysis},{path:'/assistant',label:'Agent 助手',icon:ChatDotRound},{path:'/organization',label:'团队与项目',icon:Connection},{path:'/settings',label:'系统设置',icon:Setting}]
const activePath=computed(()=>route.path.startsWith('/tasks/')?'/tasks':route.path)
const current=computed(()=>nav.find(n=>n.path===activePath.value)||nav[0]!)
const dateText=new Date().toLocaleDateString('zh-CN',{timeZone:'Asia/Shanghai',month:'long',day:'numeric',weekday:'long'})
async function login(){logging.value=true;try{await store.login(loginForm.value.email,loginForm.value.password);ElMessage.success('登录成功')}catch(e){ElMessage.error((e as Error).message)}finally{logging.value=false}}
async function logout(){try{await store.logout()}catch(e){ElMessage.error((e as Error).message)}}
async function newTask(){if(activePath.value!='/tasks')await router.push('/tasks');createKey.value++}
onMounted(()=>store.restore())
</script>
<template>
 <div v-if="!store.ready" class="boot-state"><el-icon class="is-loading" :size="28"><Loading/></el-icon><h3>正在连接研发任务中心</h3></div>
 <div v-else-if="!store.user" class="login-page">
  <div class="login-story"><div class="brand-mark">D</div><span class="eyebrow light">DEVFLOW / 研发任务中心</span><h1>让每一项工作，<br>都有清晰的下一步。</h1><p>从需求到交付，从个人执行到团队协作。<br>统一任务、计划、工时和 Agent 工作流。</p><div class="login-dots"><span></span><span></span><span></span></div><div class="login-footer">一个团队，一处工作空间。</div></div>
  <div class="login-form-wrap"><div class="login-form"><span class="eyebrow">WELCOME BACK</span><h2>登录工作空间</h2><p class="muted">使用组织账号，继续你的工作。</p><el-form @submit.prevent="login" label-position="top" size="large"><el-form-item label="邮箱"><el-input v-model="loginForm.email" type="email" autocomplete="username" placeholder="name@company.com"/></el-form-item><el-form-item label="密码"><el-input v-model="loginForm.password" type="password" show-password autocomplete="current-password" placeholder="请输入登录密码"/></el-form-item><el-button native-type="submit" type="primary" :loading="logging" class="login-submit">登录 <el-icon><ArrowRight/></el-icon></el-button></el-form><p class="login-hint">仅供组织内部使用 · 数据按团队和项目授权</p></div></div>
 </div>
 <div v-else class="app-shell">
  <aside class="sidebar"><RouterLink to="/" class="brand"><div class="brand-mark">D</div><div><strong>DevFlow</strong><span>研发任务中心</span></div></RouterLink><div class="workspace-badge"><span class="workspace-dot"></span>组织工作空间<span class="version-badge">v0.1</span></div><div class="nav-label">工作空间</div><nav><RouterLink v-for="item in nav.filter(n=>n.path!='/organization'||isManager(store.user!))" :key="item.path" :to="item.path" :class="{active:activePath===item.path}"><el-icon><component :is="item.icon"/></el-icon><span>{{item.label}}</span><span v-if="item.path==='/assistant'" class="ai-tag">AI</span></RouterLink></nav><div class="sidebar-bottom"><div class="sidebar-tip"><span class="tip-symbol">↗</span><b>保持专注，持续交付</b><p>用清晰的计划，把想法变成结果。</p></div><div class="profile"><div class="avatar">{{store.user.name?.slice(0,1)}}</div><div><b>{{store.user.name}}</b><span>{{isManager(store.user)?'主管工作台':'成员工作台'}}</span></div><el-button text :icon="SwitchButton" title="退出登录" aria-label="退出登录" @click="logout"/></div></div></aside>
  <main class="main"><header class="topbar"><div class="breadcrumb">工作空间 <span>/</span><b>{{current.label}}</b></div><div class="topbar-right"><span class="date-text">{{dateText}}</span><el-tag type="success" effect="plain" round size="small">在线</el-tag><div class="mini-avatar">{{store.user.name?.slice(0,1)}}</div></div></header>
   <section class="page-content"><div class="page-heading"><div><span class="eyebrow">{{activePath==='/assistant'?'AI WORKSPACE':'TEAM WORKSPACE'}}</span><h1>{{current.label}}</h1><p>{{ {'/':'把握团队节奏，让工作进展清晰可见。','/tasks':'从需求到验收，在同一处推进每项工作。','/mine':'专注你的下一步，记录每一次交付。','/timeline':'统一计划日期，识别依赖与时间冲突。','/reports':'让任务和工时成为可追溯的团队汇报。','/assistant':'从材料与想法出发，一起整理可执行的任务。','/organization':'维护协作关系，让合适的人负责合适的工作。','/settings':'管理连接、授权与工作空间运行状态。'}[activePath] }}</p></div><div class="heading-actions"><el-select v-if="!['/settings','/assistant','/organization'].includes(activePath)" v-model="store.projectId" placeholder="全部项目" clearable style="width:180px"><el-option v-for="p in store.projects" :key="p.id" :label="p.name" :value="p.id"/></el-select><el-button v-if="isManager(store.user)&&['/','/tasks','/mine'].includes(activePath)" type="primary" :icon="Plus" @click="newTask">新建任务</el-button></div></div>
    <Dashboard v-if="activePath==='/'" @open-task="id=>router.push('/tasks/'+id)"/>
    <TasksPanel v-else-if="activePath==='/tasks'||activePath==='/mine'" :mine="activePath==='/mine'" :create-key="createKey"/>
    <TimelinePanel v-else-if="activePath==='/timeline'"/>
    <ReportsPanel v-else-if="activePath==='/reports'"/>
    <AssistantPanel v-else-if="activePath==='/assistant'"/>
    <OrganizationPanel v-else-if="activePath==='/organization'"/>
    <SettingsPanel v-else-if="activePath==='/settings'"/>
   </section><footer class="main-footer"><span>DevFlow · 让协作有迹可循</span><span>所有业务日期使用北京时间</span></footer>
  </main>
 </div>
</template>
