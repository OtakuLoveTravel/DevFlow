<script setup lang="ts">
import {computed,ref} from 'vue'
import {tr} from '../personal'
const props=defineProps<{purpose:string}>()
const emit=defineEmits<{choose:[value:string],close:[]}>()
const choices=computed(()=>[
 ['personal',tr('个人','Personal'),tr('写一条私人速记，选出三件重点。','Write a note and pin three priorities.')],
 ['development',tr('研发','Engineering'),tr('缺陷 导出列顺序错误，明天，验收标准：与模板一致','Bug: exported columns out of order. Tomorrow. Acceptance criteria: match template')],
 ['delivery',tr('实施','Delivery'),tr('工单 核对上线环境并回复客户','Ticket: verify the release environment and reply')],
 ['ai',tr('使用插件','Plugins'),tr('连接常用工具，选择允许访问的项目。','Connect your app and choose the projects it may access.')],
 ['projects',tr('多项目','Multiple projects'),tr('按项目查看工位与风险。','Check desks and risks by project.')]
])
const selected=ref(choices.value.some(c=>c[0]===props.purpose)?props.purpose:'personal')
</script>
<template>
  <section class="paper">
    <strong>{{tr('常用工作','Usual work')}}</strong>
    <div class="bar"><button v-for="c in choices" :key="c[0]" :aria-pressed="selected===c[0]" @click="selected=c[0]">{{c[1]}}</button></div>
    <p>{{tr('示例','Example')}} · {{choices.find(c=>c[0]===selected)?.[2]}}</p>
    <div class="bar">
      <button class="primary" @click="emit('choose',selected)">{{tr('记住并打开','Remember and open')}}</button>
      <button @click="emit('close')">{{tr('关闭','Close')}}</button>
    </div>
  </section>
</template>
