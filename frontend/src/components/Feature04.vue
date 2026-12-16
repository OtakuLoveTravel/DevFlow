<script setup lang="ts">
import {fmtDate} from '../domain'
import FeatureWorkspace from './FeatureWorkspace.vue'
import {computed,onMounted,ref,watch} from 'vue'
import {api,download,query} from '../api/client'
import {locale} from '../i18n'
import {beijing,label,tr,evidenceUrl,type Brief,type Timeline,type Risks,type Risk} from '../feature04'
import ActivityTimeline from './ActivityTimeline.vue'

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
   projects.value=list;project.value=list[0]?.id||''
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
watch([project,tab,day,cadence,team],()=>{key.value='';notice.value='';clear();void load()})
function recall(){brief.value=undefined;notice.value='';void load()}
onMounted(load)
</script>
<template>
<FeatureWorkspace :page="4">

<section class="f04">
 <div class="tool-strip">
    <nav><button v-for="t in ['activity','risks','report']" :key="t" :aria-pressed="tab===t" @click="tab=t">{{label(t)}}</button></nav>
    <header class="line">
  <h2>{{tr('活动与交付分析','Activity and delivery')}}</h2>
  <select v-model="project" :aria-label="tr('项目','Project')"><option v-for="p in projects" :key="p.id" :value="p.id">{{p.name}}</option></select>
  <button :disabled="busy" @click="load">{{tr('刷新','Refresh')}}</button>
 </header>
  </div>
 <p v-if="error" role="alert">{{error}}</p><p v-if="busy" role="status">{{tr('加载中…','Loading…')}}</p>
 <p v-else-if="notice" role="status">{{tr('已保存','Saved')}}</p>
 <p v-if="!busy&&!projects.length">{{tr('暂无可见项目','No visible projects')}}</p>
 <template v-if="project">
  <div v-if="tab!=='activity'" class="line">
   <label>{{tr('基准日','Reference date')}} UTC+8<input v-model="day" type="date"></label>
   <template v-if="tab==='report'">
    <select v-model="cadence" :aria-label="tr('周期','Period')"><option v-for="p in ['day','week','month']" :key="p" :value="p">{{label(p)}}</option></select>
    <label><input type="checkbox" v-model="team">{{tr('项目团队（负责人）','Project team (managers)')}}</label>
    <select v-model="key" @change="recall" :aria-label="tr('历史记录','History')"><option value="">{{tr('实时预览','Live preview')}}</option>
     <option v-for="h in history" :key="h.id" :value="h.id">{{h.team?tr('团队','Team'):tr('个人','Personal')}} · {{h.start}} {{label(h.cadence)}} · {{fmtDate(h.created_at)}}</option>
    </select>
   </template>
  </div>
  <ActivityTimeline v-if="timeline&&tab==='activity'" :key="project" :data="timeline" :base="base" @refresh="load" @error="error=$event"/>
  <template v-if="brief&&tab==='report'">
   <div class="line">
    <strong>{{brief.team?tr('团队','Team'):tr('个人','Personal')}} · {{brief.start}} → {{brief.end_exclusive}} {{tr('（不含）','(exclusive)')}}</strong>
    <button v-if="!key" class="primary" :disabled="busy" @click="write('/briefs'+query(params))">{{tr('保存证据快照','Save evidence snapshot')}}</button>
    <button v-for="fmt in ['docx','xlsx','pptx','txt']" :key="fmt" @click="saveFile(fmt)">{{fmt==='txt'?tr('晨会提纲','Stand-up'):fmt.toUpperCase()}}</button>
   </div>
   <small>{{tr('按发生时间归集证据，状态和下一步以查询时为准。预览不保存、不发信。','Evidence uses event time. Status and next steps reflect query time. Preview does not save or send.')}}</small>
   <div class="cards"><div v-for="(values,k) in brief.standup" :key="k"><b>{{label(k)}} · {{values.length}}</b><p>{{values.join(' · ')||'—'}}</p></div></div>
   <p v-if="!brief.items.length">{{tr('本期没有可见记录','No visible records this period')}}</p>
   <article v-for="i in brief.items" :key="i.task_id">
    <div class="line"><router-link :to="'/tasks/'+i.task_id">{{i.number}} · {{i.title}}</router-link>
     <span>{{label(i.status)}} → {{label(i.next_step)}}</span><b v-if="i.risk">{{label(i.risk)}}</b>
     <small v-if="i.missing">{{tr('本期缺证据','No evidence in period')}}</small></div>
    <p v-if="i.accepted_at">{{label('accepted')}} · {{fmtDate(i.accepted_at)}}</p>
    <p v-for="e in i.evidence" :key="e.id">{{fmtDate(e.at)}} · {{label(e.kind)}} {{e.outcome?label(e.outcome):''}} {{e.minutes?e.minutes+' min':''}} {{e.source?.split(':')[0]}}
     <a v-if="e.ref&&evidenceUrl(e.ref)" :href="evidenceUrl(e.ref)" target="_blank" rel="noopener noreferrer">{{e.ref}}</a><code v-else>{{e.ref||e.id}}</code></p>
   </article>
  </template>
  <template v-if="risks&&tab==='risks'">
   <p>{{risks.start||'—'}} → {{risks.as_of}} · {{tr('任务','Tasks')}} {{Object.keys(risks.tasks).length}} · {{label('accepted')}} {{risks.accepted}} · {{tr('缺估时','Missing estimates')}} {{risks.missing_estimates}}</p>
   <small>{{tr('当前任务按基准日比较，排除已暂停任务。时长显示中位小时数，AI 按有上报的执行批次去重。','Current tasks compared to reference date. Paused tasks excluded. Median hours and distinct reported AI attempts.')}}</small>
   <details><summary>{{tr('当日到期','Due that day')}} · {{risks.day_planned.length}}</summary>
    <router-link v-for="id in risks.day_planned" :key="id" :to="'/tasks/'+id">{{risks.tasks[id]}} </router-link>
   </details>
   <details><summary>{{tr('当日验收通过（含跨日计划）','Accepted that day, regardless of due date')}} · {{risks.day_complete.length}}</summary>
    <router-link v-for="id in risks.day_complete" :key="id" :to="'/tasks/'+id">{{risks.tasks[id]}} </router-link>
   </details>
   <details><summary>{{tr('本周计划已验收','Accepted this week’s planned tasks')}} · {{risks.week_complete.length}} / {{risks.week_planned.length}}</summary>
    <router-link v-for="id in risks.week_planned" :key="id" :to="'/tasks/'+id">{{risks.week_complete.includes(id)?'✓ ':''}}{{risks.tasks[id]}} </router-link>
   </details>
   <p v-if="!risks.complete" >{{tr('仅统计可见范围','Partial visibility')}}</p>
   <p v-if="risks.paused">{{tr('项目已暂停','Project paused')}}</p>
   <details v-if="risks.manage&&!risks.paused"><summary>{{tr('启用的风险规则','Enabled rules')}}</summary>
    <label v-for="rule in risks.rules" :key="rule"><input type="checkbox" :disabled="busy" :checked="!risks.disabled.includes(rule)" @change="toggle(rule,!risks.disabled.includes(rule))">{{label(rule)}}</label>
   </details>
   <p v-if="!risks.items.length">{{tr('当前范围没有触发规则','No rules triggered in scope')}}</p>
   <article v-for="r in risks.items" :key="r.rule+r.task_id" :class="{muted:r.dismissed}">
    <div class="line"><b>{{label(r.rule)}}</b><router-link :to="'/tasks/'+r.task_id">{{r.number}} · {{r.title}}</router-link>
     <span>{{tr('建议跟进','Suggested owner')}} · {{r.owner||'—'}}</span>
     <button v-if="risks.manage" :disabled="busy" @click="toggle(r.rule,!r.dismissed,r)">{{r.dismissed?tr('恢复提醒','Restore'):tr('标记误报','False positive')}}</button>
    </div>
    <p v-if="typeof r.basis==='object'">{{r.basis.minutes}} / {{r.basis.capacity}} min · {{r.basis.tasks.join(' · ')}}</p>
    <p v-else>{{r.basis}}{{r.rule==='backlog'?' h':''}}</p>
    <small>{{tr('来源','Source')}} {{label(r.source)}} · {{tr('依据时间','Source time')}} {{fmtDate(r.at)}} · {{tr('更新','Updated')}} {{fmtDate(r.updated_at)}}</small>
   </article>
   <button v-if="risks.manage&&!risks.paused&&day===beijing().slice(0,10)" :disabled="busy" @click="explain">{{tr('AI 解读当前项目汇总','Explain current project totals with AI')}}</button>
   <p v-if="explanation" style="white-space:pre-wrap">{{explanation}}</p>
   <h3>{{tr('交付指标','Delivery metrics')}}</h3>
   <div class="cards"><div v-for="(m,k) in risks.metrics" :key="k"><strong>{{label(k)}}</strong>
    <p>{{m.value===null?tr('暂无样本','No sample'):m.value+(m.n===undefined?' h':'%')}} · {{m.n===undefined?'n=':m.n+' / '}}{{m.total}}</p>
    <details v-if="m.total"><summary>{{tr('来源（✓ 为命中）','Sources (✓ matched)')}}</summary>
     <router-link v-for="id in m.sources" :key="id" :to="'/tasks/'+id">{{m.matched?.includes(id)?'✓ ':''}}{{risks.tasks[id]}} </router-link>
    </details>
   </div></div>
  </template>
 </template>
