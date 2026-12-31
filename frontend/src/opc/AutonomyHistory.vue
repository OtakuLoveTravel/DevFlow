<script setup lang="ts">
import {tr} from '../personal'
import {displayTime} from './desk'
import {levelLabel,reasonLabel,type Autonomy} from './autonomy'
import AutonomyLevels from './AutonomyLevels.vue'
defineProps<{mode:Autonomy;zone:string;devices:{id:string;name:string}[]}>()
</script>
<template>
 <div class="authority">
  <p>{{tr('空间上限','Space limit')}} · {{levelLabel(mode.live)}}　{{tr('建单上限','Goal limit')}} · {{levelLabel(mode.pinned)}}</p>
  <p>{{tr('本轮授权','Granted')}} · {{levelLabel(mode.approved)}}　{{tr('当前上限','Effective ceiling')}} · {{levelLabel(mode.effective)}}</p>
  <small v-if="!mode.enabled&&mode.live==='bounded'">{{tr('限定调整开关已关闭，原限定授权暂停。','Bounded adjustments are disabled. Existing bounded grants are paused.')}}</small>
  <AutonomyLevels/>
  <details class="adjustments" v-if="mode.history.length">
   <summary>{{tr('调整与拒绝记录','Adjustment log')}} · {{mode.history.length}}</summary>
   <div class="change inset" v-for="(row,i) in mode.history" :key="i">
    <small>{{displayTime(row.at,zone)}} · {{row.source==='model'?tr('模型建议','Model suggestion'):row.source==='owner'?tr('本人','Owner'):tr('模板规则','Template rule')}}</small>
    <div>
     <b v-if="row.outcome==='replanned'">{{tr('计划','Plan')}} v{{row.details.before_version}} → v{{row.details.after_version}}　</b>
     <b v-if="row.outcome==='denied'">{{tr('已拒绝','Rejected')}}　</b>
     <b v-if="row.outcome==='reapproval'">{{tr('已撤权，需重新批准','Revoked, approval required')}}　</b>
     {{reasonLabel(row.reason)}}
    </div>
    <template v-if="row.outcome==='replanned'">
     <p v-if="row.details.writer_before!==row.details.writer_after">{{tr('文档员','Writer')}} v{{row.details.writer_before}} → v{{row.details.writer_after}}</p>
     <p v-if="row.details.optional_minutes">{{tr('新增只读核对','Read-only check added')}} Q1 · {{row.details.optional_minutes}} min</p>
     <small>{{tr('时间上限','Time limit')}} {{row.details.before_minutes}} → {{row.details.after_minutes}} min · {{tr('费用变化未知，无新增权限','Cost change unknown. No additional permissions.')}}</small>
    </template>
    <p v-if="row.details.step">{{row.details.step}} · {{devices.find(d=>d.id===row.details.device)?.name||row.details.device?.slice(0,10)}}</p>
    <p v-if="row.details.waiting_stop">{{tr('撤权时有设备在途，须确认停机。','Runner was active at revocation. Confirm it has stopped.')}}</p>
    <small v-if="row.details.affected?.length">{{tr('影响步骤','Affected steps')}}　{{row.details.affected.join('、')}}</small>
   </div>
  </details>
 </div>
</template>
<style scoped>
.authority{padding:4px 0 10px}
.change{margin-top:8px;line-height:1.65}
.change p,.authority p{margin:4px 0}
.change small{display:block;margin:3px 0}
</style>
