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

// 坐标相对出发座位，先侧移至桌右，再沿横向通道前往目标桌侧。
export function deliveryFrame(dx:number,dy:number,progress:number){
 const path=[{x:0,y:0},{x:48,y:0},{x:48,y:70},{x:dx+48,y:70},{x:dx+48,y:dy}]
 const outbound=progress<.5
 const fraction=Math.min(1,Math.max(0,((outbound?progress:1-progress)-.07)/.35))
 return {
  ...pathPoint(path,fraction),
  walking:fraction>0&&fraction<1,
  carrying:progress<.5,
  receiving:fraction===1
 }
}

// 工牌含选中框覆盖 y=222..282、468..528。头发最高 92，步幅上浮 9，
// 手中文件距中心最远 41。过排只走两处竖向开口，横向通道留足头顶间距。
const aisleY=390
function gap(x:number,direction:number){
 return x===171?331:x===909?749:540+direction*160
}
function aislePath(origin:number[],target:number[]){
 const [x,y]=origin,[a,b]=target,side=a>x?1:-1
 const path=[{x,y}]
 if(y===b&&Math.abs(x-a)<=450){
  return [...path,{x:x+side*118,y},{x:a-side*78,y:b-(b===410?18:34)}]
 }
 const out=y===164?gap(x,side):y===aisleY?x:x+side*118
 const entry=b===164?gap(a,-side):b===aisleY?a:a-side*116
 if(y===164)path.push({x:out,y})
 path.push({x:out,y:aisleY})
 // 绕到下排桌前经过，避开坐在桌后的人。逆向交接错开通道。
 const direction=entry>out?1:-1
 for(const desk of direction>0?[365,715]:[715,365]){
  if((desk-out)*direction>0&&(entry-desk)*direction>0){
   const lane=direction>0?456:422
   path.push({x:desk-direction*Math.min(64,Math.abs(desk-out)),y:lane},
    {x:desk+direction*Math.min(64,Math.abs(entry-desk)),y:lane})
  }
 }
 path.push({x:entry,y:aisleY})
 if(b===aisleY)return path
 if(b===164)path.push({x:entry,y:b})
 const approach=b===164&&entry>a?-1:side
 path.push({x:a-approach*78,y:b-(b===410?18:34)})
 return path
}

export function roomFrame(origin:number[],target:number[],progress:number){
 const [a,b]=target
 const path=aislePath(origin,target)
 const side=path[path.length-1].x<a?1:-1
 const move=progress<.43?progress/.43:progress>.59?(1-progress)/.41:1
 const p=pathPoint(path,Math.max(0,move))
 const f=Math.max(0,Math.min(1,(progress-.43)/.14)),put=Math.max(0,Math.min(1,(progress-.57)/.1))
 const reach=a-side*33
 const bob=6*Math.min(1,move*8)+(move<1?Math.abs(Math.sin(progress*84))*3:0)
 return {x:p.x,y:p.y-bob,walking:move<1,hand:progress>=.43&&progress<.67,reach,
  paperX:(p.x+side*24)*(1-f)+reach*f+(a-34-reach)*put,
  paperY:(p.y-bob-21)*(1-f)+(b-29)*f+30*put-Math.sin(Math.PI*f)*5}
}

export function tripFrame(seats:number[][],from:number,to:number,t:number){
 const home=Math.floor(from/5),dest=Math.floor(to/5)
 const a=seats[from%5],b=seats[to%5]
 if(home===dest)return {...roomFrame(a,b,t),room:home,paperRoom:home}
 if(t<.21||t>.8){
  const f=t<.21?t/.21:(1-t)/.2
  const p=pathPoint(aislePath(a,[1036,aisleY]),f)
  return {...p,walking:true,hand:false,reach:0,room:home,paperRoom:t<.21?home:dest,
   paperX:t<.21?p.x+24:b[0]-34,paperY:t<.21?p.y-20:b[1]+1}
 }
 const phase=t<.43?(t-.21)*.43/.22:t>.59?.59+(t-.59)*.41/.21:t
 return {...roomFrame([44,aisleY],b,phase),room:dest,paperRoom:dest}
}
