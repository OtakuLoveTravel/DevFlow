<script setup lang="ts">
import {computed,ref,onMounted,onUnmounted,nextTick,watch} from 'vue'
import {locale,t} from '../i18n'
import type {OfficeDesk,OfficeHandoff} from '../office'
import {floorPlan,type Preferences} from '../officeRoster'
import OfficeFurniture from './OfficeFurniture.vue'
import {windowPane,shelf,officeSofa,printerCabinet} from '../officeArt'
import {deskMood} from '../officeMood'
import OfficeWalker from './OfficeWalker.vue'
import {useMapTrips} from '../officeMapTrips'
import OfficePortrait from './OfficePortrait.vue'

type Seat=OfficeDesk & {state:string;label:string}
const props=defineProps<{rows:Seat[];handoffs?:OfficeHandoff[];authorized?:OfficeHandoff[];settings:Preferences;department:string}>()
defineEmits<{select:[id:string]}>()
const tr=(zh:string,en:string)=>locale.value==='en-US'?en:zh
const titles=computed(()=>({
 owner:tr('老板办公室','Owner’s office'),general:tr('总经理办公室','General manager'),
 manager:tr('经理办公室','Manager’s office'),reception:tr('前台','Reception'),office:tr('未显示部门','No visible team')
}))
const canvas=ref<HTMLElement>()
const viewport=ref<HTMLElement>()
const size=ref<{width:number;height:number}>()
const plan=computed(()=>floorPlan(props.rows,props.department,size.value))
const manual=ref<number|'fit'|null>(null)
const scale=computed(()=>{
 if(typeof manual.value==='number')return manual.value
 if(!size.value)return 1
 const {width,height,narrow}=plan.value
 const available=Math.max(1,size.value.width-(narrow?8:24))
 const fitWidth=available/width
 const fitHeight=(size.value.height-24)/height
 // 手机上优先让姓名可读，纵向滑动浏览。点「适应全图」才压缩所有楼层。
 return Math.max(.01,Math.min(narrow?1.2:1.5,fitWidth,narrow&&!manual.value?Infinity:fitHeight))
})
const percent=computed(()=>Math.round(scale.value*100))
const {trips,replay,finish,latest,reduced}=useMapTrips(props,canvas,scale,plan)
function sending(id:string){return trips.value.find(t=>t.event.from_id===id)}
function status(d:Seat){
 const trip=sending(d.id)
 if(trip)return trip.arrived?tr('返回工位','Returning'):tr('递送中','Delivering')
 if(trips.value.some(t=>t.event.to_id===d.id&&t.arrived))return tr('已接收','Received')
 if(d.profile?.active===false)return tr('已停用','Disabled')
 if(d.state!=='typing')return d.label
 const active=1+(d.parallel?.length??0)
 const label=active>1?d.label+' '+active:d.label
 return d.queue.length?label+' · '+tr('排队','Queued')+' '+d.queue.length:label
}
let observer:ResizeObserver
onMounted(()=>{
 observer=new ResizeObserver(([entry])=>{
  const {width,height}=entry.contentRect
  if(width&&height)size.value={width,height}
 })
 observer.observe(viewport.value!)
})
onUnmounted(()=>observer?.disconnect())
watch([()=>props.department,()=>plan.value.narrow],()=>{
 manual.value=null
 viewport.value?.scrollTo(0,0)
})
async function zoom(value:number|null,clientX?:number,clientY?:number){
 const box=viewport.value!
 const rect=box.getBoundingClientRect()
 const x=clientX===undefined?box.clientWidth/2:clientX-rect.left
 const y=clientY===undefined?box.clientHeight/2:clientY-rect.top
 const fx=(box.scrollLeft+x-Math.max(0,(box.clientWidth-plan.value.width*scale.value)/2))/scale.value
 const fy=(box.scrollTop+y-Math.max(0,(box.clientHeight-plan.value.height*scale.value)/2))/scale.value
 manual.value=value===null?'fit':Math.min(3,Math.max(.01,value))
 await nextTick()
 box.scrollTo(value===null?0:fx*scale.value-x,value===null?0:fy*scale.value-y)
}
function wheel(e:WheelEvent){
 if(!e.ctrlKey&&!e.metaKey)return
 e.preventDefault()
 zoom(scale.value*Math.exp(-e.deltaY*.006),e.clientX,e.clientY)
}
let drag:{x:number;y:number;left:number;top:number;id:number}|null=null
let moving=false
function start(e:PointerEvent){
 if(e.button!==0||e.pointerType!=='mouse')return
 moving=false
 const box=viewport.value!
 drag={id:e.pointerId,x:e.clientX,y:e.clientY,left:box.scrollLeft,top:box.scrollTop}
}
function move(e:PointerEvent){
 if(!drag||e.pointerId!==drag.id||!e.buttons)return
 const dx=e.clientX-drag.x,dy=e.clientY-drag.y
 if(!moving&&Math.hypot(dx,dy)<5)return
 const box=viewport.value!
 if(!moving)box.setPointerCapture(e.pointerId)
 moving=true
 box.scrollTo(drag.left-dx,drag.top-dy)
}
function stop(){drag=null;moving=false}
function role(d:Seat,teamId:string){
 const team=d.profile?.teams.find(team=>team.id===teamId)
 const roles:Record<string,string>={admin:'管理员',manager:'主管',member:'成员',viewer:'只读成员'}
 if(d.profile?.active===false)return tr('登录已停用','Login disabled')
 const job=d.profile?.position
 if(job==='lead')return tr('主管','Supervisor')
 if(job==='reception')return tr('前台','Reception')
 if(job)return d.profile?.teams.map(t=>t.name).join(' / ')||titles.value[job]
 if(team?.role==='manager')return tr('部门负责人','Team lead')
 return d.current?.position||(d.profile?t(roles[d.profile.role]??d.profile.role):tr('角色未显示','Role unavailable'))
}
</script>
<template>
 <div class="map-tools">
  <span>{{tr('工位分布图','Office floor plan')}} · {{plan.rooms.length}} {{tr('间办公室','rooms')}}</span>
  <button :aria-label="tr('缩小','Zoom out')" :disabled="scale<=.01" @click="zoom(scale/1.25)">−</button>
  <button :title="tr('恢复原始大小','Actual size')" @click="zoom(1)">{{percent}}%</button>
  <button :aria-label="tr('放大','Zoom in')" :disabled="scale>=3" @click="zoom(scale*1.25)">+</button>
  <button @click="zoom(null)">{{tr('适应全图','Fit all')}}</button>
  <button v-if="latest&&!reduced" :disabled="!!trips.length" @click="replay">{{tr('回放最近交接','Replay last handoff')}}</button>
  <small v-if="trips.length" role="status">{{trips[0].event.number}} · {{rows.find(d=>d.id===trips[0].event.from_id)?.name}} → {{rows.find(d=>d.id===trips[0].event.to_id)?.name}}<template v-if="trips.length>1"> +{{trips.length-1}}</template></small>
 </div>
 <div class="viewport" ref="viewport" tabindex="0" :aria-label="tr('工位分布图','Office floor plan')"
  @wheel="wheel" @pointerdown="start" @pointermove="move" @pointerup="stop" @pointercancel="stop"
  @keydown.+.prevent="zoom(scale*1.25)" @keydown.-.prevent="zoom(scale/1.25)">
  <div class="extent" :style="{width:plan.width*scale+'px',height:plan.height*scale+'px'}">
   <div ref="canvas" class="plan" :class="[settings.theme,{narrow:plan.narrow,multi:plan.rooms.length>1}]" :style="{transform:'scale('+scale+')',width:plan.width+'px',height:plan.height+'px'}">

    <section v-for="room in plan.rooms" :key="room.id+'-'+room.number" class="room" :class="{reverse:room.reverse}"
     :data-area="room.area"
     :style="{left:room.x+'px',top:room.y+'px',width:room.width+'px',height:room.height+'px'}">
     <header>
      <svg v-if="room.width>=700" aria-hidden="true" class="window first" viewBox="-4 0 200 74" v-html="windowPane"/>
      <svg v-if="room.width>=760||room.width>=510&&room.width<700" class="bookcase" viewBox="0 0 114 69" aria-hidden="true" v-html="shelf"/>
      <strong :title="room.name||titles[room.area]">{{room.area==='office'?room.name||titles.office:titles[room.area]}}</strong>
      <span v-if="room.total>1">{{tr('第','Room ')}}{{room.number}}{{tr('室','')}}</span>
      <b v-if="room.people.length">{{room.people.length}} {{tr('人','seats')}}</b>
      <svg v-if="room.width>=800||room.width>=600&&room.width<700" class="noticeboard" viewBox="0 0 96 60" aria-hidden="true">
       <rect x="2" y="3" width="92" height="54" rx="4" fill="#c89a68" stroke="#906442" stroke-width="4"/>
       <g transform="rotate(-6 25 27)">
        <path fill="#fff9e8" d="M10 10h30v36H10z"/>
        <path d="M15 20h19m-19 6h17m-17 6h12" stroke="#7a9ca1" stroke-width="3"/>
        <circle cx="26" cy="11" r="3" fill="#c85540"/>
       </g>
       <path fill="#ffe28b" d="M48 12h17v16H48z"/>
       <path fill="#b4dace" d="M69 12h16v16H69z"/>
       <path d="M49 34h33v13H49z" fill="#f8eee1" transform="rotate(6 65 40)"/>
       <circle cx="65" cy="34" r="2.5" fill="#42716e"/>
      </svg>
      <svg aria-hidden="true" class="window" viewBox="-4 0 200 74" v-html="windowPane"/>
     </header>
     <div class="desks">
      <OfficeFurniture v-if="room.lounge" kind="sofa" class="visitors"/>

      <div class="pod" v-for="(pod,i) in room.pods" :key="i" :style="{width:pod.width+'px'}">
       <div class="bench" v-for="(members,j) in pod.rows" :key="j">
        <button v-for="d in members" :key="d.id" class="station" :data-uid="d.id" :class="d.state" @click="$emit('select',d.id)"
         :title="[d.name,d.leave,role(d,room.id),status(d),d.current?.title,...d.profile?.teams.map(team=>team.name)??[]].filter(Boolean).join(' · ')">
         <OfficePortrait :mood="deskMood(d)" :away="!!sending(d.id)" :uid="d.id" :name="d.name" :theme="settings.theme" :portrait="settings.portrait" :working="!!d.current"/>
         <span class="plate"><strong>{{d.name}}</strong><small :class="{'on-leave':d.leave}">{{d.leave||role(d,room.id)}}</small></span>
         <span class="status">{{status(d)}}</span>
        </button>
       </div>
      </div>
     </div>
      <OfficeFurniture v-if="room.width>680&&room.area!=='office'" kind="shelf" class="shelf"/>
     <div v-if="plan.rooms.length>1" class="door" aria-hidden="true"></div>
     <template v-if="plan.rooms.length===1">
      <svg v-if="room.width>=450" class="couch" viewBox="0 0 250 112" aria-hidden="true">
       <g v-html="officeSofa"/>
       <ellipse cx="210" cy="99" rx="32" ry="9" fill="#70452028"/>
       <path d="M210 69v24m-22 5 22-11 22 11" stroke="#825838" stroke-width="8" stroke-linecap="round"/>
       <ellipse cx="210" cy="63" rx="37" ry="22" fill="#9a6743"/>
       <ellipse cx="210" cy="57" rx="37" ry="22" fill="#f4be7c"/>
       <g transform="rotate(12 220 55)">
        <rect x="209" y="44" width="21" height="25" rx="2" fill="#547f91"/>
        <path d="M211 65h18m-15-15h11" stroke="#fff1d2" stroke-width="3"/>
       </g>
       <circle cx="186" cy="55" r="4" fill="none" stroke="#fff7e7" stroke-width="3"/>
       <rect x="189" y="45" width="15" height="17" rx="4" fill="#fff7e7"/>
       <ellipse cx="196.5" cy="46" rx="6" ry="3" fill="#734932"/>
      </svg>
      <OfficeFurniture v-if="room.width>=630" kind="water" class="cooler"/>
      <svg class="printer" viewBox="0 -6 145 114" aria-hidden="true" v-html="printerCabinet"/>
     </template>
     <svg v-if="plan.rooms.length>1" class="plant" viewBox="0 0 54 70" aria-hidden="true">
      <ellipse cx="27" cy="64" rx="22" ry="5" fill="#17271422"/>
      <path d="M27 44Q-10 38 4 21Q24 20 27 44M27 41Q7 4 26 3Q43 6 27 41" fill="#438f6b"/>
      <path d="M26 44Q34 8 52 18Q55 38 26 44" fill="#83b465"/>
      <path d="M12 39H43L39 63H16Z" fill="#b86b49"/><rect x="10" y="38" width="35" height="7" rx="3" fill="#e6976f"/>
     </svg>
    </section>
    <OfficeWalker v-for="trip in trips" :key="trip.event.id" :path="trip.path" :uid="trip.event.from_id" :direction="trip.direction"
      @arrived="trip.arrived=true" @done="finish(trip.event.id)"/>
   </div>
  </div>
 </div>
