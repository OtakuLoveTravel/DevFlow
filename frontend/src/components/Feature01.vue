<script setup lang="ts">
import {fmtDate} from '../domain'
import FeatureWorkspace from './FeatureWorkspace.vue'
import {computed, ref, watch} from 'vue'
import {api} from '../api/client'
import {useAutomationData} from '../automation'
import {locale} from '../i18n'
import {pluginNames} from '../pluginInstall'
import {useWorkspace} from '../stores/workspace'

type Pair = {credential_id:string; project_id:string}
type Option = Pair & {name:string; project:string}
type Subscription = Pair & {id:string; created_at:string}
type Device = {id:string; name:string; version:string; online:boolean; revoked:boolean; paused:boolean; capabilities:string[]; last_seen_at:string}
const store = useWorkspace()
const user = () => store.user?.id
const en = computed(() => locale.value === 'en-US')
const {value:info, error, refresh} = useAutomationData<{options:Option[]; subscriptions:Subscription[]}>(()=>'/integrations', user)
const devices = useAutomationData<{devices:Device[]}>(()=>'/devices', user)
function capability(code:string){
  if(code==='workbench')return en.value?'Workbench':'工作台查询'
  if(code==='execute')return en.value?'Task execution':'任务执行'
  return code
}
const busy = ref(false)
const message = ref('')
const choice = ref<Option>()
const same = (a:Pair,b:Pair) => a.credential_id === b.credential_id && a.project_id === b.project_id
const available = computed(()=>info.value?.options.filter(o=>!info.value?.subscriptions.some(s=>same(o,s))) || [])
watch(available, options=>{choice.value=options[0]}, {immediate:true})
watch(user, ()=>{message.value=''})
function title(sub:Subscription){
  const option=info.value?.options.find(o=>same(o,sub))
  return option ? option.name+' / '+option.project : en.value?'Access unavailable':'授权不可用'
}
async function change(path:string, method:string, body?:Pair){
  if(busy.value)return
  const owner=user()
  busy.value=true
  message.value=''
  try {
    await api(path,method,body)
    if(owner===user())await Promise.all([refresh(),devices.refresh()])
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
function disconnect(d:Device){
  if(window.confirm(en.value?'Revoke this credential and stop its active leases?':'确认吊销此设备凭证并停止其有效租约？'))
    void change('/devices/'+encodeURIComponent(d.id)+'/disconnect','POST')
}
</script>

<template>
<FeatureWorkspace :page="1">

<main class="connections">
  <header>
    <h1>{{en?'Connections':'接入中心'}}</h1>
    <span>{{store.user?.name}} · {{en?'Check the signing fingerprint before pairing. Start with read access.':'配对前核对签名指纹，首次连接建议只开读取权限。'}}</span>
    <button :disabled="busy" @click="refresh(); devices.refresh()">{{en?'Refresh status':'刷新状态'}}</button>
  </header>
  <nav>
    <RouterLink v-for="(label,id) in pluginNames" :key="id" :to="{path:'/automation',query:{install:id}}">
      {{label}} <small v-if="id==='cursor'">{{en?'Experimental':'试验'}}</small> ↗
    </RouterLink>
  </nav>
  <p v-if="message||error||devices.error.value" role="alert">{{message||error||devices.error.value}}</p>
  <section>
    <h2>{{en?'My devices':'我的设备'}}</h2>
    <p v-if="devices.value.value && !devices.value.value.devices.length">{{en?'No devices yet. Open your client and ask for your DevFlow tasks.':'暂无设备。请在已连接的客户端中查询一次我的待办。'}}</p>
    <article v-for="d in devices.value.value?.devices" :key="d.id">
      <div><strong>{{d.name}}</strong> <small>{{en?'Last reported version':'最近上报版本'}} · {{d.version||'—'}}</small>
        <p>{{d.revoked?(en?'Revoked':'已撤销'):d.paused?(en?'Paused':'已暂停'):d.online?(en?'Online':'在线'):(en?'No recent heartbeat':'近期无心跳')}} · {{d.capabilities.map(capability).join(' / ')}}</p>
        <small>{{fmtDate(d.last_seen_at)}}</small>
      </div>
      <button v-if="!d.revoked" :disabled="busy" @click="disconnect(d)">{{en?'Disconnect':'断开设备'}}</button>
    </article>
    <details><summary>{{en?'Reconnect or uninstall':'重连和卸载'}}</summary>
    <p>{{en?'To reconnect, run connect_devflow in the host. To uninstall, disconnect first and remove only the DevFlow entry.':'重连请在宿主调用 connect_devflow。卸载前先断开设备，再仅移除 DevFlow 注册项。'}}</p></details>
  </section>
  <section>
    <h2>{{en?'Task event subscriptions':'任务事件订阅'}} · v1</h2>
    <details><summary>{{en?'Integration instructions':'外部系统接入说明'}}</summary>
    <p>{{en?'Use an independent read credential. Pull new events with Bearer authentication and acknowledge each after processing. Never copy plugin keys.':'使用独立读取凭证，通过 Bearer 认证拉取订阅后的事件，处理成功再逐条确认。不要复制插件密钥。'}}</p></details>
    <form v-if="available.length" @submit.prevent="subscribe">
      <select v-model="choice" :aria-label="en?'Credential and project':'凭证与项目'">
        <option v-for="o in available" :key="o.credential_id+'/'+o.project_id" :value="o">{{o.name}} · {{o.credential_id.slice(0,8)}} / {{o.project}}</option>
      </select>
      <button :disabled="busy||!choice">{{en?'Subscribe':'订阅'}}</button>
    </form>
    <p v-else-if="info">{{en?'No additional eligible projects. Check tasks:read and project access.':'暂无可新增的订阅，请检查 tasks:read 与项目授权。'}}</p>
    <article v-for="s in info?.subscriptions" :key="s.id">
      <div><strong>{{title(s)}}</strong>
        <small>{{fmtDate(s.created_at)}}</small>
        <details><summary>{{en?'Interface details':'接口详情'}}</summary>
        <code>GET /api/v1/integrations/{{s.id}}/events</code>
        <code>POST /api/v1/integrations/{{s.id}}/events/{event_id}/ack</code></details>
      </div>
      <button :disabled="busy" @click="remove(s)">{{en?'Unsubscribe':'取消订阅'}}</button>
    </article>
  </section>
  <RouterLink to="/automation">{{en?'Manage credentials and approvals':'管理凭证与授权'}}</RouterLink>
</main>
</FeatureWorkspace>
</template>

<style scoped>
header,nav,article,form{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
header,article{justify-content:space-between}
header span{color:var(--muted);font-size:13px}
nav{margin:10px 0 14px}
p,details{margin:6px 0;color:var(--muted);font-size:13px}
summary,a{cursor:pointer;color:var(--accent)}
nav a{text-decoration:none}
section{margin:12px 0;padding:10px 0 0;border-top:1px solid var(--line)}
article{border-top:1px solid var(--line);padding:10px 0}
article div{min-width:0}code{display:block;font-size:13px}
button{cursor:pointer}button:disabled{opacity:.55;cursor:default}
[role=alert]{color:var(--el-color-danger)}
</style>
