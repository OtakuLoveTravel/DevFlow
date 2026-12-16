<script setup lang="ts">
import {computed,ref,watch,onMounted,onUnmounted} from 'vue'
import {useRoute} from 'vue-router'
import {ArrowDown,Refresh,Search} from '@element-plus/icons-vue'
import {activeRelayStates,relayLabel,relayNext} from '../desktop'
import {api} from '../api/client'
import {fmtDate,nameOf,type Row} from '../domain'
import {useWorkspace} from '../stores/workspace'
import {useAutomationData} from '../automation'
import {t} from '../i18n'

const props=defineProps<{standalone?:boolean}>()
const store=useWorkspace()
const route=useRoute()
const opened=ref(false)
watch(()=>route.query.relay,v=>{opened.value=props.standalone||v==='1'},{immediate:true})
const {value:relays,error,refresh,loading}=useAutomationData<Row[]>(()=>opened.value?'/workbench/relays':'',()=>store.user?.id)
const busy=ref(''),failure=ref(''),keyword=ref('')
const mode=ref<'all'|'active'|'history'>('all')
const active=(row:Row)=>activeRelayStates.includes(row.state)
const tabs=computed(()=>{
 const total=relays.value?.length??0
 const current=relays.value?.filter(active).length??0
 return [
  {key:'all',name:t('全部'),count:total},
  {key:'active',name:t('进行中'),count:current},
  {key:'history',name:t('历史记录'),count:total-current},
 ] as const
})
const rows=computed(()=>(relays.value??[]).filter(r=>{
 const visible=mode.value==='all'||active(r)===(mode.value==='active')
 return visible&&[r.number,r.title].join(' ').toLowerCase().includes(keyword.value.trim().toLowerCase())
}))
function resume(){
 if(props.standalone&&opened.value&&!document.hidden&&!busy.value&&!loading.value)void refresh()
}
onMounted(()=>window.addEventListener('focus',resume))
onUnmounted(()=>window.removeEventListener('focus',resume))
async function revoke(id:string){
 if(busy.value)return
 busy.value=id
 failure.value=''
 try{
  await api('/workbench/relays/'+encodeURIComponent(id)+'/revoke','POST',{})
  await refresh()
 }catch(e){failure.value=(e as Error).message}
 finally{busy.value=''}
}
</script>
<template>
 <section class="relay-panel" :class="{inline:!standalone}">
  <button v-if="!standalone" class="toggle" type="button" :aria-expanded="opened" @click="opened=!opened">
   <el-icon :class="{closed:!opened}"><ArrowDown/></el-icon>{{t('Codex 自动接力')}}
  </button>
  <template v-if="opened">
   <div class="relay-toolbar">
    <nav :aria-label="t('接力记录')">
     <button v-for="tab in tabs" :key="tab.key" type="button" :aria-pressed="mode===tab.key" @click="mode=tab.key">
      {{tab.name}} <span v-if="relays">{{tab.count}}</span>
     </button>
    </nav>
    <div class="relay-actions">
     <label><el-icon><Search/></el-icon>
      <input v-model="keyword" type="search" :placeholder="t('搜索任务号或标题')" :aria-label="t('搜索任务号或标题')">
     </label>
     <button type="button" class="refresh" :disabled="loading||!!busy" @click="refresh"><el-icon><Refresh/></el-icon>{{t('刷新')}}</button>
    </div>
   </div>
   <p v-if="error||failure" role="alert">{{error||failure}}</p>
   <p v-else-if="loading" class="empty">{{t('正在读取接力记录…')}}</p>
   <p v-else-if="!rows.length" class="empty">{{keyword.trim()?t('没有匹配的任务'):t('暂无接力记录')}}</p>
   <div v-else class="records">
    <div class="columns labels" aria-hidden="true">
     <span>{{t('任务')}}</span><span>{{t('接力进度')}}</span><span>{{t('进展与下一步')}}</span><span>{{t('操作')}}</span>
    </div>
    <article v-for="r in rows" :key="r.relay_id" class="columns">
     <div class="primary">
      <RouterLink :to="'/tasks/'+r.task_id">{{r.title}}</RouterLink>
      <small>{{r.number}} · {{r.branch}}<template v-if="r.created_at"> · {{fmtDate(r.created_at)}}</template></small>
     </div>
     <div>
      <b :class="{alive:active(r)}">{{relayLabel(r.state)}}</b>
      <small>{{t('{sessions} 个会话 · 已交接 {count} 次',{sessions:r.session_count??0,count:r.handoffs_completed??0})}}</small>
     </div>
     <div>
      {{relayNext(r.state,r.task_status)}}
      <small v-if="active(r)">{{t('剩余接力')}} {{r.remaining_handoffs}} / {{r.max_handoffs}} · {{fmtDate(r.expires_at)}} {{t('到期')}}</small>
      <small v-else-if="r.state==='submitted'&&r.latest_delivery_version">
       {{t('最新交付')}} v{{r.latest_delivery_version}}
       <template v-if="r.acceptor_id && r.task_status==='pending_review'"> · {{nameOf(store.users,r.acceptor_id)}}</template>
      </small>
      <small v-if="r.state==='launching'">{{t('若没有新会话，请先核对 Codex 侧栏。确认启动失败后可撤销，再到「执行进度」核对冻结状态。')}}</small>
     </div>
     <div class="links">
      <RouterLink :to="'/office?task='+r.task_id">{{t('步骤回放')}}</RouterLink>
      <button v-if="active(r)" class="danger" type="button" :disabled="!!busy" @click="revoke(r.relay_id)">{{t('撤销接力')}}</button>
     </div>
    </article>
   </div>
   <p v-if="relays?.some(active)" class="caution">{{t('撤销会立即阻止后续平台写入和接力。已启动的本机命令可能仍需在 Codex 停止。')}}</p>
   <p v-if="!standalone&&!relays?.length&&!loading" class="caution">{{t('在已配对的 Codex 项目中新开对话，发送“用 DevFlow 无人值守接力处理任务”，并附上任务编号。核对链接并授权一次后，保持对话运行。')}}</p>
  </template>
 </section>
