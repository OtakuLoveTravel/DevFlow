<script setup lang="ts">
import {computed} from 'vue'
import {locale,t} from '../i18n'
import type {OfficeDesk,OfficeHandoff} from '../office'
import {deskState} from '../officeMotion'
import {appearance,castFor} from '../officeRoster'
import type {OfficeEnvironment} from '../officeEnvironment'
import OfficeMap from './OfficeMap.vue'

const props=defineProps<{
 desks:OfficeDesk[];department:string;masked:boolean;cast?:Map<string,number>
 handoffs?:OfficeHandoff[];authorized?:OfficeHandoff[];selected?:string;replay?:OfficeHandoff;historyMode?:boolean
 inboxCount?:number;acceptedBy?:string;environment?:OfficeEnvironment
}>()
defineEmits<{select:[id:string]}>()
const tr=(zh:string,en:string)=>locale.value==='en-US'?en:zh
const roles:Record<string,string>={admin:'管理员',manager:'主管',member:'成员',viewer:'只读成员'}
const clients:Record<string,string>={codex:'Codex',claude:'Claude Desktop',cursor:'Cursor',codebuddy:'CodeBuddy CLI','codebuddy-ide':'CodeBuddy IDE'}
const cast=computed(()=>props.cast??castFor(props.desks))
const rows=computed(()=>props.desks.map((d,index)=>{
 const items=[...d.waiting,...(d.current?[d.current]:[]),...d.parallel??[],...d.queue]
 const blocked=items.find(i=>i.blocked)
 const review=items.find(i=>i.role==='review')
 const transfer=d.waiting.find(i=>i.transfer)
 const item=blocked??transfer??review??d.current??d.queue[0]??d.waiting[0]
 const state=blocked?'blocked':transfer?'waiting':review?'review':deskState(d)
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
 const badge=leave||(disabled?tr('已停用','Disabled'):status)
 const client=item?.sessions?.find(s=>s.current)?.client
 const tool=item?.role==='review'?'':client?clients[client]??'Agent':item?.mode==='human'?'Web':item?.mode==='ai'?'AI':item?.mode==='hybrid'?tr('人机协作','Hybrid'):''
 const role=d.profile?.teams.some(team=>team.role==='manager'&&(!props.department||props.department===team.id))?
  tr('部门负责人','Team lead'):d.profile?.position==='lead'?t('主管'):d.profile?t(roles[d.profile.role]??d.profile.role):''
 const hint=props.masked?[alias,status]:[
  d.name,d.leave,role,...d.profile?.teams.map(team=>team.name)??[],item?.position,
  disabled?badge:'',status,active>1?tr('并行 ','Parallel ')+(active-1):'',
  tr('排队 ','Queued ')+d.queue.length,tr('等待 ','Waiting ')+d.waiting.length,tool,
  item?.number,item?.title,item?.role==='execute'?item.sessions?.find(s=>s.current&&s.state==='running')?.summary:'',
  props.acceptedBy===d.id?tr('已通过','Passed'):''
 ]
 // 大屏的地图、标题、无障碍标签、形象和动画均只使用匿名数据。
 const desk:OfficeDesk=props.masked?{id,name:alias,current:null,queue:[],waiting:[],complete:false}:d
 return {...desk,pose,blocked:!!blocked,review:!!review,badge,hint:hint.filter(Boolean).join(' · '),look:props.masked?index%8:cast.value.get(id)??0,variant:appearance(id)}
}))
const stats=computed(()=>{
 return [
  [tr('成员','People'),props.desks.length,'people'],
  [t('进行中'),props.desks.filter(d=>d.current).length,'typing'],
  [t('阻塞'),rows.value.filter(d=>d.blocked).length,'blocked'],
  [t('待验收'),rows.value.filter(d=>d.review).length,'review'],
  [tr('排队任务','Queued tasks'),new Set(props.desks.flatMap(d=>d.queue.map(i=>i.id))).size,'queue']
 ].filter(([,count,key])=>key==='people'||count)
})
</script>

<template>
 <section class="floor map">
  <div class="scene-info">
   <span class="counts">
    <span v-for="[label,count,key] in stats" :key="key" :class="String(key)">{{label}} <b>{{count}}</b></span>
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
.counts{display:flex;align-items:center;flex-wrap:wrap;gap:6px 18px;min-width:0;font-size:13px;line-height:20px;padding:10px 17px}
.counts span{display:flex;align-items:center;gap:6px;white-space:nowrap}
.counts span:not(.people):before{content:"";display:block;width:7px;height:7px;border-radius:50%;background:var(--dot,#7892ad)}
.counts .people:not(:only-child){padding-inline-end:16px;border-inline-end:1px solid #30473e2b}
.typing{--dot:#1caa86}.blocked{--dot:#dc5b45}.review{--dot:#f19b24}
.counts b{color:#1c3835;font-size:15px;font-variant-numeric:tabular-nums}
@container(max-width:620px){
 .scene-info{inset:9px auto auto 10px;max-width:calc(100% - 70px);border-radius:16px}
 .counts{gap:0 12px;padding:7px 11px;font-size:11px;border-radius:15px}
 .counts .people:not(:only-child){padding-inline-end:8px}
 .counts span{gap:3px}.counts b{font-size:13px}
 .counts .queue{display:none}
}
</style>
