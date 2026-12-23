<script setup lang="ts">
import {computed,ref,onMounted,onUnmounted,watch,nextTick} from 'vue'
import {locale,t} from '../i18n'
import type {OfficeDesk,OfficeHandoff} from '../office'
import {floorPlan,plateHeight} from '../officeRoster'
import {walkingStops,walkRoute,receivingSide} from '../officeWalk'
import {useMapTrips} from '../officeMapTrips'
import OfficeProps from './OfficeProps.vue'
import OfficeWorkstation from './OfficeWorkstation.vue'

type Seat=OfficeDesk & {pose:string;badge:string;look:number;variant:number;hint:string}
const props=defineProps<{rows:Seat[];handoffs?:OfficeHandoff[];authorized?:OfficeHandoff[];department:string;
 masked:boolean;selected?:string;historyMode?:boolean;replay?:OfficeHandoff;inboxCount?:number}>()
defineEmits<{select:[id:string]}>()
const tr=(zh:string,en:string)=>locale.value==='en-US'?en:zh
const titles=computed(()=>({
 owner:tr('老板办公室','Owner’s office'),general:tr('总经理办公室','General manager'),
 manager:tr('经理办公室','Manager’s office'),reception:tr('前台','Reception'),office:tr('未显示部门','No visible team')
}))
const viewport=ref<HTMLElement>()
const size=ref<{width:number;height:number}>()
// 屏外工位保留按钮和工牌，离开可视区的角色不继续绘制。滚动时提前加载相邻的一排。
const scrollBand=ref(0)
function onScroll(){scrollBand.value=Math.floor((viewport.value?.scrollTop??0)/160)*160}
function nearViewport(y:number,width:number){
 const margin=width/2+160
 return y>=scrollBand.value-margin&&y<=scrollBand.value+(size.value?.height??900)+margin+160
}
const plan=computed(()=>floorPlan(props.rows,props.department,size.value))
const {trips,finish}=useMapTrips(props)
function seatStyle(x:number,y:number,artWidth:number){
 return {left:(x-artWidth/2)+'px',top:(y-artWidth*5/12-plateHeight/2)+'px',width:artWidth+'px'}
}
function sending(id:string){return trips.value.find(t=>t.event.from_id===id)}
function receiver(id:string){return trips.value.find(t=>t.event.to_id===id)}
function mark(id:string,flag:'offering'|'arrived'){
 const trip=trips.value.find(t=>t.event.id===id)
 if(trip)trip[flag]=true
}
function status(d:Seat){
 const trip=sending(d.id)
 if(trip)return trip.arrived?tr('返回工位','Returning'):tr('递送中','Delivering')
 if(receiver(d.id)?.arrived)return tr('已接收','Received')
 return d.badge
}
const inbox=computed(()=>!!props.inboxCount||trips.value.some(t=>t.event.to_id==='@inbox'))
const walks=computed(()=>{
 if(!trips.value.length)return []
 const stops=walkingStops(plan.value)
 return trips.value.flatMap(trip=>{
  const origin=stops.get(trip.event.from_id),target=stops.get(trip.event.to_id)
  if(!origin||!target&&trip.event.to_id!=='@inbox')return []
  const to=target?receivingSide(target.spot):{...origin.spot,room:-1,direction:1,
   seat:{x:plan.value.width-86,y:plan.value.panorama+12},front:plan.value.panorama+18,
   lane:plan.value.panorama+18,right:plan.value.width-26,left:plan.value.width-26}
  return [{trip,desk:origin.desk,journey:{id:trip.event.id,origin:origin.spot,target:to,path:walkRoute(origin.spot,to)}}]
 })
})
let observer:ResizeObserver
onMounted(()=>{
 observer=new ResizeObserver(([entry])=>{
  const {width,height}=entry.contentRect
  if(width&&height)size.value={width,height}
 })
 observer.observe(viewport.value!)
})
onUnmounted(()=>observer?.disconnect())
watch(()=>props.department,()=>viewport.value?.scrollTo(0,0))
watch([()=>props.selected,()=>size.value?.width],async()=>{
 if(!props.selected)return
 await nextTick()
 viewport.value?.querySelector<HTMLElement>('[aria-pressed="true"]')?.scrollIntoView({block:'nearest'})
},{immediate:true})
</script>
<template>
 <div class="viewport" ref="viewport" @scroll.passive="onScroll" :aria-label="t('虚拟办公室')" role="region">
  <OfficeProps/>
  <div class="plan" :class="{extended:size&&plan.height>size.height+1,narrow:plan.narrow}"
   :style="{height:plan.height+'px','--sky':plan.panorama+'px'}">
   <div class="loft" aria-hidden="true">
    <div class="sky">
     <svg viewBox="0 0 100 52">
      <g class="drift">
       <rect x="43" y="26" width="27" height="16" rx="8" fill="#d98849"/>
       <rect x="46" y="28" width="21" height="10" rx="5" fill="#e8fbff"/>
       <path d="M27 20Q8 2 9 10L12 21V32Q11 36 30 27" fill="#eb7852"/>
       <ellipse cx="55" cy="21" rx="39" ry="15.5" fill="#fff5de"/>
       <path d="M29 10Q15 21 29 32Q2 20 29 10M46 6Q34 21 46 36L38 35Q26 21 38 7ZM77 8Q89 21 77 34Q111 20 77 8" fill="#ff885c"/>
       <ellipse cx="55" cy="21" rx="39" ry="15.5" fill="url(#df-round)" opacity=".71"/>
       <path d="M48 11L63 11" stroke="#fff" stroke-width="3" stroke-linecap="round"/>
      </g>
     </svg>
    </div>
   </div>
   <div v-if="inbox" class="inbox">{{t('公共收件位')}} {{inboxCount}}</div>
   <slot v-if="!rows.length"/>
   <section v-for="room in plan.rooms" :key="room.id+'-'+room.number" class="room"
    :data-area="room.area" :style="{left:room.x+'px',top:room.y+'px',width:room.width+'px',height:room.height+'px'}">
    <h3 v-if="!masked" class="sign">
     <strong :title="room.name||titles[room.area]">{{room.name||titles[room.area]}}</strong>
     <span v-if="room.total>1">{{room.number}}</span>
     <small>{{room.people.length}} {{tr('人',room.people.length===1?'seat':'seats')}}</small>
    </h3>
    <div v-if="room.divider" aria-hidden="true" class="decor divider"
     :style="{left:-plan.gap/2+'px',width:plan.gap*2.6+'px'}"></div>
    <template v-if="room.decor">
     <div aria-hidden="true" class="decor shelf" :style="{width:room.decor+'px'}"></div>
     <div aria-hidden="true" class="decor tree" :style="{width:room.decor*1.13+'px'}"></div>
    </template>
    <button v-for="{desk:d,cx,cy,size:artWidth,mirrored} in room.seats" :key="d.id"
     type="button" class="station of-seat" :class="[d.pose,{'on-leave':!!d.leave}]" :data-id="masked?undefined:d.id"
     :style="seatStyle(cx-room.x,cy-room.y,artWidth)"
     :aria-pressed="selected===d.id" :aria-label="d.hint" :disabled="masked||historyMode"
     :title="d.hint" @click="$emit('select',d.id)">
     <OfficeWorkstation v-if="nearViewport(cy,artWidth)||sending(d.id)" :mirror="mirrored" :variant="d.variant" :look="d.look"
      :pose="d.pose" :offering="receiver(d.id)?.offering" :received="receiver(d.id)?.arrived"
      :journey="walks.find(w=>w.desk.id===d.id)?.journey"
      @offer="mark($event,'offering')" @arrived="mark($event,'arrived')" @done="finish"/>
     <span v-else class="placeholder"></span>
     <span class="plate"><i></i><strong>{{d.name}}</strong><small>{{status(d)}}</small></span>
    </button>
   </section>
   <div v-if="walks.length" class="handoff" role="status">
    <span v-for="{trip,desk} in walks" :key="trip.event.id">
     {{trip.event.number}} · {{desk.name}} → {{rows.find(d=>d.id===trip.event.to_id)?.name||t('公共收件位')}}
    </span>
   </div>
  </div>
 </div>
