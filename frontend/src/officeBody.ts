import type {BodyFrame} from './officeGait'
import type {Point} from './officeWalk'

const point=(x:number,y:number)=>({x,y})
const mix=(a:number,b:number,t:number)=>a+(b-a)*t
function between(a:Point,b:Point,t:number){
 return point(mix(a.x,b.x,t),mix(a.y,b.y,t))
}
const angle=(a:Point,b:Point)=>Math.atan2(a.x-b.x,b.y-a.y)*180/Math.PI
function bone(a:Point,b:Point){
 return {transform:'translate('+a.x+' '+a.y+') rotate('+angle(a,b)+')',length:Math.hypot(a.x-b.x,a.y-b.y)}
}

// 关节都以工位为单位。腿先确定落脚点再弯膝，肘关节连接肩和手，衣物沿骨段旋转。
export function bodyPose(pose:string,frame?:BodyFrame){
 const standing=frame?.stand??0,release=frame?.release??0
 const lean=frame?.lean??0,extend=frame?.reach??0,swing=frame?.swing??0
 const yaw=frame?.angle??Math.PI*.26
 const turn=Math.acos(Math.cos(yaw))*180/Math.PI
 const front=turn<24,back=turn>132,profile=turn>=68&&!back
 const direction=front||back||Math.sin(yaw)>=0?1:-1
 const forward=Math.abs(Math.sin(yaw)),across=Math.cos(yaw)
 const hipY=155-23*standing-(frame?.bob??0)
 const shoulderX=86+lean*9+extend*8
 const shoulderY=117+hipY-155+lean*3
 const step=(side:number)=>{
  const foot=frame?.feet[direction*side===1?1:0]
  const far=side<0
  const hip=point(86-side*12*across,hipY+side*3)
  const seated=far?point(143,194):point(127,205)
  const planted=point(86+(foot?.x??0)*direction,210+(foot?.y??0)-(foot?.lift??0))
  const ankle=between(seated,planted,Math.min(1,release*.74+standing*.26))
  const mid=between(hip,ankle,.5)
  const d=Math.hypot(ankle.x-hip.x,ankle.y-hip.y)
  const bend=Math.sqrt(Math.max(0,44*44-d*d*.25))
  const knee=between(far?point(143,161):point(130,166),
    point(mid.x+forward*bend,mid.y+across*bend*.5),Math.max(standing,release*.46))
  return {hip,knee,ankle,thigh:bone(hip,knee),calf:bone(knee,ankle),sole:foot?.roll??0}
 }
 const arm=(near:boolean)=>{
  const side=near?1:-1
  const shoulder=point(shoulderX-side*33*across,shoulderY+side*4*forward)
  const reading=pose==='review'&&near,rest=pose==='blocked'&&near
  const hand=near?(reading?point(154,119):rest?point(113,110):point(157,137)):point(140,123)
  const elbow=near?(rest?point(80,149):point(97,148)):point(120,130)
  const holding=near&&!!frame&&(frame.carrying||extend>0)
  const walkingWrist=point(shoulder.x+forward*(side*swing*31+6)-side*5*across,
    shoulder.y+71-Math.abs(swing)*8+side*across*swing*11)
  const grip=back?point(shoulder.x+5,hipY+8):
   point(mix(94+forward*10,151,extend),mix(hipY+2,hipY-12,extend))
  const wrist=between(hand,holding?grip:walkingWrist,release)
  const midpoint=between(shoulder,wrist,.52)
  const walkingElbow=point(midpoint.x-(holding?19:10)*forward,midpoint.y+(holding?14:4))
  return {shoulder,elbow:between(elbow,walkingElbow,release),wrist,holding,near}
 }
 return {
  direction,front,back,profile,hipY,shoulderX,lean,extend,
  kit:back?3:front?0:profile?2:1,
  feet:[step(-1),step(1)],arms:[arm(false),arm(true)],
  transform:'translate('+(86+(frame?.dx??0))+' '+(frame?.dy??0)+') scale('+direction+' 1) translate(-86 0)',
  upper:'rotate('+(lean*10+extend*6+swing*1.5)+' 86 '+hipY+') translate(0 '+(hipY-155)+')'
 }
}
export function sleeve(from:Point,to:Point,lower=false){
 const {transform,length}=bone(from,to)
 return {transform,length:length+(lower?13:24)}
}
