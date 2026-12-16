<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,watch} from 'vue'
import {locale} from '../i18n'
import type {OfficeDesk,OfficeHandoff} from '../office'
import {roomFrame,tripFrame,deliveryQueue,deskState} from '../officeMotion'
import {seats,roomArt,restArt,seatArt} from '../officeArt'
import '../officeScene.css'

const props=defineProps<{desks:OfficeDesk[],handoffs:OfficeHandoff[],authorized?:OfficeHandoff[],selected:string,matches?:string[],acceptedBy?:string,inboxCount?:number,masked?:boolean,replay?:OfficeHandoff,historyMode?:boolean}>()
defineEmits<{select:[id:string]}>()
const labels=computed(()=>locale.value==='en-US'
 ? {idle:'On a break',unknown:'Unknown',waiting:'Waiting',ready:'Ready',typing:'In progress',review:'To review',queue:'Queued',send:'Delivering',back:'Returning',receive:'Receiving',pause:'Pause',play:'Resume',empty:'No visible desks',motion:'Animation'}
 : {idle:'摸鱼中',unknown:'状态未知',waiting:'等待',ready:'待处理',typing:'进行中',review:'待验收',queue:'排队',send:'递送中',back:'回座中',receive:'收件中',pause:'暂停',play:'继续',empty:'暂无可见工位',motion:'动画'})
const queue=deliveryQueue()
type Trip={event:OfficeHandoff,progress:number}
const trips=ref<Trip[]>([])
const paused=ref(false),reduced=ref(false),speed=ref(1)
const en=computed(()=>locale.value==='en-US')
const occupants=computed(()=>new Map(props.desks.map((desk,index)=>[desk.id,{index,desk}])))
const rooms=computed(()=>Math.ceil(props.desks.length/5))
const active=computed(()=>trips.value.flatMap(({event,progress})=>{
 const from=occupants.value.get(event.from_id),to=occupants.value.get(event.to_id)
 if(!from)return []
 if(event.to_id==='@inbox'){
  const room=Math.floor(from.index/5)
  const start=from.index%5
  const frame=roomFrame(seats[start],[968,410],progress)
  return [{...frame,room,paperRoom:room,start,event,from:from.desk.name,to:en.value?'Shared inbox':'公共收件位',progress,returned:false}]
 }
 if(!to)return []
 const frame=tripFrame(seats,from.index,to.index,progress)
 return [{...frame,start:from.index%5,event,from:from.desk.name,to:to.desk.name,progress,
  returned:['return_accepted','reject'].includes(event.kind??'')}]
}))
const counts=computed(()=>{
 const away=new Set(active.value.map(t=>t.event.from_id))
 const states=props.desks.filter(d=>!away.has(d.id)).map(d=>deskState(d))
 return [states.filter(s=>s==='typing').length,active.value.length,
  props.desks.reduce((n,d)=>n+d.queue.length,0),states.filter(s=>['waiting','review','unknown'].includes(s)).length,
  states.filter(s=>s==='idle').length]
})
function quantity(label:string,n:number,tasks=false){
 const unit=en.value?(tasks?'task':'desk')+(n===1?'':'s'):tasks?'项':'工位'
 return label+' '+n+' '+unit
}
const totals=computed(()=>(en.value?['Working','Delivering','Queued','Waiting or unavailable','On break']:['在做','交接','排队','等待或异常','摸鱼'])
 .map((name,i)=>quantity(name,counts.value[i],i===2)))
