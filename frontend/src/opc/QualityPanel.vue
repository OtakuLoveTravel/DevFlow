<script setup lang="ts">
import SpecialChecks from './SpecialChecks.vue'
import {tr} from '../personal'
import {displayTime,type Goal} from './desk'
import {money} from './budget'
import {qualityText,type Quality} from './quality'
import {useOperation} from './work'

const props=defineProps<{goal:Goal;quality:Quality;zone:string;locked:boolean}>()
const {getFile,problem}=useOperation(props,()=>{})
</script>
<template>
 <details class="quality-panel">
  <summary>{{tr('返工与版本对照','Rework and versions')}} · {{tr('自动已用','Automatic')}} {{quality.used}} / {{quality.maximum}}</summary>
  <div v-for="row in quality.history" :key="row.id" class="inset review-diff">
   <div class="line"><b>{{qualityText(row.mode)}} · {{qualityText(row.reason)}}</b><small>{{displayTime(row.at,zone)}} · v{{row.plan_version}}</small></div>
   <p v-if="row.issue">{{row.issue.criterion}} · {{row.issue.filename}} · {{row.issue.location}} · {{row.issue.sha256.slice(0,12)}}</p>
   <p v-if="row.issue">{{tr('预期','Expected')}}　{{row.issue.expected}}</p>
   <p v-else>{{row.note}}</p>
   <SpecialChecks v-if="row.issue?.special_checks" :items="row.issue.special_checks"
    :reviews="row.issue.special_review" :sha="row.issue.sha256"/>
   <p>{{tr('重做','Redo')}}　{{row.targets.join('、')}}　{{tr('重新核对','Recheck')}}　{{row.affected.filter(k=>!row.targets.includes(k)).join('、')||'—'}}</p>
   <p>{{tr('可复用','Keep')}}　{{row.kept.join('、')||'—'}}</p>
   <p v-if="row.estimate">{{tr('返工前预计','Estimate before rework')}}　{{row.estimate.attempts}} {{tr('次','calls')}} · {{row.estimate.seconds/60}} min · {{money(row.estimate.max_micros,row.estimate.currency)}}</p>
   <div v-for="code in row.affected" :key="code" class="step-diff">
    <strong>{{code}}</strong>
    <div class="columns">
     <div v-for="(item,index) in [row.before[code],row.after[code]]" :key="index">
      <b>{{index?tr('下次尝试','Next attempt'):tr('原尝试','Previous attempt')}}</b>
      <template v-if="item">
       #{{item.generation}}
       <small>{{tr('输入','Input')}} {{item.input_digest.slice(0,12)}}</small>
       <small>{{tr('结果','Result')}} {{item.result_digest.slice(0,12)}}</small>
       <small v-if="item.call_id">{{tr('费用调用号','Billing call')}} {{item.call_id}}</small>
       <button v-for="file in item.files" :key="file.id" class="link" :disabled="locked" @click="getFile(file)">{{file.filename}} · {{file.sha256.slice(0,10)}}</button>
      </template>
      <span v-else> · {{index?tr('尚未开始','Not started'):tr('无','None')}}</span>
     </div>
    </div>
   </div>
  </div>
  <p v-if="problem" class="warn" role="alert">{{problem}}</p>
 </details>
</template>
<style scoped>
.quality-panel{margin:12px 0;overflow-wrap:anywhere}
.review-diff{margin:10px 0}
.review-diff p{margin:5px 0}
.step-diff{margin-top:10px;border-top:1px solid var(--rule);padding-top:8px}
.columns{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:6px 0}
.columns small,.columns button{display:block;text-align:left;white-space:normal;overflow-wrap:anywhere;margin:3px 0}
@media(max-width:560px){.columns{grid-template-columns:1fr}}
</style>
