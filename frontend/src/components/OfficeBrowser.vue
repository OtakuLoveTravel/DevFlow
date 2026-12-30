<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {tr} from '../execution05'
import {t} from '../i18n'
import {liveDesks,officeNames,type OfficeSnapshot,type OfficeDesk} from '../office'
import {agentName,listLabel,matches,officeTime,relatedTasks,taskMatches,taskMembers,workIndex,workStatus,type OfficeList,type WorkIndex} from '../officeWork'
import OfficeResults from './OfficeResults.vue'
import OfficeFlow from './OfficeFlow.vue'

const props=defineProps<{snapshot:OfficeSnapshot;desks:OfficeDesk[];work:WorkIndex;scoped?:boolean;initial:OfficeList;projects:{id:string;name:string}[]}>()
defineEmits<{open:[id:string,delivery?:string];select:[id:string]}>()
const query=ref(''),list=ref(props.initial),detail=ref('')
const related=computed(()=>taskMembers(props.snapshot))
const groups=computed(()=>{
 const nodes=props.scoped?relatedTasks(props.snapshot,props.desks,related.value):props.snapshot.nodes
 const closed=new Set(nodes.filter(n=>!n.needs_review&&['accepted','cancelled'].includes(n.status)).map(n=>n.id))
 return {...props.work,closed}
})
const filters=computed(()=>{
 const keys:Exclude<OfficeList,'people'>[]=['open','running','blocked','queued','review','claim','transfer','closed']
 return keys.filter(k=>!['claim','transfer'].includes(k)||groups.value[k].size||k===list.value)
})
const people=computed(()=>props.desks.filter(d=>matches(query.value,[d.name,...d.profile?.teams.map(team=>team.name)??[]]))
 .map(d=>({desk:d,work:workIndex([d])})))
const records=computed(()=>{
 const names=officeNames(props.snapshot)
 const seated=new Set(liveDesks(props.snapshot).map(d=>d.id))
 const projects=new Map(props.projects.map(p=>[p.id,p.name]))
 const participants=new Map<string,Set<string>>()
 for(const d of props.desks)for(const id of workIndex([d]).open){
  if(!participants.has(id))participants.set(id,new Set())
  participants.get(id)!.add(d.id)
 }
 const key=list.value
 if(key==='people')return []
 return props.snapshot.nodes.filter(n=>groups.value[key].has(n.id)).map(node=>{
  const ids=participants.get(node.id)??new Set<string>()
  if(node.assignee_id)ids.add(node.assignee_id)
  if(node.status==='pending_review'||node.needs_review||key==='closed'){
   if(node.acceptor_id)ids.add(node.acceptor_id)
  }
  const people=[...ids].filter(id=>names.has(id)).map(id=>({id,name:names.get(id)!,seated:seated.has(id)}))
  const searchNames=[...ids,...related.value.get(node.id)??[]].flatMap(id=>names.get(id)??[])
  const previousOwner=node.last_claim&&node.last_claim.actor_id!==node.assignee_id?
    names.get(node.last_claim.actor_id)??tr('成员未知','Unknown member'):undefined
  return {node,people,searchNames,previousOwner,project:projects.get(node.project_id??''),status:workStatus(node)}
 })
})
const tasks=computed(()=>records.value.filter(r=>taskMatches(r.node,query.value,r.searchNames,r.project)))
const selected=computed(()=>detail.value?tasks.value.find(r=>r.node.id===detail.value)?.node:undefined)
watch(selected,n=>{if(!n)detail.value=''})
</script>
<template>
 <section class="office-list">
  <template v-if="selected">
   <button class="link" @click="detail=''">← {{tr('返回任务列表','Back to tasks')}}</button>
   <OfficeFlow :nodes="[selected]" :snapshot="snapshot" single @open="(id,delivery)=>$emit('open',id,delivery)"/>
  </template>
  <div v-show="!selected">
   <div class="controls">
    <input v-if="list==='people'" type="search" v-model="query" :aria-label="tr('搜索成员','Search members')" :placeholder="tr('搜索姓名或部门','Search names or departments')"/>
    <input v-else type="search" v-model="query" :aria-label="tr('搜索任务','Search tasks')" :placeholder="tr('搜索编号、标题、项目、成员、Agent 或会话','Search by number, title, project, member, agent or session')"/>
   </div>
   <OfficeResults v-if="list==='people'" :key="query" :items="people" :empty="t('没有符合条件的工位')" v-slot="{rows}">
    <button v-for="{desk:d,work:w} in rows" class="person" :key="d.id" @click="$emit('select',d.id)">
     <span><b>{{d.name}}</b> {{d.leave}} <small>{{d.profile?.teams.map(team=>team.name).join(' · ')}}</small></span>
     <span class="meta">{{t('进行中')}} {{w.running.size}} · {{t('阻塞')}} {{w.blocked.size}} · {{listLabel('queued')}} {{w.queued.size}} →</span>
    </button>
   </OfficeResults>
   <template v-else>
    <div class="chips">
     <button v-for="key in filters" :key="key" :aria-pressed="key===list" @click="list=key">{{listLabel(key)}} <b>{{groups[key].size}}</b></button>
    </div>
    <OfficeResults :key="list+query" :items="tasks" :empty="query?tr('没有匹配的任务','No matching tasks'):tr('此状态下暂无任务','No tasks in this status')" v-slot="{rows}">
     <article class="row" v-for="{node:n,people:members,previousOwner,project,status} in rows" :key="n.id">
      <div class="line">
       <span class="meta">{{[n.number,project].filter(Boolean).join(' · ')}}</span>
       <time :datetime="n.updated_at">{{officeTime(n.updated_at)}}</time>
      </div>
      <div class="line">
       <button class="subject" @click="$emit('open',n.id)">{{n.title}}</button>
       <span class="state" :class="{blocked:n.blocked,quiet:!n.blocked&&!work.running.has(n.id)}">{{status}}</span>
      </div>
      <div class="line">
       <div class="members">
        <span v-if="n.needs_claim">{{t('公共收件位')}}</span>
        <button v-for="m in members" :key="m.id" class="link" :disabled="!m.seated" @click="$emit('select',m.id)">
         {{m.id===n.assignee_id?t('执行人'):m.id===n.acceptor_id?t('验收人'):tr('参与人','Participant')}} {{m.name}}
        </button>
        <span v-if="n.last_claim">{{[tr('最近领取','Last pickup'),previousOwner,agentName(n.last_claim.agent)].filter(Boolean).join(' · ')}}</span>
       </div>
       <button class="link" @click="detail=n.id">{{tr('查看流转','View timeline')}} →</button>
      </div>
     </article>
    </OfficeResults>
   </template>
  </div>
 </section>
</template>
<style scoped src="../officeLists.css"></style>
<style scoped>
.office-list .person{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px 10px;
 border:0;border-radius:0;border-top:1px solid #e0e9e6;width:100%;padding:12px 0}
.members{display:flex;flex:1 1 184px;gap:2px 12px;flex-wrap:wrap;align-items:center}
.members span,.person small{color:#536960;font-size:12px}
</style>
