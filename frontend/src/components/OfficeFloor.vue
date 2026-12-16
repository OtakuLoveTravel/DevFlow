<script setup lang="ts">
import {computed} from 'vue'
import {locale,t} from '../i18n'
import {deskMood} from '../officeMood'
import type {OfficeDesk,OfficeHandoff} from '../office'
import {deskState} from '../officeMotion'
import {groupDesks,layoutFor,type Preferences} from '../officeRoster'
import OfficeMap from './OfficeMap.vue'
import OfficePortrait from './OfficePortrait.vue'

const props=defineProps<{desks:OfficeDesk[];handoffs?:OfficeHandoff[];authorized?:OfficeHandoff[];department:string;settings:Preferences;masked:boolean}>()
defineEmits<{select:[id:string]}>()
const tr=(zh:string,en:string)=>locale.value==='en-US'?en:zh
const layout=computed(()=>layoutFor(props.masked?'compact':props.settings.layout,props.desks))
const roles:Record<string,string>={admin:'管理员',manager:'主管',member:'成员',viewer:'只读成员'}
function assignment(d:OfficeDesk,id:string){
 const profile=d.profile
 if(!profile)return ''
 const teams=profile.teams.filter(team=>!id||team.id===id)
 const labels=teams.map(team=>[id?'':team.name,t(roles[team.role]??team.role)].filter(Boolean).join(' · '))
 if(!labels.length||profile.role!=='member')labels.unshift(t(roles[profile.role]??profile.role))
 if(!profile.active)labels.push(tr('登录已停用','Login disabled'))
 return [...new Set(labels)].join(' / ')
}
const rows=computed(()=>props.desks.map((d,index)=>{
 const items=[...d.waiting,...(d.current?[d.current]:[]),...d.parallel??[],...d.queue]
 const blocked=items.find(i=>i.blocked)
 const review=d.waiting.find(i=>i.role==='review')
 const item=blocked??review??d.current??items[0]
 const state=blocked?'blocked':review?'review':deskState(d)
 const status={
  blocked:t('阻塞'),review:t('待验收'),typing:t('进行中'),ready:tr('排队中','Queued'),
  waiting:tr('等待中','Waiting'),idle:tr('摸鱼中','On a break'),unknown:tr('状态未知','Unknown')
 }[state]
 return {...d,state,label:status,item,blocked,review,name:props.masked?t('工位')+' '+(index+1):d.name}
}))
const groups=computed(()=>groupDesks(rows.value,layout.value==='teams',props.department))
const stats=computed(()=>[
 [tr('成员','People'),rows.value.length],
 [t('进行中'),rows.value.filter(r=>r.current).length],
 [t('阻塞'),rows.value.filter(r=>r.blocked).length],
 [t('待验收'),rows.value.filter(r=>r.review).length],
 [tr('排队任务','Queued tasks'),new Set(rows.value.flatMap(r=>r.queue.map(i=>i.id))).size]
])
</script>
<template>
 <section class="floor" :class="[settings.theme,layout]">
  <header>
   <span v-for="[label,count] in stats" :key="label">{{label}} <b>{{count}}</b></span>
   <small v-if="layout==='map'">{{tr('每人一席，点击工位查看工作队列','One desk per person · Select a desk to view work')}}</small>
   <small v-if="layout==='teams'">{{tr('跨部门成员分区展示，人数按账号去重','Shared members appear in each team and count once overall')}}</small>
  </header>
  <OfficeMap v-if="layout==='map'&&rows.length" :rows="rows" :handoffs="handoffs" :authorized="authorized" :department="department" :settings="settings" @select="$emit('select',$event)"/>
  <section v-for="group in layout==='map'?[]:groups" :key="group.id" class="zone">
   <h3 v-if="layout==='teams'">{{group.name||tr('未显示部门','No visible team')}} <small>{{group.people.length}}</small></h3>
   <div class="people">
    <button v-for="d in group.people" :key="d.id" type="button" :disabled="masked" @click="$emit('select',d.id)">
      <div class="avatar"><OfficePortrait :mood="masked?undefined:deskMood(d)" :uid="masked?d.name:d.id" :name="d.name" :theme="settings.theme" :portrait="masked?'pixel':settings.portrait" :working="!!d.current"/></div>
      <div class="person">
       <div class="name"><strong>{{d.name}}</strong><span :class="d.state">{{d.label}}</span></div>
       <small v-if="!masked">{{assignment(d,layout==='teams'?group.id:department)}}</small>
       <div class="work" v-if="!masked&&d.item" :title="d.item.title">{{d.item.position?d.item.position+' · ':''}}{{d.item.title}}</div>
       <small v-if="d.queue.length||d.parallel?.length">{{tr('在做','Active')}} {{d.current?1+(d.parallel?.length??0):0}} · {{tr('排队','Queued')}} {{d.queue.length}}</small>
      </div>
    </button>
   </div>
  </section>
 </section>
</template>
<style scoped>
.floor{--paper:#eef6f3;--tile:white;--edge:#cfe1dc;--ink:#1c3936;--muted:#526e65;--accent:#126451;--alert:#a24b1c;--desk:#e4f2ed;background:var(--paper);color:var(--ink);border-radius:12px;border:1px solid var(--edge);padding:14px}
.oak{--paper:#f5efe5;--tile:#fffdf8;--edge:#e6d7bf;--ink:#443125;--muted:#74604c;--accent:#755121;--desk:#f9e6c7}
.night{--paper:#162437;--tile:#203349;--edge:#38516b;--ink:#f2f7ff;--muted:#bbccdc;--accent:#7ce7c4;--alert:#ffb889;--desk:#304760}
header,.name{display:flex;gap:6px 16px;align-items:center;flex-wrap:wrap}
header,small{font-size:12px;color:var(--muted)}
header b{color:var(--ink);font-size:18px;margin-left:4px;font-variant-numeric:tabular-nums}
header small{margin-inline-start:auto}
h3{font-size:14px;margin:0 0 8px;overflow-wrap:anywhere;border-left:3px solid var(--accent);padding-left:8px}
.zone{margin-top:12px}
.people{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,280px),1fr));gap:10px}
button{display:flex;align-items:center;gap:12px;min-width:0;padding:12px;text-align:start;border:1px solid var(--edge);border-radius:10px;background:var(--tile);color:inherit;font:inherit;box-shadow:0 2px 2px #193f3610}
button:enabled{cursor:pointer}
button:enabled:is(:hover,:focus-visible){border-color:var(--accent);outline:1px solid var(--accent)}
.avatar{width:76px;flex:none;border-radius:10px;background:var(--desk)}
.person{flex:1;min-width:0;overflow-wrap:anywhere}
.name{justify-content:space-between;gap:4px}
.name span{color:var(--muted);font-size:12px}
.name span:before{content:'';display:inline-block;width:6px;height:6px;border-radius:50%;background:currentColor;margin-right:4px;vertical-align:2px}
.name .typing{color:var(--accent)}
.name :is(.blocked,.review){color:var(--alert)}
.work{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px;margin-top:4px}
.compact .people{grid-template-columns:repeat(auto-fill,minmax(min(100%,210px),1fr));gap:5px}
.compact button{padding:7px;gap:7px}
.compact .avatar{width:40px}
.compact .work{display:none}
@media(max-width:520px){.floor{padding:8px}.avatar{width:54px}}
</style>
