<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {tr,stepName} from '../execution05'
import {t} from '../i18n'
import type {OfficeNode, OfficeSnapshot} from '../office'
import {agentName,inFlow,matches,officeActions,officeTime,signalLabels,taskTrail,workStatus,type FlowEntry} from '../officeWork'
import OfficeResults from './OfficeResults.vue'

const props=defineProps<{snapshot:OfficeSnapshot;nodes:OfficeNode[];initial?:string;single?:boolean;memberId?:string}>()
const emit=defineEmits<{open:[id:string,delivery?:string];select:[id:string]}>()
const task=ref(props.initial??''),query=ref('')
const transfersOnly=ref(false),memberOnly=ref(false)
const names=computed(()=>new Map(props.snapshot.desks.map(d=>[d.id,d.name])).set('@inbox',t('公共收件位')))
const selected=computed(()=>props.single?props.nodes[0]:props.nodes.find(n=>n.id===task.value))
watch(task,id=>emit('select',id))
watch(()=>props.nodes,()=>{if(task.value&&!selected.value)task.value=''})
function participant(p:FlowEntry['from']){
 const member=p.name||names.value.get(p.id??'')||tr('成员未知','Unknown member')
 const tool=p.agent?agentName(p.agent):p.tool
 return tool?tool+' ('+member+')':member
}
function action(row:FlowEntry){
 if(row.signal)return stepName(row.signal.step_id)+' · '+t(signalLabels[row.signal.state]??row.signal.state)
 return t(officeActions[row.action]??row.action)+(row.version?' v'+row.version:'')
}
const entries=computed(()=>{
 const byTask=new Map<string,OfficeSnapshot['handoffs']>()
 for(const h of props.snapshot.handoffs){
  if(!byTask.has(h.task_id))byTask.set(h.task_id,[])
  byTask.get(h.task_id)!.push(h)
 }
 const nodes=selected.value?[selected.value]:props.nodes
 const list=nodes.flatMap(n=>taskTrail(n,byTask.get(n.id)??[]))
 return selected.value?list:list.sort((a,b)=>b.at.localeCompare(a.at)||b.id.localeCompare(a.id))
})
const filtered=computed(()=>{
 const q=query.value.trim()
 const member=memberOnly.value?props.memberId:undefined
 return entries.value.filter(e=>inFlow(e,transfersOnly.value,member)&&(!q||matches(q,
  [e.node.number,e.node.title,participant(e.from),e.to&&participant(e.to),e.operator&&participant(e.operator),action(e),e.signal?.summary])))
})
</script>
<template>
 <section class="office-list trail">
  <template v-if="!single">
   <div class="controls">
    <select v-model="task" :aria-label="tr('按任务查看流转','Filter timeline by task')" @change="query=''">
     <option value="">{{tr('全部相关任务','All related tasks')}} ({{nodes.length}})</option>
     <option v-for="n in nodes" :key="n.id" :value="n.id">{{n.number}} · {{n.title}}</option>
    </select>
    <input type="search" v-model="query" :aria-label="tr('搜索个人流转','Search member timeline')" :placeholder="tr('任务、成员、Agent 或动作','Task, member, agent or action')"/>
   </div>
  </template>
  <div v-if="selected" class="line selected">
   <button class="subject" @click="$emit('open',selected.id)">{{selected.number}} · {{selected.title}}</button>
   <span class="state" :class="{blocked:selected.blocked}">{{workStatus(selected)}}</span>
  </div>
  <p v-else-if="nodes.length" class="meta">{{tr('按最新时间排列。选择一张任务可从头查看。','Newest first. Choose a task to follow it from the start.')}}</p>
  <div v-if="entries.length" class="options">
   <label><input type="checkbox" v-model="transfersOnly">{{tr('只看交接','Handoffs only')}}</label>
   <label v-if="memberId"><input type="checkbox" v-model="memberOnly">{{tr('只看'+names.get(memberId)+'参与的记录','Only events involving '+names.get(memberId))}}</label>
  </div>
  <OfficeResults :key="task+query+transfersOnly+memberOnly" :items="filtered" :empty="entries.length?tr('没有匹配的流转记录','No matching events'):t('暂无可见交接记录')" v-slot="{rows}">
   <ol>
    <li v-for="e in rows" :key="e.node.id+e.id">
     <button v-if="!selected" class="subject" @click="task=e.node.id;query=''">{{e.node.number}} · {{e.node.title}}</button>
     <div class="when">
      <time :datetime="e.at">{{officeTime(e.at,true)}}</time>
      <button v-if="e.deliveryId" class="link" @click="$emit('open',e.node.id,e.deliveryId)">{{action(e)}} · {{tr('查看交付','View delivery')}}</button>
      <span v-else class="action">{{action(e)}}</span>
      <span v-if="e.operator" class="meta">{{tr('操作人','Changed by')}} {{participant(e.operator)}}</span>
     </div>
     <div class="route">
      <span :class="{agent:e.from.agent||e.from.tool}">{{participant(e.from)}}</span>
      <template v-if="e.to">
       <b>→</b><span :class="{agent:e.to.agent||e.to.tool}">{{participant(e.to)}}</span>
      </template>
     </div>
     <p v-if="e.signal?.summary">{{e.signal.summary}}</p>
    </li>
   </ol>
  </OfficeResults>
 </section>
</template>
<style scoped src="../officeLists.css"></style>
<style scoped>
.trail{padding-top:10px}
.selected{margin-top:8px}
.options,.options label{display:flex;align-items:center;gap:6px}
.options{flex-wrap:wrap;gap:2px 18px;color:#415e55;font-size:13px;margin-top:5px}
.options label{min-height:28px;cursor:pointer}
.options input{flex:none;margin:0;width:14px;height:14px;padding:0;accent-color:#166553;cursor:pointer}
ol{padding:0 0 0 6px;margin:2px 0;list-style:none}
li{position:relative;border-inline-start:1px solid #cddfd8;padding:0 0 12px 17px}
li:last-child{border-color:transparent}
li:before{content:'';position:absolute;background:white;left:-5px;top:5px;width:6px;height:6px;border-radius:50%;border:2px solid #47836c}
.when{display:flex;align-items:center;gap:2px 12px;flex-wrap:wrap}
.route{display:flex;align-items:center;flex-wrap:wrap;gap:4px 8px;margin:4px 0;color:#274b41}
.route span{background:#edf4f1;padding:2px 8px;border-radius:5px;font-size:13px}
.route .agent{color:#2c557b;background:#ebf3fa}
.action,li p{font-size:13px}
</style>
