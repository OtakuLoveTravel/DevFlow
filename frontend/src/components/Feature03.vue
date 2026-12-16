<script setup lang="ts">
import FeatureWorkspace from './FeatureWorkspace.vue'
import {ref} from 'vue'
import {useRoute} from 'vue-router'
import {useWorkspace} from '../stores/workspace'
import {label as l} from '../feature03'
import InboxPanel from './InboxPanel.vue'
import WorkflowRules from './WorkflowRules.vue'
import ScheduleBoard from './ScheduleBoard.vue'
import TimelinePanel from './TimelinePanel.vue'

const store=useWorkspace(), route=useRoute()
const project=ref(store.projects.find(p=>p.id===route.query.project)?.id||store.projectId||store.projects[0]?.id||'')
const tab=ref(route.query.project ? 'board':'inbox')
</script>
<template>
<FeatureWorkspace :page="3">

 <section class="messages panel" :key="store.user?.id">
  <h2 class="feature-heading">{{l('收件箱与规则','Inbox and rules')}}</h2>
  <nav :aria-label="l('消息与协作','Messages and planning')">
   <button v-for="(title,key) in {inbox:l('收件箱','Inbox'),rules:l('消息规则','Rules'),board:l('排期与动态','Schedule & activity'),timeline:l('甘特图','Gantt')}"
    :key="key" :aria-pressed="tab===key" @click="tab=key">{{title}}</button>
  </nav>
  <InboxPanel v-if="tab==='inbox'"/>
  <WorkflowRules v-else-if="tab==='rules'"/>
  <ScheduleBoard v-else-if="tab==='board'" :initial="project" @select="project=$event"/>
  <TimelinePanel v-else :embedded-project="project"/>
 </section>
</FeatureWorkspace>
</template>
<style scoped>

nav,.messages :deep(.controls){display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:14px}
nav{border-bottom:1px solid #d7e0ea;padding-bottom:12px}
nav button,.messages :deep(.module03 :is(button,input:not([type=checkbox]),select)){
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
</style>
