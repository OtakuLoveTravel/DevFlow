<script setup lang="ts">
import {dayMark} from '../workCalendar'
import {useWorkCalendar} from '../composables/useWorkCalendar'
import { t as tr, locale } from '../i18n'

import {computed,onMounted,ref,watch} from 'vue'
import {ElMessage} from 'element-plus'
import {api,query} from '../api/client'
import {useWorkspace} from '../stores/workspace'
import {type Row,nameOf,today,statusLabel,isManager,businessDate,statisticalTasks,isOverdue} from '../domain'
import {matchesKeyword} from '../composables/useKeywordFilter'
import TaskDetail from './TaskDetail.vue'
import QuickFilters from './QuickFilters.vue'
import ListPageHeader from './ListPageHeader.vue'
import {useQuickFilter} from '../composables/useQuickFilters'
const props=defineProps<{embeddedProject?:string}>()
const activeProject=computed(()=>props.embeddedProject||store.projectId)
const store=useWorkspace(),rows=ref<Row[]>([]),loading=ref(false),selected=ref(''),scale=ref(36),team=ref(''),keyword=ref(''),dimension=ref('projects'),expanded=ref(new Set<string>()),collaborationMode=ref(!isManager(store.user!))
const {describe}=useWorkCalendar(activeProject)
const range=ref<[string,string]>([new Date(Date.now()-7*86400000).toLocaleDateString('en-CA',{timeZone:'Asia/Shanghai'}),new Date(Date.now()+35*86400000).toLocaleDateString('en-CA',{timeZone:'Asia/Shanghai'})])
const DAY=86400000
function validDay(value?:string){const day=businessDate(value);if(!/^\d{4}-\d{2}-\d{2}$/.test(day))return '';const stamp=new Date(day+'T00:00:00+08:00');return Number.isFinite(stamp.getTime())&&stamp.toLocaleDateString('en-CA',{timeZone:'Asia/Shanghai'})===day?day:''}
function dayStamp(value:string){return new Date(value+'T00:00:00+08:00').getTime()}
function projectName(task:Row){return task.project_name||nameOf(store.projects,task.project_id)}
const keywordRows=computed<Row[]>(()=>statisticalTasks(rows.value,store.projects).filter(task=>!['draft','cancelled'].includes(task.status)&&(!activeProject.value||task.project_id===activeProject.value)&&(!store.customerId||task.customer_id===store.customerId)&&(!team.value||task.owner_team_id===team.value)&&matchesKeyword(keyword.value,projectName(task),task.number,task.title,task.assignee_name||nameOf(store.users,task.assignee_id))))
const {quick,quickOptions,filteredRows}=useQuickFilter(keywordRows,()=>[
 {value:'pending',label:tr('待处理'),matches:(row:Row)=>['todo','in_progress','pending_review'].includes(row.status)},
 {value:'review',label:tr('待验收'),matches:(row:Row)=>row.status==='pending_review'},
 {value:'overdue',label:tr('逾期未完成'),matches:(row:Row)=>isOverdue(row,today())},
 {value:'mine',label:tr('本人执行'),matches:(row:Row)=>row.assignee_id===store.user?.id||(row.collaborator_ids||[]).includes(store.user?.id)},
 {value:'unplanned',label:tr('缺少截止时间'),matches:(row:Row)=>!row.due_date}
])
function schedule(task:Row){
 const due=validDay(task.due_date),explicitStart=validDay(task.start_date)
 if(!due)return {display_start_date:explicitStart,display_due_date:'',date_issue:tr('未排期：尚未设置截止时间'),scheduled:false}
 const created=validDay(task.created_at)
 const start=explicitStart||((created&&created<=due)?created:due)
 if(start>due)return {display_start_date:start,display_due_date:due,date_issue:tr('计划开始晚于截止时间，待核对'),scheduled:false}
 return {display_start_date:start,display_due_date:due,date_issue:'',scheduled:true,inferred_start:!explicitStart}
}
const taskRows=computed<Row[]>(()=>filteredRows.value.map(task=>({key:'task:'+task.id,kind:'task',project_id:task.project_id,task,title:task.title,progress:task.status==='accepted'?100:Math.max(0,Math.min(100,Number(task.progress)||0)),...schedule(task)})))
const planned=computed(()=>taskRows.value.filter(row=>row.scheduled)),unplanned=computed(()=>taskRows.value.length-planned.value.length)
const projectRows=computed<Row[]>(()=>{
 const groups=new Map<string,Row>()
 for(const entry of taskRows.value){
  const id=entry.project_id||'unassigned'
  if(!groups.has(id))groups.set(id,{key:'project:'+id,kind:'project',project_id:id,title:projectName(entry.task),tasks:[],total:0,completed:0,progress:0,unplanned:0})
  const group=groups.get(id)!;group.tasks.push(entry);group.total++;group.completed+=Number(entry.task.status==='accepted');group.progress+=entry.progress;group.unplanned+=Number(!entry.scheduled)
 }
 return [...groups.values()].map(group=>{const timed=group.tasks.filter((entry:Row)=>entry.scheduled),starts=timed.map((entry:Row)=>entry.display_start_date).sort(),ends=timed.map((entry:Row)=>entry.display_due_date).sort();return {...group,progress:Math.round(group.progress/group.total),completion_rate:Math.round(group.completed/group.total*100),display_start_date:starts[0]||'',display_due_date:ends.at(-1)||'',scheduled:timed.length>0,date_issue:timed.length?'':tr('未排期：项目内暂无有效截止计划')}})
})
const displayRows=computed<Row[]>(()=>dimension.value==='tasks'?taskRows.value:projectRows.value.flatMap(project=>expanded.value.has(project.project_id)?[project,...project.tasks]:[project]))
function toggleProject(id:string){if(!projectRows.value.some(project=>project.project_id===id))return;const next=new Set(expanded.value);next.has(id)?next.delete(id):next.add(id);expanded.value=next}
function openTask(task:Row){const current=filteredRows.value.find(row=>row.id===task.id);if(current&&current.can_open!==false)selected.value=current.id}
let loadRequest=0
async function load(){
 const request=++loadRequest;loading.value=true
 try{
  let result:Row[]
  if(collaborationMode.value){const ids=activeProject.value?[activeProject.value]:store.projects.map(project=>project.id);const results=await Promise.all(ids.map(id=>api('/projects/'+id+'/progress'+query({customer_id:store.customerId}))));result=results.flatMap(project=>project.tasks||[])}
  else result=await api('/tasks'+query({customer_id:store.customerId,project_id:activeProject.value,team_id:team.value}))
  if(request===loadRequest)rows.value=result
 }catch(error){if(request===loadRequest){rows.value=[];ElMessage.error((error as Error).message)}}finally{if(request===loadRequest)loading.value=false}
}
const start=computed(()=>dayStamp(validDay(range.value?.[0])||today()))
const days=computed(()=>Math.min(366,Math.max(1,Math.round((dayStamp(validDay(range.value?.[1])||today())-start.value)/DAY)+1)))
const dates=computed(()=>Array.from({length:days.value},(_,index)=>{
 const date=new Date(start.value+index*DAY)
 const key=date.toLocaleDateString('en-CA',{timeZone:'Asia/Shanghai'})
 const {kind,title,caption}=describe(key)
 return {key,day:Number(key.slice(-2)),label:date.toLocaleDateString(locale.value,{timeZone:'Asia/Shanghai',month:'short',day:'numeric'}),
  kind,title,caption,weekend:kind==='rest'||kind==='holiday'}
}))
function bar(entry:Row){
 if(!entry.scheduled)return {left:'0px',width:'0px'}
 const first=(dayStamp(entry.display_start_date)-start.value)/DAY,last=(dayStamp(entry.display_due_date)-start.value)/DAY+1
 return {left:Math.max(0,Math.min(days.value,first))*scale.value+'px',width:Math.max(0,Math.min(days.value,last)-Math.max(0,first))*scale.value+'px'}
}
function hasBar(entry:Row){return parseFloat(bar(entry).width)>0}
function tooltip(entry:Row){const dates=entry.scheduled?tr('{v0} 至 {v1}', {v0: entry.display_start_date, v1: entry.display_due_date}):entry.date_issue;return entry.kind==='project'?tr('{v0} · {v1}/{v2} 已完成 · {v3}% · {v4}', {v0: entry.title, v1: entry.completed, v2: entry.total, v3: entry.progress, v4: dates}):`${entry.title} · ${dates} · ${statusLabel(entry.task.status)} · ${entry.progress}%${entry.inferred_start?tr('（显示开始取创建日或截止日）'):''}`}
watch(()=>[activeProject.value,store.customerId,team.value,collaborationMode.value],()=>{selected.value='';load()});onMounted(load)
</script>
<template><div class="panel list-workspace timeline-workspace" v-loading="loading">
 <ListPageHeader>
  <template #intro>
   <div class="timeline-filters">
    <el-radio-group v-model="dimension" size="small" :aria-label="tr('甘特维度')"><el-radio-button value="projects">{{ tr('项目维度') }}</el-radio-button><el-radio-button value="tasks">{{ tr('任务维度') }}</el-radio-button></el-radio-group>
    <el-input v-model="keyword" clearable :placeholder="tr('搜索项目、任务编号、标题或执行人')" :aria-label="tr('搜索项目或任务')" class="list-keyword-input"/>
    <el-date-picker v-model="range" type="daterange" :range-separator="tr('至')" :start-placeholder="tr('开始日期')" :end-placeholder="tr('结束日期')" value-format="YYYY-MM-DD" :clearable="false"/>
    <el-select filterable v-model="team" clearable :placeholder="tr('全部团队')"><el-option v-for="item in store.teams" :key="item.id" :label="item.name" :value="item.id"/></el-select>
   </div>
  </template>
  <template #actions>
   <el-button v-if="embeddedProject===undefined" @click="$router.push({path:'/feature-03',query:{project:activeProject||'all'}})">{{locale==='en-US'?'Board & calendar':'看板与日历'}}</el-button>
   <el-switch v-model="collaborationMode" :active-text="tr('项目协作进度')"/>
   <div class="timeline-scale"><span class="muted small">{{ tr('缩放') }}</span>
   <el-radio-group v-model="scale" size="small" :aria-label="tr('甘特图缩放')"><el-radio-button :value="24">{{ tr('紧凑') }}</el-radio-button><el-radio-button :value="36">{{ tr('标准') }}</el-radio-button><el-radio-button :value="60">{{ tr('详细') }}</el-radio-button></el-radio-group></div>
  </template>
  <QuickFilters v-model="quick" :options="quickOptions" :label="tr('甘特快捷筛选')"/>
 </ListPageHeader>
 <div class="gantt-legend"><span><i class="dot blue"></i>{{ tr('待开始') }}</span><span><i class="dot green"></i>{{ tr('进行中') }}</span><span><i class="dot amber"></i>{{ tr('待验收') }}</span><span><i class="dot gray"></i>{{ tr('已完成') }}</span><span class="muted">{{projectRows.length}} {{ tr('个项目 ·') }} {{planned.length}} {{ tr('项已排期 ·') }} {{unplanned}} {{ tr('项未排期或日期待核对') }}</span></div>
 <div v-if="displayRows.length" class="gantt-chart" :aria-label="tr('项目任务甘特图')"><div class="gantt-matrix" :style="{gridTemplateColumns:`var(--gantt-label-width) ${days*scale}px`,width:`calc(var(--gantt-label-width) + ${days*scale}px)`}">
 <div class="gantt-label-head">{{dimension==='projects'?tr('项目 / 任务'):tr('任务 / 执行人')}}</div><div class="gantt-date-head"><div v-for="date in dates" :key="date.key" :title="date.key+' '+date.title" :class="{weekend:date.weekend,makeup:date.kind==='makeup',current:date.key===today()}" :style="{width:scale+'px'}"><span>{{scale>=60?date.label:date.day}}<sup v-if="date.kind!=='work'&&scale>=36">{{dayMark(date.kind,locale==='en-US')}}</sup><small v-if="date.caption&&scale>=36" class="gantt-event">{{date.caption}}</small></span></div></div>
 <template v-for="entry in displayRows" :key="entry.key">
 <div class="gantt-entry-label" :class="{'project-entry':entry.kind==='project','nested-task':dimension==='projects'&&entry.kind==='task'}">
 <button v-if="entry.kind==='project'" class="project-toggle" :aria-expanded="expanded.has(entry.project_id)" :aria-label="(expanded.has(entry.project_id)?tr('收起'):tr('展开'))+entry.title" @click="toggleProject(entry.project_id)"><span class="expand-indicator">{{expanded.has(entry.project_id)?'▾':'▸'}}</span><span class="entry-copy"><b :title="entry.title">{{entry.title}}</b><small>{{entry.completed}} / {{entry.total}} {{ tr('已完成 ·') }} {{entry.progress}}%<template v-if="entry.unplanned"> · {{entry.unplanned}} {{ tr('项未排期') }}</template></small></span></button>
 <button v-else class="task-label-button" :aria-disabled="entry.task.can_open===false" @click="openTask(entry.task)"><b :title="entry.title">{{entry.title}}</b><small>{{entry.task.number}} · {{entry.task.assignee_name||nameOf(store.users,entry.task.assignee_id)}}<template v-if="entry.task.can_open===false"> {{ tr('· 进度可见') }}</template></small></button>
 </div>
 <div class="gantt-entry-track" :class="{'project-entry':entry.kind==='project'}" :style="{backgroundSize:scale+'px 100%'}"><el-tooltip :content="tooltip(entry)"><button v-if="hasBar(entry)" class="gantt-bar" :class="entry.kind==='project'?'project-bar':entry.task.status" :style="bar(entry)" :aria-label="tooltip(entry)" :aria-disabled="entry.kind==='task'&&entry.task.can_open===false" @click="entry.kind==='project'?toggleProject(entry.project_id):openTask(entry.task)"><span v-if="entry.kind==='task'&&parseFloat(bar(entry).width)>=48">{{entry.progress}}%</span></button><span v-else class="gantt-date-note">{{entry.scheduled?tr('计划在当前时间窗外'):entry.date_issue}}</span></el-tooltip></div>
 </template>
 </div></div>
 <el-empty v-else-if="!loading" :description="keyword?tr('没有匹配的项目或任务'):tr('当前筛选下没有有效项目任务')" :image-size="70"/>
 </div><TaskDetail v-if="selected" @related="id=>selected=id" :id="selected" @close="selected=''" @changed="load"/></template>
