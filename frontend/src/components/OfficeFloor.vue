<script setup lang="ts">
import {computed} from 'vue'
import {locale,t} from '../i18n'
import type {OfficeDesk,OfficeHandoff} from '../office'
import {deskState} from '../officeMotion'
import {clientName,listLabel,workIndex,type OfficeList,type WorkIndex} from '../officeWork'
import {appearance,castFor} from '../officeRoster'
import type {OfficeEnvironment} from '../officeEnvironment'
import OfficeMap from './OfficeMap.vue'

const props=defineProps<{
 desks:OfficeDesk[];work?:WorkIndex;department:string;masked:boolean;cast?:Map<string,number>
 handoffs?:OfficeHandoff[];authorized?:OfficeHandoff[];selected?:string;replay?:OfficeHandoff;historyMode?:boolean
 inboxCount?:number;acceptedBy?:string;environment?:OfficeEnvironment
}>()
defineEmits<{select:[id:string];browse:[list:OfficeList]}>()
const tr=(zh:string,en:string)=>locale.value==='en-US'?en:zh
const roles:Record<string,string>={admin:'管理员',manager:'主管',member:'成员',viewer:'只读成员'}
const cast=computed(()=>props.cast??castFor(props.desks))
const rows=computed(()=>props.desks.map((d,index)=>{
 const items=[...d.waiting,...(d.current?[d.current]:[]),...d.parallel??[],...d.queue]
 const blocked=items.find(i=>i.blocked)
 const review=items.find(i=>i.role==='review')
 const transfer=d.waiting.find(i=>i.transfer)
 const item=blocked??transfer??d.current??d.queue[0]??review??d.waiting[0]
 const state=blocked?'blocked':transfer?'waiting':deskState(d)
 const active=d.current?1+(d.parallel?.length??0):0
 const label={
  blocked:t('阻塞'),review:t('待验收'),typing:t('进行中'),ready:tr('排队中','Queued'),
  waiting:tr('等待中','Waiting'),idle:tr('暂无任务','No tasks'),unknown:tr('状态未知','Unknown')
 }[state]
 const status=blocked?label:transfer?t(transfer.transfer==='ready'?'等待接力':'交接冻结，等待停机'):
  item?.status==='pending_review'&&item.role==='execute'?tr('等验收','Sent'):label
 const alias=t('工位')+' '+(index+1)
 const id=props.masked?alias:d.id
 const disabled=!props.masked&&!props.historyMode&&d.profile?.active===false
 const leave=!props.masked&&d.leave
 const pose=leave||disabled?'empty':state
 const work=workIndex([d])
 const counts=[
  work.running.size&&listLabel('running')+' '+work.running.size,
  work.blocked.size&&listLabel('blocked')+' '+work.blocked.size
 ].filter(Boolean).join(' · ')
 const reviewOnly=item?.status==='pending_review'&&!blocked&&!transfer
 const main=state==='blocked'||state==='typing'?counts:reviewOnly?tr('在办 ','Open ')+work.open.size:status
 const badge=leave||(disabled?tr('已停用','Disabled'):main)
 const client=item?.sessions?.find(s=>s.current)?.client
 const tool=item?.role==='review'?'':client?clientName(client):item?.mode==='human'?'Web':item?.mode==='ai'?'AI':item?.mode==='hybrid'?tr('人机协作','Hybrid'):''
 const role=d.profile?.teams.some(team=>team.role==='manager'&&(!props.department||props.department===team.id))?
  tr('部门负责人','Team lead'):d.profile?.position==='lead'?t('主管'):d.profile?t(roles[d.profile.role]??d.profile.role):''
 const hint=props.masked?[alias,status]:[
  d.name,d.leave,role,...d.profile?.teams.map(team=>team.name)??[],item?.position,
  disabled?badge:'',counts!==status?counts:'',status,active>1?tr('并行 ','Parallel ')+(active-1):'',
  tr('排队 ','Queued ')+d.queue.length,tr('等待 ','Waiting ')+d.waiting.length,tool,
  item?.number,item?.title,item?.role==='execute'?item.sessions?.find(s=>s.current&&s.state==='running')?.summary:'',
  props.acceptedBy===d.id?tr('已通过','Passed'):''
 ]
 // 大屏的地图、标题、无障碍标签、形象和动画均只使用匿名数据。
 const desk:OfficeDesk=props.masked?{id,name:alias,current:null,queue:[],waiting:[],complete:false}:d
 return {...desk,pose,badge,hint:hint.filter(Boolean).join(' · '),look:props.masked?index%8:cast.value.get(id)??0,variant:appearance(id)}
}))
const primary:Exclude<OfficeList,'closed'>[]=['people','open','running','blocked','queued']
const stats=computed(()=>{
 const work=props.work??workIndex(props.desks)
 return primary.map(key=>({key,label:listLabel(key),count:key==='people'?props.desks.length:work[key].size}))
})
</script>

