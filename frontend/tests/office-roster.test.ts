import {it,expect} from 'vitest'
import {createSSRApp,h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {castFor,floorPlan,teamList,inDepartment,plateHeight} from '../src/officeRoster'
import OfficeFloor from '../src/components/OfficeFloor.vue'
import type {OfficeDesk} from '../src/office'
const desk=(id:string):OfficeDesk=>({id,name:'成员姓名'+id,complete:true,current:null,queue:[],waiting:[],
 profile:{role:'member',active:true,teams:[{id:'dev',name:'开发部门',role:'member'}]}})
function render(desks:OfficeDesk[],masked=false){
 return renderToString(createSSRApp({render:()=>h(OfficeFloor,{desks,masked,department:''})}))
}
it('1 至 100 个可见账号按人数布局，无空工位',async()=>{
 for(const count of [0,1,5,6,24,25,100]){
  const desks=Array.from({length:count},(_,i)=>desk(String(i)))
  const plan=floorPlan(desks,'')
  expect(plan.rooms.flatMap(r=>r.seats.map(s=>s.desk.id))).toEqual(desks.map(d=>d.id))
  expect((await render(desks)).match(/class="plate"/g)?.length??0).toBe(count)
 }
})
it('跨团队按部门列出并支持只看一个部门',()=>{
 const d=desk('u')
 d.profile!.teams.push({id:'qa',name:'测试',role:'manager'})
 expect(teamList([d])).toHaveLength(2)
 expect(floorPlan([d],'qa').rooms.map(g=>g.id)).toEqual(['qa'])
 expect(floorPlan([d],'').rooms[0].people).toHaveLength(1)
 expect(inDepartment(d,'qa')).toBe(true)
 expect(inDepartment(d,'@other')).toBe(false)
})
it('脱敏大屏隐藏身份、部门与任务',async()=>{
 const d=desk('private')
 d.queue.push({id:'a',number:'Secret',title:'Secret title',status:'todo',priority:'high',role:'execute',blocked:false,updated_at:''})
 d.leave='请假信息'
 const html=await render([d],true)
 expect(html).not.toMatch(/成员姓名|private|开发部门|Secret|请假信息|data-id=|class="sign"/)
 expect(html).toMatch(/工位 1/)
 expect(html).toMatch(/<button[^>]+disabled/)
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
 expect(office.people.map(d=>d.id)).toEqual(['lead','admin'])
 expect(office.seats[0].desk.id).toBe('lead')
 const html=await render(staff)
 expect(html).not.toMatch(/主管区|普通办公区|area-label|data-zone/)
 for(const label of ['前台','经理办公室','总经理办公室','老板办公室']){
  expect(html).toContain(label)
 }
})
it('13 人平衡拆分，保留部门名和分组编号，每排不超过六人',()=>{
 const {rooms}=floorPlan(Array.from({length:13},(_,i)=>desk(String(i))),'')
 expect(rooms.map(r=>r.people.length)).toEqual([7,6])
 expect(rooms.map(r=>[r.id,r.number,r.total])).toEqual([['dev',1,2],['dev',2,2]])
 expect(rooms.every(room=>room.rows.every(row=>row.length<=6))).toBe(true)
})

it('没有可见账号不画空位，不为其他职务预留空房间',async()=>{
 const staff=Array.from({length:7},(_,i)=>desk(String(i)))
 const plan=floorPlan(staff,'')
 expect(plan.rooms.map(r=>r.id)).toEqual(['dev'])
 expect(plan.rooms[0]).toMatchObject({x:plan.inset,y:plan.panorama,width:plan.width-2*plan.inset})
 expect((await render(staff))).not.toMatch(/未入座|经理办公室|老板办公室|data-area="reception"|布局与外观|查看动画与回放/)
 const small=await render([desk('solo')])
 expect(small).toContain('class="decor shelf"')
 expect(small).toContain('class="decor tree"')
 expect(floorPlan([],'').rooms).toEqual([])
})

it('管理区随可见职务调整，同一职务单区最多四人',()=>{
 const staff=Array.from({length:6},(_,i)=>desk(String(i)))
 staff[0].profile!.position='reception'
 for(const d of staff.slice(1))d.profile!.position='owner'
 expect(floorPlan(staff,'').rooms.map(r=>[r.area,r.people.length])).toEqual([['owner',3],['owner',2],['reception',1]])
 expect(floorPlan(staff.slice(1),'dev').rooms.map(r=>r.area)).toEqual(['owner','owner'])
})

it('同一可见名单的形象稳定，前八个虚拟角色不重复，排队与验收不改变角色',()=>{
 const staff=Array.from({length:8},(_,i)=>desk('abc'+i))
 const cast=castFor(staff)
 expect(new Set(cast.values()).size).toBe(8)
 expect(castFor([...staff].reverse())).toEqual(cast)
 staff[3].complete=false
 expect(castFor(staff)).toEqual(cast)
})

it('六人加一人的办公室利用宽屏，手机纵排且成员只入座一次',()=>{
 const desks=Array.from({length:7},(_,i)=>desk(String(i)))
 desks[0].profile!.teams[0].role='manager'
 desks[6].profile!.teams=[{id:'qa',name:'测试组',role:'manager'}]
 const wide=floorPlan(desks,'',{width:1634,height:530})
 expect(wide.rooms[0].y).toBe(wide.rooms[1].y)
 expect(wide.rooms[0].rows.map(r=>r.length)).toEqual([3,3])
 expect(wide.rooms[0].seats.some(s=>s.mirrored)).toBe(true)
 expect(wide.width).toBe(1634)
 const mobile=floorPlan(desks,'',{width:328,height:480})
 expect(mobile.rooms[1].y).toBeGreaterThan(mobile.rooms[0].height)
 expect(mobile.rooms[0].width).toBeLessThanOrEqual(370)
 for(const view of [wide,mobile]){
  expect(view.rooms.flatMap(r=>r.seats.map(s=>s.desk.id))).toEqual(desks.map(d=>d.id))
  expect(view.rooms[0].seats[0].desk.id).toBe('0')
 }
})
it('窄屏、短屏和宽屏图形与工牌都在所属区域内，每人仅出现一次',()=>{
 for(const count of [1,4,7,12,13,25,100]){
  const desks=Array.from({length:count},(_,i)=>desk(String(i)))
  for(const width of [276,310,500,579,580,735,956,1244,1664]){
   const plan=floorPlan(desks,'',{width,height:490})
   const seats=plan.rooms.flatMap(r=>r.seats)
   expect(new Set(seats.map(s=>s.desk.id)).size).toBe(count)
   const header=plan.narrow?34:42
   const label=plateHeight
   expect(seats.every(s=>s.size===240&&s.size*5/6===200)).toBe(true)
   for(const room of plan.rooms){
    expect(room.seats.every(s=>{
     const h=s.size*5/6+label
     return s.cx-s.size/2>=room.x&&s.cx+s.size/2<=room.x+room.width&&
      s.cy-h/2>=room.y+header&&s.cy+h/2<=room.y+room.height
    }),width+'px '+count+' seats').toBe(true)
    expect(room.seats.every((a,i)=>room.seats.slice(i+1).every(b=>
     Math.abs(a.cx-b.cx)>=(a.size+b.size)/2||Math.abs(a.cy-b.cy)>=(a.size+b.size)*5/12+label))).toBe(true)
   }
  }
 }
})

it('工牌说明可核对的工作状态，避免给成员贴情绪标签',async()=>{
 const a=desk('a'),b=desk('b')
 const task={id:'x',title:'安排发布',number:'1',status:'in_progress',role:'execute' as const,updated_at:'',blocked:false,priority:'high'}
 b.current=task;b.parallel=[{...task,id:'other'}];b.queue=[{...task,id:'todo',status:'todo'}]
 const html=await render([a,b])
 expect(html).toContain('暂无任务')
 expect(html).toContain('进行中 · 并行 1 · 排队 1')
 expect(html).not.toMatch(/冒烟了|摸鱼中|思考中|抓狂中|每人一席|如何归座/)
})

it('按账号性别分配整套角色，同组超过四人也不跨组，未设置不挤占匹配角色',()=>{
 const staff=Array.from({length:17},(_,i)=>desk(String(i)))
 for(const [i,d] of staff.entries())d.profile!.gender=i===0?null:i%2?'male':'female'
 const cast=castFor(staff)
 expect(castFor([...staff].reverse())).toEqual(cast)
 for(const [gender,pool] of [['male',[0,2,5,7]],['female',[1,3,4,6]]] as const){
  const looks=staff.filter(d=>d.profile!.gender===gender).map(d=>cast.get(d.id))
  expect(looks.sort()).toEqual([...pool,...pool].sort())
 }
 staff[1].profile!.gender='female'
 expect([1,3,4,6]).toContain(castFor(staff).get('1'))
})