function compact(text:string,max:number){
 const chars=Array.from(text)
 let width=0
 for(const [i,c] of chars.entries()){
  width+=c.charCodeAt(0)>255?1:.55
  if(width>max)return chars.slice(0,Math.max(1,i-1)).join('')+'…'
 }
 return text
}
const clients:Record<string,string>={codex:'Codex',claude:'Claude Desktop',cursor:'Cursor',codebuddy:'CodeBuddy CLI','codebuddy-ide':'CodeBuddy IDE'}
const badges=computed(()=>props.desks.map(desk=>{
 const state=deskState(desk)
 const trip=active.value.find(t=>t.event.from_id===desk.id)
 const receiving=active.value.some(t=>t.event.to_id===desk.id&&t.hand)
 const task=desk.current??desk.waiting.find(i=>i.transfer)??desk.waiting.find(i=>i.role==='review')??desk.queue[0]??desk.waiting[0]
 const client=task?.sessions?.find(s=>s.current)?.client
 const tool=props.masked?'DevFlow':task?.role==='review'?(en.value?'Reviewer':'验收人'):client?clients[client]??'Agent':task?.mode==='human'?'Web':task?.mode==='ai'?'AI':task?.mode==='hybrid'?(en.value?'Hybrid':'人机协作'):''
 const transfer=task?.transfer
 const idle=state==='idle'&&!trip&&!receiving
 const on=!transfer&&state==='typing'&&!trip&&!receiving
 const warn=!trip&&!receiving&&(state==='unknown'||state==='review'||task?.blocked)
 const status=trip?(trip.progress<.59?(en.value?'Sending':'交接中'):labels.value.back):receiving?labels.value.receive:
   transfer==='ready'?(en.value?'Relay':'待接力'):transfer==='frozen'?(en.value?'Frozen':'待停机'):
   task?.status==='pending_review'&&task.role==='execute'?(en.value?'Sent':'等验收'):
   on&&!en.value?'在做':labels.value[state]
 const step=task?.role==='execute'&&task.status==='in_progress'&&task.sessions?.find(s=>s.current&&s.state==='running')?.summary
 const title=props.masked?status:trip?trip.event.number+' '+(trip.returned?(en.value?'Return':'退回返工'):labels.value.send):
   task?task.number+' '+(transfer?task.title:step||task.title):idle?(en.value?'No tasks':'暂无任务'):(en.value?'No visible work':'无可见在办')
 const name=props.masked||task?.role==='review'||!task?.position?desk.name:desk.name+' · '+task.position
 const count=labels.value.queue+' '+desk.queue.length
 const hint=[name,status,title===status?'':title,quantity(labels.value.queue,desk.queue.length,true),quantity(labels.value.waiting,desk.waiting.length,true),tool].filter(Boolean).join(' · ')
 return {desk,state,trip,idle,on,warn,status,title,name,count,hint,tool,
  ink:warn?'#9b441e':on?'#00635a':idle?'#64497a':'#195a75',
  fill:warn?'#fff0ce':on?'#c2f6de':idle?'#f4e8ff':'#d5edf6'}
}))
let media:MediaQueryList|undefined
let frame=0,last=0
function advance(now:number){
 frame=0
 const elapsed=Math.min(80,now-last)*speed.value
 last=now
 for(const trip of trips.value)trip.progress+=elapsed/4400
 if(trips.value.some(t=>t.progress>=1)){
  trips.value=trips.value.filter(t=>t.progress<1)
  schedule()
 }else frame=requestAnimationFrame(advance)
}
function schedule(){
 if(frame)cancelAnimationFrame(frame)
 frame=0
 if(reduced.value){
  queue.clear()
  trips.value=[]
  return
 }
 if(paused.value)return
 for(const event of queue.takeFree(trips.value.map(t=>t.event))){
  trips.value.push({event,progress:0})
 }
 if(trips.value.length){
  last=performance.now()
  frame=requestAnimationFrame(advance)
 }
}
let lastReplay=''
function sync(){
 const allowed=props.authorized?new Set(props.authorized.map(e=>e.id)):undefined
 if(props.historyMode) {
  queue.clear()
  if(props.replay&&allowed?.has(props.replay.id)&&trips.value[0]?.event.id!==props.replay.id&&lastReplay!==props.replay.id){
   trips.value=[{event:props.replay,progress:0}]
   lastReplay=props.replay.id
  }else if(!props.replay){trips.value=[];lastReplay=''}
 }else{
  if(lastReplay)trips.value=[]
  lastReplay=''
  queue.sync(props.desks,props.handoffs,allowed)
 }
 trips.value=trips.value.filter(t=>queue.sync(props.desks,[],allowed,t.event))
 schedule()
}
function motionChange(){
 reduced.value=!!media?.matches
 sync()
}
onMounted(()=>{
 media=window.matchMedia('(prefers-reduced-motion: reduce)')
 media.addEventListener('change',motionChange)
 motionChange()
})
watch([()=>props.desks,()=>props.handoffs,()=>props.authorized,()=>props.replay,()=>props.historyMode],sync,{flush:'post',deep:true})
watch(paused,schedule)
onUnmounted(()=>{
 media?.removeEventListener('change',motionChange)
 if(frame)cancelAnimationFrame(frame)
})
</script>

