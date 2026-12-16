<script setup lang="ts">
import { t,locale } from '../i18n'
import {computed,ref,watch} from 'vue'
import {fmtDate,statusLabel,type Row} from '../domain'
import {useKeywordPagination} from '../composables/useKeywordFilter'

const props=defineProps<{report:Row}>()
const categories=computed<Record<string,string>>(()=>({
 added:t('当日新增'),completed:t('当日完成'),progressed:t('当日推进'),blocked:t('受阻'),
 pending_review:t('待验收'),carryover:t('昨日遗留'),next_day:t('次日计划')
}))
const active=ref('')
const selected=computed<Row[]>(()=>{
 const ids=new Set(props.report.sections[active.value])
 return props.report.tasks.filter((task:Row)=>!active.value||ids.has(task.id))
})
const {keyword,filteredRows,pagedRows,page,pageSize}=useKeywordPagination(selected,
 task=>[task.number,task.title,task.project_name,task.assignee_name,task.blocked_reason])
watch(()=>props.report,()=>{active.value='';keyword.value=''})
const labels=computed(()=>{
 const byTask=new Map<string,string[]>()
 for(const [key,title] of Object.entries(categories.value)){
  for(const id of props.report.sections[key])byTask.set(id,[...byTask.get(id)||[],title])
 }
 return byTask
})
</script>
<template>
 <article class="daily-paper">
  <header>
   <div>
    <h2>{{report.subject_user_name||report.team_name}} · {{report.report_type==='personal'?t('个人'):t('团队')}}{{locale==='en-US'?' ':''}}{{t('日报')}}</h2>
    <span>{{report.date}} · {{report.snapshot?t('固定快照 v')+report.revision:t('实时预览')}} {{t('· 截止')}} {{fmtDate(report.cutoff)}}{{t('（北京时间）')}}</span>
   </div>
   <div class="effort">
    <strong>{{t('实际投入')}} {{report.totals.actual_minutes}} {{t('分钟')}}</strong>
    <span>{{t('手工登记')}} {{report.totals.manual_minutes}} {{t('· 日期推算')}} {{report.totals.actual_minutes-report.totals.manual_minutes}} {{t('分钟')}}</span>
   </div>
  </header>
  <nav :aria-label="t('筛选日报明细')">
   <button type="button" :aria-pressed="!active" @click="active=''">{{t('全部任务')}} <b>{{report.totals.total}}</b></button>
   <button v-for="(title,key) in categories" :key="key" type="button" :aria-pressed="active===key" @click="active=key">{{title}} <b>{{report.totals[key]}}</b></button>
  </nav>
  <div class="explain">
   <span>{{t('完成按验收或来源完成日期统计。受阻、待验收和昨日遗留按快照截止时的状态列示。次日计划依据')}} {{report.next_date}} {{t('的排期。')}}</span>
   <el-input v-model="keyword" :placeholder="t('搜索编号、任务、项目或执行人')" :aria-label="t('搜索日报任务')" clearable/>
  </div>
  <el-empty v-if="!pagedRows.length" :image-size="64" :description="keyword?t('暂无匹配任务'):t('暂无{category}记录',{category:categories[active]||t('当日工作')})"/>
  <section v-for="task in pagedRows" :key="task.id">
   <div class="daily-task">
    <span>{{task.project_name}} · {{task.assignee_name||t('待认领')}} · {{statusLabel(task.status)}} · {{task.progress}}%</span>
    <RouterLink class="text-link" :to="'/tasks/'+task.id">{{task.number}} · {{task.title}}</RouterLink>
   </div>
   <div class="facts"><span>{{labels.get(task.id)?.join(' · ')}}</span>
    <span v-if="task.completed_at">{{t('完成')}} {{fmtDate(task.completed_at)}}</span>
    <span v-if="task.start_date||task.due_date">{{t('计划')}} {{task.start_date||t('未定')}} {{t('至')}} {{task.due_date||t('未定')}}</span>
    <b v-if="task.actual_minutes">{{t('投入')}} {{task.actual_minutes}} {{t('分钟')}}</b>
   </div>
   <p v-if="task.blocked_reason" class="overdue">{{t('受阻原因')}} {{task.blocked_reason}}</p>
   <p v-for="(event,i) in task.events" :key="'event'+i">{{fmtDate(event.at).slice(11)}} · {{event.actor_name}} {{event.action}} <b v-if="event.delivery_version">v{{event.delivery_version}}</b> {{event.note}}</p>
   <p v-for="(work,i) in task.effort" :key="'work'+i">{{work.user_name}} · {{work.source==='manual'?t('手工登记'):t('日期推算')}} {{work.minutes}} {{t('分钟')}} {{work.note}}</p>
  </section>
  <el-pagination v-if="filteredRows.length>pageSize" v-model:current-page="page" :page-size="pageSize" :total="filteredRows.length" :pager-count="5" layout="total, prev, pager, next"/>
 </article>
</template>
<style scoped>
.daily-paper{padding:20px;border:1px solid #dce5e1;border-radius:12px;background:white;color:#25443b;overflow-wrap:anywhere}
header,nav,.explain,.facts{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
header,.explain{justify-content:space-between}
h2{font-size:19px;line-height:1.5;margin:0 0 4px}
span,.explain{color:#637871;font-size:12px;line-height:1.7}
.effort{display:grid;gap:4px;text-align:right;color:#176955}
nav{margin:18px 0 10px;display:grid;grid-template-columns:repeat(auto-fit,minmax(105px,1fr));gap:6px}
button{border:1px solid #dae5df;color:#37554b;background:#f8faf9;padding:10px 6px;font-size:13px;cursor:pointer;border-radius:7px}
button[aria-pressed=true],button:hover{background:#e6f4ee;color:#176955;border-color:#509b81}
button b{font-size:16px;margin-left:4px}
.explain{margin-bottom:12px}.explain span{flex:1 1 300px}.explain .el-input{max-width:240px}
section{padding:13px 0;border-top:1px solid #e2ebe6;font-size:14px;line-height:1.65}
.daily-task{display:flex;flex-direction:column;align-items:flex-start;gap:2px}
.daily-task .text-link{display:block;max-width:100%;font-size:13px;color:#176955;white-space:normal;overflow-wrap:anywhere}
.facts{font-size:12px;gap:4px 12px;margin-top:3px}.facts span:first-child{color:#176955}
p{margin:3px 0 0;font-size:13px;white-space:pre-wrap}
@media(max-width:640px){.daily-paper{padding:12px}.effort{text-align:left}nav{grid-template-columns:repeat(2,minmax(0,1fr))}header{align-items:start}.explain .el-input{max-width:none}}
</style>
