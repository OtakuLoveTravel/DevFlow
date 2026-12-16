<script setup lang="ts">
import {computed,ref,watch,onMounted,onUnmounted} from 'vue'
import {useRoute} from 'vue-router'
import {ArrowDown,Refresh,Search} from '@element-plus/icons-vue'
import {activeRelayStates,relayPhase,relayLabel,relayNext} from '../desktop'
import {api} from '../api/client'
import {fmtDate,nameOf,type Row} from '../domain'
import {useWorkspace} from '../stores/workspace'
import {useAutomationData} from '../automation'
import {t} from '../i18n'

const props=defineProps<{standalone?:boolean}>()
const emit=defineEmits<{revoked:[]}>()
const store=useWorkspace()
const route=useRoute()
const opened=ref(false)
watch(()=>route.query.relay,v=>{opened.value=props.standalone||v==='1'},{immediate:true})
const {value:relays,error,refresh,loading,revalidate}=useAutomationData<Row[]>(()=>opened.value?'/workbench/relays?include_pending=true':'',()=>store.user?.id)
const busy=ref(''),failure=ref<{id:string;message:string}>(),keyword=ref('')
const mode=ref<'all'|'pending'|'active'|'history'>('all')
const active=(row:Row)=>activeRelayStates.includes(row.state)
const tabs=computed(()=>{
 const total=relays.value?.length??0
 const waiting=relays.value?.filter(r=>r.state==='pending').length??0
 const current=relays.value?.filter(active).length??0
 return [
  {key:'all',name:t('全部'),count:total},
  {key:'pending',name:t('等你确认'),count:waiting},
  {key:'active',name:t('进行中'),count:current},
  {key:'history',name:t('历史记录'),count:total-current-waiting},
 ] as const
})
const rows=computed(()=>(relays.value??[]).filter(r=>{
 const visible=mode.value==='all'||(mode.value==='pending'?r.state==='pending':
   mode.value==='active'?active(r):r.state!=='pending'&&!active(r))
 return visible&&[r.number,r.title].join(' ').toLowerCase().includes(keyword.value.trim().toLowerCase())
}))
let generation=0
function resume(){
 if(opened.value&&!document.hidden&&!busy.value&&!loading.value&&store.user?.id)void revalidate()
}
function retry(){
 failure.value=undefined
 void refresh()
}
watch(()=>store.user?.id,()=>{
 generation++
 busy.value='';failure.value=undefined;keyword.value='';mode.value='all'
},{flush:'sync'})
// 对话可在独立窗口发起首个请求。只更新可见的接力页，不刷新整页或打断确认。
const visible=ref(false)
function visibility(){
 visible.value=!document.hidden
 if(visible.value)resume()
}
watch([relays,opened,visible,busy,loading,error,()=>store.user?.id],([list,show,seen,writing,reading,problem,user],_,cleanup)=>{
 if(!props.standalone||!show||!seen||!user||writing||reading||(!list&&!problem))return
 const moving=list?.some(row=>row.state==='pending'||active(row))
 const timer=window.setTimeout(resume,problem?30000:moving?5000:12000)
 cleanup(()=>window.clearTimeout(timer))
})
const canFilter=computed(()=>!!keyword.value||mode.value!=='all'||(relays.value?.length??0)>5)
onMounted(()=>{
 visible.value=!document.hidden
 window.addEventListener('focus',resume)
 document.addEventListener('visibilitychange',visibility)
 window.addEventListener('online',resume)
})
onUnmounted(()=>{
 generation++
 window.removeEventListener('focus',resume)
 document.removeEventListener('visibilitychange',visibility)
 window.removeEventListener('online',resume)
})
async function revoke(id:string){
 if(busy.value)return
 const owner=generation
 busy.value=id
 failure.value=undefined
 try{
  await api('/workbench/relays/'+encodeURIComponent(id)+'/revoke','POST',{})
  if(owner!==generation)return
  // 撤销已生效。父页和本页独立读取，任一读取失败都不重试撤销。
  emit('revoked')
  await refresh()
 }catch(e){if(owner===generation)failure.value={id,message:(e as Error).message}}
 finally{if(owner===generation)busy.value=''}
}
</script>
<template>
 <section class="relay-panel" :class="{inline:!standalone}">
  <button v-if="!standalone" class="toggle" type="button" :aria-expanded="opened" @click="opened=!opened">
   <el-icon :class="{closed:!opened}"><ArrowDown/></el-icon>{{t('Codex 自动接力')}}
  </button>
  <template v-if="opened">
   <div class="relay-toolbar">
    <nav v-if="canFilter" :aria-label="t('接力记录')">
     <button v-for="tab in tabs" :key="tab.key" type="button" :aria-pressed="mode===tab.key" @click="mode=tab.key">
      {{tab.name}} <span v-if="relays">{{tab.count}}</span>
     </button>
    </nav>
    <strong v-else>{{t('接力记录')}}</strong>
    <div class="relay-actions">
     <label v-if="canFilter"><el-icon><Search/></el-icon>
      <input v-model="keyword" type="search" :placeholder="t('搜索任务号或标题')" :aria-label="t('搜索任务号或标题')">
     </label>
     <button type="button" class="refresh" :disabled="loading||!!busy" @click="retry"><el-icon><Refresh/></el-icon>{{t('刷新')}}</button>
    </div>
   </div>
   <p v-if="error" role="alert">{{error}}</p>
   <p v-else-if="loading" class="empty">{{t('正在读取接力记录…')}}</p>
   <p v-else-if="!rows.length" class="empty">{{keyword.trim()?t('没有匹配的任务'):t('暂无接力记录')}}</p>
   <div v-else class="records">
    <article v-for="r in rows" :key="r.relay_id" class="columns">
     <div class="primary">
      <RouterLink :to="'/tasks/'+r.task_id">{{r.title}}</RouterLink>
      <small v-if="r.state==='pending'">{{r.number}} · {{r.device_name}} · {{fmtDate(r.expires_at)}} {{t('到期')}}</small>
      <small v-else>{{r.number}} · {{t('{sessions} 个会话 · 已交接 {count} 次',{sessions:r.session_count??0,count:r.handoffs_completed??0})}}
       <template v-if="r.state==='submitted'&&r.latest_delivery_version"> · {{t('最新交付')}} v{{r.latest_delivery_version}}</template>
      </small>
     </div>
     <div class="status">
      <b :class="{alive:active(r),pending:r.state==='pending'}">{{relayLabel(relayPhase(r),r.task_status)}}</b>
      <small v-if="active(r)">{{relayNext(relayPhase(r),r.task_status)}} · {{fmtDate(r.expires_at)}} {{t('到期')}}</small>
      <small v-else-if="r.state==='submitted'&&r.task_status==='pending_review'&&r.acceptor_id">{{t('验收人')}} · {{nameOf(store.users,r.acceptor_id)}}</small>
      <small v-else-if="r.state==='submitted'&&r.task_status!=='accepted'">{{relayNext(relayPhase(r),r.task_status)}}</small>
      <small v-if="r.state==='launching'">{{t('若没有新会话，请先核对 Codex 侧栏。确认启动失败后可撤销，再到「执行进度」核对冻结状态。')}}</small>
     </div>
     <div class="links">
      <RouterLink v-if="r.state==='pending'" class="review" :to="{path:'/automation',query:{relay:'1',review:r.relay_id}}">{{t('查看并确认')}}</RouterLink>
      <RouterLink v-else :to="'/office?task='+r.task_id">{{t('步骤回放')}}</RouterLink>
      <button v-if="active(r)" class="danger" type="button" :disabled="!!busy" @click="revoke(r.relay_id)">{{t('撤销接力')}}</button>
     </div>
     <p v-if="failure?.id===r.relay_id" class="row-error" role="alert">{{failure?.message}}</p>
    </article>
   </div>
   <p v-if="relays?.some(active)" class="caution">{{t('撤销会立即阻止后续平台写入和接力。已启动的本机命令可能仍需在 Codex 停止。')}}</p>
  </template>
 </section>
