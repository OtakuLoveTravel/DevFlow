<script setup lang="ts">
import { t,locale } from '../i18n'
import {computed,ref} from 'vue'
import {Tickets} from '@element-plus/icons-vue'
import {fmtDate,reportStatusLabel,type Row} from '../domain'
import {periodLabel,type SectionKey,type ProjectSection} from '../reportCenter'
import {useKeywordPagination} from '../composables/useKeywordFilter'

const props=defineProps<{report:Row,autoSaved?:boolean}>()
const stage=computed(()=>props.report.stage)
const monthly=computed(()=>props.report.cadence==='monthly')
const cadence=computed(()=>monthly.value?'月':'周')
const title=computed(()=>{
 const team=props.report.team_name||t('团队')
 if(locale.value==='en-US'){
  const owner=props.report.report_type==='team'?team:props.report.subject_user_name
  return [owner,monthly.value?t('月报'):t('周报')].filter(Boolean).join(' · ')
 }
 const owner=props.report.report_type==='team'?(team.endsWith(t('团队'))?team:team+t('团队')):(props.report.subject_user_name||t('我'))+t('的')
 return owner+cadence.value+t('报')
})
const sections=computed<{key:SectionKey,title:string,empty:string,groups:ProjectSection[]}[]>(()=>[
 {key:'completed',title:monthly.value?t('本月完成工作'):t('本周完成工作'),empty:t('本期暂无已完成的工作记录。'),groups:stage.value.sections?.completed||[]},
 {key:'unfinished',title:t('未完成工作与原因'),empty:t('本期暂无未完成的工作记录。'),groups:stage.value.sections?.unfinished||[]},
 {key:'next_plan',title:monthly.value?t('下月工作计划'):t('下周工作计划'),empty:t('下阶段尚未安排工作。'),groups:stage.value.sections?.next_plan||[]}
])
function ordinal(n:number){
 if(locale.value==='en-US')return String(n)
 const digits='零一二三四五六七八九'
 if(n<10)return digits[n]
 if(n>=100)return String(n)
 return (n>=20?digits[Math.floor(n/10)]:'')+'十'+(n%10?digits[n%10]:'')
}

const open=ref(false),detailTitle=ref(''),tasks=ref<Row[]>([])
const {keyword,filteredRows,page,pageSize,pagedRows}=useKeywordPagination(tasks,
 row=>[row.number,row.title,row.project_name,row.assignee_name,row.reason,row.blocked_reason])
function viewTasks(key:SectionKey,group:ProjectSection){
 const ids=new Set(group.task_ids)
 tasks.value=stage.value[key].filter((task:Row)=>ids.has(task.id))
 detailTitle.value=group.project_name+' · '+sections.value.find(section=>section.key===key)?.title
 keyword.value='';page.value=1;open.value=true
}
</script>

<template>
 <article class="stage-paper">
  <header>
   <h2>{{title}}</h2>
   <p>{{periodLabel(report.start,report.end)}}<span v-if="autoSaved" class="save-state screen-only" role="status"> {{t('· 已自动保存')}}</span></p>
  </header>
  <div class="abstract" v-if="stage.summary">
   <p><strong>{{monthly?t('本月总结'):t('本周总结')}}</strong>{{stage.summary}}</p>
   <p v-if="stage.totals?.total" class="counts">
    {{t('已完成')}} {{stage.totals.completed}} {{t('项　未完成')}} {{stage.totals.unfinished}} {{t('项　完成率')}} {{stage.totals.progress}}%
   </p>
  </div>
  <section v-for="section in sections" :key="section.key">
   <h3>{{section.title}}</h3>
   <p v-if="!section.groups.length" class="blank">{{section.empty}}</p>
   <ol v-else-if="section.key==='next_plan'" class="plans">
    <li v-for="group in section.groups" :key="group.project_id">
     <button class="project" type="button" :aria-label="t('查看')+group.project_name+t('计划明细')" @click="viewTasks(section.key,group)">
      {{group.project_name}}
     </button>
     <span>{{group.points.join('')}}</span>
    </li>
   </ol>
   <template v-else>
    <div v-for="(group,index) in section.groups" :key="group.project_id" class="project-block">
     <h4>
      <button class="project" type="button" :aria-label="t('查看')+group.project_name+section.title+t('明细')" @click="viewTasks(section.key,group)">
       {{ordinal(index+1)}}{{locale==='en-US'?'. ':'、'}}{{group.project_name}}
       <el-icon aria-hidden="true"><Tickets/></el-icon>
      </button>
     </h4>
     <ul><li v-for="(point,i) in group.points" :key="i">{{point}}</li></ul>
    </div>
   </template>
  </section>
  <footer>
   <p v-if="stage.note">{{stage.note}}</p>
   <p>{{report.team_name}} · {{report.snapshot?t('快照 v')+(report.revision||1):t('实时预览')}} {{t('· 截至')}} {{fmtDate(report.cutoff)}}{{t('（北京时间）')}}</p>
   <RouterLink v-if="!stage.totals?.total&&!stage.next_plan?.length" class="text-link" :to="report.report_type==='personal'?'/mine':'/tasks'">{{t('查看任务与排期 →')}}</RouterLink>
  </footer>
 </article>
 <el-dialog v-model="open" :title="detailTitle" width="min(680px,94vw)" align-center destroy-on-close>
  <el-input v-model="keyword" :aria-label="t('筛选项目工作明细')" :placeholder="t('搜索任务、执行人或原因')" clearable/>
  <article v-for="task in pagedRows" :key="task.id" class="task-facts">
   <RouterLink class="text-link" :to="'/tasks/'+task.id">{{task.number}} · {{task.title}}</RouterLink>
   <p>{{task.assignee_name||t('待认领')}} · {{reportStatusLabel(task)}}<template v-if="task.progress!=null"> · {{task.progress}}%</template></p>
   <p v-if="task.start_date||task.due_date">{{t('排期')}} {{task.start_date||t('未定')}} {{t('至')}} {{task.due_date||t('未定')}}</p>
   <p v-if="task.completed_at">{{t('完成于')}} {{fmtDate(task.completed_at)}}</p>
   <p v-if="task.recorded_by_self&&task.recorded_at">{{t('登记时间')}} {{fmtDate(task.recorded_at)}}</p>
   <p v-if="task.reason||task.blocked_reason">{{task.reason||task.blocked_reason}}</p>
  </article>
  <el-empty v-if="!pagedRows.length" :description="t('暂无匹配任务')" :image-size="56"/>
  <el-pagination v-if="filteredRows.length>pageSize" v-model:current-page="page" :page-size="pageSize" :total="filteredRows.length" :pager-count="5" layout="total, prev, pager, next"/>
 </el-dialog>
