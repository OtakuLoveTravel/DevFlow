import {onMounted,onUnmounted,ref,watch} from 'vue'
import type {BodyFrame,WalkView} from './officeGait'

// 角色图集以 1254 个单位标定。补帧与后侧坐姿使用相同的角色分组。
const unit=1254/4
const gestureRows=[
 // 图号、上缘、下缘、鞋底、松手、站立各自的水平中心
 [0,0,314,311,161,167],
 [1,0,320,318,169,178],
 [0,314,627,623,162,167],
 [0,627,941,935,163,170],
 [0,941,1254,1242,164,175],
 [1,320,630,628,168,176],
 [1,630,941,938,170,176],
 [1,941,1254,1244,160,167]
]
export function gestureSheet(look:number){return gestureRows[look][0]}
function bounds(column:number,top:number,bottom:number,cx:number,sole:number,x:number,y:number,size:number){
 const scale=size/unit
 return {
  x:x-cx*scale,y:y-(sole-top)*scale,width:size,height:(bottom-top)*scale,
  viewBox:[column*unit,top,unit,bottom-top].join(' ')
 }
}
// 同一角色在不同视角的站立高度，以工位的 SVG 单位计。只在建立图集时校准一次。
const standing=[242,245,244,241,244,240,244,242]
type Tile={bounds:ReturnType<typeof bounds>;gestures?:number;aisle?:number;seat?:number}
const characterRows=[0,0,1,2,3,1,2,3]
// 两张斜后方坐姿原画每行一人。按指尖标定一次，按键、抬手、看单、托腮共用位置。
const seatRows=[
 [[0,317,93,198],[317,630,93,201],[630,941,93,203],[941,1254,93,206]],
 [[0,317,99,215],[317,630,99,218],[630,941,99,217],[941,1254,99,215]]
]
const atlas:Tile[][]=gestureRows.map(([sheet,top,bottom,sole,release,center],look)=>
 Array.from({length:20},(_,cell)=>{
  const col=cell%4,row=Math.floor(cell/4)*unit
  if(cell<=4||cell===19){
   const [start,end,x,y]=seatRows[sheet][characterRows[look]]
   const pose=cell===19?3:cell>=3?2:cell===1?1:0
   return {seat:sheet,bounds:bounds(pose,start,end,154,start+313,x,y,222)}
  }
  if(cell>=16){
   const sizeAtRest=standing[look]*unit/[305,310,303,298,297,300,304,301][look]
   const [cx,x,y,size]=[
    [release,86,224,sizeAtRest],
    [center,86,224,sizeAtRest],
    [release-8,96,213,231]
   ][col]
   return {gestures:sheet,bounds:bounds(col,top,bottom,cx,sole,x,y,size)}
  }
  const walking=cell>=8
  const cx=cell===5?143:cell===6?169:cell===7?146:164
  const size=cell===5?239:walking?(look===3?262:256):252
  return {bounds:bounds(col,row,row+unit,cx,row+(walking?306:309),cell===5?96:86,cell===5?213:224,size)}
 })
)
// 纵向行走的四张图集每行六格，前三格抱文件，后三格空手。
// 每行按鞋底与头顶测量，避免不同图集的透明边距改变角色站立高度。
const aisleSheets=[
 {centers:[176,426,659,888,1114,1358],rows:[[0,259,256,253],[259,509,505,244],[509,758,755,243],[758,1024,1015,255]]},
 {centers:[187,420,653,884,1118,1351],rows:[[0,256,253,251],[256,510,507,248],[510,762,759,245],[762,1024,1007,243]]},
 {centers:[168,417,664,895,1136,1376],rows:[[0,255,249,241],[255,513,504,243],[513,767,759,237],[767,1024,1016,240]]},
 {centers:[152,410,667,921,1178,1435],rows:[[0,257,253,251],[257,514,510,249],[514,766,762,245],[766,1024,1017,248]]}
]
const aisleTiles=standing.map((height,look)=>[0,2].map(offset=>{
 const aisle=gestureSheet(look)+offset
 const sheet=aisleSheets[aisle]
 const [top,bottom,sole,pixels]=sheet.rows[characterRows[look]]
 const scale=height/pixels
 return sheet.centers.map((center):Tile=>({aisle,bounds:{
  x:86-100*scale,y:224-(sole-top)*scale,width:200*scale,height:(bottom-top)*scale,
  viewBox:[center-100,top,200,bottom-top].join(' ')
 }}))
}))
function tileFor(look:number,cell:number,view:WalkView){
 if(view==='side')return atlas[look][cell]
 const column=(cell<12?0:3)+[0,1,2,1][cell%4]
 return aisleTiles[look][view==='front'?0:1][column]
}

export function bodyPose(pose:string,frame?:BodyFrame,take=0,received=false,key=0,look=0){
 const idle=['idle','waiting','blocked'].includes(pose)
 let cell=pose==='review'?3:pose==='typing'?key:idle?19:0
 if(take>0)cell=received?4:1
 if(frame)cell=frame.cell
 const {dx=0,dy=0,direction=1,view='side'}=frame??{}
 return {cell,view,tile:tileFor(look,cell,view),seated:cell<5||cell===19,folder:cell>=4&&cell<=11,
  transform:'translate('+(86+dx)+' '+dy+') scale('+direction+' 1) translate(-86 0)'}
}

// 动作间隔不完全等长，几次短促输入后留出看屏幕的停顿。只在换画格时更新工位。
export function useKeystrokes(seed:number,enabled:()=>boolean){
 const key=ref(0)
 const timing=[135,160,100,165,95,360,112,180,143,705,110,215,117,370,105,980]
 let timer:number,index=seed%timing.length

 function tap(){
  key.value=index%2?0:1
  timer=window.setTimeout(tap,Math.round(timing[index]*(.94+seed%9/45)))
  index=(index+1)%timing.length
 }
 function sync(){
  window.clearTimeout(timer)
  key.value=0
  if(enabled())timer=window.setTimeout(tap,120+seed%930)
 }
 onMounted(sync)
 watch(enabled,sync)
 onUnmounted(()=>window.clearTimeout(timer))
 return key
}
