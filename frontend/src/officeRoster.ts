import type {OfficeDesk,OfficeTeam} from './office'

export type Layout='map'|'auto'|'teams'|'grid'|'compact'
export type Portrait='studio'|'pixel'|'initial'
export type Theme='mint'|'oak'|'night'
export interface Preferences {layout:Layout;portrait:Portrait;theme:Theme}
export function preferences(raw:string|null):Preferences{
 let value
 try{value=JSON.parse(raw||'{}')}catch{value={}}
 return {
  layout:['auto','teams','grid','compact'].includes(value?.layout)?value.layout:'map',
  portrait:['pixel','initial'].includes(value?.portrait)?value.portrait:'studio',
  theme:['oak','night'].includes(value?.theme)?value.theme:'mint'
 }
}
export function teamList(desks:OfficeDesk[]){
 const teams=new Map<string,string>()
 for(const d of desks)for(const team of d.profile?.teams??[])teams.set(team.id,team.name)
 return [...teams].sort((a,b)=>a[1].localeCompare(b[1]))
}
export function inDepartment(d:OfficeDesk,id:string){
 if(!id)return true
 return id==='@other'?!d.profile?.teams.length:d.profile?.teams.some(team=>team.id===id)
}
export function layoutFor(layout:Layout,desks:OfficeDesk[]){
 if(layout!=='auto')return layout
 if(desks.length>24)return 'compact'
 return teamList(desks).length>1?'teams':'grid'
}
export function groupDesks<D extends OfficeDesk>(desks:D[],grouped:boolean,department:string){
 const groups=new Map<string,{id:string;name:string;people:D[]}>()
 function add(d:D,team?:OfficeTeam){
  const id=team?.id??'@other'
  if(!groups.has(id))groups.set(id,{id,name:team?.name??'',people:[]})
  groups.get(id)!.people.push(d)
 }
 for(const desk of desks){
  const teams=desk.profile?.teams
  if(!grouped||!teams?.length)add(desk)
  else for(const team of teams)if(!department||team.id===department)add(desk,team)
 }
 return [...groups.values()].sort((a,b)=>Number(!a.name)-Number(!b.name)||a.name.localeCompare(b.name))
}
export function appearance(id:string){
 let n=2166136261
 for(const c of id)n=Math.imul(n^c.charCodeAt(0),16777619)
 return n>>>0
}

// 逻辑像素与 OfficeMap 中的工位尺寸共用，分组之间保留通行空间。
const seatWidth=148, rowHeight=156, passage=64, hall=64
function divide<T>(items:T[],capacity:number){
 const count=Math.ceil(items.length/capacity)
 return Array.from({length:count},(_,i)=>items.slice(
  Math.ceil(i*items.length/count),Math.ceil((i+1)*items.length/count)))
}

type Area='office'|'owner'|'general'|'manager'|'reception'
interface Zone<D>{id:string;name:string;people:D[];area:Area}

export function isLead(d:OfficeDesk,teamId:string){
 return d.profile?.position==='lead'||d.profile?.teams.some(t=>t.id===teamId&&t.role==='manager')||
  (!d.profile?.position&&d.profile?.role==='manager')
}

