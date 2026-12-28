import {afterEach,describe,expect,it,vi} from 'vitest'
import {createRenderer,h,nextTick,ssrContextKey} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import Dashboard from '../src/components/Dashboard.vue'
import RoleWorkbench from '../src/components/RoleWorkbench.vue'
import type {Row} from '../src/domain'

vi.mock('element-plus',()=>({ElMessage:{error:vi.fn(),success:vi.fn()}}))
type Node={children:Node[],parent?:Node}
const renderer=createRenderer<Node,Node>({
 createElement:()=>({children:[]}),createText:()=>({children:[]}),createComment:()=>({children:[]}),
 setText:()=>{},setElementText:()=>{},parentNode:n=>n.parent||null,nextSibling:()=>null,patchProp:()=>{},
 insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{}
})
const asOf=new Date('2026-12-14T08:00:00Z')
const task=(project_id:string,owner_team_id='t')=>({id:project_id+owner_team_id,project_id,owner_team_id,assignee_id:'worker',customer_id:'c'+project_id,status:'in_progress'})
const rows=[task('a'),task('b'),task('b','other'),task('outside','unknown')]
const ids=(items:Row[])=>items.map(t=>t.id)
const answer=(data:unknown)=>new Response(JSON.stringify(data))
async function flush(){await nextTick();for(let i=0;i<18;i++)await Promise.resolve();await nextTick()}
function setup(){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'manager',role:'manager',name:'主管'}
 store.users=[{id:'worker',name:'成员'}]
 store.projects=['a','b','outside'].map(id=>({id,manager_ids:id==='outside'?[]:['manager']}))
 store.teams=['t','other'].map(id=>({id,manager_id:'manager',members:[{user_id:'worker'}]}))
 store.projectId='a';store.customerId='ca'
 vi.stubGlobal('fetch',vi.fn(async(path:string)=>{
  const url=new URL(path,'http://local'),params=url.searchParams
  const scoped=rows.filter(t=>['project_id','customer_id','owner_team_id'].every(key=>{
   const id=params.get(key==='owner_team_id'?'team_id':key)
   return !id||(t as Row)[key]===id
  }))
  return answer(url.pathname.endsWith('/tasks')?scoped:{by_member:[{user_id:'worker',actual_minutes:scoped.length*30}]})
 }))
 function mount(component:any,props:Row={}){
  const app=renderer.createApp({...component,render:()=>h('div')},{organization:true,...props})
  app.provide(ssrContextKey,{modules:new Set()});app.use(pinia);app.directive('loading',{});app.mount({children:[]})
  return {state:(app as any)._instance.setupState,app}
 }
 return {mount,store}
}
afterEach(()=>vi.unstubAllGlobals())
it('本人有执行工作时首页优先个人队列，计数能打开真实任务，排除其他项目',async()=>{
 const {mount,store}=setup()
 store.user={...store.user!,role:'admin'}
 const own={...task('a'),assignee_id:'manager',id:'available',allowed_actions:['submit_own','submit']}
 const available={...own,id:'free',assignee_id:null,status:'todo',allowed_actions:['claim_start']}
 const tasks=[own,{...own,id:'blocked',dependency_blocked:true,due_date:'2026-12-01'},
  {...own,id:'waiting',status:'pending_review',acceptor_id:'worker'},
  {...own,id:'review',status:'pending_review',acceptor_id:'manager',allowed_actions:['accept']},
  available,{...available,id:'hidden',project_id:'b'}]
 const {state,app}=mount(RoleWorkbench,{organization:false,tasks,asOf,loading:false})
 expect(state.view).toBe('mine')
 expect(ids(state.filtered).slice(0,2).sort()).toEqual(['available','review'])
 const todo={...own,status:'todo',allowed_actions:['start','submit_own']}
 expect(state.canCompleteNow(todo)).toBe(true)
 expect(state.canCompleteNow({...todo,execution_reserved:true})).toBe(false)
 expect(state.canCompleteNow({...todo,dependency_blocked:true})).toBe(false)
 expect(state.canCompleteNow({...todo,blocked_reason:'等待'})).toBe(false)
 expect(state.canCompleteNow({...todo,status:'pending_review'})).toBe(false)
 for(const [label,expected] of [['现在能做',['available']],['我在等',['blocked','waiting']],['待我验收',['review']],['可认领',['free']]] as const){
  state.pickGroup(label)
  expect(ids(state.filtered).sort()).toEqual(expected)
 }
 state.view='project'
 await flush()
 expect(ids(state.source)).not.toContain('hidden')
 app.unmount()
})
describe('组织页独立的项目与团队范围',()=>{
 it('首页限定客户和项目 A，组织页可选 B 并下钻，首页条件不被覆盖',async()=>{
  const {mount,store}=setup()
  const home=mount(Dashboard,{organization:false}),org=mount(Dashboard)
  await flush()
  expect(ids(home.state.authorizedTasks)).toEqual(['at'])
  const board=mount(RoleWorkbench,{tasks:org.state.authorizedTasks,asOf,loading:false})
  board.state.chosenProject='b';await flush()
  expect(ids(board.state.source)).toEqual(['bt','bother'])
  expect(ids(board.state.closure.rows.effective)).toEqual(['bt','bother'])
  expect(ids(board.state.portfolio[0].rows)).toEqual(['bt','bother'])
  expect([store.projectId,store.customerId]).toEqual(['a','ca'])
  home.app.unmount()
  vi.mocked(fetch).mockClear();store.projectId='b';store.customerId='cb';await flush()
  expect(fetch).not.toHaveBeenCalled()
  board.app.unmount();org.app.unmount()
 })
 it('切入团队视角后清单、闭环和成员下钻覆盖该团队所有项目，不继承隐藏筛选',async()=>{
  const {mount}=setup()
  const {state,app}=mount(RoleWorkbench,{tasks:rows,asOf,loading:false})
  state.chosenProject='b';await flush()
  state.view='team';await flush()
  expect(ids(state.queue.rows).sort()).toEqual(['at','bt'])
  expect(ids(state.closure.rows.effective)).toEqual(['at','bt'])
  expect(ids(state.members[0].tasks)).toEqual(['at','bt'])
  expect(state.members[0]).not.toHaveProperty('actual')
  expect(fetch).not.toHaveBeenCalled()
  state.view='project';await flush()
  expect(ids(state.source)).toEqual(['bt','bother'])
  app.unmount()
 })
 it('成员权限撤回后清空工作台，不回退到个人任务或保留已打开详情',async()=>{
  const {mount,store}=setup()
  store.user={id:'worker',role:'member',name:'成员'}
  const {state,app}=mount(RoleWorkbench,{tasks:rows,asOf,loading:false})
  await flush()
  expect(state.views).toEqual([])
  expect(state.source).toEqual([])
  expect(fetch).not.toHaveBeenCalled()
  app.unmount()
 })
 it('切换团队仅使用当前授权清单，撤权不再显示旧数据',async()=>{
  const {mount,store}=setup()
  const {state,app}=mount(RoleWorkbench,{tasks:rows,asOf,loading:false})
  state.view='team';await flush();state.chosenTeam='other';await flush()
  expect(ids(state.members[0].tasks)).toEqual(['bother'])
  expect(fetch).not.toHaveBeenCalled()
  state.selected='bother';store.teams=[];await flush()
  expect(state.summary).toBeNull()
  expect(state.selected).toBe('')
  app.unmount()
 })
 it('账号切换后只接受新用户的任务列表',async()=>{
  const {mount,store}=setup()
  let resolve!:(value:Response)=>void
  vi.mocked(fetch).mockImplementationOnce(()=>new Promise(done=>resolve=done))
  const {state,app}=mount(Dashboard)
  store.user={id:'new',name:'新主管',role:'manager'}
  await flush()
  resolve(answer([{...task('a'),id:'private'}]));await flush()
  expect(ids(state.authorizedTasks)).not.toContain('private')
  app.unmount()
 })
})

