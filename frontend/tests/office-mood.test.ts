import {it,expect} from 'vitest'
import {h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import type {OfficeDesk,OfficeTask} from '../src/office'
import OfficeFloor from '../src/components/OfficeFloor.vue'
import {makeJourney,type BodyFrame} from '../src/officeGait'
import {floorPlan} from '../src/officeRoster'
import {receivingSide,walkingStops,walkRoute} from '../src/officeWalk'
import OfficeFigure from '../src/components/OfficeFigure.vue'
import OfficeWorkstation from '../src/components/OfficeWorkstation.vue'

const desk:OfficeDesk={id:'1',name:'A',complete:true,current:null,queue:[],waiting:[]}
const job:OfficeTask={id:'j',number:'1',title:'Work',status:'in_progress',priority:'P1',role:'execute',blocked:false,updated_at:''}
function render(props:Partial<OfficeDesk>){
 return renderToString(h(OfficeFloor,{desks:[{...desk,...props}],department:'',masked:false}))
}
it('动作只依据可核对的任务状态，并行数不触发情绪表情',async()=>{
 expect(await render({})).toMatch(/class="[^"]*\bstretch\b/)
 expect(await render({complete:false})).toMatch(/class="[^"]*\bunknown\b/)
 expect(await render({current:job,parallel:[job],queue:[job,job]})).toMatch(/class="[^"]*\btyping\b/)
 expect(await render({current:job})).toContain('class="monitor-light"')
 const blocked=await render({current:{...job,blocked:true},parallel:[job]})
 expect(blocked).toMatch(/class="[^"]*\bblocked\b/)
 expect(blocked).not.toMatch(/figure typing|editor|frustrated|smoking/)
 const waiting=await render({waiting:[{...job,status:'pending_review',role:'review'}]})
 expect(waiting).toMatch(/class="[^"]*\breading\b/)
 expect(waiting).toContain('待验收')
 expect(await render({current:job,waiting:[{...job,transfer:'frozen'}]})).toMatch(/class="[^"]*\bwaiting\b/)
})
it('休假和停用时保留桌椅、关闭显示器，不画坐在椅子上的人物',async()=>{
 for(const state of [{leave:'年假'},{profile:{active:false,role:'member',teams:[]}}]){
  const html=await render({...state,current:job})
  expect(html).toContain('#df-chair')
  expect(html).toContain('#df-desk')
  expect(html).not.toMatch(/class="monitor-light"|class="actor"|<image /)
 }
})
it('工位和行走共用角色，递交后收起文件夹并显示收件状态',async()=>{
 const seats=walkingStops(floorPlan([desk,{...desk,id:'2'}],''))
 const origin=seats.get('1')!.spot,target=receivingSide(seats.get('2')!.spot)
 const route=makeJourney({id:'handoff',origin,target,path:walkRoute(origin,target)})
 const person=(frame?:BodyFrame)=>renderToString(h(OfficeFigure,{look:6,pose:'typing',frame}))
 const seated=await person(),walk=await person(route.sample(route.rise+350))
 for(const html of [seated,walk]){
  expect(html).toContain('data-look="6"')
  expect(html.match(/<image /g)).toHaveLength(1)
 }
 expect(walk).toMatch(/class="[^"]*\bfolder\b/)
 expect(await person(route.sample(route.returning))).not.toMatch(/class="[^"]*\bfolder\b/)
 const receipt=await renderToString(h(OfficeWorkstation,{look:2,mirror:false,variant:0,pose:'idle',received:true}))
 expect(receipt).toContain('class="receipt"')
})
