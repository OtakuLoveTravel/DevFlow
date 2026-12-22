import {it,expect} from 'vitest'
import {createSSRApp,h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {floorPlan,layoutFor,groupDesks,preferences,inDepartment} from '../src/officeRoster'
import OfficeFloor from '../src/components/OfficeFloor.vue'
import type {OfficeDesk} from '../src/office'
const desk=(id:string):OfficeDesk=>({id,name:'成员姓名'+id,complete:true,current:null,queue:[],waiting:[],
 profile:{role:'member',active:true,teams:[{id:'dev',name:'开发部门',role:'member'}]}})
function render(desks:OfficeDesk[],masked=false){
 return renderToString(createSSRApp({render:()=>h(OfficeFloor,{desks,masked,department:'',settings:preferences(null)})}))
}
it('1 至 100 个可见账号按人数布局，无空工位',async()=>{
 for(const count of [0,1,5,6,24,25,100]){
  const desks=Array.from({length:count},(_,i)=>desk(String(i)))
  expect(layoutFor('auto',desks)).toBe(count>24?'compact':'grid')
  expect((await render(desks)).match(/class="plate"/g)?.length??0).toBe(count)
 }
})
it('跨团队按部门列出并支持只看一个部门',()=>{
 const d=desk('u')
 d.profile!.teams.push({id:'qa',name:'测试',role:'manager'})
 expect(layoutFor('auto',[d])).toBe('teams')
 expect(groupDesks([d],true,'')).toHaveLength(2)
 expect(groupDesks([d],true,'qa').map(g=>g.id)).toEqual(['qa'])
 expect(groupDesks([d],false,'')[0].people).toHaveLength(1)
 expect(inDepartment(d,'qa')).toBe(true)
 expect(inDepartment(d,'@other')).toBe(false)
})
it('脱敏大屏隐藏身份、部门与任务',async()=>{
 const d=desk('private')
 d.queue.push({id:'a',number:'Secret',title:'Secret title',status:'todo',priority:'high',role:'execute',blocked:false,updated_at:''})
 expect(await render([d],true)).not.toMatch(/成员姓名|private|开发部门|Secret/)
 expect(preferences('{')).toEqual(preferences(null))
})
it('跨部门账号在全图只占一个工位，优先负责人所在部门，按部门查看时跟随所选部门',()=>{
 const d=desk('a')
 d.profile!.teams.push({id:'qa',name:'测试',role:'manager'})
 expect(floorPlan([d],'').rooms.filter(r=>r.people.length).map(r=>r.id)).toEqual(['qa'])
 expect(floorPlan([d],'dev').rooms.map(r=>r.id)).toEqual(['dev'])
 d.profile!.teams=[]
 expect(floorPlan([d],'').rooms.find(r=>r.people.length)?.id).toBe('@other')
})
it('一百名成员在单部门、多部门及每人独立部门时都无重叠、无遗漏',()=>{
 for(const count of [1,2,11,100]){
  const desks=Array.from({length:100},(_,i)=>{
   const d=desk(String(i))
   d.profile!.teams[0].id=String(i%count)
   return d
  })
  const {rooms,width,height}=floorPlan(desks,'')
  expect(new Set(rooms.filter(r=>r.area==='office').map(r=>r.id)).size).toBe(count)
  expect(rooms.every(r=>r.people.length<=12)).toBe(true)
  expect(new Set(rooms.flatMap(r=>r.people.map(d=>d.id))).size).toBe(100)
  expect(rooms.every((r,i)=>r.x+r.width<=width&&r.y+r.height<=height&&
   rooms.slice(i+1).every(s=>s.x>=r.x+r.width||s.y>=r.y+r.height))).toBe(true)
 }
})

it('管理办公室按职务归座，权限管理员不会被当作老板',async()=>{
 const admin=desk('admin')
 admin.profile!.role='admin'
 const staff=[admin,...(['owner','general','manager','lead','reception'] as const).map(position=>{
  const d=desk(position)
  d.profile!.position=position
  return d
 })]
 const {rooms}=floorPlan(staff,'')
 for(const area of ['owner','general','manager','reception']){
  expect(rooms.find(r=>r.area===area)?.people.map(d=>d.id)).toEqual([area])
 }
 const office=rooms.find(r=>r.area==='office')!
 expect(office.people.map(d=>d.id)).toEqual(['admin','lead'])
 expect(office.pods.find(p=>p.lead)?.rows[0][0].id).toBe('lead')
 const html=await render(staff)
 expect(html).not.toMatch(/主管区|普通办公区|area-label|data-zone/)
 for(const label of ['前台','经理办公室','总经理办公室','老板办公室']){
  expect(html).toContain(label)
 }
})
it('13 人均分为相邻两室，房门通向走廊，每桌组不超过六人',()=>{
 const {rooms,corridors,hall}=floorPlan(Array.from({length:13},(_,i)=>desk(String(i))),'')
 const offices=rooms.filter(r=>r.area==='office')
 expect(offices.map(r=>r.people.length).sort()).toEqual([6,7])
 for(const room of offices){
  expect(corridors).toContain(room.reverse?room.y-hall:room.y+room.height)
  expect(room.pods.every(pod=>pod.rows.flat().length<=6)).toBe(true)
 }
})


it('无职务的成员保留工位，空房间和公共区域不留占位',async()=>{
 const staff=Array.from({length:7},(_,i)=>desk(String(i)))
 const plan=floorPlan(staff,'')
 expect(plan.rooms.map(r=>r.id)).toEqual(['dev'])
 expect(plan.rooms[0]).toMatchObject({x:0,y:0,width:plan.width})
 expect(plan.height).toBe(plan.rooms[0].height+plan.hall)
 const map=(await render(staff)).split('</details>').pop()
 for(const name of ['bookcase','noticeboard','printer','couch','cooler'])expect(map).toContain('class="'+name+'"')
 const small=await render([desk('solo')])
 expect(small).toContain('class="printer"')
 expect(small).not.toMatch(/class="(bookcase|noticeboard|couch|cooler)"/)
 expect(map).not.toMatch(/未入座|茶歇区|饮水机|会议室|经理办公室|老板办公室|data-area="reception"|class="commons"/)
 expect(floorPlan([],'').rooms).toEqual([])
})

it('前台与办公室随可见成员增减，多条横走道之间预留纵向通路',()=>{
 const staff=[desk('reception'),desk('owner'),desk('member')]
 staff[0].profile!.position='reception'
 staff[1].profile!.position='owner'
 const plan=floorPlan(staff,'')
 expect(plan.rooms.map(r=>r.area)).toEqual(['owner','office','reception'])
 expect(plan.corridors).toHaveLength(2)
 expect(plan.spine).toBeGreaterThan(0)
 expect(plan.rooms.every(r=>r.x>=plan.spine)).toBe(true)
 const filtered=floorPlan(staff.slice(1),'dev')
 expect(filtered.rooms.map(r=>r.area)).toEqual(['owner','office'])
 expect(filtered.spine).toBe(0)
})

it('六人加一人的办公室利用宽屏，手机纵排且成员只入座一次',()=>{
 const desks=Array.from({length:7},(_,i)=>desk(String(i)))
 desks[0].profile!.teams[0].role='manager'
 desks[6].profile!.teams=[{id:'qa',name:'测试组',role:'manager'}]
 const wide=floorPlan(desks,'',{width:1634,height:530})
 const fit=Math.min(1610/wide.width,506/wide.height)
 expect(wide.rooms[0].y).toBe(wide.rooms[1].y)
 expect(wide.width*fit).toBeGreaterThan(1400)
 expect(fit).toBeGreaterThan(1)
 const mobile=floorPlan(desks,'',{width:328,height:480})
 expect(mobile.rooms[1].y).toBeGreaterThan(mobile.rooms[0].height)
 expect(mobile.rooms[0].width).toBeLessThanOrEqual(370)
 for(const view of [wide,mobile]){
  expect(view.rooms.flatMap(r=>r.pods.flatMap(p=>p.rows.flat().map(d=>d.id)))).toEqual(desks.map(d=>d.id))
  expect(view.rooms[0].pods[0].lead).toBe(true)
 }
})
it('手机纵排为每个桌组留出高度，席位不超出墙面',()=>{
 for(const count of [1,4,7,12,13,25,100]){
  const desks=Array.from({length:count},(_,i)=>desk(String(i)))
  const plan=floorPlan(desks,'',{width:310,height:500})
  for(const room of plan.rooms){
   expect(room.pods.every(p=>p.width<=room.width-60)).toBe(true)
   expect(room.pods.reduce((h,p)=>h+156*p.rows.length,0)+180).toBeLessThanOrEqual(room.height)
   expect(plan.corridors).toContain(room.reverse?room.y-plan.hall:room.y+room.height)
  }
 }
})
it('卡片说明可核对的工作状态，避免给成员贴情绪标签',async()=>{
 const a=desk('a'),b=desk('b')
 const task={id:'x',title:'安排发布',number:'1',status:'in_progress',role:'execute' as const,updated_at:'',blocked:false,priority:'high'}
 b.current=task;b.parallel=[{...task,id:'other'}];b.queue=[{...task,id:'todo',status:'todo'}]
 const html=await render([a,b])
 expect(html).toContain('暂无任务')
 expect(html).toContain('进行中 2 · 排队 1')
 expect(html).not.toMatch(/冒烟了|摸鱼中|思考中|抓狂中|每人一席|如何归座/)
})
