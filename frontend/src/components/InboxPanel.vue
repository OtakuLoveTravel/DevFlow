<script setup lang="ts">
import {fmtDate} from '../domain'
import {computed,onMounted,ref} from 'vue'
import {useRouter} from 'vue-router'
import {query} from '../api/client'
import {label as l,groupNotices,messageTerm,request,useAction} from '../feature03'
import type {Row} from '../domain'

const props=defineProps<{viewer?:boolean}>()
const router=useRouter(), {error,busy,run}=useAction()
const items=ref<Row[]>([]), cursor=ref(''), total=ref(0), filter=ref('all')
const summary=ref<{tasks:number;unread:number;by_kind:Record<string,number>}>()
const channels=ref<string[]>([]), prefs=ref<Row>(), tasks=ref<Row[]>([]), saved=ref(false)
const kinds=computed<Record<string,string>>(()=>({
 all:l('全部待处理','All pending'),unread:l('未读','Unread'),later:l('稍后','Later'),assigned:l('新分配给我','Assigned to me'),
 returned:l('退回修改','Changes requested'),review:l('待验收','Review'),blocked:l('遇到困难，需协助','Needs help'),
 authorization:l('待确认是否交给 AI','Decide whether AI can work on this'),due:l('已到期','Due'),stale:l('七天未更新','Inactive for 7 days'),
 failed:l('执行失败','Run failed'),unknown:l('发送结果待核对','Check delivery'),following:l('关注','Following'),reminder:l('提醒','Reminder')
}))
const actions=computed<Record<string,string>>(()=>({start:l('查看任务','View task'),submit:l('修改后送验','Revise'),verify:l('核对','Verify'),
 review:l('查看交付','Review delivery'),help:l('协助处理','Help'),progress:l('更新进度','Update'),open:l('查看','Open')}))
