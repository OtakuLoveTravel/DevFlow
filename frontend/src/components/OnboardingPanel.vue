<script setup lang="ts">
import {computed,ref} from 'vue'
import {entryState,tr} from '../personal'
import {useWorkspace} from '../stores/workspace'
const props=defineProps<{purpose:string,count:number}>()
const emit=defineEmits<{choose:[value:string]}>()
const store=useWorkspace()
const state=computed(()=>entryState(props.purpose,props.count,store.projects.length,store.user?.role==='viewer'))
const choices=computed(()=>[
 ['personal',tr('个人','Personal'),tr('写一条私人速记，选出三件重点。','Write a note and pin three priorities.')],
 ['development',tr('研发','Engineering'),tr('缺陷 导出列顺序错误，明天，验收标准：与模板一致','Bug: exported columns out of order. Tomorrow. Acceptance criteria: match template')],
 ['delivery',tr('实施','Delivery'),tr('工单 核对上线环境并回复客户','Ticket: verify the release environment and reply')],
 ['ai','AI',tr('在自动化页面配对客户端，逐单确认授权。','Pair a client under Automation and authorize each task.')],
 ['projects',tr('多项目','Multiple projects'),tr('按项目查看工位与风险。','Check desks and risks by project.')]
])
const selected=ref(choices.value.some(c=>c[0]===props.purpose)?props.purpose:'personal')
</script>
<template>
<p v-if="state==='readOnly'">{{tr('只读权限，请在任务中心维护自建任务。','Read only. Manage your own tasks in Tasks.')}}</p>
<template v-else>
  <p v-if="state==='noProject'">{{tr('尚无授权项目，请联系项目负责人。仍可记录私人速记。','Ask a project lead for access. Private notes are available.')}}</p>
  <details class="paper" :open="state==='new'">
    <summary>{{tr('从第一件事开始','Get started')}}</summary>
    <div class="bar"><button v-for="c in choices" :key="c[0]" :aria-pressed="selected===c[0]" @click="selected=c[0]">{{c[1]}}</button></div>
    <p>{{tr('示例（不会自动保存）','Example (never saved automatically)')}} · {{choices.find(c=>c[0]===selected)?.[2]}}</p>
    <p>{{tr('无需插件即可使用网页。未连接可前往','No plugin required. Connect through')}} <router-link to="/automation">{{tr('自动化','Automation')}}</router-link></p>
    <div class="bar">
      <button class="primary" @click="emit('choose',selected)">{{tr('使用此视图','Use this view')}}</button>
      <button @click="emit('choose','skip')">{{tr('跳过并回首页','Skip and return home')}}</button>
    </div>
  </details>
</template>
</template>
