<script setup lang="ts">
import {tr} from '../personal'
import {levelLabel} from './autonomy'
</script>
<template>
 <details class="limits">
  <summary>{{tr('比较三档权限','Compare autonomy levels')}}</summary>
  <dl>
   <dt>{{levelLabel('suggest')}}</dt><dd>{{tr('总经理可建议计划和提问。设备不能自动领取。','The manager can suggest a plan and ask questions. No automated claims.')}}</dd>
   <dt>{{levelLabel('fixed')}}</dt><dd>{{tr('批准计划、确认主单和授权后，设备按原岗位和步骤执行。','After approval, task confirmation and a grant, devices follow the approved roles and steps.')}}</dd>
   <dt>{{levelLabel('bounded')}}</dt><dd>{{tr('仅对勾选的选项生效。可调整就绪顺序，使用同权备选或增加一次只读核对。','Selected options only. Reorder ready steps, use an equivalent role or add one read-only check.')}}</dd>
  </dl>
  <small>{{tr('提级不会扩大旧单权限。收紧后会重新校验。三档均不能外发、部署、付款或代你终验。','Higher limits never upgrade existing grants. Lower limits trigger a new check. No sending, deployment, payment or final acceptance at any level.')}}</small>
 </details>
</template>
<style scoped>
.limits{margin:10px 0}
dt{font-weight:600}
dd{margin:2px 0 10px}
</style>