<style scoped>
.timeline-workspace{--gantt-row:44px;--gantt-label-width:280px;display:flex;flex-direction:column;height:100%;min-height:0;overflow:hidden}
.timeline-scale{display:flex;align-items:center;gap:8px}
.timeline-filters{display:flex;flex-wrap:wrap;align-items:center;gap:8px;max-width:100%;min-width:0}
.timeline-filters .list-keyword-input{width:260px;max-width:100%}
.timeline-filters .el-select{width:150px}
.timeline-filters :deep(.el-date-editor){max-width:100%;flex:none;width:265px}
.gantt-legend{flex:none;padding:0 12px 6px;gap:14px}
@container (max-width:760px){
 .timeline-filters{width:100%}
 .timeline-filters .list-keyword-input{flex:1 1 200px}
 .timeline-filters :deep(.el-date-editor){flex:1 1 230px}
 .timeline-filters .el-select{flex:1 1 130px}
}
.gantt-chart{flex:1;min-height:0;min-width:0;overflow:auto;position:relative;overscroll-behavior:contain;border-top:1px solid #e2e8df}.gantt-matrix{display:grid;min-width:100%;grid-auto-rows:var(--gantt-row);align-content:start;isolation:isolate}.gantt-label-head,.gantt-date-head{position:sticky;top:0;height:var(--gantt-row);background:#f4f7f1;border-bottom:1px solid #e0e7dc;z-index:3}.gantt-label-head{left:0;z-index:4;display:flex;align-items:center;padding:0 10px;font-size:12px;color:#657a5a}.gantt-date-head{display:flex}.gantt-date-head>div{height:var(--gantt-row);display:grid;place-items:center;flex-shrink:0;border-right:1px solid #e8ede3;font-size:11px;color:#7c8f72}.gantt-date-head .weekend{background:#fff5f0;color:#a44536}.gantt-date-head .makeup{color:#146957}.gantt-date-head .current{background:#dfead5;color:#3e6b39;font-weight:600}.gantt-entry-label{position:sticky;left:0;z-index:2;height:var(--gantt-row);min-width:0;background:#fff;border-right:1px solid #e1e8dc;border-bottom:1px solid #e9eee5;padding:0 12px;display:flex;align-items:center}.gantt-entry-label.project-entry,.gantt-entry-track.project-entry{background-color:#f1f5ec}.project-toggle,.task-label-button{width:100%;height:100%;border:0;background:transparent;color:#48633f;text-align:left;display:flex;align-items:center;gap:7px;padding:0;min-width:0;cursor:pointer}.task-label-button{flex-direction:column;align-items:stretch;justify-content:center;gap:3px}.entry-copy{min-width:0;display:flex;flex-direction:column;gap:3px}.expand-indicator{width:14px;flex-shrink:0;color:#5c7d4b}.gantt-entry-label b{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px;font-weight:600;line-height:17px}.gantt-entry-label small{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:10px;line-height:14px;color:#829378}.nested-task{padding-left:30px}.task-label-button[aria-disabled=true]{cursor:default}.gantt-entry-track{height:var(--gantt-row);min-width:0;position:relative;border-bottom:1px solid #e9eee5;background-image:linear-gradient(to right,transparent calc(100% - 1px),#eaf0e5 calc(100% - 1px))}.gantt-entry-track .gantt-bar{top:calc((var(--gantt-row) - 24px) / 2);height:24px;min-height:24px;line-height:20px;padding:0 7px;box-shadow:none;white-space:nowrap}.gantt-entry-track .gantt-bar span{font-size:10px}.gantt-entry-track .project-bar{background:#90b576;color:#fff;border-radius:4px}.gantt-date-note{display:inline-block;padding:15px 12px;font-size:11px;line-height:18px;color:#9aa58e}.timeline-workspace>.el-empty{flex:1;min-height:0;overflow:auto}@media(max-width:700px){.timeline-workspace{--gantt-label-width:210px}.gantt-legend{gap:9px}}@media(max-width:480px){.timeline-workspace{--gantt-label-width:165px}.gantt-entry-label{padding:0 8px}.nested-task{padding-left:21px}.gantt-entry-label small{font-size:9px}}
.gantt-date-head .gantt-event{display:block;overflow:hidden;white-space:nowrap;max-width:100%;text-overflow:ellipsis;font-size:10px;line-height:13px}
</style>
