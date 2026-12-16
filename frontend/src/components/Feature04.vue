<script setup lang="ts">
import {fmtDate} from '../domain'
import FeatureWorkspace from './FeatureWorkspace.vue'
import {computed,onMounted,ref,watch} from 'vue'
import {api,download,query} from '../api/client'
import {locale} from '../i18n'
import {beijing,label,tr,type Brief,type Timeline,type Risks,type Risk} from '../feature04'
import ProjectMetrics04 from './ProjectMetrics04.vue'
import WorkBrief04 from './WorkBrief04.vue'
import ActivityTimeline from './ActivityTimeline.vue'

import {validDate} from '../reportCenter'
const props=defineProps<{readOnly?:boolean,selection?:Record<string,unknown>}>()
const emit=defineEmits<{navigate:[details:Record<string,string>]}>()
function applySelection(){
 const q=props.selection||{}
 const id=q.project===undefined?projects.value[0]?.id:q.project
 if(!projects.value.some(p=>p.id===id)||typeof id!=='string'||
    (q.view!==undefined&&!['activity','risks','report'].some(view=>view===q.view))||
    (q.date!==undefined&&!validDate(q.date))||
    (q.cadence!==undefined&&!['week','month','day'].some(period=>period===q.cadence))){
  serial++
  busy.value=false
  clear()
  project.value=''
  error.value=tr('工作记录链接无效或项目不可见，请重新选择项目。','Invalid work log link or unavailable project. Select a project.')
  return
 }
 tab.value=typeof q.view==='string'?q.view:'activity'
 day.value=validDate(q.date)?q.date:beijing().slice(0,10)
 cadence.value=typeof q.cadence==='string'?q.cadence:'week'
 project.value=id
}
function remember(){
 if(!project.value||!validDate(day.value))return
 emit('navigate',{project:project.value,view:tab.value,date:day.value,cadence:cadence.value})
}
watch(()=>props.selection,()=>{if(projects.value.length)applySelection()})

const projects=ref<{id:string,name:string}[]>([]),project=ref(''),tab=ref('activity')
const day=ref(beijing().slice(0,10)),cadence=ref('week'),team=ref(false),key=ref('')
const timeline=ref<Timeline>(),brief=ref<Brief>(),risks=ref<Risks>()
const history=ref<{id:string,created_at:string,cadence:string,start:string,team:boolean}[]>([])
const error=ref(''),notice=ref(''),busy=ref(false)
const base=computed(()=>'/feature-04/'+encodeURIComponent(project.value))
const params=computed(()=>({day:day.value,cadence:cadence.value,team:team.value}))
const explanation=ref('')
async function explain(){
 if(!confirm(tr('将当前项目汇总数字发送给已配置的模型，继续？','Send current project totals to the configured model?')))return
 const id=serial
 busy.value=true;error.value=''
 try{
  const result=await api('/dashboard/analysis','POST',{project_id:project.value})
  if(id===serial)explanation.value=result.text
 }catch(e){
  if(id===serial){
   if([401,403,404].includes((e as {status:number}).status))clear()
   error.value=(e as Error).message
  }
 }finally{if(id===serial)busy.value=false}
}
let serial=0
function clear(){timeline.value=brief.value=risks.value=undefined;history.value=[]}
async function load(){
 explanation.value=''
 const id=++serial
 busy.value=true;error.value=''
 try{
  if(!project.value){
   const list=await api('/feature-04/projects')
   if(id!==serial)return
   projects.value=list
   if(list.length)applySelection()
   return
  }
  const path=base.value
  if(tab.value==='activity'){
   const result=await api(path+'/activity')
   if(id===serial)timeline.value=result
  }else if(tab.value==='report'){
   const [result,records]=await Promise.all([api(path+(key.value?'/briefs/'+key.value:'/report'+query(params.value))),api(path+'/briefs')])
   if(id===serial){brief.value=result;history.value=records}
  }else{
   const result=await api(path+'/risks'+query({as_of:day.value}))
   if(id===serial)risks.value=result
  }
 }catch(e){if(id===serial){clear();error.value=(e as Error).message}}
 finally{if(id===serial)busy.value=false}
}
async function write(path:string,body?:unknown){
 const id=serial
 busy.value=true;notice.value=''
 try{
  await api(base.value+path,'POST',body)
  if(id!==serial)return
  notice.value='saved'
  await load()
 }catch(e){if(id===serial){clear();error.value=(e as Error).message;busy.value=false}}
}
function toggle(rule:string,disabled:boolean,r?:Risk){
 write('/rules',{rule,disabled,task_id:r?.task_id,version:r?.version})
}
async function saveFile(fmt:string){
 const id=serial
 try{await download(base.value+'/download'+query({...params.value,fmt,key:key.value,english:locale.value==='en-US'}))}
 catch(e){if(id===serial){clear();error.value=(e as Error).message}}
}
watch(project,()=>{team.value=false})
watch([project,tab,day,cadence,team],()=>{key.value='';notice.value='';clear();if(project.value)void load()})
function recall(){brief.value=undefined;notice.value='';void load()}
onMounted(load)
</script>
<template>
<FeatureWorkspace :page="4">

