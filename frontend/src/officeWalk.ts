import {figureScale,plateHeight,type floorPlan} from './officeRoster'
import type {OfficeDesk} from './office'

export type Point={x:number;y:number}
export type WalkSeat={seat:Point;chair:Point;lane:number;left:number;right:number;front:number;spine:number;room:number;direction:number}

// 角色从椅子外侧出发，沿本排桌前行走。不同排借用两侧过道，不穿过中间的桌子。
export function walkingStops<D extends OfficeDesk>(plan:ReturnType<typeof floorPlan<D>>){
 const stops=new Map<string,{spot:WalkSeat;size:number;desk:D}>()
 const spine=58
 for(const [i,room] of plan.rooms.entries()){
  const front=room.y+room.height-24
  const left=Math.max(spine,room.x+room.decor)
  const right=Math.min(plan.width-spine,room.x+room.width-room.decor)
  for(const {cx,cy,mirrored,size,desk,row} of room.seats){
   const direction=mirrored?-1:1
   const chair={x:cx-direction*64*figureScale,y:cy-plateHeight/2+99*figureScale}
   const x=Math.max(spine,Math.min(plan.width-spine,cx-direction*size*.34))
   const lane=front-(room.rows.length-1-row)*plan.pitch
   const seat={x,y:Math.min(lane-8,chair.y+5)}
   const spot={seat,chair,direction,lane,front,left,right,spine,room:i}
   stops.set(desk.id,{desk,size,spot})
  }
 }
 return stops
}

// 送件人停在接收人桌前的另一侧，两人相向伸手。
export function receivingSide(b:WalkSeat):WalkSeat{
 return {...b,seat:{x:b.chair.x+b.direction*139*figureScale,y:Math.min(b.lane-3,b.chair.y+30)},direction:-b.direction}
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
