<script setup lang="ts">
import { t } from '../i18n'
import {computed,onMounted,onBeforeUnmount,ref,shallowRef,watch} from 'vue'
import {ElMessage} from 'element-plus'
import {Download} from '@element-plus/icons-vue'
import {api,query,download} from '../api/client'
import {useWorkspace} from '../stores/workspace'
import {type Row,today,nameOf,endExclusive,selectMetricTasks,weekStartDate} from '../domain'
import {useKeywordPagination} from '../composables/useKeywordFilter'
import MetricDetails from './MetricDetails.vue'
const store=useWorkspace(),loading=ref(true),analysisReady=ref(false),analysisError=ref(''),exporting=ref(false)
const summary=shallowRef<Row>({}),period=ref('month'),range=ref<string[]>([]),team=ref(''),project=ref(''),customer=ref('')
const customers=computed(()=>store.customerOptions.filter(c=>!project.value||
 store.projectCustomers.some(link=>link.project_id===project.value&&link.customer_id===c.id)))
watch(project,()=>{if(!customers.value.some(c=>c.id===customer.value))customer.value=''})
function setPeriod(){const t=today(),monday=weekStartDate(t);if(period.value==='week')range.value=[monday,t];else if(period.value==='previous_week'){const start=new Date(monday+'T12:00:00Z'),end=new Date(start);start.setUTCDate(start.getUTCDate()-7);end.setUTCDate(end.getUTCDate()-1);range.value=[start.toISOString().slice(0,10),end.toISOString().slice(0,10)]}else range.value=period.value==='year'?[t.slice(0,4)+'-01-01',t]:period.value==='month'?[t.slice(0,7)+'-01',t]:range.value}
let analysisRequest=0
function params(){
 return {start:range.value[0],end:endExclusive(range.value[1]),team_id:team.value,customer_id:customer.value,project_id:project.value}
}
async function load(){
 if(range.value.length!==2)return
 const request=++analysisRequest
 loading.value=true;analysisReady.value=false
 try{
  const result=await api('/reports/summary'+query({...params(),compact:true}))
  if(request===analysisRequest){summary.value=result;analysisReady.value=true;analysisError.value=''}
 }catch(e){if(request===analysisRequest)analysisError.value=(e as Error).message}
 finally{if(request===analysisRequest)loading.value=false}
}
async function exportReport(format:string){
 if(!analysisReady.value||exporting.value)return
 exporting.value=true
 try{await download('/exports'+query({...params(),format}),t('工作分析.')+format)}
 catch(e){ElMessage.error((e as Error).message)}
 finally{exporting.value=false}
}
const totals=computed(()=>summary.value.totals||{}),members=computed(()=>Array.isArray(summary.value.by_member)?summary.value.by_member:Object.entries(summary.value.by_member||{}).map(([id,v])=>({user_id:id,...v as Row}))),projects=computed(()=>Array.isArray(summary.value.by_project)?summary.value.by_project:Object.entries(summary.value.by_project||{}).map(([id,v])=>({project_id:id,...v as Row})))
const {keyword:memberKeyword,filteredRows:filteredMembers,page:memberPage,pageSize:memberSize,pagedRows:memberRows,tableSort:memberSort,onSortChange:sortMembers}=useKeywordPagination(members,row=>[memberName(row)])
const {keyword:projectKeyword,filteredRows:filteredProjects,page:projectPage,pageSize:projectSize,pagedRows:projectRows,tableSort:projectSort,onSortChange:sortProjects}=useKeywordPagination(projects,row=>[row.name||row.project_name||nameOf(store.projects,row.project_id||row.id)])
const details=ref<InstanceType<typeof MetricDetails>>()
function drill(metric:string,label:string,row?:Row,kind?:string){
 let tasks:Row[]=summary.value.tasks||[]
 if(kind==='member')tasks=tasks.filter(task=>task.assignee_id===(row?.user_id||row?.id))
 if(kind==='project')tasks=tasks.filter(task=>task.project_id===(row?.project_id||row?.id))
 const options={start:range.value[0],end:range.value[1]?endExclusive(range.value[1]):undefined}
 if(metric==='overdue'&&summary.value.closure?.task_ids?.overdue_open){
  const ids=new Set(summary.value.closure.task_ids.overdue_open)
  details.value?.open(label,tasks.filter(task=>ids.has(task.id)),'')
  return
 }
 if(metric==='on_time'){
  const ids=new Set(summary.value.closure?.task_ids?.period_due||[])
  details.value?.open(label,tasks.filter(task=>ids.has(task.id)),t('区间内截止日已过的有效任务共 {known} 项，按期完成 {onTime} 项。按北京时间计算，包含未完成任务。',{known:totals.value.on_time_denominator,onTime:totals.value.on_time_numerator}))
  return
 }
 details.value?.open(label,selectMetricTasks(tasks,metric,options),'')
}

