import type {OfficeDesk} from './office'

export function teamList(desks:OfficeDesk[]){
 const teams=new Map<string,string>()
 for(const d of desks)for(const team of d.profile?.teams??[])teams.set(team.id,team.name)
 return [...teams].sort((a,b)=>a[1].localeCompare(b[1]))
}
export function inDepartment(d:OfficeDesk,id:string){
 if(!id)return true
 return id==='@other'?!d.profile?.teams.length:d.profile?.teams.some(team=>team.id===id)
}
export function appearance(id:string){
 let n=2166136261
 for(const c of id)n=Math.imul(n^c.charCodeAt(0),16777619)
 return n>>>0
}

// 对应 OfficeFigure 中的整套坐姿、步态和交接画格。
const maleLooks=[0,2,5,7]
const femaleLooks=[1,3,4,6]
const allLooks=[0,1,2,3,4,5,6,7]

export function castFor(desks:OfficeDesk[]){
 const cast=new Map<string,number>()
 const counts=allLooks.map(()=>0)
 // 已设置的成员先选，未设置者沿用全套素材，不从姓名推断。
 const ordered=[...desks].sort((a,b)=>Number(!!b.profile?.gender)-Number(!!a.profile?.gender)
  ||(a.id<b.id?-1:a.id>b.id?1:0))
 for(const {id,profile} of ordered){
  const pool=profile?.gender==='male'?maleLooks:profile?.gender==='female'?femaleLooks:allLooks
  const min=Math.min(...pool.map(i=>counts[i]))
  const start=appearance(id)%pool.length
  let slot=start
  while(counts[pool[slot]]!==min)slot=(slot+1)%pool.length
  const look=pool[slot]
  counts[look]++
  cast.set(id,look)
 }
 return cast
}

type Area='office'|'owner'|'general'|'manager'|'reception'
interface Zone<D>{id:string;name:string;people:D[];area:Area}
export function isLead(d:OfficeDesk,teamId:string){
 return d.profile?.position==='lead'||d.profile?.teams.some(t=>t.id===teamId&&t.role==='manager')||
  (!d.profile?.position&&d.profile?.role==='manager')
}

function departments<D extends OfficeDesk>(desks:D[],department:string){
 const zones=new Map<string,Zone<D>>()
 for(const desk of desks){
  const job=desk.profile?.position
  const area=job&&job!=='lead'?job:'office'
  const teams=desk.profile?.teams??[]
  const team=department?teams.find(t=>t.id===department):[...teams].sort((a,b)=>
   Number(b.role==='manager')-Number(a.role==='manager')||a.id.localeCompare(b.id))[0]
  const id=area==='office'?team?.id??'@other':'@'+area
  if(!zones.has(id))zones.set(id,{area,id,name:area==='office'?team?.name??'':'',people:[]})
  zones.get(id)!.people.push(desk)
 }
 const order:Area[]=['manager','general','owner','office','reception']
 return [...zones.values()].sort((a,b)=>order.indexOf(a.area)-order.indexOf(b.area)||
  b.people.length-a.people.length||a.id.localeCompare(b.id))
}

function divide<T>(items:T[],capacity:number){
 const count=Math.ceil(items.length/capacity)
 return Array.from({length:count},(_,i)=>items.slice(
  Math.ceil(i*items.length/count),Math.ceil((i+1)*items.length/count)))
}

// 一个工位固定为 240 × 200 CSS 像素，图中的 300 个单位对应这 240 个像素。
// 人物起身、转身和回座一直在同一坐标系内，不随排数、人数或屏幕大小缩放。
export const deskWidth=240
export const figureScale=deskWidth/300
export const plateHeight=31
const seatPitch=deskWidth+6
// 坐标均为场景内 CSS 像素。工位、光影和交接过道共用同一份几何数据。
export function floorPlan<D extends OfficeDesk>(desks:D[],department:string,
 viewport={width:1440,height:760}){
 const width=Math.max(deskWidth+12,viewport.width),height=viewport.height
 const narrow=width<580
 const gap=narrow?16:Math.min(60,width*.034)
 const inset=narrow?6:Math.min(42,width*.017)
 const available=width-2*inset
 const capacity=Math.min(6,Math.max(1,Math.floor(available/seatPitch)))
 const zones=departments(desks,department)
 const sections=zones.flatMap(zone=>{
  const sorted=[...zone.people].sort((a,b)=>Number(!!isLead(b,zone.id))-Number(!!isLead(a,zone.id)))
  const parts=divide(sorted,zone.area==='office'?12:4)
  return parts.map((people,index)=>{
   const count=people.length
   const cols=Math.min(capacity,count<=3&&(zones.length===1||narrow)?count:Math.ceil(count/2))
   return {...zone,people,number:index+1,total:parts.length,cols,rows:divide(people,cols)}
  })
 })
 const bands:{items:typeof sections;cols:number;depth:number}[]=[]
 for(const room of sections){
  let band=bands.at(-1)
  if(!band||band.cols+room.cols>capacity||(band.cols+room.cols)*seatPitch+gap*band.items.length>available||narrow){
   band={items:[],cols:0,depth:0}
   bands.push(band)
  }
  band.items.push(room)
  band.cols+=room.cols
  band.depth=Math.max(band.depth,room.rows.length)
 }
 const rows=bands.reduce((sum,b)=>sum+b.depth,0)
 const panorama=Math.round(Math.max(116,width*.152))
 const heading=narrow?34:42
 const free=height-panorama-bands.length*heading-12
 const pitch=Math.max(250,free/Math.max(1,rows))
 let y=panorama
 const rooms=bands.flatMap((band,i)=>{
  const unit=(width-2*inset-gap*(band.items.length-1))/band.cols
  const depth=pitch*band.depth
  const top=y
  y+=depth+heading
  let x=inset
  return band.items.map((room,j)=>{
   const left=x,w=unit*room.cols
   x+=w+gap
   const seats=room.rows.flatMap((row,k)=>{
    const size=deskWidth
    const spacing=Math.min(w/row.length,Math.max(size*1.44,unit*.84))
    const middle=top+heading+depth/2+(k-(room.rows.length-1)/2)*pitch
    return row.map((desk,n)=>{
     const offset=n-(row.length-1)/2
     const cx=left+w/2+offset*spacing
     const cy=middle+(!narrow&&row.length>1?(n%2?1:-1)*Math.min(6,pitch*.016):0)
     const mirrored=offset>0||offset===0&&(k+j)%2===1
     return {desk,cx,cy,size,mirrored,row:k}
    })
   })
   const sideSpace=Math.min(...seats.map(s=>s.cx-left-s.size/2))
   return {...room,x:left,y:top,width:w,height:depth+heading,seats,band:i,divider:j>0,
    decor:!narrow&&band.items.length===1&&sideSpace>112?Math.min(204,sideSpace*.91):0}
  })
 })
 return {rooms,width,height:Math.max(height,y+12),panorama,pitch,gap,inset,narrow}
}
