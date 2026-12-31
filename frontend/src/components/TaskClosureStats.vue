<script setup lang="ts">
import { t as tr } from '../i18n'

import {computed,ref} from 'vue'
import {type Row} from '../domain'
import {taskClosure} from '../taskClosure'
import MetricDetails from './MetricDetails.vue'
const props=defineProps<{tasks:Row[];userId?:string;asOf?:string;projects?:Row[];scopeLabel?:string}>(),details=ref<InstanceType<typeof MetricDetails>>()
const data=computed(()=>taskClosure(props.tasks,props.userId,props.asOf?new Date(props.asOf):new Date(),props.projects||[]))
const definitions:Record<string,string>={get closure_rate(){return tr('分子：已完成；分母：待开始、进行中、待验收、已完成。排除草稿、终止、暂停任务及暂停项目。明细展示分母任务。')},get open(){return tr('待开始、进行中、待验收的有效任务，按任务去重。')},get pending_acceptance(){return tr('仅待验收且当前登录人是任务负责人或指定验收人；项目管理身份不会自动算作本人验收。')},get overdue_open(){return tr('当前未完成且截止日期早于统计日期的任务；已完成不计逾期未闭环。')},get week_closed(){return tr('北京时间本周一至统计时点，实际完成日期已知且不在未来的已完成任务。')},get due_rate(){return tr('按北京时间统计已过截止日的有效任务，包含未完成任务。')}}
const cards=[{key:'closure_rate',get label(){return tr('任务闭环率')},rows:'effective',percent:true},{key:'open_count',get label(){return tr('未闭环')},rows:'open'},{key:'pending_acceptance_count',get label(){return tr('待我验收')},rows:'pending_acceptance'},{key:'overdue_open_count',get label(){return tr('逾期未闭环')},rows:'overdue_open'},{key:'week_closed_count',get label(){return tr('本周闭环')},rows:'week_closed'},{key:'due_rate',get label(){return tr('按期完成率')},rows:'due_tasks',percent:true}]
function value(card:Row){const n=data.value.totals[card.key];return n==null?tr('暂无样本'):`${n}${card.percent?'%':tr(' 项')}`}
function drill(card:Row){const key=card.percent?card.key:card.rows;details.value?.open(card.label,data.value.rows[card.rows]||[],`${props.scopeLabel||tr('当前授权台账')}。${definitions[key]||tr('当前任务明细。')}${card.key==='closure_rate'?tr(' 分子{v0}项，分母{v1}项。', {v0: data.value.totals.closed_count, v1: data.value.totals.effective_count}):card.key==='due_rate'?tr(' 分子{v0}项，分母{v1}项。', {v0: data.value.totals.due_met_count, v1: data.value.totals.due_tasks_count}):''}`)}
</script>
<template><section class="closure-summary" :aria-label="tr('任务闭环统计')"><div class="closure-label">{{scopeLabel||tr('当前任务闭环')}}<span>{{ tr('按任务状态统计，点击数字查看明细') }}</span></div><div class="closure-grid"><div v-for="card in cards" :key="card.key"><span>{{card.label}}</span><button class="metric-number compact" @click="drill(card)">{{value(card)}}<small v-if="card.key==='due_rate'&&data.totals.due_tasks_count"> {{data.totals.due_met_count}}/{{data.totals.due_tasks_count}}</small></button></div></div>
 <small v-if="data.totals.invalid_due_date_count||data.totals.missing_due_date_count">
  {{tr('截止日期异常 {invalid} 项，未设置 {missing} 项，均未计入到期任务。',{invalid:data.totals.invalid_due_date_count,missing:data.totals.missing_due_date_count})}}
 </small>
 <MetricDetails ref="details"/></section></template>
<style scoped>
.closure-summary{margin:8px 0 12px}.closure-label{display:flex;justify-content:space-between;gap:10px;font-size:12px;font-weight:600;color:#35594a;margin-bottom:6px}.closure-label>span{font-size:11px;color:#7c8a81;font-weight:400}.closure-grid{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px}.closure-grid>div{padding:9px 10px;border:1px solid #e2e9df;border-radius:7px;background:#f6f8f3;min-width:0}.closure-grid>div>span{display:block;font-size:11px;color:#758273;margin-bottom:5px}.metric-number{font-size:21px;white-space:nowrap}@media(max-width:1000px){.closure-grid{grid-template-columns:repeat(3,minmax(0,1fr))}}@media(max-width:550px){.closure-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.closure-label{flex-wrap:wrap}}
</style>
