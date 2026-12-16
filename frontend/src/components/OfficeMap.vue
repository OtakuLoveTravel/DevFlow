<script setup lang="ts">
import {computed,ref,onMounted,onUnmounted,nextTick,watch} from 'vue'
import {locale,t} from '../i18n'
import type {OfficeDesk} from '../office'
import {floorPlan,type Preferences} from '../officeRoster'
import OfficeFurniture from './OfficeFurniture.vue'
import OfficeCommons from './OfficeCommons.vue'
import OfficePortrait from './OfficePortrait.vue'

type Seat=OfficeDesk & {state:string;label:string}
const props=defineProps<{rows:Seat[];settings:Preferences;department:string}>()
defineEmits<{select:[id:string]}>()
const tr=(zh:string,en:string)=>locale.value==='en-US'?en:zh
const plan=computed(()=>floorPlan(props.rows,props.department))
const titles=computed(()=>({
 owner:tr('老板办公室','Owner’s office'),general:tr('总经理办公室','General manager'),
 manager:tr('经理办公室','Manager’s office'),reception:tr('前台','Reception'),office:tr('普通办公区','Open office')
}))
const amenities=computed(()=>{
 const slots=Math.max(1,Math.min(5,Math.floor(plan.value.height/208)))
 return Array.from({length:slots},(_,i)=>{
  const end=slots-i
  if(end===1)return plan.value.hasReception?'waiting':'reception'
  return end%2===0?'meeting':'lounge'
 })
})
const viewport=ref<HTMLElement>()
const width=ref(0),height=ref(0),manual=ref<number|null>(null)
const fit=computed(()=>Math.min((width.value-24)/plan.value.width,(height.value-24)/plan.value.height))
const scale=computed(()=>manual.value??(width.value?Math.max(.01,Math.min(1.5,fit.value)):1))
const percent=computed(()=>Math.round(scale.value*100))
let observer:ResizeObserver
onMounted(()=>{
 observer=new ResizeObserver(([entry])=>{
  width.value=entry.contentRect.width
  height.value=entry.contentRect.height
 })
 observer.observe(viewport.value!)
})
onUnmounted(()=>observer?.disconnect())
watch(()=>props.department,()=>manual.value=null)
async function zoom(value:number|null,clientX?:number,clientY?:number){
 const box=viewport.value!
 const rect=box.getBoundingClientRect()
 const x=clientX===undefined?box.clientWidth/2:clientX-rect.left
 const y=clientY===undefined?box.clientHeight/2:clientY-rect.top
 const fx=(box.scrollLeft+x-Math.max(0,(box.clientWidth-plan.value.width*scale.value)/2))/scale.value
 const fy=(box.scrollTop+y-Math.max(0,(box.clientHeight-plan.value.height*scale.value)/2))/scale.value
 manual.value=value===null?null:Math.min(3,Math.max(.01,value))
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
  <span>{{tr('办公区域分布图','Office floor plan')}} · {{plan.departments}} {{tr('个部门分区','team zones')}} · {{plan.rooms.length}} {{tr('间办公室','rooms')}}</span>
  <button :aria-label="tr('缩小','Zoom out')" :disabled="scale<=.01" @click="zoom(scale/1.25)">−</button>
  <button :title="tr('恢复原始大小','Actual size')" @click="zoom(1)">{{percent}}%</button>
  <button :aria-label="tr('放大','Zoom in')" :disabled="scale>=3" @click="zoom(scale*1.25)">+</button>
  <button @click="zoom(null)">{{tr('适应全图','Fit all')}}</button>
  <details><summary>{{tr('如何归座','Seating rules')}}</summary>
   <p>{{tr('在「团队与项目」的成员职责说明中单独写一行“职务：总经理”。可填写老板、总经理、经理、主管或前台。部门负责人默认归入主管区。未指定职务的管理办公室保留空房。','In a member’s responsibilities, add a separate line such as “Job title: General Manager”. Titles include Owner, General Manager, Manager, Supervisor and Receptionist. Team leads sit in the supervisor area by default.')}}</p>
  </details>
 </div>
 <div class="viewport" ref="viewport" tabindex="0" :aria-label="tr('办公区域分布图','Office floor plan')"
  @wheel="wheel" @pointerdown="start" @pointermove="move" @pointerup="stop" @pointercancel="stop"
  @keydown.+.prevent="zoom(scale*1.25)" @keydown.-.prevent="zoom(scale/1.25)">
  <div class="extent" :style="{width:plan.width*scale+'px',height:plan.height*scale+'px'}">
   <div class="plan" :style="{transform:'scale('+scale+')',width:plan.width+'px',height:plan.height+'px'}">
    <div class="commons" v-if="plan.shared" :style="{width:plan.shared+'px'}">
     <OfficeCommons v-for="(kind,i) in amenities" :key="i" :kind="kind"/>
    </div>
    <div class="spine" :style="{left:plan.shared+'px',width:plan.spine+'px'}"></div>
    <div v-for="(y,index) in plan.corridors" :key="y" class="hall" :style="{top:y+'px',height:plan.hall+'px',left:plan.shared+'px'}">
     <b>{{index+1}}</b><span>{{tr('主走廊','Corridor')}}</span>
     <span v-if="index===plan.corridors.length-1">{{tr('← 入口与接待','← Entrance')}}</span>
    </div>
    <section v-for="room in plan.rooms" :key="room.id+'-'+room.number" class="room" :class="{reverse:room.reverse}"
     :data-zone="room.zoneIndex%5" :data-area="room.area"
     :style="{left:room.x+'px',top:room.y+'px',width:room.width+'px',height:room.height+'px'}">
     <header>
      <strong>{{room.area==='office'?room.name||tr('普通办公区','Open office'):titles[room.area]}}</strong>
      <span v-if="room.total>1">{{tr('第','Room ')}}{{room.number}}{{tr('室','')}}</span>
      <b v-if="room.people.length">{{room.people.length}} {{tr('人','seats')}}</b>
      <span v-else>{{tr('未入座','Unoccupied')}}</span>
     </header>
     <div class="desks">
      <OfficeFurniture v-if="room.lounge" kind="sofa" class="visitors"/>
      <OfficeFurniture v-if="!room.people.length" kind="suite" class="vacant"/>
      <div class="pod" :class="{lead:pod.lead}" v-for="(pod,i) in room.pods" :key="i" :style="{width:pod.width+'px'}">
       <small v-if="room.area==='office'" class="area-label">{{pod.lead?tr('主管区','Team leads'):tr('普通办公区','Open office')}}</small>
       <div class="bench" v-for="(members,j) in pod.rows" :key="j">
        <button v-for="d in members" :key="d.id" class="station" :class="d.state" @click="$emit('select',d.id)"
         :title="[d.name,role(d,room.id),d.label,d.current?.title,...d.profile?.teams.map(team=>team.name)??[]].filter(Boolean).join(' · ')">
         <OfficePortrait :uid="d.id" :name="d.name" :theme="settings.theme" :portrait="settings.portrait" :working="!!d.current"/>
         <span class="plate"><strong>{{d.name}}</strong><small>{{role(d,room.id)}}</small></span>
         <span class="status">{{d.label}}</span>
        </button>
       </div>
      </div>
     </div>
      <OfficeFurniture v-if="room.width>680&&room.area!=='office'" kind="shelf" class="shelf"/>
     <div class="door"></div>
     <svg class="plant" viewBox="0 0 54 70" aria-hidden="true">
      <ellipse cx="27" cy="64" rx="22" ry="5" fill="#17271422"/>
      <path d="M27 44Q-10 38 4 21Q24 20 27 44M27 41Q7 4 26 3Q43 6 27 41" fill="#438f6b"/>
      <path d="M26 44Q34 8 52 18Q55 38 26 44" fill="#83b465"/>
      <path d="M12 39H43L39 63H16Z" fill="#b86b49"/><rect x="10" y="38" width="35" height="7" rx="3" fill="#e6976f"/>
     </svg>
    </section>
   </div>
  </div>
 </div>
</template>
<style scoped>
.map-tools{display:flex;gap:5px;align-items:center;flex-wrap:wrap;font-size:13px;margin:6px 0 10px}
.map-tools details[open]{flex-basis:100%}
.map-tools summary{cursor:pointer;color:var(--accent)}
.map-tools span{margin-inline-end:auto;font-weight:600}
button{color:inherit;font:inherit;cursor:pointer}
.map-tools button{border:1px solid var(--edge);border-radius:6px;background:var(--tile);padding:4px 10px;min-width:32px;min-height:32px}
button:disabled{opacity:.5}
.viewport{overflow:auto;height:clamp(370px,57vh,720px);display:flex;position:relative;cursor:grab;user-select:none;border-radius:9px;background:radial-gradient(var(--edge) 1px,transparent 1px) 0 0 / 14px 14px,var(--desk);overscroll-behavior:contain}
.viewport:active{cursor:grabbing}
.extent{position:relative;margin:auto;flex:none;overflow:clip}
.plan{position:absolute;transform-origin:0 0;background:var(--desk)}
.commons{position:absolute;inset:0 auto 0 0;display:grid;grid-auto-rows:1fr;gap:8px}
.spine,.hall{position:absolute;background:var(--desk);display:flex;align-items:center;color:var(--muted)}
.spine{top:0;bottom:0;justify-content:center}
.spine:after{content:'';height:100%;border-left:2px dashed var(--muted);opacity:.35}
.hall{right:0;gap:17px;font-size:17px;letter-spacing:3px}
.hall b{display:grid;place-items:center;background:var(--muted);color:var(--tile);width:32px;height:32px;margin-left:14px;border-radius:50%;letter-spacing:0}
.hall:after{content:'';flex:1;border-top:2px dashed currentColor;opacity:.4}
.room{--zone:#367e79;box-sizing:border-box;position:absolute;display:flex;flex-direction:column;
 border:5px solid var(--muted);border-radius:6px;overflow:visible;
 background:repeating-linear-gradient(0deg,transparent 0 29px,#8c754310 29px 30px),var(--tile)}
.room[data-area="owner"]{--zone:#896030}
.room[data-zone="1"]{--zone:#476da2}
.room[data-zone="2"]{--zone:#905779}
.room[data-zone="3"]{--zone:#916428}
.room[data-zone="4"]{--zone:#607839}
.reverse{flex-direction:column-reverse}
.door{position:absolute;bottom:-6px;left:50%;width:78px;height:8px;background:var(--desk);transform:translateX(-50%);border-inline:5px solid var(--muted)}
.door:after{content:'';position:absolute;bottom:5px;left:0;width:38px;height:34px;border-left:4px solid var(--muted);border-top:1px solid var(--edge);border-radius:0 100% 0 0}
.reverse .door{top:-6px;bottom:auto;transform:translateX(-50%) rotate(180deg)}
header{display:flex;align-items:center;gap:8px;padding:0 12px;height:45px;background:var(--paper);border-left:9px solid var(--zone);color:var(--ink);font-size:18px}
header:after{content:'';flex:1;min-width:32px;max-width:210px;height:24px;margin-left:auto;background:repeating-linear-gradient(90deg,#acdbec 0 34px,#fff 34px 37px);border:2px solid var(--edge);border-radius:3px}
header strong{min-width:0}
header span,header b{flex:none;font-size:15px}
header b{background:var(--zone);color:white;padding:1px 10px;border-radius:7px}
strong,small{overflow:hidden;white-space:nowrap;text-overflow:ellipsis;display:block}
.plant{position:absolute;width:38px;bottom:10px;right:7px}
.reverse .plant{top:10px;bottom:auto}
.desks{flex:1;display:flex;align-items:center;justify-content:space-evenly;gap:64px;padding:12px 0 43px}
.reverse .desks{padding:43px 0 12px}
.shelf{position:absolute;top:65px;right:12px;width:94px}
.reverse .shelf{top:auto;bottom:66px}
.visitors{width:190px;max-height:144px}
.vacant{width:216px;max-height:150px}
.pod.lead{outline:2px solid var(--zone)}
.area-label{text-align:center;font-size:13px;font-weight:600;line-height:22px;letter-spacing:1px}
.lead .area-label{background:var(--zone);color:white;border-radius:9px 9px 0 0}
.pod{background:var(--paper);border-radius:10px;box-shadow:0 0 0 2px var(--edge)}
.bench{display:flex;justify-content:center;position:relative;height:156px}
.bench:before{content:'';position:absolute;left:8px;right:8px;top:70px;height:20px;border-radius:4px;background:var(--edge);border-bottom:4px solid var(--muted);opacity:.8}
.bench+.bench{box-shadow:inset 0 3px var(--edge)}
.station{position:relative;width:148px;height:156px;padding:0;border:0;background:none;display:flex;flex-direction:column;align-items:center;justify-content:center;border-radius:10px}
.station:hover,.station:focus-visible,.map-tools button:enabled:hover{outline:2px solid var(--accent)}
.station .portrait{width:102px;flex:none}
.plate{box-sizing:border-box;width:136px;border-radius:7px;background:var(--tile);border:1px solid var(--edge);line-height:1.35;padding:2px 4px;font-size:15px}
small{color:var(--muted);font-size:12px}
.status{font-size:12px;line-height:19px;color:var(--muted);font-weight:600}
.typing .status{color:var(--accent)}
.blocked .status,.review .status{color:var(--alert)}
.status:before{content:'';display:inline-block;width:7px;height:7px;background:currentColor;border-radius:50%;margin-right:4px}
</style>