function memberName(row:Row){return row.name||row.user_name||row.member_name||nameOf(store.users,row.user_id||row.id)}

setPeriod()
watch(period,()=>{if(period.value!=='custom')setPeriod()})
watch([team,customer,project,range],load)
onMounted(load)
onBeforeUnmount(()=>analysisRequest++)
</script>
<template>
 <div class="panel report-panel">
  <div class="toolbar report-toolbar">
   <div class="inline-controls report-toolbar-filters">
    <el-radio-group class="report-control-period" v-model="period" :aria-label="t('分析周期')">
     <el-radio-button value="week">{{t('本周')}}</el-radio-button>
     <el-radio-button value="previous_week">{{t('上周')}}</el-radio-button>
     <el-radio-button value="month">{{t('本月')}}</el-radio-button>
     <el-radio-button value="year">{{t('本年')}}</el-radio-button>
     <el-radio-button value="custom">{{t('自定义')}}</el-radio-button>
    </el-radio-group>
    <el-date-picker v-if="period==='custom'" class="report-control-range" v-model="range" type="daterange" value-format="YYYY-MM-DD" :range-separator="t('至')" :clearable="false"/>
    <el-select class="report-control-team" filterable v-model="team" clearable :placeholder="t('全部团队')" :aria-label="t('分析团队')">
     <el-option v-for="t in store.teams" :key="t.id" :label="t.name" :value="t.id"/>
    </el-select>
    <el-select class="report-control-team" filterable v-model="project" clearable :placeholder="t('全部项目')" :aria-label="t('分析项目')">
     <el-option v-for="p in store.projectOptions" :key="p.id" :label="p.name" :value="p.id"/>
    </el-select>
    <el-select class="report-control-team" filterable v-model="customer" clearable :placeholder="t('全部客户')" :aria-label="t('分析客户')">
     <el-option v-for="c in customers" :key="c.id" :label="c.name" :value="c.id"/>
    </el-select>
   </div>
   <el-dropdown class="report-toolbar-actions" @command="exportReport">
    <el-button :disabled="!analysisReady" :loading="exporting" :icon="Download">{{t('导出分析')}}</el-button>
    <template #dropdown>
     <el-dropdown-menu>
      <el-dropdown-item command="docx">{{t('Word 汇报')}}</el-dropdown-item>
      <el-dropdown-item command="xlsx">{{t('Excel 明细')}}</el-dropdown-item>
     </el-dropdown-menu>
    </template>
   </el-dropdown>
  </div>
  <div class="muted small">{{t('统计日期')}} {{range[0]}} {{t('至')}} {{range[1]}}{{t('（北京时间）')}}</div>
  <div v-loading="loading">
   <el-skeleton v-if="loading" :rows="8" animated style="padding:24px"/>
   <template v-else-if="analysisReady">
    <div class="report-stats">
     <div><span>{{t('任务总计')}}</span><button class="metric-number" @click="drill('total',t('任务总计'))">{{totals.total??summary.tasks?.length??0}}</button></div>
     <div><span>{{t('有效任务')}}</span><button class="metric-number" @click="drill('effective',t('有效任务'))">{{totals.effective??0}}</button></div>
     <div><span>{{t('当前逾期')}}</span><button class="metric-number" @click="drill('overdue',t('当前逾期'))">{{totals.overdue??0}}</button></div>
     <div><span>{{t('当前阻塞')}}</span><button class="metric-number" @click="drill('blocked',t('当前阻塞'))">{{totals.blocked??0}}</button></div>
     <div><span>{{t('区间完成数')}}</span><button class="metric-number" @click="drill('accepted_period',t('区间完成数'))">{{totals.accepted_in_period??totals.accepted_count??totals.accepted??0}}<small>{{t('项')}}</small></button></div>
     <div><span>{{t('区间到期任务按期率')}}</span><button class="metric-number" @click="drill('on_time',t('区间到期任务按期率'))">{{totals.on_time_rate!==undefined&&totals.on_time_rate!==null?`${Number(totals.on_time_rate).toFixed(1)}%`:t('暂无样本')}}<small v-if="totals.on_time_denominator"> {{totals.on_time_numerator}}/{{totals.on_time_denominator}}</small></button></div>
    </div>
    <p v-if="totals.invalid_due_date_count||totals.missing_due_date_count" role="status">
     {{t('截止日期异常 {invalid} 项，未设置 {missing} 项，均未计入到期任务。',{invalid:totals.invalid_due_date_count||0,missing:totals.missing_due_date_count||0})}}
    </p>
    <section class="report-disclosure">
     <h3>{{t('成员任务')}}</h3>
     <div v-if="members.length>1||memberKeyword" class="list-search-toolbar"><el-input v-model="memberKeyword" clearable :placeholder="t('筛选明细：搜索成员名称')" :aria-label="t('筛选明细：搜索成员名称')"/></div>
     <el-table :default-sort="memberSort" @sort-change="sortMembers" :data="memberRows">
      <el-table-column :label="t('成员')"><template #default="{row}">{{memberName(row)}}</template></el-table-column>
      <el-table-column :label="t('区间完成')"><template #default="{row}"><button class="metric-link" @click="drill('accepted_period',t('区间完成'),row,'member')">{{row.accepted_count??row.accepted??0}}</button></template></el-table-column>
      <el-table-column :label="t('当前阻塞')"><template #default="{row}"><button class="metric-link" @click="drill('blocked',t('当前阻塞'),row,'member')">{{row.blocked_count??row.blocked??0}}</button></template></el-table-column>
      <el-table-column :label="t('有效任务')"><template #default="{row}"><button class="metric-link" @click="drill('effective',t('有效任务'),row,'member')">{{row.tasks??0}}</button></template></el-table-column>
     </el-table>
     <el-pagination v-if="filteredMembers.length>memberSize" v-model:current-page="memberPage" v-model:page-size="memberSize" :total="filteredMembers.length" :page-sizes="[10,20,50]" layout="total, sizes, prev, pager, next"/>
    </section>
    <section class="report-disclosure">
     <h3>{{t('项目统计')}} </h3>
     <div v-if="projects.length>1||projectKeyword" class="list-search-toolbar"><el-input v-model="projectKeyword" clearable :placeholder="t('筛选明细：搜索项目名称')" :aria-label="t('筛选明细：搜索项目名称')"/></div>
     <el-table :default-sort="projectSort" @sort-change="sortProjects" :data="projectRows">
      <el-table-column :label="t('项目')"><template #default="{row}">{{row.name||row.project_name||nameOf(store.projects,row.project_id||row.id)}}</template></el-table-column>
      <el-table-column :label="t('有效任务')"><template #default="{row}"><button class="metric-link" @click="drill('effective',t('有效任务'),row,'project')">{{row.tasks??row.total_count??row.total??row.task_count??0}}</button></template></el-table-column>
      <el-table-column :label="t('当前已完成')"><template #default="{row}"><button class="metric-link" @click="drill('accepted',t('当前已完成'),row,'project')">{{row.accepted_count??row.accepted??0}}</button></template></el-table-column>
     </el-table>
     <el-pagination v-if="filteredProjects.length>projectSize" v-model:current-page="projectPage" v-model:page-size="projectSize" :total="filteredProjects.length" :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next"/>
    </section>
   </template>
   <p v-else class="overdue">{{analysisError}} <el-button text @click="load">{{t('重试')}}</el-button></p>
  </div>
 </div>
 <MetricDetails ref="details"/>
