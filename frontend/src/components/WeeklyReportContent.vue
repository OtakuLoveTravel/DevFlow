<script setup lang="ts">
import { t,locale } from '../i18n'
import {computed,ref} from 'vue'
import {nameOf,reportStatusLabel,fmtDate,type Row} from '../domain'
import {useWorkspace} from '../stores/workspace'
import MetricDetails from './MetricDetails.vue'
import TaskClosureStats from './TaskClosureStats.vue'
import {useKeywordPagination} from '../composables/useKeywordFilter'
const props=defineProps<{report:Row;personal?:boolean}>(),store=useWorkspace(),details=ref<InstanceType<typeof MetricDetails>>()
const tasks=computed<Row[]>(()=>props.report.task_details||[]),totals=computed<Row>(()=>props.report.weekly_totals||{}),members=computed<Row[]>(()=>props.report.member_analysis||[])
const {keyword:taskKeyword,filteredRows:filteredTasks,page:taskPage,pageSize:taskSize,pagedRows:taskRows,tableSort:taskSort,onSortChange:sortTasks}=useKeywordPagination(tasks,row=>[row.number,row.title,row.description,row.assignee_name,row.owner_names,reportStatusLabel(row)],{accepted_at:row=>row.accepted_at||row.completed_at})
const {keyword:memberKeyword,filteredRows:filteredMembers,page:memberPage,pageSize:memberSize,pagedRows:memberRows}=useKeywordPagination(members,row=>[row.name,row.user_name,nameOf(store.users,row.user_id)])
const displayMetrics=computed(()=>[
 {key:'total',label:t('任务总计')},{key:'completed',label:t('已完成')},
 {key:'completion_rate',label:t('完成率')},{key:'blocked',label:t('受阻')}
])
const showMemberAnalysis=computed(()=>!props.personal)
const contributions=computed(()=>[
 {key:'primary',label:t('主办完成')},{key:'participant',label:t('共同参与')},{key:'record_only',label:t('仅代录')}
])
function drillRole(row:Row,key:string,label:string){
 const items=key==='record_only'?row.recorded_tasks||[]:(row.task_details||[]).filter((item:Row)=>
  item.completed_this_week&&!item.recorded_by_self&&((item.assignee_id===row.user_id)===(key==='primary')))
 details.value?.open(label,items,'')
}
const progressTasks=computed(()=>tasks.value.filter(task=>!['draft','cancelled','paused'].includes(task.status)&&task.project_status!=='paused'))
function progressOf(source:Row[]){const total=source.length,completed=source.filter(task=>task.status==='accepted').length;return {total,completed,unfinished:total-completed,progress:total?Math.round(source.reduce((sum,task)=>sum+(task.status==='accepted'?100:Math.min(100,Math.max(0,Number(task.progress)||0))),0)/total*10)/10:0}}
const overallProgress=computed(()=>progressOf(progressTasks.value))
const projectProgress=computed<Row[]>(()=>{const grouped=new Map<string,Row[]>();for(const task of progressTasks.value){const id=task.project_id||'';if(!grouped.has(id))grouped.set(id,[]);grouped.get(id)!.push(task)}return [...grouped].map(([project_id,items])=>({project_id,name:items[0]?.project_name||nameOf(store.projects,project_id)||t('未注明项目'),...progressOf(items),tasks:items}))})
const {keyword:projectKeyword,filteredRows:filteredProjects,page:projectPage,pageSize:projectSize,pagedRows:projectRows}=useKeywordPagination(projectProgress,row=>[row.name])
function progressDrill(key:string,project?:Row){let source:Row[]=project?.tasks||progressTasks.value;if(key==='completed')source=source.filter(task=>task.status==='accepted');if(key==='unfinished')source=source.filter(task=>task.status!=='accepted');details.value?.open((project?.name||t('报告内任务'))+t(' · 当前进度'),source,t('按报告保存的当前任务状态核对。进度为有效任务完成百分比的平均值；已完成按100%计，草稿、终止和暂停不计入。该进度不是历史周末状态。'))}
function value(key:string,row=totals.value){
 const amount=(row.weekly_totals||row)[key]
 return amount==null?'—':key==='completion_rate'?amount+'%':amount
}
function drill(key:string,row?:Row){
 const source:Row[]=row?row.task_details||[]:tasks.value
 const label=displayMetrics.value.find(metric=>metric.key===key)?.label
 const title=(row?row.name||row.user_name||nameOf(store.users,row.user_id):t('周报'))+' · '+label
 let items=source
 if(key==='completed')items=source.filter(task=>task.completed_this_week)
 if(key==='blocked')items=source.filter(task=>task.blocked_reason&&!['accepted','cancelled'].includes(task.status))
 details.value?.open(title,items,key==='completion_rate'?t('本周完成数除以本周任务数。'):'')
}
</script>
<template><article class="weekly-complete" :class="{'personal-weekly':personal}">
 <TaskClosureStats v-if="!personal" :tasks="report.tasks||tasks" :user-id="store.user?.id" :as-of="report.cutoff" :scope-label="t('快照任务闭环')"/>
 <h3>{{t('本周概览')}}</h3>
 <div class="report-stats"><div v-for="metric in displayMetrics" :key="metric.key"><span>{{metric.label}}</span><button class="metric-number compact" @click="drill(metric.key)">{{value(metric.key)}}</button></div></div>
 <section v-if="progressTasks.length" class="report-section">
  <h3>{{t('报告内任务当前进度')}} · {{overallProgress.progress}}%</h3>
  <el-progress :percentage="overallProgress.progress" :show-text="false"/>
 <h3>{{personal?t('我的项目进展'):t('各项目进度')}}</h3><el-input v-if="projectProgress.length>10" v-model="projectKeyword" clearable :placeholder="t('筛选项目明细')" :aria-label="t('搜索周报项目进度')" class="list-keyword"/><el-table :data="projectRows" :empty-text="t('本报告暂无有效项目任务')"><el-table-column prop="name" :label="t('项目')" min-width="180"/><el-table-column :label="t('有效任务')" min-width="100"><template #default="{row}"><button class="metric-link" @click="progressDrill('total',row)">{{row.total}}</button></template></el-table-column><el-table-column :label="t('当前已完成')" min-width="110"><template #default="{row}"><button class="metric-link" @click="progressDrill('completed',row)">{{row.completed}}</button></template></el-table-column><el-table-column v-if="!personal" :label="t('尚未完成')" min-width="110"><template #default="{row}"><button class="metric-link" @click="progressDrill('unfinished',row)">{{row.unfinished}}</button></template></el-table-column><el-table-column :label="t('当前进度')" min-width="170"><template #default="{row}"><div class="project-progress-value"><el-progress :percentage="row.progress" :show-text="false"/><button class="metric-link" @click="progressDrill('progress',row)">{{row.progress}}%</button></div></template></el-table-column></el-table><el-pagination v-if="filteredProjects.length>10" v-model:current-page="projectPage" v-model:page-size="projectSize" :total="filteredProjects.length" :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next"/></section>
 <p v-if="members.length&&!members.some(row=>row.contribution_counts)">{{t('旧报告未区分代录和本人参与。')}}</p>
 <section v-if="personal&&members[0]?.contribution_counts" class="report-section">
  <el-button v-for="role in contributions" :key="role.key" link @click="drillRole(members[0],role.key,role.label)">{{role.label}} {{members[0].contribution_counts[role.key]}}</el-button>
 </section>
 <section v-if="showMemberAnalysis&&members.length" class="report-section member-analysis">
  <h3>{{t('成员工作分析')}}</h3>
  <el-input v-if="members.length>10" v-model="memberKeyword" :placeholder="t('筛选成员明细')" :aria-label="t('搜索周报成员')" clearable class="list-keyword"/>
  <el-table :data="memberRows">
   <el-table-column :label="t('成员')" min-width="120"><template #default="{row}">{{row.name||row.user_name||nameOf(store.users,row.user_id)}}</template></el-table-column>
   <template v-if="members.some(row=>row.contribution_counts)">
    <el-table-column v-for="role in contributions" :key="role.key" :label="role.label" min-width="96">
     <template #default="{row}"><button v-if="row.contribution_counts" class="metric-link" @click="drillRole(row,role.key,role.label)">{{row.contribution_counts[role.key]}}</button></template>
    </el-table-column>
   </template>
   <el-table-column v-for="metric in displayMetrics" :key="metric.key" :label="metric.label" min-width="96">
    <template #default="{row}"><button class="metric-link" @click="drill(metric.key,row)">{{value(metric.key,row)}}</button></template>
   </el-table-column>
  </el-table>
  <el-pagination v-if="filteredMembers.length>10" v-model:current-page="memberPage" v-model:page-size="memberSize" :total="filteredMembers.length" :page-sizes="[10,20,50]" layout="total, sizes, prev, pager, next"/>
 </section>
 <section class="report-section"><h3>{{personal?t('本周任务清单'):t('任务与完成明细')}}</h3><el-input v-if="tasks.length>10" v-model="taskKeyword" :placeholder="t('搜索编号、任务或执行人')" :aria-label="t('搜索周报任务明细')" clearable class="list-keyword"/><el-table :default-sort="taskSort" @sort-change="sortTasks" :data="taskRows" :empty-text="t('本报告暂无匹配任务')"><el-table-column v-if="!personal" prop="number" :label="t('编号')" width="120"/><el-table-column :label="t('任务')" min-width="220"><template #default="{row}"><RouterLink :to="'/tasks/'+row.id" class="text-link">{{row.title}}</RouterLink><p v-if="row.blocked_reason" class="task-note">{{t('受阻：')}}{{row.blocked_reason}}</p></template></el-table-column><el-table-column :label="t('状态')" width="100"><template #default="{row}">{{reportStatusLabel(row)}}</template></el-table-column><el-table-column v-if="!personal" :label="t('任务负责人')" min-width="130"><template #default="{row}">{{(row.owner_names||row.owner_ids?.map((id:string)=>nameOf(store.users,id))||[]).join(locale==='en-US'?', ':'、')||'—'}}</template></el-table-column><el-table-column v-if="!personal" :label="t('执行人')" width="100"><template #default="{row}">{{row.assignee_name||nameOf(store.users,row.assignee_id)}}</template></el-table-column><el-table-column :label="t('完成时间')" prop="accepted_at" sortable="custom" width="175"><template #default="{row}">{{fmtDate(row.accepted_at||row.completed_at)}}</template></el-table-column><el-table-column v-if="!personal" :label="t('工作与交付说明')" min-width="300"><template #default="{row}"><div class="task-report-reading"><p v-if="row.description&&row.description!==row.title">{{row.description}}</p><p v-if="row.deliverable"><b>{{t('产出：')}}</b>{{row.deliverable}}</p><p v-if="row.acceptance_criteria"><b>{{t('验收标准：')}}</b>{{row.acceptance_criteria}}</p><p v-if="row.inclusion_reasons?.length"><b>{{t('本周纳入原因：')}}</b>{{row.inclusion_reasons.join(locale==='en-US'?', ':'、')}}</p></div></template></el-table-column></el-table><el-pagination v-if="filteredTasks.length>10" v-model:current-page="taskPage" v-model:page-size="taskSize" :total="filteredTasks.length" :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next"/></section>
 <MetricDetails ref="details"/></article></template>
<style scoped>
.weekly-complete{color:#31483d}
.weekly-complete h3{font-size:15px;margin:12px 0}
.report-section{margin:16px 0 0}
.report-section .el-input{margin-bottom:8px}
.report-section .el-pagination{margin-top:10px}
.report-stats{grid-template-columns:repeat(4,minmax(0,1fr))}
.project-progress-value{display:flex;align-items:center;gap:6px}
.project-progress-value>.el-progress{flex:1}
.task-report-reading p,.task-note{margin:4px 0;line-height:1.5;white-space:pre-wrap;overflow-wrap:anywhere}
@media(max-width:700px){.report-stats{grid-template-columns:repeat(2,minmax(0,1fr))}}
</style>
