import {figureScale,plateHeight,type floorPlan} from './officeRoster'
import type {OfficeDesk} from './office'

export type Point={x:number;y:number}
export type WalkSeat={seat:Point;chair:Point;lane:number;left:number;right:number;front:number;spine:number;width:number;room:number;direction:number}

// 角色从椅子外侧出发，沿本排桌前行走。不同排借用两侧过道，不穿过中间的桌子。
export function walkingStops<D extends OfficeDesk>(plan:ReturnType<typeof floorPlan<D>>){
 const stops=new Map<string,{spot:WalkSeat;size:number;desk:D}>()
 // 在边缘给马尾、兜帽和迈步的鞋跟留出空间。
 const spine=80
 for(const [i,room] of plan.rooms.entries()){
  const front=room.y+room.height-24
  const left=Math.max(spine,room.x+room.decor)
  const right=Math.min(plan.width-spine,room.x+room.width-room.decor)
  for(const {cx,cy,mirrored,size,desk,row} of room.seats){
   const direction=mirrored?-1:1
   const chair={x:cx-direction*64*figureScale,y:cy-plateHeight/2+99*figureScale}
   // 收脚后重心移到脚背上方，起立时先向桌前迈出一步。
   const x=Math.max(spine,Math.min(plan.width-spine,chair.x+direction*8*figureScale))
   const lane=front-(room.rows.length-1-row)*plan.pitch
   const seat={x,y:Math.min(lane-8,chair.y+5)}
   const spot={seat,chair,direction,lane,front,left,right,spine,width:plan.width,room:i}
   stops.set(desk.id,{desk,size,spot})
  }
 }
 return stops
}

// 送件人停在接收人桌前的另一侧，两人相向伸手。
export function receivingSide(b:WalkSeat):WalkSeat{
 const ideal=b.chair.x+b.direction*177*figureScale
 const x=Math.max(b.spine,Math.min(b.width-b.spine,ideal))
 const y=Math.min(b.lane-3,b.chair.y+21+Math.abs(ideal-x))
 return {...b,seat:{x,y},direction:-b.direction}
}

export function inboxStop(origin:WalkSeat,panorama:number):WalkSeat{
 // 窄屏的窗台低于角色身高，收件时在窗台前站定，给头顶和伸出的文件夹留空间。
 const x=origin.width-115,y=Math.max(212,panorama+55)
 return {...origin,room:-1,direction:1,seat:{x,y},front:y+18,lane:y+18,right:x,left:x}
}

export function walkRoute(a:WalkSeat,b:WalkSeat){
 const path=[a.seat,{x:a.seat.x,y:a.lane}]
 const turn=(x:number,y:number)=>{
  const prev=path.at(-1)!
  if(prev.x!==x||prev.y!==y)path.push({x,y})
 }
 if(a.lane!==b.lane){
  if(a.room===b.room){
   const detour=(x:number)=>Math.abs(a.seat.x-x)+Math.abs(b.seat.x-x)
   const via=detour(a.left)<detour(a.right)?a.left:a.right
   turn(via,a.lane)
   turn(via,b.lane)
  }else{
   // 同一排的部门共用横向通道。只有跨排的部门需要走到楼层左侧。
   const side=(s:WalkSeat,target:WalkSeat)=>s.front===target.front&&s.right<=target.left?s.right:s.left
   if(a.lane!==a.front){turn(side(a,b),a.lane);turn(side(a,b),a.front)}
   if(a.front!==b.front){
    const edge=a.spine
    turn(edge,a.front)
    turn(edge,b.front)
   }
   if(b.lane!==b.front){turn(side(b,a),b.front);turn(side(b,a),b.lane)}
  }
 }
 turn(b.seat.x,b.lane)
 turn(b.seat.x,b.seat.y)
 return path
}
