<script setup lang="ts">
import { t as tr } from '../i18n'

import {computed,onMounted,onUnmounted,ref,watch} from 'vue'
import {TrendCharts} from '@element-plus/icons-vue'
import {api,query} from '../api/client'
import {useWorkspace} from '../stores/workspace'
import {type Row,isOverdue,nameOf,taskStatusSummary,weeklyTaskTrend,periodComparison,selectMetricTasks,businessDate,statisticalTasks} from '../domain'
import RoleWorkbench from './RoleWorkbench.vue'
import {scopeFor,reviews,handoffMetrics} from '../workbench'
import MetricDetails from './MetricDetails.vue'
import TaskClosureStats from './TaskClosureStats.vue'
import QuickFilters from './QuickFilters.vue'
import {taskClosure} from '../taskClosure'
const props=defineProps<{organization?:boolean}>()
const analysisOpen=ref(false)
const store=useWorkspace(),tasks=ref<Row[]>([]),loading=ref(true),loadError=ref(''),details=ref<InstanceType<typeof MetricDetails>>(),asOf=ref(new Date())
const viewer=computed(()=>store.user?.role==='viewer')
const overviewScope=ref('all')
const authorizedTasks=computed(()=>statisticalTasks(tasks.value,store.projects))
const overviewClosure=computed(()=>taskClosure(authorizedTasks.value,store.user?.id,asOf.value))
const myReviews=computed(()=>overviewClosure.value.rows.pending_acceptance!.filter(row=>reviews(row,store.user?.id)))
const overviewOptions=computed(()=>[{value:'all',label:tr('全部'),count:authorizedTasks.value.length},{value:'execution',label:tr('我执行'),count:authorizedTasks.value.filter(t=>t.assignee_id===store.user?.id||t.collaborator_ids?.includes(store.user?.id)).length},{value:'acceptance',label:tr('待我验收'),count:myReviews.value.length},{value:'overdue',label:tr('逾期未闭环'),count:overviewClosure.value.rows.overdue_open!.length}])
const businessTasks=computed(()=>overviewScope.value==='acceptance'?myReviews.value:overviewScope.value==='overdue'?overviewClosure.value.rows.overdue_open!:overviewScope.value==='execution'?authorizedTasks.value.filter(t=>t.assignee_id===store.user?.id||t.collaborator_ids?.includes(store.user?.id)):authorizedTasks.value)
// 首页沿用顶部条件。组织页一次读取当前账户可见任务，由工作台按所选管理视角过滤。
const taskQuery=computed(()=>props.organization?'':query({customer_id:store.customerId,project_id:store.projectId,personal_plan:true}))
const actorScope=computed(()=>{
 const user=store.user
 if(!user?.id)return ''
 const scope=scopeFor(user,store.projects,store.teams)
 if(!props.organization)return JSON.stringify([user.id,user.role,[...scope.visible],[...scope.managed],[...scope.groups]])
 if(!scope.admin&&!scope.managed.size&&!scope.groups.size)return ''
 return JSON.stringify([scope.id,scope.admin,[...scope.visible],[...scope.managed],[...scope.groups]])
})
let alive=true,requestId=0,taskController:AbortController|undefined
async function load(){
 const request=++requestId
 taskController?.abort()
 cancelAnalysis();aiResult.value=null;aiError.value='';loadError.value=''
 tasks.value=[]
 if(!actorScope.value){loading.value=false;return}
 taskController=new AbortController()
 loading.value=true
 try{
  const result=await api('/tasks'+taskQuery.value,'GET',undefined,{signal:taskController.signal})
  if(alive&&request===requestId){tasks.value=result;asOf.value=new Date()}
 }catch(e){
  if(alive&&request===requestId&&(e as Error).name!=='AbortError')loadError.value=(e as Error).message
 }finally{
  if(request===requestId){loading.value=false;taskController=undefined}
 }
}
const counts=computed(()=>taskStatusSummary(businessTasks.value)),trend=computed(()=>weeklyTaskTrend(businessTasks.value,asOf.value)),currentWeek=computed(()=>trend.value.at(-1)!),previousWeek=computed(()=>trend.value.at(-2)!),maxTrend=computed(()=>Math.max(1,...trend.value.flatMap(w=>[w.created,w.completed])))
const activeTasks=computed(()=>businessTasks.value.filter(t=>['todo','in_progress','pending_review'].includes(t.status)))
const pending=computed(()=>activeTasks.value.filter(t=>t.status==='pending_review')),overdue=computed(()=>activeTasks.value.filter(t=>isOverdue(t,businessDate(asOf.value.toISOString())))),blocked=computed(()=>activeTasks.value.filter(t=>t.blocked_reason))
const dueSoon=computed(()=>{
 const start=businessDate(asOf.value.toISOString()),d=new Date(start+'T00:00:00Z')
 d.setUTCDate(d.getUTCDate()+3)
 const end=d.toISOString().slice(0,10)
 return activeTasks.value.filter(t=>{const due=businessDate(t.due_date);return due&&due>=start&&due<=end})
})
const attention=computed(()=>{const ids=new Set([...pending.value,...overdue.value,...blocked.value,...dueSoon.value].map(t=>t.id));return activeTasks.value.filter(t=>ids.has(t.id)).sort((a,b)=>Number(isOverdue(b))-Number(isOverdue(a))||Number(!!b.blocked_reason)-Number(!!a.blocked_reason)||(businessDate(a.due_date)||'9999-12-31').localeCompare(businessDate(b.due_date)||'9999-12-31'))})
const aiLoading=ref(false),aiResult=ref<Row|null>(null),aiError=ref('')
let analysisGeneration=0,analysisController:AbortController|undefined
function cancelAnalysis(){analysisGeneration++;analysisController?.abort();analysisController=undefined;aiLoading.value=false}
async function generateAnalysis(){if(aiLoading.value||overviewScope.value!=='all'||!authorizedTasks.value.length)return;const generation=++analysisGeneration,controller=new AbortController();analysisController=controller;aiLoading.value=true;aiError.value='';try{const result=await api('/dashboard/analysis','POST',{project_id:store.projectId||undefined,customer_id:store.customerId||undefined},{signal:controller.signal});if(alive&&generation===analysisGeneration)aiResult.value=result}catch(e){if(alive&&generation===analysisGeneration&&(e as Error).name!=='AbortError')aiError.value=(e as Error).message}finally{if(generation===analysisGeneration){aiLoading.value=false;analysisController=undefined}}}
const definitions:Record<string,string>={get total(){return tr('当前项目、客户筛选及本人权限范围内所有任务，含草稿和已终止任务，排除暂停任务及暂停项目。')},get effective(){return tr('全部任务排除草稿、终止、暂停任务和暂停项目；完成率分母。')},get todo(){return tr('状态为待开始（待进行）的任务，包含已分配和未分配执行人。')},get in_progress(){return tr('状态为进行中的任务。')},get pending_review(){return tr('状态为待验收的任务。')},get accepted(){return tr('状态为已完成的任务，包含来源历史完成。')},get paused(){return tr('状态为已暂停的任务。')},get draft(){return tr('尚未发布的草稿任务。')},get cancelled(){return tr('已终止任务，计入总数，不计入有效任务。')},get unassigned(){return tr('待开始且执行人为空，可由有权限的成员认领。')}}
const handoffGroups=computed(()=>handoffMetrics(businessTasks.value,asOf.value))
const stats=computed(()=>[
 ['total',tr('总数')],['todo',tr('待开始')],['in_progress',tr('进行中')],['pending_review',tr('待验收')],
 ['accepted',tr('已完成')],['draft',tr('草稿')],['cancelled',tr('已终止')],['unassigned',tr('待认领')]
] as const)
const analysisScope=computed(()=>[
 store.projectId?nameOf(store.projects,store.projectId):tr('全部项目'),
 store.customerId?nameOf(store.customers,store.customerId):tr('全部客户'),
].join(' · '))
function openAnalysis(){
 overviewScope.value='all'
 analysisOpen.value=true
}
watch(overviewScope,()=>{cancelAnalysis();aiResult.value=null;aiError.value=''})
watch(analysisOpen,open=>{if(!open)cancelAnalysis()})
watch([actorScope,taskQuery],()=>{analysisOpen.value=false;overviewScope.value='all'})
function showMetric(metric:string,label:string,projectId?:string){details.value?.open(label,selectMetricTasks(businessTasks.value,metric,{project_id:projectId}),definitions[metric]||tr('当前授权任务明细。'))}
function showTrend(week:string,metric:'created'|'completed'){const d=new Date(week+'T12:00:00Z');d.setUTCDate(d.getUTCDate()+7);const end=d.toISOString().slice(0,10),isEligible=(t:Row)=>{const value=metric==='created'?t.created_at:t.accepted_at||t.completed_at;return !value||value.length===10||new Date(value).getTime()<=asOf.value.getTime()};details.value?.open(tr('{v0} 起 · {v1}', {v0: week, v1: metric==='created'?tr('新增'):tr('实际完成')}),selectMetricTasks(businessTasks.value,metric,{start:week,end,as_of:businessDate(asOf.value.toISOString())}).filter(isEligible),tr('北京时间周一至周日，当前周截至当前时点；完成优先采用实际验收时间，其次来源实际完成时间。未来完成日期不计入。'))}
function showAttention(){details.value?.open(tr('今日关注'),attention.value,tr('待验收、受阻、逾期或三天内截止的授权任务，按任务去重。'))}
watch([actorScope,taskQuery],load)
onMounted(load)
onUnmounted(()=>{alive=false;taskController?.abort();cancelAnalysis()})
</script>
<template>
 <div v-loading="loading" class="dashboard">
  <el-alert v-if="loadError" type="error" :closable="false" :title="loadError">
   <el-button text @click="load">{{ tr('重新加载') }}</el-button>
  </el-alert>
  <RoleWorkbench v-else :key="actorScope" :tasks="authorizedTasks" :as-of="asOf" :loading="loading" :organization="organization" @refresh="load">
   <template v-if="!organization" #tools>
    <el-button class="analysis-trigger" :icon="TrendCharts" :disabled="loading" @click="openAnalysis">{{tr('趋势分析')}}</el-button>
   </template>
  </RoleWorkbench>
  <el-drawer v-if="!organization" v-model="analysisOpen" :title="tr('趋势分析')" size="min(850px, 100vw)" destroy-on-close append-to-body>
   <div class="analysis-sheet">
    <p class="range">{{analysisScope}} {{ tr('· 当前账号可见的全部任务，排除暂停任务和暂停项目。') }}</p>
    <QuickFilters v-model="overviewScope" :options="overviewOptions" :label="tr('分析范围')"/>
    <section class="handoff-summary">
     <div class="analysis-title"><h3>{{tr('交接与等待')}}</h3></div>
     <div class="handoff-groups">
      <button v-for="g in handoffGroups" :key="g.label" :title="g.note" @click="details?.open(g.label,g.rows,g.note)">
       <span>{{g.label}}</span><b>{{g.rows.length}}</b>
      </button>
     </div>
    </section>
    <section class="trend-panel">
     <div class="analysis-title">
      <h3>{{ tr('近八周进展') }}</h3>
      <span><i class="created"/>{{ tr('新增') }} <i class="completed"/>{{ tr('完成') }}</span>
     </div>
     <div class="trend-summary">
      <div>{{ tr('本周新增') }} <button @click="showTrend(currentWeek.week_start,'created')">{{currentWeek.created}}</button> {{ tr('项') }}
       <button class="comparison" @click="showTrend(previousWeek.week_start,'created')">{{ tr('较上周') }} {{periodComparison(currentWeek.created,previousWeek.created)}}</button>
      </div>
      <div>{{ tr('本周完成') }} <button @click="showTrend(currentWeek.week_start,'completed')">{{currentWeek.completed}}</button> {{ tr('项') }}
       <button class="comparison" @click="showTrend(previousWeek.week_start,'completed')">{{ tr('较上周') }} {{periodComparison(currentWeek.completed,previousWeek.completed)}}</button>
      </div>
     </div>
     <div class="trend-chart" role="group" :aria-label="tr('近八周新增与完成任务，点击查看明细')">
      <div v-for="week in trend" :key="week.week_start" class="trend-week">
       <div class="trend-bars">
        <button v-for="key in (['created','completed'] as const)" :key="key" :class="key"
         :style="{height:(week[key]/maxTrend*86+2)+'px'}"
         :aria-label="week.week_start+tr('起')+(key==='created'?tr('新增'):tr('完成'))+week[key]+tr('项，查看明细')"
         @click="showTrend(week.week_start,key)"><span>{{week[key]}}</span></button>
       </div>
       {{week.week_start.slice(5)}}
      </div>
     </div>
     <small>{{ tr('按北京时间统计，本周截至现在。') }}</small>
    </section>
    <section v-if="!viewer" class="analysis-note">
     <div class="analysis-title"><h3>{{ tr('进展摘要') }}</h3>
      <div v-if="overviewScope==='all'">
       <el-button v-if="aiLoading" text @click="cancelAnalysis">{{ tr('取消') }}</el-button>
       <el-button size="small" :loading="aiLoading" :disabled="!authorizedTasks.length" @click="generateAnalysis">{{aiResult?tr('重新分析'):tr('生成分析')}}</el-button>
      </div>
      <el-button v-else text type="primary" @click="overviewScope='all'">{{ tr('切换至全部') }}</el-button>
     </div>
     <p v-if="overviewScope!=='all'">{{ tr('汇总范围为当前项目和客户下的全部可见任务。') }}</p>
     <p v-else-if="aiError" class="error" role="alert">{{aiError}}</p>
     <div v-else-if="aiResult" aria-live="polite">
      <p v-for="(text,i) in aiResult.text.split(/\n+/).filter(Boolean)" :key="i">{{text}}</p>
      <small>{{aiResult.source==='llm'?tr('由已配置的模型生成'):tr('根据任务数据汇总')}}</small>
     </div>
     <p v-else>{{ tr('分析时只向模型发送汇总数字。') }}</p>
    </section>
    <TaskClosureStats :tasks="businessTasks" :projects="store.projects" :user-id="store.user?.id" :as-of="asOf.toISOString()" :scope-label="tr('当前筛选任务闭环')"/>
    <div class="stat-row" :aria-label="tr('按状态查看明细')">
     <button v-for="[key,label] in stats" :key="key" @click="showMetric(key,label)">{{label}} <b>{{counts[key]}}</b></button>
     <button @click="showAttention">{{ tr('需关注') }} <b>{{attention.length}}</b></button>
    </div>
   </div>
   <MetricDetails :key="actorScope+taskQuery+overviewScope" ref="details"/>
  </el-drawer>
 </div>