<template>
 <section class="floor map">
  <div class="scene-info">
   <span class="counts">
    <template v-for="{key,label,count} in stats" :key="key">
     <span v-if="masked||historyMode" :class="key">{{label}} <b>{{count}}</b></span>
     <button v-else type="button" :class="key" aria-haspopup="dialog" @click="$emit('browse',key)">{{label}} <b>{{count}}</b></button>
    </template>
   </span>
   <slot/>
  </div>
  <OfficeMap :rows="rows" :environment="environment" :department="masked?'':department" :masked="masked" :selected="masked?undefined:selected"
   :handoffs="masked?[]:handoffs" :authorized="masked?[]:authorized" :replay="masked?undefined:replay"
   :history-mode="historyMode" :inbox-count="masked?undefined:inboxCount" @select="$emit('select',$event)">
   <slot name="empty"/>
  </OfficeMap>
 </section>
</template>

<style scoped>
.floor{position:relative;flex:1;min-height:0;isolation:isolate;overflow:hidden;border-radius:16px;background:#ececdc;color:#183937;container-type:inline-size}
.scene-info{position:absolute;inset:16px auto auto 16px;z-index:4;display:flex;align-items:center;max-width:calc(100% - 32px);
 border-radius:22px;color:#425750;pointer-events:none;background:#fffffff0;box-shadow:0 2px 10px #163d4621,inset 0 1px #fff;backdrop-filter:blur(9px)}
.counts{display:flex;align-items:center;flex-wrap:wrap;gap:2px;min-width:0;font-size:13px;line-height:20px;padding:4px 8px}
.counts>*{display:flex;align-items:center;gap:6px;white-space:nowrap;padding:7px 10px}
.counts button{border:none;border-radius:14px;background:none;font:inherit;color:inherit;pointer-events:auto}
.counts button:is(:hover,:focus-visible){background:#e3f3ed;color:#125849}
.counts button:focus-visible{outline:2px solid #168771}
.counts :is(.running,.blocked,.queued):before{content:"";width:7px;height:7px;border-radius:50%;background:var(--dot,#7892ad)}
.counts .people{border-inline-end:1px solid #30473e2b;border-end-end-radius:0;border-start-end-radius:0}
.running{--dot:#159576}.blocked{--dot:#dc5b45}
.counts b{color:#1c3835;font-size:15px;font-variant-numeric:tabular-nums}
@container(max-width:620px){
 .scene-info{inset:8px auto auto 8px;max-width:calc(100% - 16px);border-radius:14px}
 .counts{padding:3px 5px;font-size:12px;justify-content:center}
 .counts>*{gap:4px;padding:4px 6px}.counts b{font-size:13px}
}
@container(max-width:450px){
 .counts{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));flex:1;line-height:16px}
 .scene-info{right:8px}
 .counts .people{border:0}
 .counts>*{grid-column:span 2;justify-content:center;padding:4px 1px;white-space:normal;text-align:center;min-height:28px}
 .counts :is(.people,.open){grid-column:span 3}
 .counts :is(.running,.blocked,.queued):before{flex:none}
}
</style>