<section class="f04">
 <div class="tool-strip">
    <nav><button v-for="t in ['activity','risks','report']" :key="t" :aria-pressed="tab===t" @click="tab=t;remember()">{{label(t)}}</button></nav>
    <header class="line">
  <select v-model="project" @change="remember" :aria-label="tr('项目','Project')"><option disabled value="" v-if="!project">{{tr('请选择项目','Select a project')}}</option><option v-for="p in projects" :key="p.id" :value="p.id">{{p.name}}</option></select>
  <button :disabled="busy" @click="load">{{tr('刷新','Refresh')}}</button>
 </header>
  </div>
 <p v-if="error" role="alert">{{error}}</p><p v-if="busy" role="status">{{tr('加载中…','Loading…')}}</p>
 <p v-else-if="notice" role="status">{{tr('已保存','Saved')}}</p>
 <p v-if="!busy&&!projects.length">{{tr('暂无可见项目','No visible projects')}}</p>
 <template v-if="project">
  <div v-if="tab==='report'" class="line report-tools">
   <select v-model="cadence" @change="remember" :aria-label="tr('周期','Period')"><option v-for="p in ['day','week','month']" :key="p" :value="p">{{label(p)}}</option></select>
   <label>{{tr('选择日期','Choose a date')}} <input v-model="day" @change="remember" required type="date"></label>
   <button v-if="!key&&!readOnly" class="primary" :disabled="busy||!brief" @click="write('/briefs'+query(params))">{{tr('保存证据快照','Save evidence snapshot')}}</button>
   <button v-else-if="key" @click="key='';recall()">{{tr('返回最新记录','Back to latest records')}}</button>
  </div>
  <details v-if="tab==='report'">
   <summary>{{tr('导出、历史版本和团队记录','Exports, versions and team records')}}</summary>
   <div class="line">
    <label v-if="!readOnly"><input type="checkbox" v-model="team">{{tr('查看团队记录（项目负责人）','Team records (project leads)')}}</label>
    <select v-model="key" @change="recall" :aria-label="tr('历史版本','Saved versions')"><option value="">{{tr('最新记录','Latest records')}}</option>
     <option v-for="h in history" :key="h.id" :value="h.id">{{h.team?tr('团队','Team'):tr('个人','Personal')}} · {{h.start}} {{label(h.cadence)}} · {{fmtDate(h.created_at)}}</option>
    </select>
   </div>
   <div class="line">
    <button v-for="fmt in ['docx','xlsx','pptx','txt']" :key="fmt" :disabled="busy||!brief" @click="saveFile(fmt)">{{fmt==='txt'?tr('晨会提纲','Stand-up notes'):fmt==='pptx'?'PowerPoint':fmt==='docx'?'Word':'Excel'}}</button>
   </div>
   <small>{{tr('按北京时间统计。保存和下载不会发送邮件。','Dates use Beijing time. Saving and downloading do not send email.')}}</small>
  </details>
  <label v-if="tab==='risks'">{{tr('查看日期','Date')}}<input v-model="day" @change="remember" type="date" required></label>
  <ActivityTimeline v-if="timeline&&tab==='activity'" :key="project" :data="timeline" :base="base" @refresh="load" @error="error=$event"/>
  <WorkBrief04 v-if="brief&&tab==='report'" :brief="brief" :archived="!!key"/>
  <template v-if="risks&&tab==='risks'">
   <p>{{tr('风险基准日','Risk reference date')}} {{risks.as_of}} · {{tr('任务','Tasks')}} {{Object.keys(risks.tasks).length}} · {{label('accepted')}} {{risks.accepted}} · {{tr('缺估时','Missing estimates')}} {{risks.missing_estimates}}</p>
   <small v-if="risks.historical">{{tr('截至当日北京时间 24 时。按已记录的任务变更回看，权限、项目状态、人员容量和风险规则沿用当前设置。','End of day in Beijing. Uses recorded changes with current access, project status, capacity and risk rules.')}}</small>
   <small v-else>{{tr('按查看日期比较到期风险，排除已暂停任务。','Due dates are compared to the selected date. Paused tasks are excluded.')}}</small>
   <p v-if="risks.unknown?.length">{{tr('缺少历史记录，无法判断当时状态','Historical status unavailable')}} · {{risks.unknown.map((id:string)=>risks?.tasks[id]).join(', ')}}</p>
   <details><summary>{{tr('当日到期','Due that day')}} · {{risks.day_planned.length}}</summary>
    <router-link v-for="id in risks.day_planned" :key="id" :to="'/tasks/'+id">{{risks.tasks[id]}} </router-link>
   </details>
   <details><summary>{{tr('当日验收通过（含跨日计划）','Accepted that day, regardless of due date')}} · {{risks.day_complete.length}}</summary>
    <router-link v-for="id in risks.day_complete" :key="id" :to="'/tasks/'+id">{{risks.tasks[id]}} </router-link>
   </details>
   <details><summary>{{tr('本周计划已验收','Accepted this week’s planned tasks')}} · {{risks.week_complete.length}} / {{risks.week_planned.length}}</summary>
    <router-link v-for="id in risks.week_planned" :key="id" :to="'/tasks/'+id">{{risks.week_complete.includes(id)?'✓ ':''}}{{risks.tasks[id]}} </router-link>
   </details>
   <details>
    <summary>{{tr('本周人员负荷','Workload this week')}} · {{risks.week_start}}</summary>
    <small>{{tr('仅计算本周到期且尚未送验的任务。估时、容量或可见范围不完整时不计算占比。','Includes work due this week before review. Incomplete estimates, capacity or visibility hide utilization.')}}</small>
    <p v-for="w in risks.workloads" :key="w.task_ids[0]">
     <strong>{{w.owner||tr('未知','Unknown')}}</strong> · {{w.minutes}} / {{w.capacity??'—'}} min · {{w.utilization==null?tr('占比未知','Unknown utilization'):w.utilization+'%'}}
     <span v-if="w.missing">{{tr('缺估时','Missing estimates')}} {{w.missing}}</span>
     <router-link v-for="id in w.task_ids" :key="id" :to="'/tasks/'+id"> {{risks.tasks[id]}}</router-link>
    </p>
   </details>
   <p v-if="!risks.complete"  >{{tr('仅统计可见范围','Partial visibility')}}</p>
   <p v-if="risks.paused">{{tr('项目已暂停','Project paused')}}</p>
   <details v-if="risks.manage&&!risks.paused&&!risks.historical"><summary>{{tr('启用的风险规则','Enabled rules')}}</summary>
    <label v-for="rule in risks.rules" :key="rule"><input type="checkbox" :disabled="busy" :checked="!risks.disabled.includes(rule)" @change="toggle(rule,!risks.disabled.includes(rule))">{{label(rule)}}</label>
   </details>
   <p v-if="!risks.items.length">{{tr('当前范围没有触发规则','No rules triggered in scope')}}</p>
   <article v-for="r in risks.items" :key="r.rule+r.task_id" :class="{muted:r.dismissed}">
    <div class="line"><b>{{label(r.rule)}}</b><router-link :to="'/tasks/'+r.task_id">{{r.number}} · {{r.title}}</router-link>
     <span>{{tr('建议跟进','Suggested owner')}} · {{r.owner||'—'}}</span>
     <button v-if="risks.manage&&!risks.historical" :disabled="busy" @click="toggle(r.rule,!r.dismissed,r)">{{r.dismissed?tr('恢复提醒','Restore'):tr('标记误报','False positive')}}</button>
    </div>
    <p v-if="typeof r.basis==='object'&&'blocked_until' in r.basis">{{tr('预计解除阻塞','Expected unblock date')}} {{r.basis.blocked_until}} · {{tr('截止','Due')}} {{r.basis.due_date}}</p>
    <p v-else-if="typeof r.basis==='object'">{{r.basis.minutes}} / {{r.basis.capacity}} min · {{r.basis.tasks.join(' · ')}}</p>
    <p v-else-if="r.rule==='blocked'&&r.basis==='historical_blocked'">{{tr('当时处于阻塞状态，未保存原因','Blocked at the time. Reason unavailable.')}}</p>
    <p v-else>{{r.basis}}{{r.rule==='backlog'?' h':''}}</p>
    <small>{{tr('来源','Source')}} {{label(r.source)}} · {{tr('依据时间','Source time')}} {{fmtDate(r.at)}} · {{tr('更新','Updated')}} {{fmtDate(r.updated_at)}}</small>
   </article>
   <button v-if="risks.manage&&!risks.paused&&day===beijing().slice(0,10)" :disabled="busy" @click="explain">{{tr('AI 解读当前项目汇总','Explain current project totals with AI')}}</button>
   <p v-if="explanation" style="white-space:pre-wrap">{{explanation}}</p>
   <ProjectMetrics04 :data="risks"/>
  </template>
 </template>
