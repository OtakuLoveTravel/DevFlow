import {it,expect} from 'vitest'
import {floorPlan,figureScale} from '../src/officeRoster'
import {walkingStops,receivingSide,walkRoute,inboxStop} from '../src/officeWalk'

import {makeJourney} from '../src/officeGait'
import {bodyPose} from '../src/officeBody'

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
 const a=at('0-4'),b=receivingSide(at('1-0'))
 const path=walkRoute(a,b)
 expect(path).toEqual([a.seat,{x:a.seat.x,y:a.lane},{x:b.seat.x,y:a.lane},b.seat])
 const tour=makeJourney({id:'deliver',origin:a,target:b,path})
 const {sample,arrived,returning,seating,duration}=tour
 expect(sample(0)).toMatchObject({dx:expect.closeTo(0),dy:expect.closeTo(0),stand:0,carrying:false,seated:true})
 expect(sample(tour.rise)).toMatchObject({stand:1,carrying:true,received:false})
 expect(sample(arrived)).toMatchObject({carrying:true,reach:0,stand:1,take:0})
 expect(a.chair.x+sample(arrived).dx*a.direction*figureScale).toBeCloseTo(b.seat.x)
 expect(a.chair.y+sample(arrived).dy*figureScale).toBeCloseTo(b.seat.y)
 expect(sample(arrived+750)).toMatchObject({take:1,reach:1,received:false,carrying:true})
 expect(sample(arrived+960)).toMatchObject({take:1,reach:1,received:true,carrying:false})
 expect(sample(returning)).toMatchObject({take:0,reach:0,carrying:false})
 expect(sample(seating)).toMatchObject({stand:1,carrying:false})
 expect(sample(duration)).toMatchObject({dx:expect.closeTo(0),dy:expect.closeTo(0),stand:0,seated:true,done:true})
 expect(bodyPose('typing',sample(duration)).transform).toEqual(bodyPose('typing').transform)
 expect(bodyPose('typing',sample(duration)).cell).toBe(0)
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
   const target=receivingSide(b)
   expect(target.seat.x).toBeGreaterThanOrEqual(target.spine)
   expect(target.seat.x).toBeLessThanOrEqual(width-target.spine)
   const path=walkRoute(a,target)
   expect(path.every(({x,y},i)=>x>0&&x<width&&y>plan.panorama&&y<plan.height&&
    (!i||(path[i-1].x===x)!==(path[i-1].y===y)))).toBe(true)
   expect(path.at(-1)).toEqual(target.seat)
   const trip=makeJourney({id:'round-trip',origin:a,target,path})
   const out=trip.sample(trip.rise+620),back=trip.sample(trip.seating-620)
   expect(back.dx).toBeCloseTo(out.dx)
   expect(back.dy).toBeCloseTo(out.dy)
  }
 }
})
it('窄屏送往公共收件位时，人物和举起的文件留在画面内',()=>{
 for(const width of [252,276,390,1024]){
  const {plan,at}=seats([6,1],width)
  const origin=at('0-4'),target=inboxStop(origin,plan.panorama)
  expect(target.seat.y).toBeGreaterThan(250*figureScale)
  expect(width-target.seat.x).toBeGreaterThan(135*figureScale)
  expect(walkRoute(origin,target).at(-1)).toEqual(target.seat)
 }
})