export function floorPlan<D extends OfficeDesk>(desks:D[],department:string,viewport?:{width:number;height:number}){
 const narrow=!!viewport&&viewport.width<560
 const ratio=viewport?Math.max(.4,(viewport.width-24)/Math.max(1,viewport.height-24)):2
 const zones=new Map<string,Zone<D>>()
 const suites=new Map<Area, Zone<D>>()
 for(const desk of desks){
  const job=desk.profile?.position
  if(job&&job!=='lead'){
   if(!suites.has(job))suites.set(job,{id:'@'+job,name:'',area:job,people:[]})
   suites.get(job)!.people.push(desk)
   continue
  }
  const teams=desk.profile?.teams??[]
  const team=department?teams.find(t=>t.id===department):[...teams].sort((a,b)=>
   Number(b.role==='manager')-Number(a.role==='manager')||a.id.localeCompare(b.id))[0]
  const id=team?.id??'@other'
  if(!zones.has(id))zones.set(id,{id,name:team?.name??'',people:[],area:'office'})
  zones.get(id)!.people.push(desk)
 }
 function makeRooms(zone:Zone<D>,zoneIndex:number,wide=false){
  const normal=zone.area==='office'
  const parts=divide(zone.people,normal?12:4)
  return parts.map((people,index)=>{
   const leads=normal?people.filter(d=>isLead(d,zone.id)):[]
   const others=people.filter(d=>!leads.includes(d))
   // 窄屏按列阅读。负责人仍排在首位，无需单独占用一侧的桌组和过道。
   const groups=narrow?divide([...leads,...others],6):[...divide(leads,6),...divide(others,6)]
   const pods=groups.map(members=>{
    const count=members.length
    const cols=narrow?Math.min(2,count):wide||count<=3?count:Math.ceil(count/2)
    return {lead:leads.includes(members[0]),width:cols*seatWidth,rows:divide(members,cols)}
   })
   const width=narrow?360:Math.max(normal?276:310,pods.reduce((sum,p)=>sum+p.width,0)+passage*(pods.length-1)+106)
   const height=222+(narrow
    ?pods.reduce((total,p)=>total+rowHeight*p.rows.length,0)+(pods.length-1)*32
    :Math.max(...pods.map(p=>p.rows.length))*rowHeight)
   return {...zone,zoneIndex,people,pods,width,height,number:index+1,total:parts.length}
  })
 }
 // 入口靠近来访区。管理办公室在远侧，部门内均分房间和桌组。
 const executive=(['manager','general','owner'] as const).flatMap(area=>suites.get(area)??[]).flatMap((zone,i)=>makeRooms(zone,i))
 const reception=suites.has('reception')?makeRooms(suites.get('reception')!,0):[]
 const teams=[...zones.values()].sort((a,b)=>b.people.length-a.people.length||a.id.localeCompare(b.id))
 const rooms=teams.flatMap((zone,i)=>makeRooms(zone,i))
 const gap=8
 function arrange(columns:number,offices=rooms){
  const strips=[...divide(executive,narrow?1:Math.max(3,columns)),...divide(offices,columns),...divide(reception,columns)]
  const widths=strips.map(strip=>strip.reduce((w,r)=>w+r.width+gap,-gap))
  const breadth=Math.max(0,...widths)
  // 一条横向走道可连接上下两排房间，更多排才需要纵向通道。
  const spine=strips.length>2?60:0
  const width=spine+breadth
  const corridors:number[]=[]
  let height=0
  const positioned=strips.flatMap((strip,i)=>{
   const reverse=i%2===1
   const stripHeight=Math.max(...strip.map(room=>room.height))
   const spare=breadth-widths[i]
   const row=reverse?[...strip].reverse():strip
   let x=spine
   const result=row.map((room,j)=>{
    const roomWidth=j===row.length-1?width-x:
     room.width+Math.floor(spare*room.width/(widths[i]-gap*(row.length-1)))
    const lounge=!narrow&&room.area!=='office'&&roomWidth>=room.width+286
    const result={...room,width:roomWidth,height:stripHeight,x,y:height,reverse,lounge}
    x+=roomWidth+gap
    return result
   })
   height+=stripHeight
   if(!reverse){corridors.push(height);height+=hall}
   else if(i<strips.length-1)height+=gap
   return result
  })
  // 先让工位在实际可视范围内尽量大，接近时优先占地较小的排法。
  const score=Math.max(width/ratio,height)*.9+Math.sqrt(width*height/ratio)*.1
  return {rooms:positioned,width,height,score,corridors,spine,hall,narrow,departments:zones.size}
 }
 let best=arrange(1)
 if(narrow)return best
 const layouts=[rooms]
 if(ratio>2&&rooms.some(r=>r.pods.some(p=>p.rows.length>1))){
  layouts.push(teams.flatMap((zone,i)=>makeRooms(zone,i,true)))
 }
 for(const layout of layouts){
  for(let n=layout===rooms?2:1;n<=Math.max(rooms.length,executive.length,reception.length);n++){
   const candidate=arrange(n,layout)
   if(candidate.score<best.score)best=candidate
  }
 }
 return best
}
