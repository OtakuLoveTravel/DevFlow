<script setup lang="ts">
import {computed,ref} from 'vue'
import type {OfficeSnapshot,OfficeDesk} from '../office'
import {locale} from '../i18n'
import {statusLabel} from '../domain'
const props=defineProps<{snapshot:OfficeSnapshot,desks:OfficeDesk[],projects:{id:string,name:string}[],lanes:boolean,positions?:boolean}>()
const emit=defineEmits<{select:[id:string],open:[id:string,delivery?:string]}>()
function openItem(item:{id:string,deliveryId?:string}){
 if(item.deliveryId)emit('open',item.id,item.deliveryId)
 else emit('open',item.id)
}
const en=computed(()=>locale.value==='en-US')
const expanded=ref('')
const day=(stamp:string)=>new Date(Date.parse(stamp)+28800000).toISOString().slice(0,10)
const rows=computed(()=>props.desks.map(d=>{
 const active=[...(d.current?[d.current]:[]),...d.parallel??[]]
 const items=[...active,...d.queue,...d.waiting]
 const sent=props.snapshot.nodes.flatMap(n=>n.deliveries.filter(v=>v.from_id===d.id&&day(v.at)===day(props.snapshot.as_of)).map(v=>({...n,deliveryId:v.id,updated_at:v.at,number:n.number+' v'+v.version})))
 const groups=[active,d.queue,d.waiting.filter(i=>i.role==='review'),items.filter(i=>i.blocked),
  items.filter(i=>i.sessions?.some(s=>s.current&&s.state==='unknown')),sent]
 const latest=[...items,...sent].map(i=>i.updated_at).sort().pop()
 return {d,groups,latest,score:groups[3].length+groups[4].length}
}).sort((a,b)=>b.score-a.score))
function responsible(n:OfficeSnapshot['nodes'][number]) {
 return n.needs_review||n.status==='pending_review'||(n.job?.review&&n.job.root_id===n.id)?n.acceptor_id:n.assignee_id
}
const jobs=computed(()=>{
 const byRoot=new Map<string,OfficeSnapshot['nodes']>()
 const nodes=new Map(props.snapshot.nodes.map(n=>[n.id,n]))
 for(const n of props.snapshot.nodes){
  const root=n.job?.root_id
  if(!root||!nodes.has(root))continue
  if(!byRoot.has(root))byRoot.set(root,[])
  byRoot.get(root)!.push(n)
 }
 return [...byRoot].map(([id,list])=>({
  root:nodes.get(id)!,list,passed:list.filter(n=>n.status==='accepted'&&!n.needs_review).length,
  people:new Set(list.map(responsible).filter(Boolean)).size,
  agents:list.filter(n=>n.mode==='ai'||n.mode==='hybrid').length
 }))
})
const groupedProjects=computed(()=>{
 const projects=new Map(props.projects.map(p=>[p.id,p.name]))
 const groups=new Map<string,OfficeSnapshot['nodes']>()
 for(const node of props.snapshot.nodes){
  const key=node.project_id??''
  if(!groups.has(key))groups.set(key,[])
  groups.get(key)!.push(node)
 }
 return [...groups].map(([id,nodes])=>({id,name:projects.get(id)??(en.value?'Project':'项目'),nodes}))
})
const names=computed(()=>new Map(props.snapshot.desks.map(d=>[d.id,d.name])))
const date=(stamp:string)=>new Date(stamp).toLocaleString(locale.value,{timeZone:'Asia/Shanghai'})
</script>
<template>
 <div class="directory">
  <template v-if="positions">
   <p v-if="!jobs.length">{{en?'No visible workflow instances':'暂无可见流程实例'}}</p>
   <section v-for="flow in jobs" :key="flow.root.id">
    <h3>{{flow.root.number}} · {{flow.root.title}}</h3>
    <p>{{en?'Passed':'已通过'}} {{flow.passed}} / {{flow.list.length}} · {{en?'Owners':'责任人'}} {{flow.people}} · {{en?'AI or hybrid roles':'AI 或协作岗位'}} {{flow.agents}}</p>
    <div class="lane">
     <button v-for="n in flow.list" :key="n.id" @click="$emit('open',n.id)">
      <b>{{n.job?.name}}</b> · {{n.mode==='ai'?'AI':n.mode==='human'?(en?'Human':'真人'):(en?'Hybrid':'人机协作')}}<br>
      {{n.position}} · {{names.get(responsible(n)??'')||'—'}}<br>
      {{n.number}} · {{n.needs_review?(en?'Recheck delivery':'交付待复核'):statusLabel(n.status)}} · {{en?'Limit':'并发上限'}} {{n.job?.concurrency}}
      <strong v-if="n.job?.review">{{en?'Manual gate':'人工关口'}}</strong>
     </button>
    </div>
   </section>
  </template>
  <template v-else-if="lanes">
   <p v-if="!groupedProjects.length">{{en?'No visible tasks':'暂无可见任务'}}</p>
   <section v-for="lane in groupedProjects" :key="lane.id">
    <h3>{{lane.name}} · {{lane.nodes.length}}</h3>
    <div class="lane">
     <button v-for="n in lane.nodes" :key="n.id" @click="$emit('open',n.id)">
      <b>{{n.number}}</b> · {{n.title}}<br>
      {{n.needs_review?(en?'Recheck delivery':'交付待复核'):statusLabel(n.status)}} · {{names.get(responsible(n)??'')||'—'}}
     </button>
    </div>
   </section>
  </template>
  <p v-else-if="!snapshot.desks.length">{{en?'No visible desks':'暂无可见工位'}}</p>
  <table v-else>
   <thead><tr><th v-for="label in en?['Member','Active','Queue','Review','Blocked','Lost signal','Sent today','Updated (Beijing)']:['成员','在做','排队','待确认','阻塞','信号未知','今日已交付','最近更新时间（北京）']" :key="label">{{label}}</th></tr></thead>
   <tbody v-for="r in rows" :key="r.d.id">
    <tr>
     <td><button @click="$emit('select',r.d.id)">{{r.d.name}}<template v-if="r.d.leave"> · {{r.d.leave}}</template></button></td>
     <td v-for="(group,i) in r.groups" :key="i">
      <button :disabled="!group.length" :aria-expanded="expanded===r.d.id+'/'+i" @click="expanded=expanded===r.d.id+'/'+i?'':r.d.id+'/'+i">{{group.length}}</button>
     </td>
     <td>{{r.latest?date(r.latest):'—'}}</td>
    </tr>
    <template v-for="(group,i) in r.groups" :key="i">
     <tr v-if="expanded===r.d.id+'/'+i"><td colspan="8">
      <button v-for="item in group" :key="item.number" @click="openItem(item)">{{item.number}} · {{item.title}} · {{date(item.updated_at)}}</button>
     </td></tr>
    </template>
   </tbody>
  </table>
 </div>
</template>
<style scoped>
.directory,.lane{overflow:auto;max-width:100%}
.lane{display:flex;gap:10px;padding-bottom:8px}
.lane button{min-width:210px;max-width:300px;flex:0 0 240px;text-align:left;white-space:normal;overflow-wrap:anywhere;border:1px solid #dfe7e4;padding:8px 10px}
table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}
td,th{text-align:left;padding:6px;border-bottom:1px solid #dfe7e4}
th{font-weight:500;color:#667772;background:#f5f8f7;font-size:13px}
td:last-child{color:#667772;font-size:13px}
h3{font-size:15px;margin:10px 0 6px;overflow-wrap:anywhere}
p{margin:8px 0;color:#667772;font-size:13px}
button{font:inherit;background:none;border:none;padding:5px 8px;color:#166553;border-radius:6px;cursor:pointer}
button:enabled:hover,button[aria-expanded=true]{background:#edf6f2}
button:disabled{color:#667772;cursor:default}
td[colspan] button{display:block;white-space:normal;overflow-wrap:anywhere;text-align:left;max-width:min(760px,85vw)}
</style>