</template>
<style scoped>
.map-tools{display:flex;gap:5px;align-items:center;flex-wrap:wrap;font-size:13px;margin:6px 0 10px}
.map-tools small{max-width:100%}
.map-tools span{margin-inline-end:auto;font-weight:600}
button{color:inherit;font:inherit;cursor:pointer}
.map-tools button{border:1px solid var(--edge);border-radius:6px;background:var(--tile);padding:4px 10px;min-width:32px;min-height:32px}
button:disabled{opacity:.5}
.viewport{overflow:auto;height:clamp(370px,57vh,720px);display:flex;position:relative;cursor:grab;user-select:none;border-radius:9px;background:var(--desk);overscroll-behavior:contain}
.viewport:active{cursor:grabbing}
.extent{position:relative;margin:auto;flex:none;overflow:clip}
.plan{
 position:absolute;transform-origin:0 0;
 --wood:url(../officeWood.svg);--wall:#906848;--trim:#c99a6c;--hall:#e2c6a4;--mat:#8c6244;
 background:var(--wood);border-radius:5px;box-shadow:inset 0 0 0 5px var(--wall)
}
.plan.night{--wood:linear-gradient(#241d29aa,#241d29aa),url(../officeWood.svg);--wall:#273445;--trim:#707882;--hall:#514748;--mat:#88adbd}
.night .window{filter:brightness(.7) saturate(.8)}
.plan.multi{background:var(--hall);box-shadow:none}
.room{--zone:var(--accent);box-sizing:border-box;position:absolute;display:flex;flex-direction:column;border:5px solid transparent}
.multi .room{
 background:var(--wood);border-color:var(--wall);border-radius:5px;
 box-shadow:inset 0 0 0 2px var(--trim),inset 0 10px 12px #603e2c26,0 3px 0 #402b221c
}
.reverse{flex-direction:column-reverse}
/* 开口与交接动画的通道共用房间中线。门槛横跨墙体，两侧连上门柱。 */
.door{position:absolute;bottom:-7px;left:50%;width:98px;height:11px;box-sizing:border-box;transform:translateX(-50%);
 background:var(--trim);border-inline:7px solid var(--wall);pointer-events:none}
.door:before{content:'';position:absolute;inset:2px 0;background:#ffefcc60;border-block:1px solid #80583c52}
.door:after{content:'';position:absolute;top:14px;left:5px;right:5px;height:15px;border-radius:3px;
 background:repeating-linear-gradient(90deg,#ffffff22 0 2px,transparent 2px 4px),var(--mat);border:2px solid var(--mat)}
.reverse .door{top:-7px;bottom:auto;transform:translateX(-50%) rotate(180deg)}
header{display:flex;align-items:center;gap:8px;padding:0 12px;height:66px;box-sizing:border-box;background:var(--paper);border-bottom:5px solid #ac805e;color:var(--ink);font-size:18px}
.window{width:156px;max-width:42%;min-width:26px;margin-left:auto;flex:0 2 auto}
.window.first{margin-left:0;margin-right:auto}
.bookcase,.noticeboard{width:88px;flex:none;pointer-events:none}
.bookcase{margin-right:auto}
.noticeboard{margin-left:auto}
.couch,.printer,.cooler{position:absolute;pointer-events:none;bottom:-53px}
.couch{width:160px;left:20px}
.printer{width:94px;right:20px}
.cooler{width:118px;right:108px}
.reverse header{border-top:5px solid #ac805e;border-bottom:none}
header strong{min-width:0;flex-shrink:1}
.night header b{color:#122839}
.narrow .desks{flex-direction:column;gap:32px}
.narrow .desks .pod{flex:none}
header span,header b{flex:none;font-size:15px}
header b{background:var(--zone);color:white;padding:1px 10px;border-radius:7px}
strong,small{overflow:hidden;white-space:nowrap;text-overflow:ellipsis;display:block}
.plant{position:absolute;width:38px;bottom:10px;right:7px}
.reverse .plant{top:10px;bottom:auto}
.desks{flex:1;display:flex;align-items:center;justify-content:space-evenly;gap:64px;padding:56px 0 58px}
.reverse .desks{padding:58px 0 56px}
.shelf{position:absolute;top:65px;right:12px;width:94px}
.reverse .shelf{top:auto;bottom:66px}
.visitors{width:190px;max-height:144px}

.bench{display:flex;justify-content:center;position:relative;height:156px}
.station{position:relative;width:148px;height:156px;padding:0;border:0;background:none;display:flex;flex-direction:column;align-items:center;justify-content:center;border-radius:10px}
.station:hover{background:#fff8e84d;box-shadow:inset 0 0 0 1px #8b5a3e57}
.night .station:hover{background:#ffffff17}
.station:focus-visible,.map-tools button:enabled:hover{outline:2px solid var(--accent)}
.station .portrait{width:102px;flex:none}
.plate{box-sizing:border-box;width:136px;line-height:1.35;padding:2px 4px 0;font-size:15px}
small{color:var(--muted);font-size:12px}
.station .plate,.station .plate small,.station .status{color:#443326}
.night .station .plate,.night .station .plate small,.night .station .status{color:#fff7ea}
.status{white-space:nowrap;max-width:100%;overflow:hidden;text-overflow:ellipsis;font-size:12px;line-height:19px;color:var(--muted);font-weight:600}
.station.typing .status{color:var(--accent)}
.station.blocked .status,.station.review .status{color:var(--alert)}
.status:before{content:'';display:inline-block;width:7px;height:7px;background:currentColor;border-radius:50%;margin-right:4px}
@media(max-width:600px){
 .viewport{height:clamp(410px,64svh,680px)}
 .map-tools{gap:4px}
 .map-tools span{width:100%}
 .map-tools button{padding:4px 7px;min-height:36px}
}
.station .plate .on-leave{font-weight:700;color:#a34025;background:#fff3d8;border-radius:4px;padding:0 4px}
</style>