const groups=computed(()=>groupNotices(items.value))
const expanded=ref(new Set<string>())
function toggle(key:string){
 if(expanded.value.has(key))expanded.value.delete(key)
 else expanded.value.add(key)
}
function shortDate(at?:string){
 const date=fmtDate(at)
 return date==='—'?date:date.slice(5,16)
}
function primaryAction(row:Row){
 if(row.kind==='review'&&row.delivery_id)return (props.viewer?l('查看交付','View delivery'):actions.value.review)+' v'+row.delivery_version
 return row.task_id?l('查看任务','View task'):l('查看详情','View details')
}
async function load(more=false,keepPage=false){
 const previous=more?items.value:[], next=cursor.value
 const limit=keepPage?Math.min(200,Math.max(50,groups.value.length)):50
 try{
  const page=await request('/notifications'+query({filter:filter.value,cursor:more?next:'',group_tasks:true,limit}))
  items.value=previous.concat(page.items);cursor.value=page.next_cursor;total.value=page.total;summary.value=page.summary
  expanded.value=new Set(groups.value.filter(g=>expanded.value.has(g.key)).map(g=>g.key))
 }catch(e){
  summary.value=undefined;items.value=[];cursor.value='';total.value=0;expanded.value.clear()
  throw e
 }
}
const {busy:loadingPrefs,error:prefsError,run:loadPrefs}=useAction()
function togglePreferences(open:boolean){
 if(!open||prefs.value||props.viewer)return
 return loadPrefs(async()=>{
  const data=await request('/preferences')
  channels.value=data.channels
  prefs.value=data.prefs
  tasks.value=data.tasks
 })
}
function act(id:string,action:string){
 if(props.viewer){
  // 打开消息的 POST 会同时标记已读。只读成员直接进入有权限校验的任务详情。
  const row=items.value.find(item=>item.id===id)
  if(action!=='open'||!row?.task_id)return
  return run(async()=>{
   await router.push({path:'/tasks/'+encodeURIComponent(row.task_id),query:row.delivery_id?{delivery:row.delivery_id}:{}})
  })
 }
 run(async()=>{
  try{
   const result=await request('/notifications','POST',{id,action})
   if(action==='open'){await router.push(result.url);return}
  }catch(e){
   await load()
   if((e as {code?:string}).code==='STALE_NOTIFICATION')
    throw Error(l('这条消息已失效，列表已更新。','This message is no longer current. The list has been refreshed.'))
   throw e
  }
  await load(false,true)
 })
}
function save(){
 if(props.viewer)return
 run(async()=>{await request('/preferences','PUT',prefs.value);await load();saved.value=true})
}
onMounted(()=>run(()=>load()))
</script>
<template>
 <div class="module03">
  <div class="controls">
   <select v-model="filter" :disabled="busy" :aria-label="l('分类','Category')" @change="run(()=>load())">
    <option v-for="(name,id) in kinds" :key="id" :value="id">{{name}}{{filter==='all'&&summary?.by_kind[id]?' · '+summary.by_kind[id]:''}}</option>
   </select>
   <span aria-live="polite" class="counts"><template v-if="summary">{{summary.tasks}} {{l('个任务',summary.tasks===1?'task':'tasks')}} · </template>{{total}} {{l('条消息',total===1?'message':'messages')}}<template v-if="summary"> · {{summary.unread}} {{l('条未读','unread')}}</template></span>
   <button :disabled="busy" @click="run(()=>load())">{{l('刷新','Refresh')}}</button>
  </div>
  <p v-if="error" role="alert">{{error}}</p>
  <p v-else-if="!busy&&!items.length">{{l('当前分类没有消息','No messages in this view')}}</p>
  <article class="notice-row" v-for="group in groups" :key="group.key">
   <div class="notice-title">
    <strong><i v-if="group.unread" class="unread-dot" role="img" :aria-label="kinds.unread"></i>{{group.latest.title}}</strong>
    <small>{{group.reasons.map(kind=>kinds[kind]||kind).join(' · ')}}</small>
   </div>
   <time :datetime="group.latest.updated_at">{{shortDate(group.latest.updated_at)}}</time>
   <div class="controls">
    <button v-if="!viewer||group.primary.task_id" class="open-task" :disabled="busy" @click="act(group.primary.id,'open')">{{primaryAction(group.primary)}}</button>
    <button class="text-action" :aria-expanded="expanded.has(group.key)" @click="toggle(group.key)">{{expanded.has(group.key)?l('收起','Less'):l('更多','More')}}</button>
   </div>
   <ul v-if="expanded.has(group.key)" class="notice-details">
    <li v-for="item in group.messages" :key="item.id">
     <div>
      <span>{{kinds[item.kind]||item.kind}}</span>
      <small>{{item.read?l('已读','Read'):kinds.unread}} · {{shortDate(item.updated_at)}}<template v-if="item.sources?.length||item.source"> · {{(item.sources||[item.source]).map(messageTerm).join(' / ')}}</template></small>
     </div>
     <div class="controls">
      <button v-if="!viewer||item.task_id" class="text-action" :disabled="busy" @click="act(item.id,'open')">{{viewer||item.kind==='review'?primaryAction(item):actions[item.next_action]||l('查看详情','View details')}}</button>
      <button v-if="!viewer" class="text-action" :disabled="busy" @click="act(item.id,item.later?'restore':'later')">{{item.later?l('恢复','Restore'):l('1 小时后提醒','Snooze 1h')}}</button>
      <button v-if="!viewer&&!item.read" class="text-action" :disabled="busy" @click="act(item.id,'read')">{{l('标为已读','Mark read')}}</button>
     </div>
    </li>
   </ul>
  </article>
  <button v-if="cursor" :disabled="busy" @click="run(()=>load(true))">{{l('加载更多','Load more')}}</button>
  <details v-if="!viewer" @toggle="togglePreferences(($event.target as HTMLDetailsElement).open)">
   <summary>{{l('关注与免打扰','Following and quiet hours')}}</summary>
   <p v-if="prefsError" role="alert">{{prefsError}}</p>
   <p v-else-if="loadingPrefs" role="status">{{l('加载中…','Loading…')}}</p>
   <div v-else-if="prefs" class="controls" @change="saved=false">
    <label><input v-model="prefs.push" type="checkbox">{{l('允许规则发送企业摘要','Allow channel digests')}}</label>
    <label v-for="c in channels" :key="c"><input v-model="prefs.muted" type="checkbox" :value="c">{{l('停用','Mute')}} {{messageTerm(c)}}</label>
    <label>{{l('免打扰开始（北京时间）','Quiet from (Beijing)')}}<input v-model.number="prefs.quiet_start" type="number" min="0" max="23"></label>
    <label>{{l('结束','Until')}}<input v-model.number="prefs.quiet_end" type="number" min="0" max="23"></label>
    <label>{{l('关注任务（多选）','Follow tasks (multiple)')}}<select v-model="prefs.following" multiple>
     <option v-for="t in tasks" :key="t.id" :value="t.id">{{t.label}}</option>
    </select></label>
    <button :disabled="busy" @click="save">{{l('保存','Save')}}</button><span v-if="saved">{{l('已保存','Saved')}}</span>
   </div>
  </details>
 </div>
</template>

<style scoped>
.notice-row{display:grid;grid-template-columns:minmax(0,1fr) auto auto;align-items:center;gap:8px 20px}
.notice-row>*{min-width:0;max-width:100%}
.notice-row .notice-title{overflow-wrap:anywhere}
.notice-row strong{font-weight:600}
.notice-row small{display:block;margin-top:3px}
.notice-row time,.counts{color:var(--muted);font-size:13px;font-variant-numeric:tabular-nums}
.unread-dot{display:inline-block;width:6px;height:6px;border-radius:50%;margin:0 7px 2px 0;background:var(--accent)}
.module03 .notice-row .controls{margin:0;gap:8px}
.module03 .notice-row .controls .text-action{background:transparent;border:0;color:var(--accent);font-size:13px;padding-inline:4px}
.module03 .notice-row .controls .text-action:hover{text-decoration:underline}
.module03 .notice-row .controls .open-task{color:var(--accent);font-size:13px}
.notice-details{grid-column:1/-1;list-style:none;padding:0 0 0 14px;margin:0;border-left:2px solid var(--line)}
.notice-details li{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:4px 14px;padding:6px 0;font-size:13px}
.notice-details li+li{border-top:1px solid var(--line)}
.notice-details li>div{min-width:0;overflow-wrap:anywhere}
.module03 summary{font-size:13px;color:var(--muted)}
@container (max-width:620px){
 .notice-row{grid-template-columns:minmax(0,1fr) auto;gap:6px 10px}
 .notice-row>.controls{grid-column:1/-1}
 .notice-row time{align-self:start}
}
@container (max-width:360px){
 .notice-row{grid-template-columns:minmax(0,1fr)}
 .notice-details{padding-left:8px}
}
</style>