</template>
<style scoped>
.dashboard{min-width:0}
@media(min-width:941px){
 .dashboard{min-height:0;height:100%;container:overview / size}
}
.analysis-sheet{color:#28483c;display:grid;gap:16px;font-size:13px;grid-template-columns:minmax(0,1fr)}
.analysis-sheet p{margin:5px 0 0;line-height:1.65;overflow-wrap:anywhere}
.analysis-sheet .range{margin:0}
.handoff-groups{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:6px;margin-top:8px}
.handoff-groups button{display:flex;justify-content:space-between;gap:6px;align-items:center;text-align:left;padding:9px 10px;border:1px solid #d9e8e0;border-radius:6px;background:#f7faf9;color:#28483c;cursor:pointer;font:inherit}
.handoff-groups button:hover{border-color:#29775e}
.handoff-groups b{font-size:17px;color:#176955}
.analysis-sheet .range,.analysis-sheet small,.trend-summary .comparison,.analysis-title span{color:#65776f;font-size:12px}
.analysis-title,.trend-summary,.trend-chart,.trend-bars,.stat-row{display:flex;align-items:center}
.analysis-title{justify-content:space-between;gap:6px}
.analysis-title h3{margin:0;font-size:15px}
.analysis-title i{display:inline-block;width:9px;height:9px;border-radius:2px;margin:0 4px 0 10px}
.trend-summary,.stat-row{gap:5px 20px;flex-wrap:wrap}
.trend-summary{margin:10px 0}
.trend-summary button,.stat-row button,.trend-bars button{padding:0;border:0;background:transparent;cursor:pointer;color:#176955;font:inherit}
.trend-summary button:not(.comparison){font-size:20px;font-weight:600}
.trend-chart{margin:8px 0;gap:8px;overflow-x:auto}
.trend-week{flex:1;min-width:47px;text-align:center;font-size:11px;color:#596d63}
.trend-bars{height:116px;justify-content:center;align-items:flex-end;gap:4px;margin-bottom:6px}
.trend-bars button{width:40%;max-width:24px;position:relative;border-radius:4px 4px 0 0}
.trend-bars span{position:absolute;inset:-17px -3px auto;font-size:10px;color:#375449}
.trend-panel .created{background:#7ca5c6}
.trend-panel .completed{background:#22836c}
.analysis-note{padding:14px;background:#f0f7f3;border-radius:10px}
.analysis-note .error{color:#aa4936}
.stat-row button{padding:5px 3px}
.stat-row b{margin-left:5px}
.stat-row button:hover,.trend-summary button:hover{text-decoration:underline}
</style>
