import type {OfficeDesk, OfficeHandoff} from './office'

export function deskState(desk:OfficeDesk):'waiting'|'review'|'typing'|'ready'|'idle'|'unknown'{
 const task=desk.current
 const current=task?.sessions?.filter(s=>s.current)??[]
 if(current.length&&!current.some(s=>s.state==='running'))return current.some(s=>s.state==='unknown')?'unknown':'waiting'
 if(task?.blocked)return 'waiting'
 if(task?.role==='review')return 'review'
 if(task?.status==='in_progress')return 'typing'
 if(!task&&desk.waiting.some(i=>i.transfer))return 'waiting'
 if(task||desk.queue.length)return 'ready'
 if(desk.waiting.some(t=>t.role==='review'&&!t.blocked))return 'review'
 if(desk.waiting.length)return 'waiting'
 return desk.complete?'idle':'unknown'
}

// 有共同参与人的交接按序播放，其余交接可以同时开始。
export function deliveryQueue(){
 const seen=new Set<string>()
 let pending:OfficeHandoff[]=[]
 return {
  sync(desks:OfficeDesk[],events:OfficeHandoff[],allowed?:Set<string>,trip?:OfficeHandoff){
   const ids=new Set(desks.map(d=>d.id))
   for(const event of events){
    if(seen.has(event.id))continue
    seen.add(event.id)
    pending.push(event)
   }
   const valid=(e:OfficeHandoff)=>(!allowed||allowed.has(e.id))&&ids.has(e.from_id)&&(ids.has(e.to_id)||e.to_id==='@inbox')&&e.from_id!==e.to_id
   pending=pending.filter(valid)
   return !trip||valid(trip)
  },
  takeFree(active:OfficeHandoff[]){
   const reserved=new Set(active.flatMap(e=>[e.from_id,e.to_id]))
   const batch:OfficeHandoff[]=[]
   pending=pending.filter(e=>{
    const busy=reserved.has(e.from_id)||reserved.has(e.to_id)
    reserved.add(e.from_id)
    reserved.add(e.to_id)
    if(!busy)batch.push(e)
    return busy
   })
   return batch
  },
  next:()=>pending.shift(),
  clear(){pending=[]}
 }
}

type Point={x:number;y:number}
const distance=(a:Point,b:Point)=>Math.hypot(b.x-a.x,b.y-a.y)
export function pathPoint(path:Point[],fraction:number){
 let left=path.slice(1).reduce((sum,p,i)=>sum+distance(path[i],p),0)*fraction
 for(let i=1;i<path.length;i++){
  const a=path[i-1], b=path[i], length=distance(a,b)
  if(length && left<=length){
   return {x:a.x+(b.x-a.x)*left/length,y:a.y+(b.y-a.y)*left/length}
  }
  left-=length
 }
 return path[path.length-1]
}
