import {it,expect} from 'vitest'
import {floorPlan} from '../src/officeRoster'
import {walkingStops,walkFrame,walkRoute} from '../src/officeWalk'

function seats(counts:number[],width=1244){
 const desks=counts.flatMap((count,i)=>Array.from({length:count},(_,index)=>({
  id:i+'-'+index,name:'成员',complete:true,current:null,queue:[],waiting:[],
  profile:{active:true,role:'member',teams:[{id:String(i),name:'部门',role:'member'}]}
 })))
 const plan=floorPlan(desks,'',{width,height:758})
 const stops=walkingStops(plan)
 return {plan,stops,at:(id:string)=>stops.get(id)!.spot}
}

it('跨部门沿共享通道前往对方的工位，递出文件后原路空手返回',()=>{
 const {at}=seats([6,1])
 const a=at('0-4'),b=at('1-0')
 const path=walkRoute(a,b)
 expect(path).toEqual([a.seat,{x:a.seat.x,y:a.lane},{x:b.seat.x,y:a.lane},b.seat])
 expect(walkFrame(path,0,2000)).toMatchObject({...a.seat,hand:0})
 expect(walkFrame(path,2300,2000)).toMatchObject({...b.seat,walking:false})
 expect(walkFrame(path,2620,2000)).toMatchObject({hand:1,reach:1,walking:false})
 expect(walkFrame(path,3200,2000)).toMatchObject({returning:true,hand:1,reach:0})
 expect(walkFrame(path,4850,2000)).toMatchObject({...a.seat,done:true,walking:false})
})
it('同排直接经过桌前，跨排从靠近的侧边通行',()=>{
 const {at}=seats([6])
 const a=at('0-0'),b=at('0-2'),c=at('0-3')
 expect(walkRoute(a,b).map(p=>p.y)).toEqual([a.seat.y,a.lane,b.lane,b.seat.y])
 expect(walkRoute(a,c).some(p=>p.x===a.left)).toBe(true)
 expect(walkRoute(b,at('0-5')).some(p=>p.x===b.right)).toBe(true)
})
it('跨楼层排布的中间部门也走统一侧通道，避开沿途办公桌',()=>{
 const {at}=seats(Array(16).fill(2))
 const a=at('1-1'),b=at('8-1')
 expect(a.front).not.toBe(b.front)
 expect(a.left).toBeGreaterThan(a.spine)
 expect(b.left).toBeGreaterThan(a.spine)
 const path=walkRoute(a,b)
 expect(path).toContainEqual({x:a.spine,y:a.front})
 expect(path).toContainEqual({x:a.spine,y:b.front})
})
it('手机、横屏和多部门下的任意两席可双向到达，路线平直、坐标有效且不越出场景',()=>{
 for(const width of [276,585,1030,1540]){
  const {stops,plan}=seats([6,1,4,2],width)
  for(const {spot:a} of stops.values())for(const {spot:b} of stops.values()){
   if(a===b)continue
   const path=walkRoute(a,b)
   expect(path.every(({x,y},i)=>x>0&&x<width&&y>plan.panorama&&y<plan.height&&
    (!i||(path[i-1].x===x)!==(path[i-1].y===y)))).toBe(true)
   expect(path.at(-1)).toEqual(b.seat)
   const out=walkFrame(path,620,2000),back=walkFrame(path,4230,2000)
   expect(back.x).toBeCloseTo(out.x)
   expect(back.y).toBeCloseTo(out.y)
  }
 }
})
