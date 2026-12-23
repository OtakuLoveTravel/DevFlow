<script setup lang="ts">
import {fmtDate} from '../domain'
import {validCredential} from './subscriptionState'
import DeviceManager from './DeviceManager.vue'
import FeatureWorkspace from './FeatureWorkspace.vue'
import {computed, onMounted, ref, watch} from 'vue'
import {api} from '../api/client'
import {useAutomationData} from '../automation'
import {locale} from '../i18n'
import {pluginNames} from '../pluginInstall'
import {desktop} from '../desktop'
import {useWorkspace} from '../stores/workspace'

type DesktopRelease = {filename:string; version:string; arch:'x64'|'arm64'; size:number; sha256:string}
type Pair = {credential_id:string; project_id:string}
type Option = Pair & {name:string; project:string}
type Subscription = Pair & {id:string; created_at:string}
const store = useWorkspace()
const user = () => store.user?.id
const en = computed(() => locale.value === 'en-US')
const {value:info, error, refresh} = useAutomationData<{options:Option[]; subscriptions:Subscription[]; desktop_releases?:DesktopRelease[]}>(()=>'/integrations', user)
const readOnly=computed(()=>!store.user?.id||store.user.role==='viewer')
const busy = ref(false)
const message = ref('')
const choice = ref<Option>()
const downloads = ref(false)
const connections=ref<{id:string;name:string;active:boolean}[]>([])
async function myConnections(){
  if(!readOnly.value||!user())return
  try{
    const rows=await api('/agent-credentials')
    connections.value=rows.filter((row:{active:boolean})=>validCredential(row))
  }catch(e){message.value=(e as Error).message}
}
async function disconnect(id:string){
  if(busy.value||!window.confirm(en.value?'Disconnect this plugin?':'断开这个插件连接？'))return
  busy.value=true
  try{
    await api('/agent-credentials/'+encodeURIComponent(id),'DELETE')
    await myConnections()
  }catch(e){message.value=(e as Error).message}
  finally{busy.value=false}
}
onMounted(myConnections)
const origin = typeof window==='undefined'?'':window.location.origin
const same = (a:Pair,b:Pair) => a.credential_id === b.credential_id && a.project_id === b.project_id
const subscriptions=computed(()=>info.value?.subscriptions.filter(s=>info.value?.options.some(o=>same(o,s)))||[])
const available = computed(()=>info.value?.options.filter(o=>!info.value?.subscriptions.some(s=>same(o,s))) || [])
watch(available, options=>{choice.value=options[0]}, {immediate:true})
watch(user, ()=>{message.value='';connections.value=[];void myConnections()})
function title(sub:Subscription){
  const option=info.value?.options.find(o=>same(o,sub))
  return option ? option.name+' / '+option.project : ''
}
async function change(path:string, method:string, body?:Pair){
  if(busy.value)return
  const owner=user()
  busy.value=true
  message.value=''
  try {
    await api(path,method,body)
    if(owner===user())await refresh()
  } catch(e) {
    if(owner===user())message.value=(e as Error).message
  } finally {busy.value=false}
}
function subscribe(){
  const o=choice.value
  if(o)void change('/integrations','POST',{credential_id:o.credential_id,project_id:o.project_id})
}
function remove(sub:Subscription){
  if(window.confirm(en.value?'Delete the subscription and receipts?':'删除该订阅及其确认记录？'))
    void change('/integrations/'+encodeURIComponent(sub.id),'DELETE')
}
</script>

<template>
<FeatureWorkspace :page="1" :show-guide="!readOnly">

