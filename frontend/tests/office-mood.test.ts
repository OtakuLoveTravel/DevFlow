import {it,expect} from 'vitest'
import {h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import type {OfficeDesk,OfficeTask} from '../src/office'
import OfficeFloor from '../src/components/OfficeFloor.vue'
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
  expect(html).not.toMatch(/<image |class="editor"|class="head"/)
 }
})
it('工位和行走共用角色，递交后收起文件夹并显示收件状态',async()=>{
 const person=(pose:string,carrying=false)=>renderToString(h(OfficeFigure,{look:6,pose,carrying}))
 const seated=await person('typing'),walk=await person('walk',true)
 const crop=(html:string)=>html.match(/<image [^>]+>/)?.[0]
 expect(crop(walk)).toBeTruthy()
 expect(crop(walk)).toEqual(crop(seated))
 expect(walk).toContain('class="folder"')
 expect(await person('walk')).not.toContain('class="folder"')
 const receipt=await renderToString(h(OfficeWorkstation,{look:2,mirror:false,variant:0,pose:'idle',received:true}))
 expect(receipt).toContain('class="receipt"')
})
