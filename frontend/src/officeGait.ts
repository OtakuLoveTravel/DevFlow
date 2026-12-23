import {figureScale} from './officeRoster'
import type {Point,WalkSeat} from './officeWalk'

export type Journey={id:string;path:Point[];origin:WalkSeat;target:WalkSeat}
const strideLength=69
const stepMs=324
const clamp=(v:number,min=0,max=1)=>Math.max(min,Math.min(max,v))
const smooth=(v:number)=>clamp(v)**2*(3-2*clamp(v))
const mix=(a:number,b:number,t:number)=>a+(b-a)*t
const lerp=(a:Point,b:Point,t:number)=>({x:mix(a.x,b.x,t),y:mix(a.y,b.y,t)})
const distance=(a:Point,b:Point)=>Math.hypot(a.x-b.x,(a.y-b.y)*1.55)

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
 const count=Math.max(1,Math.round(length/(figureScale*strideLength)))
 function point(u:number){
  const d=clamp(u/count)*length
  const i=lens.findIndex(s=>s>=d)
  return i<=0?path[0]:lerp(path[i-1],path[i],(d-lens[i-1])/(lens[i]-lens[i-1]))
 }
 return {count,point}
}

// 每一脚对应一次着地和一次经过支撑脚。步幅来自整身原画里的前后脚距离。
// 位置和帧序号都由走过的路程决定，过小弯或掉帧时不会原地多走几步。
function strides(path:Point[]){
 const {count,point}=track(path)
 const duration=(count+.5)*stepMs
 // 每半步决定一次朝向，在换脚时转弯。在纵向过道里使用正面和背面的整身动作。
 const poses=Array.from({length:2*count+1},(_,leg)=>{
  const a=point(leg/2-.25),b=point(leg/2+.25)
  const dx=b.x-a.x,dy=b.y-a.y
  const view:WalkView=Math.abs(dy)*1.55>Math.abs(dx)?dy<0?'back':'front':'side'
  return {view,direction:view==='side'?Math.sign(dx)||1:1,step:(leg+3)%4}
 })
 function sample(elapsed:number){
  const t=clamp(elapsed/stepMs,0,count+.5)
  // 起步和收步用半步加减速，中间保持匀速。
  const u=t<.5?t*t:t>count?count-(count+.5-t)**2:t-.25
  // 原画已经画出了抬脚和落地，支撑脚与脚下的影子始终在同一地面上。
  return {position:point(u),...poses[Math.round(u*2)]}
 }
 return {duration,sample}
}

export type WalkView='side'|'front'|'back'
export function makeJourney({origin,target,path}:Journey){
 const away=strides(path)
 const home=strides([...path].reverse())
 const rise=930,hold=1570,lower=890
 const arrived=rise+away.duration,returning=arrived+hold,seating=returning+home.duration
 const duration=seating+lower
 function sample(time:number){
  const t=clamp(time,0,duration)
  const outbound=t<returning
  const stride=outbound?away.sample(t-rise):home.sample(t-returning)
  const chairTime=Math.min(t,duration-t)
  const stand=smooth((chairTime-185)/595)
  const position=lerp(origin.chair,stride.position,stand)
  const exchange=t-arrived
  const received=exchange>=860
  const reach=smooth((exchange-100)/510)*(1-smooth((exchange-960)/370))
  const take=smooth((exchange-130)/500)*(1-smooth((exchange-960)/560))
  const walking=t>=rise&&t<arrived||t>=returning&&t<seating
  const view:WalkView=walking?stride.view:'side'
  const direction=walking?stride.direction*origin.direction:
   t>=arrived&&t<returning?target.direction*origin.direction:1
  const carrying=t>=145&&!received
  const seated=chairTime<295
  let cell:number
  if(walking)cell=(outbound?8:12)+stride.step
  else if(seated)cell=carrying?4:0
  else if(chairTime<560)cell=carrying?5:18
  else if(carrying)cell=exchange>325?7:6
  else cell=exchange<1100?16:17
  const dx=(position.x-origin.chair.x)*origin.direction/figureScale
  const dy=(position.y-origin.chair.y)/figureScale
  return {dx,dy,cell,view,direction,stand,seated,walking,carrying,reach,take,received,done:t===duration}
 }
 return {duration,arrived,returning,seating,rise,sample}
}

export type BodyFrame=ReturnType<ReturnType<typeof makeJourney>['sample']>
