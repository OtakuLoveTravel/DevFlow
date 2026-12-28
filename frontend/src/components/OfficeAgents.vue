<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {tr} from '../execution05'
import {t} from '../i18n'
import {matches,officeTime,signalLabels,workStatus,type AgentGroup} from '../officeWork'
import OfficeResults from './OfficeResults.vue'
const props=defineProps<{groups:AgentGroup[]}>()
defineEmits<{open:[id:string];flow:[id:string]}>()
const filter=ref(''),query=ref('')
watch(()=>props.groups,groups=>{
 if(!groups.some(g=>g.key===filter.value))filter.value=''
})
const rows=computed(()=>props.groups.filter(g=>!filter.value||filter.value===g.key).flatMap(g=>
 g.tasks.map(task=>({...task,group:g}))).filter(({node,group,sessions})=>
 matches(query.value,[node.number,node.title,group.name,...sessions.map(s=>s.session_alias)]))
 .sort((a,b)=>b.at.localeCompare(a.at)))
</script>
<template>
 <section class="office-list">
  <p v-if="!groups.length" class="meta">{{tr('暂无这个成员的 Agent 领取或执行记录。','No visible Agent pickups or execution records for this member.')}}</p>
  <template v-else>
   <div class="chips">
    <button :aria-pressed="!filter" @click="filter=''">{{tr('全部 Agent','All agents')}}</button>
    <button v-for="g in groups" :key="g.key" :aria-pressed="filter===g.key" @click="filter=g.key">{{g.name}} <b>{{g.tasks.length}}</b></button>
   </div>
   <div class="controls">
    <input v-model="query" type="search" :placeholder="tr('搜索任务、Agent 或会话','Search tasks, agents or sessions')" :aria-label="tr('搜索 Agent 任务','Search agent tasks')"/>
   </div>
   <OfficeResults :key="filter+query" :items="rows" :empty="tr('没有匹配的任务','No matching tasks')" v-slot="{rows:items}">
    <article v-for="row in items" :key="row.group.key+row.node.id" class="row">
     <div class="line">
      <span class="meta">{{row.group.name}} · {{row.node.number}}</span>
      <span class="state" :class="{blocked:row.node.blocked,quiet:!row.claimed||['accepted','cancelled'].includes(row.node.status)}">{{tr('任务','Task')}} · {{workStatus(row.node)}}</span>
     </div>
     <div class="line">
      <button class="subject" @click="$emit('open',row.node.id)">{{row.node.title}}</button>
      <button class="link" @click="$emit('flow',row.node.id)">{{tr('查看流转','View timeline')}} →</button>
     </div>
     <p v-if="row.claimed" class="meta">{{tr('最近领取','Last pickup')}} {{officeTime(row.claimed)}}</p>
     <p v-else class="meta">{{tr('曾参与','Past activity')}} · {{officeTime(row.at)}}</p>
     <p v-if="!row.sessions.length" class="meta">{{tr('暂无会话上报','No session reports')}}</p>
     <div v-for="s in row.sessions" :key="s.attempt_id+s.session_alias" class="session">
      <div class="line">
       <span>{{s.current?t('本次'):t('历史')}} · {{t(signalLabels[s.state]??s.state)}} · {{s.session_alias}}</span>
       <time :datetime="s.received_at">{{officeTime(s.received_at)}}</time>
      </div>
      <p v-if="s.summary">{{s.summary}}</p>
     </div>
    </article>
   </OfficeResults>
  </template>
 </section>
</template>
<style scoped src="../officeLists.css"></style>
<style scoped>
.office-list{padding-top:8px}
.session{border-left:2px solid #cbe4da;margin-top:8px;padding-inline-start:10px;font-size:13px}
.session span{font-size:12px;color:#48695d}
</style>
