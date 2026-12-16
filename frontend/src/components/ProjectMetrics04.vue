<script setup lang="ts">
import {display,label,tr,type Risks} from '../feature04'

defineProps<{data:Pick<Risks,'metrics'|'start'|'as_of'|'historical'|'metric_cutoff'|'tasks'|'paused'|'complete'>}>()
const titles:Record<string,[string,string]>={
 first_pass:['一次验收通过率','First-pass acceptance'],
 waiting_hours:['当前送验等待','Open review wait'],
 reviewed_hours:['已处理的送验等待','Completed review wait'],
 ai_completed:['AI 完成率','AI completion rate'],
 intervention:['人工介入率','Human intervention rate'],
 case_reuse:['重复案例引用率','Case reuse rate']
}
const definitions:Record<string,[string,string]>={
 on_time:['在截止日结束前完成的任务占已到期任务的比例。无截止日或截止日尚未结束的任务不计入。','Tasks completed by the end of their due date, among tasks whose due date has passed. Undated work is excluded.'],
 first_pass:['首次验收通过的任务占已有验收结论任务的比例。','Tasks accepted on the first review among tasks with a review decision.'],
 rework:['发生过退回或验收后退回的任务占已有验收结论任务的比例。多次退回只计一次。','Tasks returned or reopened among tasks with a review decision. Each task counts once.'],
 cycle_hours:['从发布到验收通过，须有两个时间点。','Elapsed time from publication to acceptance. Both timestamps are required.'],
 waiting_hours:['仅统计当前待验收任务，从最近一次送验算到统计截止时刻。','From the latest submission to the cutoff for tasks still awaiting review.'],
 reviewed_hours:['同一任务每次送验到通过或退回的时长相加，未结束的轮次单列。','Time from submission to acceptance or rejection, summed per task. Open reviews are shown separately.'],
 blocked_hours:['按任务累计已知的阻塞时段。仍阻塞的算到统计截止时刻，缺少起点的不推算。','Recorded blocked intervals summed per task. Ongoing blocks end at the cutoff. Missing starts are not estimated.'],
 ai_completed:['有执行上报的授权批次中，主会话最后一次上报成功的比例。只读协作会话不计入。','Authorized attempts with a successful latest primary report among attempts with execution reports. Read-only sessions are excluded.'],
 intervention:['有执行上报的授权批次中，已按批次编号登记人工介入的比例。','Reported authorized attempts with a matching human intervention record.'],
 case_reuse:['按任务统计工作记录和可见知识库中的案例引用。同一任务只计一次，未关联任务的反馈不计入。','Eligible tasks with citations in work records or visible knowledge entries. Each task counts once. Unlinked feedback is excluded.']
}
function title(key:string){const pair=titles[key];return pair?tr(...pair):label(key)}
function definition(key:string){const pair=definitions[key];return pair?tr(...pair):''}
</script>
<template>
 <section class="metrics">
  <h3>{{tr('交付指标','Delivery metrics')}}</h3>
  <p>
   {{tr('统计区间（北京时间）','Period (Beijing time)')}} ·
   <template v-if="data.start">{{data.start}} → {{data.historical?data.as_of+tr(' 日末',' end of day'):display(data.metric_cutoff||data.as_of)}}</template>
   <template v-else>{{data.paused?tr('项目已暂停','Project paused'):tr('暂无可统计任务','No eligible tasks')}}</template>
  </p>
  <small>{{tr('排除暂停及状态未知的任务。时长按任务取中位数，包含非工作时间。展开指标查看口径和来源。','Paused and unknown tasks are excluded. Durations are medians of elapsed time per task. Expand for definitions and sources.')}}</small>
  <details v-for="(m,key) in data.metrics" :key="key">
   <summary>
    <span>{{title(key)}}</span>
    <strong>{{!m.total||m.value==null?tr('暂无样本','No sample'):m.value+(m.n===undefined?tr(' 小时',' h'):'%')}}</strong>
    <span v-if="m.total">{{m.n===undefined?'':m.n+' / '}}{{m.total}} {{m.batches?tr('批次','attempts'):tr('项任务','tasks')}}</span>
   </summary>
   <p>{{definition(key)}}</p>
   <div v-if="m.total" class="sources">
    <span>{{tr('来源','Sources')}}</span>
    <router-link v-for="id in m.sources" :key="id" :to="'/tasks/'+encodeURIComponent(id)">
     {{data.tasks[id]}}
     <template v-if="m.batches?.[id]"> · {{m.batches[id].n}} / {{m.batches[id].total}} {{tr('批次','attempts')}}</template>
     <template v-else-if="m.hours?.[id]!=null"> · {{m.hours[id]}} {{tr('小时','h')}}</template>
     <template v-else-if="m.matched?.includes(id)"> ✓</template>
    </router-link>
   </div>
  </details>
 </section>
</template>
<style scoped>
.metrics{margin-top:18px;font-size:14px}
.metrics p{margin:6px 0}
.metrics small{display:block;margin-bottom:12px}
details{border-top:1px solid var(--line);padding:9px 0}
summary{cursor:pointer;display:grid;align-items:baseline;grid-template-columns:12px minmax(9em,1.3fr) 1fr 1fr;gap:8px}
summary::before{content:'›';color:var(--accent)}
details[open] summary::before{transform:rotate(90deg)}
summary span:last-child{color:var(--muted)}
.sources{display:flex;flex-wrap:wrap;gap:6px 14px}
@container (max-width:460px){
 summary{grid-template-columns:12px 1fr auto}
 summary span:last-child{grid-column:2/-1;font-size:13px}
}
</style>
