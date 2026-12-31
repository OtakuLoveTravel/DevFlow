<script setup lang="ts">
import {computed,onMounted,onBeforeUnmount,ref,watch} from 'vue'
import {ArrowLeft,Clock,Lock,Monitor,Plus,SwitchButton,User} from '@element-plus/icons-vue'
import {api} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {tr} from '../personal'
import {useWorkspace} from '../stores/workspace'
import {broadcastChange} from '../workspaceBoundary'
import DevFlowMark from './DevFlowMark.vue'
import LanguageSwitch from './LanguageSwitch.vue'
import Desk from '../opc/Desk.vue'

const props=defineProps<{checking:boolean}>()
defineEmits<{logout:[]}>()
const store=useWorkspace()
const home=computed(()=>store.opcHome)
const space=computed(()=>home.value?.space)
const archived=computed(()=>space.value?.status==='archived')
const name=ref(''),customer=ref(''),error=ref(''),saving=ref(false),confirmArchive=ref(false)
const zone=ref(Intl.DateTimeFormat().resolvedOptions().timeZone||'Asia/Shanghai')
const zones=[...new Set([zone.value,'Asia/Shanghai','UTC',...(
 typeof Intl.supportedValuesOf==='function'?Intl.supportedValuesOf('timeZone'):['Asia/Tokyo','Europe/London','America/New_York']
)])]
let last={key:'',request:''}
function recover(){
 if(!home.value&&store.opcError==='retry')void store.refresh()
}
onMounted(()=>window.addEventListener('online',recover))
onBeforeUnmount(()=>window.removeEventListener('online',recover))
watch(()=>[space.value?.id,space.value?.status].join('/'),()=>{
 name.value='';customer.value='';confirmArchive.value=false;error.value=''
})
async function submit(action:'create'|'customer'|'archive'){
 const current=space.value
 if(props.checking||saving.value||!home.value||home.value.owner_id!==store.user?.id)return
 if(action==='create'?!!current:!current||archived.value)return
 if(action==='archive'&&!confirmArchive.value)return
 const suffix=action==='create'?'':'/'+encodeURIComponent(current!.id)+(action==='customer'?'/customers':'/archive')
 const body=action==='create'?{name:name.value.trim(),timezone:zone.value}:action==='customer'?
  {name:customer.value.trim()}:{expected_version:current!.version}
 if('name' in body&&!body.name)return
 const key=JSON.stringify([home.value.owner_id,suffix,body])
 if(key!==last.key)last={key,request:newRequestId()}
 saving.value=true;error.value=''
 try{
  await api('/opc/spaces'+suffix,'POST',{...body,request_id:last.request})
  customer.value='';last={key:'',request:''}
  await store.refresh()
  broadcastChange('personal')
 }catch(e){
  if((e as Error).name==='AbortError')return
  const status=(e as {status?:number}).status
  if(status===401||status===403||status===404||status===409)await store.refresh()
  if(home.value)error.value=(e as Error).message
 }finally{saving.value=false}
}
</script>
<template>
 <div class="solo" :aria-busy="checking||saving">
  <header>
   <div class="solo-bar">
    <div class="logo"><DevFlowMark/><b>DevFlow</b></div>
    <a href="/" class="back"><el-icon><ArrowLeft/></el-icon>{{tr('返回团队','Back to team')}}</a>
    <LanguageSwitch/>
    <button class="exit" :aria-label="tr('退出登录','Sign out')" :title="tr('退出登录','Sign out')" @click="$emit('logout')"><el-icon><SwitchButton/></el-icon></button>
   </div>
  </header>
  <main v-if="checking" class="state" role="status">{{tr('正在核对空间权限…','Checking workspace access…')}}</main>
  <main v-else-if="!home" class="state" role="alert">
   <el-icon :size="26"><Lock/></el-icon>
   <h1>{{store.opcError==='mapping'?tr('空间归属需要核对','Workspace ownership needs review'):tr('暂时无法打开工作空间','Workspace unavailable')}}</h1>
   <p v-if="store.opcError==='mapping'">{{tr('请联系管理员核对项目和团队的绑定。','Ask an administrator to check the project and team links.')}}</p>
   <button class="action" @click="store.refresh()">{{tr('重新检查','Try again')}}</button>
  </main>
  <main v-else-if="!space" class="setup">
   <section class="intro">
    <div class="eyebrow"><span/>{{tr('一人公司','Solo workspace')}}</div>
    <h1>{{tr('创建我的工作空间','Create my workspace')}}</h1>
    <p>{{tr('继续使用当前账号。这里的客户和资料只对你开放，团队任务会照常执行。','Use your current account. Customers and files here are private to you. Team tasks keep running.')}}</p>
    <div class="owner"><span class="initial">{{store.user?.name?.slice(0,1)}}</span>
     <div><strong>{{store.user?.name}}</strong><small>{{tr('经营者','Owner')}}</small></div>
    </div>
   </section>
   <form class="card" :aria-label="tr('新建个人空间','New workspace')" @submit.prevent="submit('create')">
    <label for="workspace-name">{{tr('工作空间名称','Workspace name')}}</label>
    <input id="workspace-name" v-model="name" required maxlength="80" autocomplete="off" :placeholder="tr('例如，青竹工作室','For example, Bamboo Studio')">
    <label for="workspace-timezone">{{tr('时区','Time zone')}}</label>
    <select id="workspace-timezone" v-model="zone"><option v-for="item in zones" :key="item">{{item}}</option></select>
    <p class="support">{{tr('用来确定你的工作日期和报告周期。','Used for work dates and reporting periods.')}}</p>
    <p v-if="error" role="alert">{{error}}</p>
    <button class="action" type="submit" :disabled="saving||!name.trim()">{{tr('创建并进入','Create workspace')}}</button>
   </form>
  </main>
  <main v-else class="home">
   <div class="eyebrow"><span/>{{tr('一人公司','Solo workspace')}}</div>
   <div class="heading">
    <h1>{{space.name}}</h1>
    <strong v-if="archived" class="archived">{{tr('已归档','Archived')}}</strong>
   </div>
   <div class="meta">
    <span><el-icon><User/></el-icon>{{store.user?.name}}</span>
    <span><el-icon><Clock/></el-icon>{{space.timezone}}</span>
   </div>
   <Desk :key="space.id+space.status" :space="space" :customers="home.customers"/>
   <div class="columns">
    <section id="solo-customers" class="card customers">
     <h2>{{tr('客户资料','Customers')}} <span>{{home.customers.length}}</span></h2>
     <form v-if="!archived" @submit.prevent="submit('customer')">
      <input v-model="customer" maxlength="80" required autocomplete="off" :aria-label="tr('客户名称','Customer name')" :placeholder="tr('输入客户名称','Customer name')">
      <button class="action" :disabled="saving||!customer.trim()"><el-icon><Plus/></el-icon>{{tr('添加客户','Add customer')}}</button>
     </form>
     <p v-if="error&&!confirmArchive" role="alert">{{error}}</p>
     <ul v-if="home.customers.length">
      <li v-for="row in home.customers" :key="row.id"><span class="initial">{{row.name.slice(0,1)}}</span>{{row.name}} <small>{{row.id.slice(-6)}}</small></li>
     </ul>
     <div v-else class="empty"><el-icon :size="22"><Lock/></el-icon>
      <p>{{tr('暂无客户资料','No customers yet')}}</p>
      <small v-if="!archived">{{tr('这里可以使用和团队相同的客户名称。','You can reuse customer names from your team.')}}</small>
     </div>
    </section>
    <aside>
     <section class="card device">
      <h2><el-icon><Monitor/></el-icon>{{tr('执行设备','Execution device')}}</h2>
      <div class="status" :class="{busy:home.device_busy}">
       <span/>{{home.device_busy?tr('设备占用中','Device busy'):tr('暂无执行占用','No active lease')}}
      </div>
      <p>{{home.device_busy?tr('等待当前执行结束后再使用设备。','Wait for the current run to finish before using the device.'):
       tr('进入空间不会自动派发任务。','Opening a workspace never starts a task.')}}</p>
     </section>
     <section class="protection">
      <h2><el-icon><Lock/></el-icon>{{tr('空间管理','Workspace settings')}}</h2>
      <p v-if="archived">{{tr('历史资料已保留，当前只可查看。','Your archived records are read-only.')}}</p>
      <template v-else>
       <p>{{tr('归档后保留资料，停止新增。团队工作不受影响。','Archiving preserves your records and stops new entries. Team work continues.')}}</p>
       <button v-if="!confirmArchive" class="archive" @click="confirmArchive=true;error=''">{{tr('归档空间','Archive workspace')}}</button>
       <div v-else>
        <p v-if="error" role="alert">{{error}}</p>
        <button class="archive" :disabled="saving" @click="submit('archive')">{{tr('确认归档','Confirm archive')}}</button>
        <button class="cancel" :disabled="saving" @click="confirmArchive=false;error=''">{{tr('取消','Cancel')}}</button>
       </div>
      </template>
     </section>
    </aside>
   </div>
  </main>
 </div>