<template>
 <section class="of-scene" :class="{'of-paused':paused}">
  <div class="of-tools">
   <strong v-if="desks.length"><span v-for="(item,i) in totals" :key="i">{{item}}</span></strong>
   <span v-else>{{labels.empty}}</span>
   <template v-if="!reduced&&desks.length">
    <button type="button" @click="paused=!paused">{{paused?labels.play:labels.pause}}</button>
    <button type="button" :aria-label="labels.motion" @click="speed=speed===1?2:speed===2?.5:1">{{speed}}×</button>
   </template>
  </div>
  <div v-if="desks.length" class="of-banner" aria-live="polite">
   <span v-if="historyMode">{{en?'History · Recorded assignments only':'历史回放 · 仅还原有记录的分工'}}</span>
   <template v-if="active.length">
    <span v-for="t in active" :key="t.event.id">{{t.from}} {{t.progress>.59?labels.back:labels.send}} · {{t.event.number}} {{t.event.version?'v'+t.event.version:''}} → {{t.to}}</span>
   </template>
   <template v-else>{{badges.find(b=>b.desk.id===selected)?.hint||labels.empty}}</template>
  </div>
  <div v-for="room in rooms" :key="room" class="of-scroll">
   <strong v-if="rooms>1" class="of-number">{{en?'Room':'办公室'}} {{room}}</strong>
   <div class="of-room">
    <svg viewBox="0 0 1080 542" aria-hidden="true">
     <g v-html="roomArt"/>
     <g v-if="inboxCount||active.some(t=>t.room===room-1&&t.event.to_id==='@inbox')" transform="translate(964 410)">
      <rect x="-67" y="-17" width="134" height="52" rx="10" fill="#855037"/>
      <rect x="-62" y="-13" width="124" height="22" rx="6" fill="#ffd17e"/>
      <text y="27" font-size="13" fill="white">{{en?'Shared inbox':'公共收件位'}} {{inboxCount}}</text>
     </g>
     <g v-for="([x,y],i) in seats.slice(0,desks.length-(room-1)*5)" :key="i" :opacity="matches&&!matches.includes(badges[(room-1)*5+i]?.desk.id) ? .32 : 1" :transform="'translate('+x+' '+y+')'">
      <g v-html="seatArt[i].chair"/>
      <template v-for="b in [badges[(room-1)*5+i]]" :key="b?.desk.id??i">
       <g v-if="b&&!b.trip" :class="{typing:b.on}" v-html="seatArt[i].sitting"/>
       <g v-html="b?.on?seatArt[i].lit:seatArt[i].table"/>
       <template v-if="b">
        <text v-if="b.tool||b.desk.parallel?.length" y="50" fill="#fff6de" font-size="13">{{compact(b.tool,9)}}<tspan v-if="b.desk.parallel?.length">{{b.tool?' · ':''}}+{{b.desk.parallel.length}} {{en?'active':'并行'}}</tspan></text>
        <g v-if="!b.trip" :class="{typing:b.on}" fill="#ffd1a5">
         <ellipse class="arm a0" cx="-25" cy="-7" rx="7" ry="5"/>
         <ellipse class="arm a1" cx="3" cy="-7" rx="7" ry="5"/>
        </g>
        <g v-if="!masked&&acceptedBy===b.desk.id" transform="translate(-59 -62)">
         <rect x="-40" y="-14" width="80" height="26" rx="13" fill="#00635a"/>
         <text y="4" fill="white" font-size="13">{{en?'✓ Passed':'✓ 已通过'}}</text>
        </g>
        <g v-if="b.idle" v-html="restArt"/>
        <g v-else-if="b.warn"><circle cx="42" cy="-69" r="15" fill="#b95926"/><text x="42" y="-63" fill="white" font-size="18">{{b.state==='unknown'?'?':'!'}}</text></g>
       </template>
      </template>
     </g>
     <g v-for="t in active.filter(t=>t.room===room-1||t.paperRoom===room-1)" :key="t.event.id">
      <g v-if="t.room===room-1" class="of-away" :transform="'translate('+t.x+' '+t.y+')'">
       <ellipse cy="-6" rx="26" ry="7" fill="#4d342633"/>
       <g :class="{'of-stride':t.walking}" v-html="seatArt[t.start].standing"/>
      </g>
      <g v-if="t.paperRoom===room-1" :transform="'translate('+t.paperX+' '+t.paperY+')'">
       <rect x="-17" y="-11" width="34" height="24" :fill="t.returned?'#d65c36':'#df8d20'" rx="3"/>
       <rect x="-14" y="-15" width="28" height="21" fill="#fff9eb" rx="2"/>
       <path d="M-10 -10h20m-20 5h14" stroke="#759090" stroke-width="2"/>
       <rect x="-17" width="34" height="13" rx="2" :fill="t.returned?'#f08752':'#ffcb53'"/>
       <text v-if="t.progress>.57" y="10" font-size="13" fill="#315653">✓</text>
      </g>
     </g>
     <g class="of-badges">
      <g v-for="(b,i) in badges.slice((room-1)*5,room*5)" :key="b.desk.id"
       :opacity="matches&&!matches.includes(b.desk.id) ? .32 : 1"
       :transform="'translate('+seats[i][0]+' '+seats[i][1]+')'">
        <rect v-if="b.desk.id===selected" x="-115" y="58" width="230" height="60" fill="#245866" rx="12"/>
        <rect x="-112" y="61" width="224" height="54" :fill="b.fill" rx="10"/>
        <text x="-59" y="82" fill="#1b3443" font-size="14">{{compact(b.name,6.6)}}</text>
        <text x="15" y="82" :fill="b.ink" :font-size="en?10:13">{{compact(b.status,en?5.8:4)}}</text>
        <rect x="52" y="65" width="54" height="22" :fill="b.desk.queue.length?'#23556a':'#ffffffaa'" rx="7"/>
        <text x="79" y="81" :font-size="en?10:13" :fill="b.desk.queue.length?'white':b.ink">{{compact(b.count,en?5:4)}}</text>
        <text class="of-task" y="104" font-size="15" :fill="b.ink">{{compact(b.title,14)}}</text>
      </g>
     </g>
    </svg>
    <button v-for="(b,i) in badges.slice((room-1)*5,room*5)" :key="b.desk.id"
     type="button" class="of-seat" :data-id="masked?undefined:b.desk.id" :data-state="b.state" :disabled="masked||historyMode" :title="b.hint"
     :aria-pressed="b.desk.id===selected" :aria-label="b.hint" @click="$emit('select',b.desk.id)"
     :style="{left:100*(seats[i][0]-114)/1080+'%',top:100*(seats[i][1]-87)/542+'%'}">
     <span class="of-task">{{b.title}}</span>
    </button>
   </div>
  </div>
  <slot/>
 </section>
</template>

<style scoped>
.of-scene{border-color:#dfe7e4;border-radius:6px;color:#1d302c;font:inherit}
.of-tools{padding:8px 12px;line-height:1.5;color:#667772;font-size:13px}
.of-tools strong{font-weight:500;color:#1d302c;flex:1 1 300px;display:flex;flex-wrap:wrap;gap:2px 14px}
.of-tools strong span{white-space:nowrap}
@media(max-width:560px){.of-tools strong{font-size:12px;gap:2px 10px}}
.of-tools button{border-radius:6px;border-color:#dfe7e4;color:#166553;padding:4px 10px}
.of-banner{font-size:13px;line-height:1.5;padding:6px 12px;text-align:left;font-weight:500;background:#166553;color:white}
.of-scroll{overscroll-behavior-inline:contain}
.of-room .of-seat:disabled{cursor:default;outline:none}
</style>
