<script setup lang="ts">
import FeatureWorkspace from './FeatureWorkspace.vue'
import {computed,ref} from 'vue'
import {useRoute} from 'vue-router'
import {useWorkspace} from '../stores/workspace'
import {label as l} from '../feature03'
import InboxPanel from './InboxPanel.vue'
import WorkflowRules from './WorkflowRules.vue'
import ScheduleBoard from './ScheduleBoard.vue'


const store=useWorkspace(), route=useRoute()
const project=ref(store.projects.find(p=>p.id===route.query.project)?.id||store.projectId||store.projects[0]?.id||'')
const dateParam=(key:string)=>typeof route.query[key]==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(route.query[key])?route.query[key]:''
const tab=ref('inbox')
const viewer=computed(()=>store.user?.role==='viewer')
</script>
<template>
<FeatureWorkspace :page="3" :show-guide="!viewer&&!route.query.project">

 <section class="messages" :key="store.user?.id">
  <template v-if="route.query.project">
   <nav><RouterLink to="/timeline">{{l('返回计划与甘特','Back to Gantt')}}</RouterLink></nav>
   <ScheduleBoard :initial="project" :start="dateParam('start')" :end="dateParam('end')" @select="project=$event"/>
  </template>
  <template v-else>
  <nav v-if="!viewer" :aria-label="l('消息与协作','Messages and planning')">
   <button v-for="(title,key) in {inbox:l('待处理消息','Inbox'),rules:l('提醒规则','Reminders')}"
    :key="key" :aria-pressed="tab===key" @click="tab=key">{{title}}</button>
  </nav>
  <InboxPanel v-if="viewer||tab==='inbox'" :key="String(viewer)" :viewer="viewer"/>
  <WorkflowRules v-else-if="tab==='rules'"/>
  </template>
 </section>
</FeatureWorkspace>
</template>
<style scoped>

nav,.messages :deep(.controls){display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:14px}
nav{border-bottom:1px solid #d7e0ea;padding-bottom:12px}
nav button,.messages :deep(.module03 :is(button,input:not([type=checkbox],.el-input__inner),select)){
 border:1px solid #c3cfdd;border-radius:6px;padding:7px 11px;background:white;color:var(--ink);font:inherit;max-width:100%}
nav button,.messages :deep(.module03 button){cursor:pointer}
nav button[aria-pressed=true],.messages :deep(.module03 button.primary){background:var(--accent);color:white}
.messages :deep(.module03 button:disabled){opacity:.55;cursor:default}
.messages :deep(.module03 article){padding:14px 0;border-top:1px solid #e4eaf2}
.messages :deep(.module03 small){color:var(--muted)}
.messages :deep(.module03 label){display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;max-width:100%}
.messages :deep(.module03 [role=alert]){color:#a33321}
.messages :deep(.module03 details){margin:12px 0}
.messages :deep(.module03 summary){cursor:pointer;margin-bottom:10px}

.messages nav,.messages :deep(.module03 .controls){min-width:0;max-width:100%;box-sizing:border-box}
.messages nav button,.messages :deep(.module03 :is(button,summary,a,small,b)){
 white-space:normal;overflow-wrap:anywhere;max-width:100%
}
.messages :deep(.module03 .controls>*){min-width:0;max-width:100%;box-sizing:border-box}
.messages :deep(.module03 label select[multiple]){width:100%;min-height:98px}
@container (max-width:480px){
 .messages :deep(.module03 .controls>label:has(select,input:not([type=checkbox],.el-input__inner))){width:100%;display:grid;grid-template-columns:minmax(0,1fr)}
 .messages :deep(.module03 .controls>label>:is(select,input:not([type=checkbox],.el-input__inner))){width:100%}
}
.messages nav{justify-content:flex-start}
</style>