</template>
<style scoped>
.report-panel{background:white}
.list-search-toolbar{display:flex;align-items:center;gap:12px;margin:12px 0;flex-wrap:wrap}.list-search-toolbar .el-input{max-width:380px}

.report-toolbar{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;position:sticky;top:0;z-index:8;background:#fff;box-shadow:0 1px 0 #e7ece5}
.report-panel .report-toolbar>.report-toolbar-filters{display:flex;flex:1 1 auto;align-items:center;flex-wrap:wrap;width:auto;gap:8px;min-width:0}
.report-panel .report-toolbar>.report-toolbar-actions{display:flex;flex:0 0 auto;align-items:center;flex-wrap:wrap;width:auto;gap:8px;max-width:100%}
.report-panel .report-toolbar :deep(.report-control-team){flex:0 1 144px;width:144px;min-width:128px;max-width:164px}
.report-panel .report-toolbar :deep(.report-control-date){flex:0 0 140px;width:140px;min-width:140px;max-width:140px}
.report-panel .report-toolbar :deep(.report-control-range){flex:0 1 280px;width:280px;min-width:250px;max-width:300px}
.report-panel .report-toolbar :deep(.report-control-period){max-width:100%}
.report-panel .report-toolbar :deep(.el-button){margin-left:0;white-space:nowrap}

@media(max-width:640px){.report-panel .report-toolbar{position:static}.report-panel .report-toolbar :deep(.el-radio-button__inner){padding:9px 8px}.report-panel .report-toolbar>.report-toolbar-filters{flex-basis:100%}.report-panel .report-toolbar :deep(.report-control-range){min-width:220px;max-width:100%}.report-panel .report-toolbar>.report-toolbar-actions{justify-content:flex-start}}
</style>