describe('总览用同一份任务处理到期和最近动态',()=>{
 it('切换日期、搜索真实成员和最近更新均先筛再分页，重置后回到角色范围',async()=>{
  const {mount,store}=setup()
  store.projects[0]!.name='星光项目'
  const tasks=Array.from({length:19},(_,i)=>({...task('a'),id:'t'+i,title:'工作'+i,due_date:i%2?'2026-12-15':'2026-12-14',updated_at:'2026-12-'+String(i+1).padStart(2,'0')}))
  const {state,app}=mount(RoleWorkbench,{tasks:[...tasks,{...task('a'),status:'paused',id:'stopped',due_date:'2026-12-14'},{...task('a'),status:'accepted',id:'finished',due_date:'2026-12-14'}],asOf,loading:false})
  state.order='recent';await flush()
  expect(state.paged[0].id).toBe('t18')
  expect(state.filtered).toHaveLength(19)
  state.page=2;state.keyword='工作0';await flush()
  expect(state.page).toBe(1);expect(ids(state.paged)).toEqual(['t0'])
  state.keyword='成员';await flush()
  expect(state.filtered).toHaveLength(19)
  state.keyword='星光';state.pickDeadline('2026-12-14');await flush()
  expect(state.filtered).toHaveLength(10)
  state.pickDeadline('2026-12-15');await flush()
  expect(state.filtered).toHaveLength(9)
  state.view='team';await flush()
  expect(state.filtered).toHaveLength(19);expect(state.keyword).toBe('')
  app.unmount()
 })
})

it('主管按本人管理范围汇总协调，不重复计算逾期且受阻的任务，查看交付不直接发起验收',async()=>{
 const {mount,store}=setup()
 store.projectId='';store.customerId=''
 const normal={...task('a'),id:'normal',owner_ids:['person'],due_date:'2026-12-20'}
 const review={...normal,id:'review',acceptor_id:'manager',status:'pending_review',allowed_actions:['accept','reject']}
 const tasks=[normal,{...normal,id:'blocked',blocked_reason:'等待测试',due_date:'2026-12-10'},review,
  {...review,id:'readonly',allowed_actions:[]},{...normal,id:'outside',project_id:'outside',blocked_reason:'other'}]
 const {state,app}=mount(RoleWorkbench,{organization:false,tasks,asOf,loading:false})
 expect(state.view).toBe('project')
 expect(state.needsReview).toBe(1)
 expect(ids(state.needsCoordination).sort()).toEqual(['blocked','readonly','review'])
 state.pickGroup('需要协调')
 expect(ids(state.filtered).sort()).toEqual(['blocked','readonly','review'])
 state.view='review'
 await flush()
 expect(ids(state.filtered)).toEqual(['review'])
 await state.handle(review)
 expect(state.selected).toBe('review')
 expect(state.action).toBe('deliveries')
 expect(fetch).not.toHaveBeenCalled()
 app.unmount()
})
