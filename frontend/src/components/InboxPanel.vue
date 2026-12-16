<script setup lang="ts">
import {fmtDate} from '../domain'
import {computed,onMounted,ref} from 'vue'
import {useRouter} from 'vue-router'
import {query} from '../api/client'
import {label as l,messageTerm,request,useAction} from '../feature03'
import type {Row} from '../domain'

const router=useRouter(), {error,busy,run}=useAction()
const items=ref<Row[]>([]), cursor=ref(''), total=ref(0), filter=ref('all')
const summary=ref<{tasks:number;unread:number;by_kind:Record<string,number>}>()
const channels=ref<string[]>([]), prefs=ref<Row>(), tasks=ref<Row[]>([]), saved=ref(false)
const kinds=computed<Record<string,string>>(()=>({
 all:l('全部','All'),unread:l('未读','Unread'),later:l('稍后','Later'),assigned:l('新分派','Assigned'),
 returned:l('退回修改','Changes requested'),review:l('待验收','Review'),blocked:l('阻塞求助','Blocked'),
 authorization:l('核对 AI 授权','Check AI approval'),due:l('已到期','Due'),stale:l('七天未更新','Inactive for 7 days'),
 failed:l('执行失败','Run failed'),unknown:l('投递待核对','Verify delivery'),following:l('关注','Following'),reminder:l('提醒','Reminder')
}))
const actions=computed<Record<string,string>>(()=>({start:l('开始处理','Start'),submit:l('修改后送验','Revise'),verify:l('核对','Verify'),
 review:l('验收','Review'),help:l('协助处理','Help'),progress:l('更新进度','Update'),open:l('查看','Open')}))
async function load(more=false){
 const previous=more?items.value:[], next=cursor.value
 summary.value=undefined;items.value=[];cursor.value='';total.value=0
 const page=await request('/notifications'+query({filter:filter.value,cursor:more?next:''}))
 items.value=previous.concat(page.items);cursor.value=page.next_cursor;total.value=page.total;summary.value=page.summary
}
async function refresh(){
 prefs.value=undefined;tasks.value=[]
 await load()
 const data=await request('/preferences')
 channels.value=data.channels;prefs.value=data.prefs;tasks.value=data.tasks
}
function act(id:string,action:string){
 run(async()=>{
  try{
   const result=await request('/notifications','POST',{id,action})
   if(action==='open'){await router.push(result.url);return}
  }catch(e){await refresh();throw e}
  await load()
 })
}
function save(){
 run(async()=>{await request('/preferences','PUT',prefs.value);await refresh();saved.value=true})
}
onMounted(()=>run(refresh))
</script>
<template>
 <div class="module03">
  <div class="controls">
   <select v-model="filter" :disabled="busy" :aria-label="l('分类','Category')" @change="run(()=>load())">
    <option v-for="(name,id) in kinds" :key="id" :value="id">{{name}}</option>
   </select>
   <b aria-live="polite">{{total}} {{l('条消息','messages')}}</b>
   <button :disabled="busy" @click="run(refresh)">{{l('刷新','Refresh')}}</button>
  </div>
  <div v-if="summary&&total" class="controls">
   <span>{{summary.tasks}} {{l('个任务','tasks')}} · {{summary.unread}} {{l('条未读','unread')}}</span>
   <button v-for="(count,kind) in summary.by_kind" :key="kind" :disabled="busy||filter==='later'"
           @click="filter=String(kind);run(()=>load())">{{kinds[kind]}} · {{count}}</button>
  </div>
  <details v-if="prefs">
   <summary>{{l('关注与免打扰','Following and quiet hours')}}</summary>
   <div class="controls" @change="saved=false">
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
  <p v-if="error" role="alert">{{error}}</p>
  <p v-else-if="!busy&&!items.length">{{l('当前分类没有消息','No messages in this view')}}</p>
  <article class="notice-row" v-for="item in items" :key="item.id">
   <small>{{item.read?'':'● '}}{{kinds[item.kind]}} · {{messageTerm(item.source)}} · {{fmtDate(item.updated_at)}}</small>
   <p><b>{{item.number}}</b> {{item.title}}</p>
   <div class="controls">
    <button class="primary" :disabled="busy" @click="act(item.id,'open')">{{actions[item.next_action]}}</button>
    <button v-if="!item.read" :disabled="busy" @click="act(item.id,'read')">{{l('标为已读','Mark read')}}</button>
    <button :disabled="busy" @click="act(item.id,item.later?'restore':'later')">{{item.later?l('恢复','Restore'):l('一小时后','Snooze 1h')}}</button>
   </div>
  </article>
  <button v-if="cursor" :disabled="busy" @click="run(()=>load(true))">{{l('加载更多','Load more')}}</button>
 </div>
</template>

<style scoped>
.notice-row{display:grid;grid-template-columns:minmax(130px,20%) minmax(0,1fr) auto;align-items:center;gap:12px}
.notice-row p,.module03 .notice-row .controls{margin:0}
.notice-row small{font-variant-numeric:tabular-nums}
@container (max-width:760px){.notice-row{grid-template-columns:1fr;gap:5px}}
</style>
