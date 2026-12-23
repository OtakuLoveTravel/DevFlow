import {computed,onMounted,onUnmounted,ref,shallowRef,watch} from 'vue'
import type {OfficeDesk,OfficeHandoff} from './office'
import {deliveryQueue} from './officeMotion'

import {makeJourney,type BodyFrame,type Journey} from './officeGait'

type Trip={event:OfficeHandoff;arrived:boolean;partner:{take:number}}

export function useMapTrips(props:{rows:OfficeDesk[];handoffs?:OfficeHandoff[];authorized?:OfficeHandoff[];replay?:OfficeHandoff;historyMode?:boolean}){
 const queue=deliveryQueue(),trips=ref<Trip[]>([]),reduced=ref(false)
 const visible=computed(()=>{
  const ids=new Set(props.rows.filter(d=>props.historyMode||(!d.leave&&d.profile?.active!==false)).map(d=>d.id))
  return new Set((props.authorized??[]).filter(e=>e.recorded!==false&&e.from_id!==e.to_id&&ids.has(e.from_id)&&
   (ids.has(e.to_id)||e.to_id==='@inbox')).map(e=>e.id))
 })
 function drain(){
  for(const event of queue.takeFree(trips.value.map(t=>t.event)))trips.value.push({event,arrived:false,partner:{take:0}})
 }
 function finish(id:string){
  trips.value=trips.value.filter(t=>t.event.id!==id)
  if(!props.historyMode)drain()
 }
 let replaying:string|undefined
 function sync(){
  if(props.historyMode){
   queue.clear()
   const event=props.replay
   if(!event||reduced.value||!visible.value.has(event.id)){
    replaying=undefined
    trips.value=[]
   }else if(replaying!==event.id){
    replaying=event.id
    trips.value=[{event,arrived:false,partner:{take:0}}]
   }
   return
  }
  if(replaying){trips.value=[];replaying=undefined}
  queue.sync(props.rows,props.handoffs??[],visible.value)
  trips.value=trips.value.filter(t=>visible.value.has(t.event.id))
  if(reduced.value){queue.clear();trips.value=[]}
  else drain()
 }
 let media:MediaQueryList
 function motion(){reduced.value=media.matches;sync()}
 onMounted(()=>{media=window.matchMedia('(prefers-reduced-motion: reduce)');media.addEventListener('change',motion);motion()})
 onUnmounted(()=>media?.removeEventListener('change',motion))
 watch([()=>props.handoffs,visible,()=>props.historyMode,()=>props.replay],sync,{flush:'post'})
 return {trips,finish,reduced}
}

// 每次递送只更新出发工位的画格和位置，接收工位只响应伸手、签收两个状态。
export function useJourney(props:{journey?:Journey},emit:(e:'done'|'offer'|'arrived',id:string,take?:number)=>void){
 const frame=shallowRef<BodyFrame>()
 const route=computed(()=>props.journey&&makeJourney(props.journey))
 let token=0
 watch(()=>props.journey?.id,id=>{
  if(token)cancelAnimationFrame(token)
  frame.value=undefined
  if(!id||!route.value)return
  const start=performance.now()
  const initial=route.value.duration
  function animate(now:number){
   const path=route.value
   if(!id||!path)return
   const current=path.sample((now-start)*path.duration/initial)
   if(current.take!==(frame.value?.take??0))emit('offer',id,current.take)
   if(current.received&&!frame.value?.received)emit('arrived',id)
   frame.value=current
   if(current.done)emit('done',id)
   else token=requestAnimationFrame(animate)
  }
  token=requestAnimationFrame(animate)
 },{immediate:true})
 onUnmounted(()=>{if(token)cancelAnimationFrame(token)})
 return frame
}