</section>
</FeatureWorkspace>
</template>
<style scoped>

.f04 :deep(.line),.f04 :deep(form){display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:8px 0}
.f04 :deep(form){align-items:flex-end;padding:14px;background:#f6f8f7;border-radius:0}
.f04 :deep(label){display:inline-flex;flex-wrap:wrap;gap:6px;font-size:13px;align-items:center;max-width:100%;margin-right:8px}
.f04 :deep(form label){flex-direction:column;align-items:flex-start}
.f04 :deep(button),.f04 :deep(input),.f04 :deep(select){border:1px solid #ccd7e4;background:white;color:inherit;border-radius:6px;padding:8px;font:inherit;max-width:100%;min-width:0;box-sizing:border-box}
.f04 :deep(button),.f04 :deep(summary){cursor:pointer}
.f04 :deep(button:hover),.f04 :deep(.primary),.f04 button[aria-pressed=true]{border-color:var(--accent)}
.f04 :deep(button:disabled),.muted{opacity:.6}
.f04 :deep(article){border-top:1px solid #e1e7ef;margin-top:12px;padding:8px 0}
.f04 :deep(p){margin:7px 0}
.f04 :deep(small){color:#556881}
.f04 :deep(a){color:var(--accent);text-decoration:underline;text-underline-offset:3px}
[role=alert]{color:#984117}
.f04 summary{color:var(--accent);font-size:13px;cursor:pointer}
.f04 :deep(:is(.line,form,nav)>*){min-width:0;max-width:100%;box-sizing:border-box}
.f04 :deep(:is(button,a,summary,code)){white-space:normal;overflow-wrap:anywhere}
.f04 :deep(form label){margin:0;flex:1 1 230px}
.f04 :deep(form label>:is(input:not([type=checkbox]),select)){width:100%}
.f04 :deep(form){gap:12px}
.f04 :deep(.line label){margin-right:0}
@container (max-width:700px){
 .f04 .tool-strip>header{width:100%}
 .f04 .tool-strip>header select{flex:1 1 160px;max-width:100%}
 .f04 :deep(form){padding:10px}
}
@container (max-width:480px){
 .f04 :deep(form label){flex-basis:100%}
 .f04 :deep(form>input){width:100%}
 .f04>.line>select{width:100%}
}
</style>