</template>
<style scoped>
.save-state{display:none}
@media(max-width:1180px){.save-state{display:inline;white-space:nowrap}}
.stage-paper{
 margin:0 auto;background:#fff;border:1px solid #e0e8e4;border-radius:5px;width:min(100%,940px);
 box-shadow:0 2px 8px #183d3206;padding:34px clamp(36px,6vw,80px) 32px;overflow-wrap:anywhere;
 font-size:15px;line-height:1.9;color:#232727;letter-spacing:.02em
}
.stage-paper header{text-align:center;margin:0 0 21px}
.stage-paper h2,.stage-paper h3,.stage-paper h4,.stage-paper p{margin:0}
.stage-paper h2{font-family:"Songti SC","STSong","SimSun",serif;font-weight:700;line-height:1.5;font-size:27px;letter-spacing:.065em;color:#151919}
.stage-paper header p{font-size:13px;letter-spacing:.055em;color:#626e6a;margin-top:5px}
.abstract{line-height:1.95;text-align:justify;padding-bottom:18px;border-bottom:1px solid #e1e8e5}
.abstract strong{margin-right:1em;color:#175d4b;white-space:nowrap}
.abstract .counts{color:#586c63;font-size:13px;line-height:1.6;margin-top:7px;text-align:left}
.stage-paper section{margin-top:21px}
.stage-paper h3{font-size:18px;color:#171d1b;line-height:1.55;margin-bottom:8px;letter-spacing:.04em}
.stage-paper h4{font-size:15px;line-height:1.8;color:#1d2925}
.project-block+.project-block{margin-top:11px}
.project{cursor:pointer;font:inherit;font-weight:650;color:inherit;border:0;background:transparent;text-align:left;padding:0;overflow-wrap:anywhere}
.project .el-icon{color:#81978e;font-size:13px;vertical-align:-1px;margin-left:3px}
.project:hover,.project:hover .el-icon{color:#176955;text-decoration:underline;text-underline-offset:3px}
.stage-paper ul,.stage-paper ol{margin:3px 0 0;padding-left:1.55em}
.stage-paper li{padding-left:3px;margin-bottom:3px;text-align:justify}
.stage-paper li::marker{color:#38433f}
.plans .project{margin-right:.75em}
.plans li::marker{font-weight:600}
.blank{color:#67726e;font-size:14px}
.stage-paper footer{margin-top:28px;border-top:1px solid #e7ebe9;padding-top:13px;color:#68766f;font-size:12px;line-height:1.8}
.task-facts{font-size:13px;line-height:1.7;padding:13px 0;border-bottom:1px solid #e0e7e4}
.task-facts p{margin:2px 0}
@media(max-width:640px){
 .stage-paper .abstract,.stage-paper li{text-align:start}
 .stage-paper{padding:22px 18px;font-size:14px;line-height:1.85}
 .stage-paper h2{font-size:23px}.stage-paper h3{font-size:17px}.stage-paper h4{font-size:14px}
 .stage-paper header{margin-bottom:15px}.stage-paper section{margin-top:17px}
}
@media print{
 :global(html:has(.stage-paper)),:global(body:has(.stage-paper)),:global(#app:has(.stage-paper)),:global(.app-shell:has(.stage-paper)),:global(.main:has(.stage-paper)),:global(.page-content:has(.stage-paper)),:global(.page-body:has(.stage-paper)),:global(.report-workspace:has(.stage-paper)),:global(.report-content:has(.stage-paper)){
  background:#fff!important;display:block!important;position:static!important;height:auto!important;overflow:visible!important;width:100%!important;margin:0!important;padding:0!important
 }
 :global(.app-shell:has(.stage-paper) .sidebar),:global(.app-shell:has(.stage-paper) .topbar),:global(.report-workspace:has(.stage-paper) .screen-only){display:none!important}
 .stage-paper{box-shadow:none;padding:0;border:0;border-radius:0;width:100%;font-size:12pt}
 .stage-paper header,.stage-paper h3,.stage-paper h4{break-after:avoid}
 .stage-paper li{break-inside:avoid}
 .stage-paper button,.stage-paper button:focus-visible,.stage-paper button:hover{outline:none!important;color:inherit;text-decoration:none}
 .project .el-icon,.stage-paper a{display:none}
}
@media screen and (min-width:961px){
 .stage-paper{padding:22px clamp(28px,4vw,60px);line-height:1.75}
 .stage-paper header{margin-bottom:14px}
}
</style>