</template>
<style scoped>
.relay-panel{container-type:inline-size;color:#1d302c;font:inherit;font-size:14px;line-height:1.55;overflow-wrap:anywhere}
.inline{border-bottom:1px solid #dfe7e4}
button{font:inherit;background:none;border:0;padding:0;display:inline-flex;align-items:center;gap:5px;cursor:pointer;color:#415752}
button:disabled{opacity:.5;cursor:default}
button:hover,a:hover{color:#125241;text-decoration:underline}
.relay-toolbar,nav,.relay-actions,label{display:flex;align-items:center;gap:10px}
.relay-toolbar{flex-wrap:wrap;justify-content:space-between;border-bottom:1px solid #dfe7e4;padding:0 0 9px}
nav{gap:22px;flex-wrap:wrap}
nav button{position:relative;min-height:32px;white-space:nowrap}
nav button[aria-pressed=true]{color:#166553;font-weight:600}
nav button[aria-pressed=true]::after{content:"";height:2px;background:#166553;position:absolute;bottom:-10px;left:0;right:0}
nav span{font-variant-numeric:tabular-nums;font-size:13px}
.toggle{padding:12px 0;font-weight:600}
.closed{transform:rotate(-90deg)}
label,.refresh{height:32px;border:1px solid #cfdcd6;padding:0 9px;border-radius:6px;font-size:13px}
label{color:#667772;gap:5px;flex:1;min-width:120px}
label:focus-within{border-color:#166553;box-shadow:0 0 0 2px #e5f3ee}
input{font:inherit;width:185px;min-width:0;outline:none;border:0;color:#1d302c}
.columns{display:grid;grid-template-columns:minmax(0,1.65fr) minmax(125px,.86fr) minmax(130px,1.1fr) minmax(78px,.46fr);gap:18px;padding:15px 12px;align-items:start;border-bottom:1px solid #e3ebe7}
.labels{padding:8px 12px;background:#f6f8f7;font-size:13px;color:#586963}
a{color:#166553}
.primary a{font-weight:600;color:#1d302c}
small,.caution{display:block;color:#667772;margin-top:5px;font-size:13px}
b{font-weight:500}.alive{color:#166553}
.links{display:grid;gap:6px;justify-items:start;font-size:13px}
.empty{text-align:center;color:#667772;padding:42px 12px;border-bottom:1px solid #dfe7e4}
.danger,[role=alert]{color:#a64129}
@container (max-width:735px){
 .columns{grid-template-columns:1fr 1fr;gap:10px 18px;padding:14px 0}
 .primary,.links{grid-column:1/-1}
 .links{display:flex;gap:18px}
 .labels{display:none}
 .relay-actions{width:100%;padding-top:9px}
 input{width:100%}
}
</style>