</section>
</FeatureWorkspace>
</template>
<style scoped>

.f04 :deep(.line),.f04 :deep(form),.f04 nav{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:8px 0}
.f04 :deep(form){align-items:flex-end;padding:14px;background:#f6f8f7;border-radius:0}
.f04 :deep(label){display:inline-flex;flex-wrap:wrap;gap:6px;font-size:13px;align-items:center;max-width:100%;margin-right:8px}
.f04 :deep(form label){flex-direction:column;align-items:flex-start}
h2{font-size:21px;margin:0 auto 0 0}
.f04 :deep(button),.f04 :deep(input),.f04 :deep(select){border:1px solid #ccd7e4;background:white;color:inherit;border-radius:6px;padding:8px;font:inherit;max-width:100%;min-width:0;box-sizing:border-box}
.f04 :deep(button),.f04 :deep(summary){cursor:pointer}
.f04 :deep(button:hover),.f04 :deep(.primary),.f04 button[aria-pressed=true]{border-color:var(--accent)}
.f04 :deep(button:disabled),.muted{opacity:.6}
.f04 :deep(article){border-top:1px solid #e1e7ef;margin-top:12px;padding:8px 0}
.f04 :deep(p){margin:7px 0}
.f04 :deep(small){color:#556881}
.f04 :deep(a){color:var(--accent);text-decoration:underline;text-underline-offset:3px}
.f04 :deep(b),[role=alert]{color:#984117}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(210px,100%),1fr));gap:10px;margin:18px 0}
.cards>div{border-top:1px solid var(--line);padding:10px 0}
</style>
