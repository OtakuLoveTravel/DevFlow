import {pathPoint} from './officeMotion'

type Point={x:number;y:number}
export type WalkSeat={seat:Point;aisle:Point;door:Point;hall:number;room:number}
export function walkRoute(a:WalkSeat,b:WalkSeat,spine:number){
 function exit(s:WalkSeat){
  // 同室递送沿桌前行走，给靠墙沙发和打印柜留出落脚空间。
  const lane=a.room===b.room&&s.hall>s.door.y?s.door.y-24:s.door.y
  return [s.seat,{x:s.seat.x,y:s.aisle.y},s.aisle,{x:s.aisle.x,y:lane}]
 }
 const path=exit(a)
 if(a.room!==b.room){
  path.push(a.door,{x:a.door.x,y:a.hall})
  if(a.hall!==b.hall)path.push({x:spine/2,y:a.hall},{x:spine/2,y:b.hall})
  path.push({x:b.door.x,y:b.hall},b.door)
 }
 path.push(...exit(b).reverse())
 // 同一桌组走最近的过道，不绕行房门。
 if(a.room===b.room&&a.aisle.y===b.aisle.y)
  return [a.seat,{x:a.seat.x,y:a.aisle.y},{x:b.seat.x,y:b.aisle.y},b.seat]
 return path
}
export function walkFrame(path:Point[],elapsed:number,duration:number){
 const remaining=duration*2+850-elapsed
 const progress=Math.min(1,elapsed/duration,Math.max(0,remaining/duration))
 const at=pathPoint(path,progress)
 const hand=Math.min(1,Math.max(0,(elapsed-duration-100)/520))
 return {...at,hand,walking:progress<1,done:remaining<=0,returning:elapsed>duration+850}
}