<main class="connections">
  <header>
    <h2>{{en?'Install a plugin':'安装插件'}}</h2>
    <button v-if="!desktop&&info?.desktop_releases?.length" :aria-expanded="downloads" @click="downloads=!downloads">{{en?'Download desktop app':'下载桌面端'}}</button>
  </header>
  <section class="downloads" v-if="!desktop&&downloads&&info?.desktop_releases?.length">
    <h2>{{en?'Desktop apps':'桌面客户端下载'}}</h2>
    <p v-if="info.desktop_releases.some(item=>item.filename.startsWith('DevFlow-macOS-'))">{{en?'Mac with Apple silicon · macOS 13 or later. This internal build connects through a local tunnel at 127.0.0.1:8000.':'苹果芯片 Mac · macOS 13 及以上。此内部版需要先开通本机 127.0.0.1:8000 到团队服务器的转发。'}}</p>
    <p>{{en?'Extract the ZIP and open DevFlow.exe. Use x64 for Intel or AMD, ARM64 for Windows on Arm.':'解压后双击 DevFlow.exe。英特尔或 AMD 电脑选 x64，搭载 ARM 处理器的电脑选 ARM64。'}}</p>
    <p v-if="origin.startsWith('https://')">{{en?'Team server':'团队服务地址'}} · <code>{{origin}}</code></p>
    <p v-else>{{en?'For use on a different PC, ask your administrator for the team’s HTTPS address.':'在另一台电脑使用时，请向管理员获取团队的 HTTPS 服务地址。'}}</p>
    <article v-for="item in info.desktop_releases" :key="item.filename">
      <div>
        <a :download="item.filename" :href="'/api/v1/integrations/desktop/'+encodeURIComponent(item.filename)">{{item.filename.startsWith('DevFlow-macOS-')?'macOS':'Windows'}} {{item.arch==='x64'?'x64':'ARM64'}} · v{{item.version}}</a>
        <small>{{(item.size/1048576).toFixed(1)}} MB</small>
        <details><summary>SHA-256</summary><code>{{item.sha256}}</code></details>
      </div>
    </article>
    <p>{{en?'Windows · Unsigned internal build. Requires Microsoft Edge WebView2 Runtime.':'Windows 内部试用包未签名，需要 Microsoft Edge WebView2 运行时。'}}</p>
  </section>
  <nav :aria-label="en?'Install a plugin':'安装插件'">
    <RouterLink v-for="(label,id) in pluginNames" :key="id" :to="{path:'/automation',query:{install:id}}">
      {{label}} <small v-if="id==='cursor'">{{en?'Experimental':'试验'}}</small>
    </RouterLink>
  </nav>
  <p v-if="message||error" role="alert">{{message||error}}</p>
  <section>
    <template v-if="readOnly">
      <h2>{{en?'My connections':'我的连接'}}</h2>
      <p v-if="!connections.length">{{en?'No active connections':'暂无连接'}}</p>
      <div v-for="connection in connections" :key="connection.id" class="actions">
        <span>{{connection.name}} · {{connection.id.slice(0,8)}}</span>
        <button :disabled="busy" @click="disconnect(connection.id)">{{en?'Disconnect':'断开连接'}}</button>
      </div>
    </template>
    <template v-else>
      <DeviceManager embedded @changed="refresh"/>
      <details><summary>{{en?'Reconnect or uninstall':'重连和卸载'}}</summary>
      <p>{{en?'To reconnect, ask the app to connect to DevFlow. To uninstall, disconnect here first and then remove the DevFlow plugin in that app.':'要重新连接，请在对应软件的对话里说“连接 DevFlow”。要卸载，先在这里断开设备，再到对应软件里移除 DevFlow 插件。'}}</p></details>
    </template>
  </section>
  <details v-if="!readOnly||subscriptions.length" class="external-apps">
    <summary>{{en?'External integrations':'外部系统订阅'}}</summary>
    <button type="button" :disabled="busy" @click="refresh">{{en?'Refresh subscriptions':'刷新订阅'}}</button>
    <details><summary>{{en?'Integration instructions':'外部系统接入说明'}}</summary>
    <p>{{en?'Use an independent read credential. Pull new events with Bearer authentication and acknowledge each after processing. Never copy plugin keys.':'使用独立读取凭证，通过 Bearer 认证拉取订阅后的事件，处理成功再逐条确认。不要复制插件密钥。'}}</p></details>
    <form v-if="!readOnly&&available.length" @submit.prevent="subscribe">
      <select v-model="choice" :aria-label="en?'Credential and project':'凭证与项目'">
        <option v-for="o in available" :key="o.credential_id+'/'+o.project_id" :value="o">{{o.name}} · {{o.credential_id.slice(0,8)}} / {{o.project}}</option>
      </select>
      <button :disabled="busy||!choice">{{en?'Subscribe':'订阅'}}</button>
    </form>
    <p v-else-if="!readOnly&&info">{{en?'No additional eligible projects. Check tasks:read and project access.':'暂无可新增的订阅，请检查 tasks:read 与项目授权。'}}</p>
    <article v-for="s in subscriptions" :key="s.id">
      <div><strong>{{title(s)}}</strong>
        <small>{{fmtDate(s.created_at)}}</small>
        <details><summary>{{en?'Interface details':'接口详情'}}</summary>
        <code>GET /api/v1/integrations/{{s.id}}/events</code>
        <code>POST /api/v1/integrations/{{s.id}}/events/{event_id}/ack</code></details>
      </div>
      <button :disabled="busy" @click="remove(s)">{{en?'Unsubscribe':'取消订阅'}}</button>
    </article>
  </details>
  <footer v-if="!readOnly" class="actions">
    <RouterLink to="/automation">{{en?'Task subscriptions':'任务订阅'}}</RouterLink>
    <RouterLink to="/settings?tab=mcp">{{en?'Manage credentials and approvals':'管理凭证与授权'}}</RouterLink>
    <a :href="'/api/v1/integrations/help?lang='+locale">{{en?'Help and feedback':'帮助与反馈'}}</a>
  </footer>
</main>
</FeatureWorkspace>
</template>

<style scoped>
.downloads code{user-select:text;display:inline}
.downloads small{margin-left:12px}
header,nav,article,form,.actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
header,article{justify-content:space-between}
header h2{font-size:16px;font-weight:600;margin:0}
nav{margin:10px 0 14px}
p,details{margin:6px 0;color:var(--muted);font-size:13px}
summary,a{cursor:pointer;color:var(--accent)}
nav a{text-decoration:none}
section,.external-apps{margin:12px 0;padding:10px 0 0;border-top:1px solid var(--line)}
article{border-top:1px solid var(--line);padding:10px 0}
article div{min-width:0}code{display:block;font-size:13px}
button{cursor:pointer}button:disabled{opacity:.55;cursor:default}
[role=alert]{color:var(--el-color-danger)}

.connections :is(header,nav,article,form,.actions)>*{min-width:0;max-width:100%;box-sizing:border-box}
.connections :is(a,button,code,summary,strong){white-space:normal;overflow-wrap:anywhere}
.connections article>div{flex:1 1 260px}
.connections :is(header,article,form) button{flex:none}
.connections .external-apps select{flex:1 1 250px}
@container (max-width:440px){
 .connections .actions{width:100%}
 .connections .actions button{flex:1 1 auto}
 .connections .downloads small{display:block;margin:3px 0}
 .connections .external-apps select{flex-basis:100%}
}
</style>
