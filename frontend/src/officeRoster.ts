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
const seatWidth=148, rowHeight=156, passage=64, hall=64, spine=60, serviceWidth=254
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

export function floorPlan<D extends OfficeDesk>(desks:D[],department:string){
 const zones=new Map<string,Zone<D>>()
 const suites:Zone<D>[]=[]
 const addSuite=(area:Area)=>suites.push({id:'@'+area,name:'',area,people:[]})
 if(!department&&desks.length){
  addSuite('manager')
  addSuite('general')
  addSuite('owner')
 }
 for(const desk of desks){
  const job=desk.profile?.position
  if(job&&job!=='lead'){
   if(!suites.some(s=>s.area===job))addSuite(job)
   suites.find(s=>s.area===job)!.people.push(desk)
   continue
  }
  const teams=desk.profile?.teams??[]
  const team=department?teams.find(t=>t.id===department):[...teams].sort((a,b)=>
   Number(b.role==='manager')-Number(a.role==='manager')||a.id.localeCompare(b.id))[0]
  const id=team?.id??'@other'
  if(!zones.has(id))zones.set(id,{id,name:team?.name??'',people:[],area:'office'})
  zones.get(id)!.people.push(desk)
 }
 function makeRooms(zone:Zone<D>,zoneIndex:number){
  const normal=zone.area==='office'
  const parts=zone.people.length?divide(zone.people,normal?12:4):[[] as D[]]
  return parts.map((people,index)=>{
   const leads=normal?people.filter(d=>isLead(d,zone.id)):[]
   const others=people.filter(d=>!leads.includes(d))
   const pods=[...divide(leads,6),...divide(others,6)].map(members=>{
    const cols=members.length<=3?members.length:Math.ceil(members.length/2)
    return {lead:leads.includes(members[0]),width:cols*seatWidth,rows:divide(members,cols)}
   })
   const width=Math.max(normal?276:310,pods.reduce((sum,p)=>sum+p.width,0)+passage*(pods.length-1)+106)
   const height=Math.max(1,...pods.map(p=>p.rows.length))*rowHeight+148
   return {...zone,zoneIndex,people,pods,width,height,number:index+1,total:parts.length}
  })
 }
 // 入口靠近来访区。管理办公室在远侧，部门内均分房间和桌组。
 const executive=suites.filter(s=>s.area!=='reception').flatMap(makeRooms)
 const reception=suites.filter(s=>s.area==='reception').flatMap(makeRooms)
 const rooms=[...zones.values()].sort((a,b)=>b.people.length-a.people.length||a.id.localeCompare(b.id)).flatMap(makeRooms)
 const gap=8,shared=serviceWidth
 function arrange(columns:number){
  const strips=[...divide(executive,Math.max(3,columns)),...divide(rooms,columns),...divide(reception,columns)]
  const widths=strips.map(strip=>strip.reduce((w,r)=>w+r.width+gap,-gap))
  const breadth=Math.max(0,...widths)
  const width=shared+spine+breadth
  const corridors:number[]=[]
  let height=0
  const positioned=strips.flatMap((strip,i)=>{
   const reverse=i%2===1
   const stripHeight=Math.max(...strip.map(room=>room.height))
   const spare=breadth-widths[i]
   const row=reverse?[...strip].reverse():strip
   let x=shared+spine
   const result=row.map((room,j)=>{
    const roomWidth=j===row.length-1?width-x:
     room.width+Math.floor(spare*room.width/(widths[i]-gap*(row.length-1)))
    const lounge=room.area!=='office'&&roomWidth>=room.width+286
    const result={...room,width:roomWidth,height:stripHeight,x,y:height,reverse,lounge}
    x+=roomWidth+gap
    return result
   })
   height+=stripHeight
   if(!reverse){corridors.push(height);height+=hall}
   else if(i<strips.length-1)height+=gap
   return result
  })
  // 宽屏下同时考虑外框比例和总面积，减少缩放后的空白。
  const score=Math.max(width/2,height)*.6+Math.sqrt(width*height/2)*.4
  return {rooms:positioned,width,height,score,corridors,shared,spine,hall,departments:zones.size,
   hasReception:reception.length>0}
 }
 let best=arrange(1)
 for(let n=2;n<=Math.max(rooms.length,executive.length,reception.length);n++){
  const candidate=arrange(n)
  if(candidate.score<best.score)best=candidate
 }
 return best
}
