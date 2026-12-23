import {expect,it} from 'vitest'
import {h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import OfficeProps from '../src/components/OfficeProps.vue'
import OfficeWorkstation from '../src/components/OfficeWorkstation.vue'
import {bodyPose} from '../src/officeBody'
import {makeJourney} from '../src/officeGait'
import {figureScale,floorPlan} from '../src/officeRoster'
import {receivingSide,walkingStops,walkRoute} from '../src/officeWalk'

const desks=Array.from({length:7},(_,index)=>({
 id:String(index),name:'测试',complete:true,current:null,waiting:[],queue:[],
 profile:{active:true,role:'member',teams:[{id:index===6?'qa':'dev',name:'小组',role:'member'}]}
}))
function journey(first:number,last:number){
 const stops=walkingStops(floorPlan(desks,'',{width:1262,height:804}))
 const origin=stops.get(String(first))!.spot,target=receivingSide(stops.get(String(last))!.spot)
 return makeJourney({origin,target,path:walkRoute(origin,target),id:'demo'})
}


it('八个角色的工位、在途、回座状态各有完整的整身画格，坐姿能回到原位',()=>{
 const {sample,rise,arrived,returning,seating,duration}=journey(4,6)
 const cells=[0,145,350,590,rise+20,arrived+400,arrived+900,arrived+1210,returning+100,seating+430,duration]
 for(let look=0;look<8;look++){
  const pose=(time:number)=>bodyPose('typing',sample(time),0,false,0,look)
  expect(cells.map(t=>pose(t).cell)).toEqual([0,4,5,6,11,7,16,17,15,18,0])
  expect(pose(duration)).toEqual(pose(0))
  const waiting=bodyPose('waiting',undefined,0,false,0,look)
  expect(waiting.cell).toBe(19)
  expect(waiting.tile.seat).toBe(look===0||look>=2&&look<=4?0:1)
  const work=bodyPose('typing',undefined,0,false,0,look)
  const read=bodyPose('review',undefined,0,false,0,look)
  expect(read.cell).toBe(3)
  expect(read.tile.bounds.y).toBe(work.tile.bounds.y)
  const tap=bodyPose('typing',undefined,0,false,1,look)
  expect(work.tile.seat).toBe(waiting.tile.seat)
  expect(tap.tile.bounds.viewBox).not.toBe(work.tile.bounds.viewBox)
  expect(tap.tile.bounds).toMatchObject({x:work.tile.bounds.x,y:work.tile.bounds.y,width:work.tile.bounds.width})
 }
})

it('柜门和屏幕都朝向座椅，键盘正对屏幕中心',async()=>{
 const svg=await renderToString(h(OfficeProps))
 const planes=new Map([...svg.matchAll(/id="df-([\w-]+)" transform="matrix\(([^)]+)\)"/g)]
  .map(([,name,matrix])=>[name,matrix.split(' ').map(Number)] as const))
 const [a,b,c,d,kx,ky]=planes.get('keyboard')!
 // 横排沿桌面长边，人物朝斜上方。整组镜像只反转水平方向。
 expect(b).toBeGreaterThan(0)
 expect(c).toBeLessThan(0)
 for(const face of ['drawer-front','monitor-face']){
  expect(planes.get(face)!.slice(0,4)).toEqual([a,b,0,1])
 }
 const [u,v,w,z,x,y]=planes.get('monitor-base')!
 const dx=x+18*u+8*w-(kx+34*a+17.5*c)
 const dy=y+18*v+8*z-(ky+34*b+17.5*d)
 expect(dx).toBeGreaterThan(0)
 expect(dy).toBeLessThan(0)
 expect(dy).toBeCloseTo(dx*d/c,1)
})

async function keyboardPlane(){
 const svg=await renderToString(h(OfficeProps))
 const keyboard=svg.match(/id="df-keyboard" transform="matrix\(([^)]+)\)"[^>]*>\s*<rect width="(\d+)" height="(\d+)"/)!
 const [a,b,c,d,tx,ty]=keyboard[1].split(' ').map(Number)
 const det=a*d-b*c
 return {width:Number(keyboard[2]),height:Number(keyboard[3]),project(x:number,y:number){
  return [(d*(x-tx)-c*(y-ty))/det,(a*(y-ty)-b*(x-tx))/det]
 }}
}

it('工位左右翻转后，鼠标始终在使用者右手侧，且与键区分开',async()=>{
 const {width,height,project}=await keyboardPlane()
 for(const mirror of [false,true]){
  const html=await renderToString(h(OfficeWorkstation,{look:7,pose:'typing',mirror,variant:2}))
  const mice=[...html.matchAll(/href="#df-mouse" x="([^"]+)" y="([^"]+)"/g)]
  expect(mice).toHaveLength(1)
  const [column,row]=project(Number(mice[0][1]),Number(mice[0][2]))
  expect(mirror?-column:column-width).toBeGreaterThan(7)
  expect(row).toBeGreaterThan(0)
  expect(row).toBeLessThan(height)
 }
})

it('斜后方坐姿按下和抬手时，两手指尖都在键区内',async()=>{
 const {width,height,project}=await keyboardPlane()
 // 在原画单格中采样近侧和远侧的指尖，反投影到键盘局部坐标，排除键盘外框。
 const contacts=[
  [[222,204,253,220],[222,200,253,220]], [[229,189,250,194],[229,166,250,196]],
  [[222,200,253,216],[222,195,253,216]], [[222,196,253,210],[222,191,253,211]],
  [[222,194,253,212],[222,193,253,212]], [[229,173,250,190],[229,162,250,193]],
  [[229,174,250,191],[229,171,250,193]], [[229,177,250,194],[229,189,250,196]]
 ]
 for(const [look,phases] of contacts.entries())for(const [key,[lx,ly,rx,ry]] of phases.entries()){
  const tile=bodyPose('typing',undefined,0,false,key,look).tile.bounds
  const scale=tile.width/(1254/4)
  for(const [u,v] of [[lx,ly],[rx,ry]]){
   const [column,row]=project(tile.x+u*scale,tile.y+v*scale)
   expect(column).toBeGreaterThan(2)
   expect(column).toBeLessThan(width-2)
   expect(row).toBeGreaterThan(2)
   expect(row).toBeLessThan(height-2)
  }
 }
})

it('只有一份文件，松手后由接收人拿稳，送件人空手站定再返回',()=>{
 const {sample,arrived,returning}=journey(4,6)
 for(const offset of [500,810,859,860,910,1080,1200]){
  const state=sample(arrived+offset)
  const giver=bodyPose('typing',state)
  const receiver=bodyPose('typing',undefined,state.take,state.received)
  expect(giver.folder).toBe(!receiver.folder)
  expect(state.carrying).toBe(giver.folder)
  expect(receiver.cell).toBe(state.received?4:1)
 }
 expect(sample(arrived+1200)).toMatchObject({cell:17,walking:false,received:true})
 expect(sample(returning)).toMatchObject({walking:true,carrying:false})
})

it('镜像和跨排不缩放，行走距离决定迈步节奏，转角没有位置突变',()=>{
 for(const [from,to] of [[4,6],[6,4],[0,5],[3,1]]){
  const {sample,rise,seating}=journey(from,to)
  const cells=new Set<number>()
  let maxSpeed=0,invalid=false
  for(let t=rise;t<seating;t+=16){
   const a=sample(t),b=sample(t+16)
   const body=bodyPose('typing',a)
   const step=figureScale*Math.hypot(a.dx-b.dx,a.dy-b.dy)
   maxSpeed=Math.max(maxSpeed,step)
   if(!/scale\(-?1 1\)/.test(body.transform))invalid=true
   if(!a.walking)continue
   cells.add(a.cell)
   if(body.seated||body.folder!==a.carrying)invalid=true
  }
  expect(invalid).toBe(false)
  expect(maxSpeed).toBeLessThan(4.5)
  expect([...cells].sort((a,b)=>a-b)).toEqual([8,9,10,11,12,13,14,15])
 }
})

it('经过纵向过道时按行进方向转身，空手和抱文件各有左右落脚与经过帧',()=>{
 const tour=journey(4,6)
 for(let look=0;look<8;look++){
  const views=new Map<string,Set<string>>()
  for(let t=tour.rise;t<tour.seating;t+=32){
   const frame=tour.sample(t)
   if(!frame.walking)continue
   const body=bodyPose('typing',frame,0,false,0,look)
   const dir=body.view
   if(dir==='side')continue
   const key=dir+(frame.carrying?'Out':'Home')
   if(!views.has(key))views.set(key,new Set())
   views.get(key)!.add(body.tile.bounds.viewBox)
   const dy=tour.sample(t+1).dy-frame.dy
   if(Math.abs(dy)>.075)expect(dir).toBe(dy>0?'front':'back')
   expect(body.tile.aisle).toBe((dir==='back'?2:0)+([1,5,6,7].includes(look)?1:0))
   expect(body.transform).toContain(' '+frame.dy+') scale(')
  }
  expect(views.get('backOut')?.size).toBe(3)
  expect(views.get('frontHome')?.size).toBe(3)
 }
})