</template>
<style scoped>
.viewport{position:absolute;inset:0;overflow:auto;overscroll-behavior:contain;scroll-padding-top:68px;scrollbar-width:thin}
.plan{position:relative;overflow:hidden;isolation:isolate;background-color:#eeebd8;background-image:linear-gradient(#a5a98124 1px,transparent 1px),linear-gradient(90deg,#a5a98120 1px,transparent 1px),linear-gradient(127deg,#efeedf,#fff3d8 43%,#efe9d7);background-size:235px 139px,235px 139px,100% 100%}
.loft{--position:center;position:absolute;inset:0;pointer-events:none}
/* 保持窗景和家具比例，宽窄屏只延展下面的地面。两段在素材高度的 42.5% 处相接。 */
.loft:before,.loft:after{content:"";position:absolute;left:0;right:0;background-image:url(../assets/office/loft.webp);background-repeat:no-repeat}
.loft:before{top:0;height:calc(var(--sky)*1.335);background-size:max(100%,765px) 235.294%;background-position:var(--position) top}
.loft:after{top:calc(var(--sky)*1.335 - 1px);bottom:0;background-size:max(100%,765px) 173.92%;background-position:var(--position) bottom}
.extended .loft{height:calc(var(--sky)*3.72);mask-image:linear-gradient(black 58%,transparent 90%)}
.narrow .loft{--position:22%}
/* 只在两块中窗内漂过，窗框始终在飞艇前面。 */
.sky{position:absolute;z-index:1;pointer-events:none;top:calc(var(--sky)*.076);width:100%;height:calc(var(--sky)*.35);
 mask-image:linear-gradient(90deg,transparent 32%,black 32.1% 49.6%,transparent 49.7% 50.5%,black 50.6% 67.3%,transparent 67.4%)}
.sky svg{position:absolute;width:5.3%;height:auto;left:0;top:0;opacity:.9;animation:float-by 34s linear -8s infinite}
.drift{animation:drift 6.5s ease-in-out infinite}
@keyframes float-by{from{transform:translateX(470%)}72%,100%{transform:translateX(1300%)}}
@keyframes drift{50%{transform:translateY(7px)}}
@container(max-width:860px){.sky{display:none}}
@media(prefers-reduced-motion:reduce){.sky{display:none}}
.room{position:absolute}
.sign,.plate,.inbox,.handoff{display:flex;align-items:center;justify-content:center;gap:8px;white-space:nowrap;box-sizing:border-box;line-height:1.3;width:max-content}
.sign{position:absolute;top:5px;left:50%;transform:translateX(-50%);max-width:100%;font-size:15px;line-height:22px;margin:0;padding:5px 14px;border-radius:10px;
 background:#204a47e8;color:white;box-shadow:0 2px 5px #4a362623, inset 0 1px #ffffff42}
.sign small{font-weight:400;font-size:12px;color:#c9ede0;border-inline-start:1px solid #ffffff4a;padding-inline-start:8px}
.sign strong,.plate strong,.plate small{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.decor{position:absolute;aspect-ratio:1;pointer-events:none}
.decor:after,.decor:before{content:"";position:absolute;inset:0}
.decor:after{background:url(../assets/office/decor.webp) left center/300% 100% no-repeat}
.decor:before{background:radial-gradient(ellipse closest-side,#673a2361,transparent);top:80%;bottom:-7%;transform:translateX(-7%)}
.divider{top:53%;transform:translate(-50%,-50%)}.divider:before{left:19%;right:19%}
.shelf{top:52%;left:0;transform:translateY(-35%)}.shelf:after{background-position:50%}
.tree{top:49%;right:-1%;transform:translateY(-42%)}.tree:after{background-position:100%}
.station{position:absolute;display:flex;flex-direction:column;align-items:center;
 font:inherit;gap:0;padding:0;border:0;background:none;cursor:pointer;user-select:none;overflow:visible;color:#173932;--dot:#8296a1}
.placeholder{width:100%;aspect-ratio:6/5}
.station:disabled{cursor:default;opacity:1}
.station.typing{--dot:#16a57c}.station.review{--dot:#f19b24}.station.blocked{--dot:#e5624b}
.station.ready,.station.waiting{--dot:#5393cd}.station.on-leave{--dot:#9568d6}
.plate{position:relative;z-index:1;height:31px;max-width:106%;padding:4px 13px;font-size:14px;border-radius:18px;background:#ffffffed;box-shadow:0 2px 6px #63431f20,0 1px 1px #5a391222;transition:box-shadow .2s,background .2s}
.plate small{font-size:12px;flex-shrink:0;max-width:min(63%,120px);color:#556865}
.plate i{width:8px;height:8px;border-radius:50%;flex:none;background:var(--dot)}
.station:enabled:is(:hover,:focus-visible,[aria-pressed=true]) .plate{background:white;box-shadow:0 0 0 2px #168771,0 4px 13px #14655738}
.station:focus-visible{outline:none!important}
.inbox,.handoff{position:absolute;right:3%;padding:6px 12px;background:#fffaf1;color:#824525;font-size:12px;border-radius:14px}
.handoff{position:sticky;top:65px;left:50%;transform:translateX(-50%);z-index:3;flex-direction:column;max-width:90%;white-space:normal;background:#173c3b;color:white}
.narrow .sign{top:0;padding:4px 12px;font-size:13px}
.narrow .plate{height:31px;gap:5px;padding:3px 8px;font-size:12px}
.narrow .plate small{font-size:11px}
.narrow .plate i{width:6px;height:6px}
.inbox{top:calc(var(--sky) - 35px);z-index:1;max-width:88%;overflow:hidden}
.narrow .inbox{top:74px}
</style>