</template>
<style scoped>
.relay-panel{container-type:inline-size;color:#1d302c;font:inherit;font-size:14px;line-height:1.55;overflow-wrap:anywhere}
.row-error{grid-column:1/-1;margin:0;color:#9a3412}
.inline{border-bottom:1px solid #dfe7e4}
button{font:inherit;background:none;border:0;padding:0;display:inline-flex;align-items:center;gap:5px;cursor:pointer;color:#415752}
button:disabled{opacity:.5;cursor:default}
button:hover,a:hover{color:#125241;text-decoration:underline}
.relay-toolbar,nav,.relay-actions,label{display:flex;align-items:center;gap:10px}
.relay-toolbar{flex-wrap:wrap;justify-content:space-between;border-bottom:1px solid #dfe7e4;padding:0 0 9px}
nav{gap:6px 18px;flex-wrap:wrap}
nav button{border-bottom:2px solid transparent;min-height:32px;white-space:nowrap}
nav button[aria-pressed=true]{color:#166553;font-weight:600}
nav button[aria-pressed=true]{border-bottom-color:currentColor}
nav span{font-variant-numeric:tabular-nums;font-size:13px}
.toggle{padding:12px 0;font-weight:600}
.closed{transform:rotate(-90deg)}
label,.refresh{height:32px;border:1px solid #cfdcd6;padding:0 9px;border-radius:6px;font-size:13px}
label{color:#667772;gap:5px;flex:1;min-width:120px}
label:focus-within{border-color:#166553;box-shadow:0 0 0 2px #e5f3ee}
input{font:inherit;width:185px;min-width:0;outline:none;border:0;color:#1d302c}
.columns{display:grid;grid-template-columns:minmax(0,1fr) minmax(130px,24%) auto;gap:14px;padding:16px 0;align-items:center;border-bottom:1px solid #e3ebe7}
.columns>div{min-width:0}
.pending{color:#915500}
.relay-actions{max-width:100%}
.links .review{color:white;background:#166553;border-radius:5px;display:inline-block;padding:6px 12px}
.links .review:hover{background:#115445;color:white}
a{color:#166553}
.primary a{font-weight:600;color:#1d302c}
small,.caution{display:block;color:#667772;margin-top:5px;font-size:13px}
b{font-weight:500}.alive{color:#166553}
.links{display:grid;gap:6px;justify-items:end;font-size:13px}
.empty{text-align:center;color:#667772;padding:42px 12px;border-bottom:1px solid #dfe7e4}
.danger,[role=alert]{color:#a64129}
@container (max-width:735px){
 .columns{grid-template-columns:minmax(0,1fr) auto;gap:10px 18px;padding:14px 0}
 .primary{grid-column:1/-1}
 .links{display:flex;gap:18px}
 .relay-actions:has(label){width:100%;padding-top:9px}
 input{width:100%}
}
</style>
