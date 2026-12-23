import {figureScale} from './officeRoster'
import type {Point,WalkSeat} from './officeWalk'

export type Journey={id:string;path:Point[];origin:WalkSeat;target:WalkSeat}
const halfTurn=Math.PI
const clamp=(v:number,min=0,max=1)=>Math.max(min,Math.min(max,v))
const smooth=(v:number)=>clamp(v)**2*(3-2*clamp(v))
const mix=(a:number,b:number,t:number)=>a+(b-a)*t
const lerp=(a:Point,b:Point,t:number)=>({x:mix(a.x,b.x,t),y:mix(a.y,b.y,t)})
const distance=(a:Point,b:Point)=>Math.hypot(a.x-b.x,(a.y-b.y)*1.55)
const turn=(a:number,b:number,t:number)=>a+Math.atan2(Math.sin(b-a),Math.cos(b-a))*t
const sitAngle=Math.PI*.26

// 在直角处加入小弧线。按地面上的实际距离分配脚印，斜俯视的纵向距离要换算回地面。
function track(points:Point[]){
 const path=[points[0]]
 for(let i=1;i<points.length-1;i++){
  const p=points[i],before=points[i-1],after=points[i+1]
  const a=distance(before,p),b=distance(p,after)
  if(!a||!b)continue
  const r=Math.min(26,a*.42,b*.42)
  const start=lerp(p,before,r/a),end=lerp(p,after,r/b)
  for(let j=0;j<=6;j++){
   const t=j/6
   path.push(lerp(lerp(start,p,t),lerp(p,end,t),t))
  }
 }
 path.push(points.at(-1)!)
 const lens=[0]
 for(let i=1;i<path.length;i++)lens.push(lens[i-1]+distance(path[i-1],path[i]))
 const length=lens.at(-1)!
 const count=Math.max(1,Math.ceil(length/(figureScale*60)))
 function point(u:number){
  const d=clamp(u/count)*length
  const i=lens.findIndex(s=>s>=d)
  return i<=0?path[0]:lerp(path[i-1],path[i],(d-lens[i-1])/(lens[i]-lens[i-1]))
 }
 return {count,point}
}

// 第一步从并脚到迈步，最后一步再收脚。支撑脚在两个落点间保持世界坐标不变。
function strides(path:Point[],base:WalkSeat,startAngle:number,endAngle:number){
 const {count,point}=track(path)
 const stepMs=286
 const duration=(count+1)*stepMs
 const dir=base.direction
 const heading=(u:number)=>{
  const a=point(u-.55),b=point(u+.55)
  const tangent=Math.atan2((b.x-a.x)*dir,(b.y-a.y)*1.55)
  const depart=turn(startAngle,tangent,smooth((u+.22)/.9))
  return turn(depart,endAngle,smooth((u-count+1.05)/1.05))
 }
 const contact=(step:number,side:number)=>{
  const u=clamp(step,0,count)
  const p=point(u),angle=u===0?startAngle:heading(u)
  return {x:p.x-dir*side*12*figureScale*Math.cos(angle),y:p.y+side*5*figureScale*Math.sin(angle)}
 }
 function sample(elapsed:number){
  const step=clamp(elapsed/stepMs,0,count+1)
  const i=Math.min(count,Math.floor(step)),t=step-i
  const u=i===0?t*t*.5:i===count?count-(1-t)**2*.5:step-.5
  const position=point(u)
  const weight=Math.min(1,step,count+1-step)
  const rise=Math.sin(t*halfTurn)
  const foot=(side:number)=>{
   const planted=side===(i%2?1:-1)
   const p=planted?contact(i,side):lerp(contact(i-1,side),contact(i+1,side),smooth(t))
   return {x:(p.x-position.x)*dir/figureScale,y:(p.y-position.y)/figureScale,
    lift:planted?0:rise*13,roll:planted?0:Math.sin(2*t*halfTurn)*13}
  }
  const angle=heading(u)
  return {position,angle,feet:[foot(-1),foot(1)],swing:Math.cos(step*halfTurn)*weight,bob:rise*rise*3*weight}
 }
 return {duration,sample}
}

export function makeJourney({origin,target,path}:Journey){
 const facing=target.direction*origin.direction*Math.PI*.39
 const away=strides(path,origin,sitAngle,facing)
 const home=strides([...path].reverse(),origin,facing,sitAngle)
 const rise=880,hold=1480,lower=880
 const arrived=rise+away.duration,returning=arrived+hold,seating=returning+home.duration
 const duration=seating+lower
 function sample(time:number){
  const elapsed=clamp(time,0,duration)
  const leaving=elapsed<returning
  const stride=leaving?away.sample(elapsed-rise):home.sample(elapsed-returning)
  const chairTime=Math.min(elapsed,duration-elapsed)
  const stand=smooth((chairTime-180)/640)
  const release=smooth(chairTime/380)
  const lean=Math.sin(clamp(chairTime/820)*Math.PI)
  const position=lerp(origin.chair,stride.position,smooth((chairTime-120)/760))
  const dx=(position.x-origin.chair.x)*origin.direction/figureScale
  const dy=(position.y-origin.chair.y)/figureScale
  const exchange=elapsed-arrived
  const hand=smooth((exchange-160)/700)
  const reach=hand*(1-smooth((exchange-930)/440))
  const angle=turn(sitAngle,stride.angle,stand)
  return {dx,dy,angle,stand,lean,release,feet:stride.feet,bob:stride.bob,swing:stride.swing,
   offering:exchange>40&&exchange<1280,received:hand===1,reach,
   carrying:elapsed>130&&hand<1,grip:smooth((elapsed-130)/210),
   seated:chairTime<1,done:elapsed>=duration}
 }
 return {duration,arrived,returning,seating,rise,sample}
}

export type BodyFrame=ReturnType<ReturnType<typeof makeJourney>['sample']>