</template>
<style scoped>
.solo{height:100dvh;overflow:auto;background:#f6f8f7;color:#183a32;--rule:#dce6e1;--green:#14634f;--muted:#586f68;font-size:14px;line-height:1.6}
.solo *{box-sizing:border-box}
header{background:#fff;border-bottom:1px solid var(--rule)}
.solo-bar,.logo,.back,.exit,.eyebrow,.owner,.heading,.meta,.meta>span,h2,.status,.customers form,li,.action{display:flex;align-items:center;gap:10px}
.solo-bar{width:min(1160px,92%);margin:auto;min-height:66px;gap:22px}
.logo{margin-right:auto;color:#143e33;font-size:20px;letter-spacing:-.6px;gap:7px}
.back{color:var(--green);text-decoration:none;font-weight:600;gap:5px;min-height:38px}
.solo button{font:inherit;cursor:pointer}
.exit,.archive,.cancel{color:#405d54;background:transparent;border:0;padding:6px}
.exit{font-size:18px!important}
.solo button:disabled{cursor:default;opacity:.56}
.solo :focus-visible{outline:3px solid #5f9d87;outline-offset:3px}
main{width:min(1060px,90%);margin:auto;overflow-wrap:anywhere}
.setup,.columns{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:clamp(32px,7vw,100px)}
.setup{max-width:980px;align-items:center;padding:clamp(66px,15vh,175px) 0 50px}
.eyebrow{font-size:14px;font-weight:700;color:var(--green);letter-spacing:.05em}
.eyebrow span{width:24px;height:3px;background:#24816b}
h1{font-size:clamp(27px,3.1vw,40px);font-weight:650;margin:14px 0;letter-spacing:-.03em;line-height:1.28}
.intro p{max-width:27em;font-size:16px;line-height:1.8;color:var(--muted);margin:14px 0 26px}
.owner{gap:12px}
.initial{width:40px;height:40px;border-radius:50%;display:grid;place-items:center;flex:none;background:#e0eee6;font-size:16px;font-weight:600;color:#1b654e}
small{display:block;color:var(--muted);font-size:13px}
.card{background:white;border:1px solid var(--rule);box-shadow:0 3px 12px #0d4b3606;border-radius:14px;padding:clamp(22px,3vw,34px)}
label{display:block;color:#233f37;margin-bottom:8px;font-weight:600}
input,select{display:block;width:100%;min-width:0;background:white;color:#193e33;padding:10px 12px;min-height:45px;font:inherit;border:1px solid #bdcfc8;border-radius:7px}
input::placeholder{color:#738a81}
input+label{margin-top:22px}
.support,.device p,.protection p{color:var(--muted);font-size:13px;margin:9px 0 0}
.solo .action{justify-content:center;white-space:nowrap;background:var(--green);border:0;border-radius:7px;font-weight:600;padding:10px 16px;min-height:45px;color:white;gap:6px}
.action:hover:not(:disabled){background:#094e3d}
.setup .action{width:100%;margin-top:28px}
.home{padding:clamp(22px,4vh,40px) 0 48px}
.heading{gap:16px;flex-wrap:wrap}
.archived{background:#e3e8e5;padding:3px 10px;border-radius:6px;color:var(--muted)}
.meta{flex-wrap:wrap;color:var(--muted);gap:8px 20px}
.meta>span{gap:6px;min-width:0}
.columns{margin-top:30px;grid-template-columns:minmax(0,2fr) minmax(260px,1fr);gap:24px;align-items:start}
h2{font-size:17px;font-weight:650;margin:0 0 16px}
h2 span{font-size:13px;font-weight:500;color:var(--muted)}
ul{padding:0;margin:24px 0 0}
li{list-style:none;padding:12px 0;gap:14px;border-top:1px solid #edf1ee}
li .initial{width:32px;height:32px;font-size:14px;border-radius:8px}
.empty{text-align:center;padding:45px 0 22px;color:#638577}
.empty p{color:#35574d;margin:5px 0}
.device,.protection{padding:22px}
.device h2,.protection h2{font-size:15px}
.protection{margin-top:8px}
.status{font-weight:600;color:var(--green);gap:7px}
.status span{display:inline-block;width:8px;height:8px;border-radius:50%;background:currentColor}
.status.busy{color:#97600b}
.solo .archive{color:#94442c;padding:0;margin:12px 12px 0 0;font-weight:600}
.state{max-width:540px;text-align:center;margin:13vh auto}
.state h1{font-size:24px}
.state button{margin:20px auto}
.solo [role=alert] p,.solo p[role=alert]{color:#99452c}
@media(max-width:720px){
 .solo-bar{min-height:57px;gap:8px}
 .logo{font-size:16px;gap:3px}
 .logo svg{width:24px}
 .back{font-size:13px}
 .columns,.setup{grid-template-columns:1fr;gap:18px}
 .setup{padding:36px 0}
 .intro p{font-size:14px;margin:8px 0 16px}
 .owner small{display:inline;margin-left:8px}
 .initial{width:30px;height:30px}
 .home{padding-top:27px}
 .columns{margin-top:21px}
 .customers{padding:17px}
 .customers .action{font-size:13px;padding:9px}
 .customers input{font-size:16px}
 .empty{padding:24px 0 10px}
 .protection{padding:5px 4px 20px}
 .heading{gap:5px 12px}
}
</style>
