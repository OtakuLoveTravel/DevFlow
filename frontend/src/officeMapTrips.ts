import {computed,onMounted,onUnmounted,ref,watch,type Ref} from 'vue'
import type {OfficeDesk,OfficeHandoff} from './office'
import {deliveryQueue} from './officeMotion'
import {walkRoute,type WalkSeat} from './officeWalk'

function locate(button:HTMLElement,root:HTMLElement,scale:number,hall:number):WalkSeat {
 const bounds=root.getBoundingClientRect()
 function rect(el:HTMLElement){
  const b=el.getBoundingClientRect()
  return {x:(b.left-bounds.left)/scale,y:(b.top-bounds.top)/scale,w:b.width/scale,h:b.height/scale}
 }
 const room=button.closest<HTMLElement>('.room')!
 const r=rect(room),station=rect(button),pod=rect(button.closest<HTMLElement>('.pod')!)
 const top=room.classList.contains('reverse')
 const x=station.x+station.w/2,side=x<pod.x+pod.w/2?-1:1
 const upper=station.y+station.h/2<pod.y+pod.h/2-25||top&&pod.h<250
 const corridor=top?r.y-hall/2:r.y+r.h+hall/2
 return {
  seat:{x:x+side*51,y:station.y+71},
  aisle:{x:side<0?pod.x-25:pod.x+pod.w+25,y:upper?pod.y-10:pod.y+pod.h+36},
  door:{x:r.x+r.w/2,y:top?r.y+48:r.y+r.h-10},
  hall:Math.round(corridor),room:room.offsetTop*100000+room.offsetLeft
 }
}

type Trip={event:OfficeHandoff;path:{x:number;y:number}[];direction:number;arrived:boolean}
export function useMapTrips(props:{rows:OfficeDesk[];handoffs?:OfficeHandoff[];authorized?:OfficeHandoff[]},
 root:Ref<HTMLElement|undefined>,scale:Ref<number>,plan:Ref<{hall:number;spine:number;width:number;height:number}>){
 const queue=deliveryQueue(),trips=ref<Trip[]>([]),reduced=ref(false)
 const ids=computed(()=>new Set(props.rows.map(d=>d.id)))
 const visible=computed(()=>(props.authorized??[]).filter(e=>e.recorded!==false&&e.from_id!==e.to_id&&ids.value.has(e.from_id)&&ids.value.has(e.to_id)))
 const latest=computed(()=>visible.value.at(-1))
 function start(event:OfficeHandoff){
  const el=root.value
  if(!el||!scale.value||reduced.value)return
  const stations=Array.from(el.querySelectorAll<HTMLElement>('.station'))
  const from=stations.find(s=>s.dataset.uid===event.from_id),to=stations.find(s=>s.dataset.uid===event.to_id)
  if(!from||!to)return
  const seat=(b:HTMLElement)=>locate(b,el,scale.value,plan.value.hall)
  const destination=seat(to)
  const path=walkRoute(seat(from),destination,plan.value.spine)
  trips.value.push({event,path,direction:destination.aisle.x<destination.seat.x?1:-1,arrived:false})
 }
 function drain(){
  for(const e of queue.takeFree(trips.value.map(t=>t.event)))start(e)
 }
 function finish(id:string){
  trips.value=trips.value.filter(t=>t.event.id!==id)
  drain()
 }
 let lastLayout=''
 function sync(){
  const layout=JSON.stringify(props.rows.map(d=>[d.id,d.profile?.position,d.profile?.role,d.profile?.teams.map(t=>[t.id,t.role])]))
  if(layout!==lastLayout){trips.value=[];lastLayout=layout}
  const allowed=new Set(visible.value.map(e=>e.id))
  queue.sync(props.rows,props.handoffs??[],allowed)
  trips.value=trips.value.filter(t=>allowed.has(t.event.id))
  if(reduced.value){queue.clear();trips.value=[]}
  else drain()
 }
 let media:MediaQueryList
 function motion(){reduced.value=media.matches;sync()}
 onMounted(()=>{media=window.matchMedia('(prefers-reduced-motion: reduce)');media.addEventListener('change',motion);motion()})
 onUnmounted(()=>media?.removeEventListener('change',motion))
 watch([()=>props.handoffs,visible],sync,{flush:'post'})
 // 改变窗宽可能把横排的房间重新排成纵列。按新门口和工位重新定位正在播放的交接。
 watch(plan,(current,previous)=>{
  if(!trips.value.length||current.width===previous.width&&current.height===previous.height)return
  const active=trips.value
  trips.value=[]
  for(const trip of active)start(trip.event)
 },{flush:'post'})
 return {trips,finish,latest,reduced,replay:()=>{if(latest.value&&!trips.value.length)start(latest.value)}}
}
