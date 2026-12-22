<script setup lang="ts">
import {fmtDate} from '../domain'
import {computed,ref,watch} from 'vue'
import {beijing,evidenceUrl,kinds,label,tr,type Timeline,type EventRow} from '../feature04'
import {api} from '../api/client'
const props=defineProps<{data:Timeline,base:string}>()
const emit=defineEmits<{refresh:[],error:[message:string]}>()
const outcome=ref(''),task=ref(''),source=ref('manual'),kind=ref('document'),event=ref(''),proof=ref(''),time=ref(beijing()),message=ref('')
const repo=ref(''),pending=ref(false),busy=ref(false),secret=ref(''),reason=ref(''),target=ref(''),editing=ref('')
const needsId=computed(()=>source.value!=='manual'||kind.value==='git')
watch([source,kind],()=>{event.value=''})
const rows=computed(()=>props.data.items.filter(r=>!pending.value||!r.task_id))
const active=computed(()=>props.data.sources.filter(s=>s.enabled))
async function send(path:string,body:unknown,after:(v:any)=>void){
 if(busy.value)return
 busy.value=true
 try{const result=await api(props.base+path,'POST',body);after(result);emit('refresh')}
 catch(e){emit('error',(e as Error).message)}
 finally{busy.value=false}
}
function add(){
 send('/activity',{source:source.value,task_id:task.value||null,kind:kind.value,
  outcome:kind.value==='ci'&&outcome.value||null,...(needsId.value?{event_id:event.value}:{}),occurred_at:time.value+':00+08:00',message:message.value,evidence_ref:proof.value},
 ()=>{event.value=proof.value=message.value='';task.value=''})
}
function bind(name:string,enabled:boolean){
 if(props.data.sources.some(s=>s.name===name)&&!confirm(tr('原令牌将失效，继续？','Invalidate the previous token?')))return
 send('/source',{name,enabled},r=>{secret.value=r.token||'';repo.value='';source.value='manual'})
}
function correct(row:EventRow){
 send('/activity/'+row.id,{task_id:target.value||null,version:row.version,reason:reason.value},()=>{editing.value=''})
}
</script>
<template>
 <details v-if="data.manage&&data.writable">
  <summary>{{tr('仓库与 Webhook','Repositories and webhooks')}}</summary>
  <form @submit.prevent="bind(repo,true)">
   <input v-model.trim="repo" placeholder="owner/repo" required :aria-label="tr('代码仓库','Repository')">
   <button :disabled="busy">{{tr('绑定或重置令牌','Bind or rotate token')}}</button>
  </form>
  <p v-if="secret">{{tr('令牌仅本次显示','Token shown once')}} <code>{{secret}}</code> <button @click="secret=''">{{tr('隐藏','Hide')}}</button></p>
  <p v-for="s in data.sources" :key="s.id">{{s.name}} · <code>/api/v1/feature-04/hooks/{{s.id}}</code>
   <button :disabled="busy" @click="bind(s.name,!s.enabled)">{{s.enabled?tr('停用','Disable'):tr('重新启用','Enable')}}</button></p>
 </details>
 <details v-if="data.writable"><summary>{{tr('登记工作记录','Add work record')}}</summary>
 <form @submit.prevent="add">
  <label>{{tr('来源','Source')}}<select v-model="source"><option value="manual">{{label('manual')}}</option><option v-for="s in active" :key="s.id">{{s.name}}</option></select></label>
  <label>{{tr('类型','Type')}}<select v-model="kind"><option v-for="k in kinds" :key="k" :value="k">{{label(k)}}</option></select></label>
  <label v-if="kind==='ci'">{{tr('结果','Result')}}<select v-model="outcome"><option value="">—</option><option value="failed">{{label('failed')}}</option><option value="succeeded">{{label('succeeded')}}</option></select></label>
  <label v-if="needsId">{{kind==='git'?tr('提交哈希','Commit SHA'):tr('来源事件编号','Source event ID')}}<input v-model.trim="event" required :placeholder="kind==='git'?tr('完整提交哈希','Full SHA'):'ID'"></label>
  <label>{{tr('发生时间','Occurred')}} UTC+8<el-date-picker v-model="time" type="datetime" format="YYYY-MM-DD HH:mm" value-format="YYYY-MM-DDTHH:mm" :clearable="false" style="max-width:100%"/></label>
  <label>{{tr('证据链接或编号','Evidence URL or ID')}}<input v-model.trim="proof" required :placeholder="tr('如文档链接或测试单号','Document link or test ID')"></label>
  <label>{{tr('归属任务','Task')}}<select v-model="task"><option value="">{{tr('按任务号匹配','Match by number')}}</option><option v-for="t in data.tasks" :key="t.id" :value="t.id">{{t.number}} · {{t.title}}</option></select></label>
  <label v-if="!task">{{tr('提交说明（仅用于匹配）','Message for matching only')}}<input v-model="message"></label>
  <button class="primary" :disabled="busy">{{tr('保存记录','Save record')}}</button>
 </form></details>
 <label><input type="checkbox" v-model="pending">{{tr('仅待确认','Pending only')}} · {{rows.length}}</label>
 <p v-if="!rows.length">{{tr('暂无活动','No activity')}}</p>
 <article v-for="r in rows" :key="r.id">
  <div class="line"><strong>{{label(r.kind)}} {{r.outcome?label(r.outcome):''}} · {{label(r.source)}}</strong>
   <small>{{fmtDate(r.occurred_at)}} · {{r.automated?tr('自动采集','Webhook'):tr('主动登记','Recorded')}}</small>
   <router-link v-if="r.task_id" :to="'/tasks/'+r.task_id">{{r.number}}</router-link><b v-else>{{tr('待确认','Pending')}}</b>
   <button v-if="r.editable" @click="editing=editing===r.id?'':r.id;target='';reason=''">{{tr('调整归属','Relink')}}</button>
  </div>
  <details><summary>{{tr('查看原始记录','View source')}}</summary>
  <template v-if="r.source!=='manual'||!r.event_id.startsWith('manual:')"><code>{{r.event_id}}</code> · </template><a v-if="evidenceUrl(r.evidence_ref)" :href="evidenceUrl(r.evidence_ref)" target="_blank" rel="noopener noreferrer">{{r.evidence_ref}}</a><span v-else>{{r.evidence_ref}}</span></details>
  <form v-if="editing===r.id" @submit.prevent="correct(r)">
   <select v-model="target" :aria-label="tr('任务','Task')"><option value="">{{tr('移至待确认','Unlink')}}</option><option v-for="t in data.tasks" :key="t.id" :value="t.id">{{t.number}} · {{t.title}}</option></select>
   <input v-model.trim="reason" required :placeholder="tr('调整原因','Reason')"><button :disabled="busy||target===(r.task_id||'')">{{tr('确认','Confirm')}}</button>
  </form>
  <details v-if="r.history.length"><summary>{{tr('纠错记录','Corrections')}}</summary><p v-for="h in r.history" :key="h.at">{{fmtDate(h.at)}} · {{h.before||'—'}} → {{h.after||'—'}} · {{h.reason}}</p></details>
 </article>
</template>
