import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import {createRenderer,h,nextTick,ssrContextKey} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import DeploymentsPanel from '../src/components/DeploymentsPanel.vue'
import ImportsPanel from '../src/components/ImportsPanel.vue'
import OrganizationPanel from '../src/components/OrganizationPanel.vue'
import SettingsPanel from '../src/components/SettingsPanel.vue'
import TaskDetail from '../src/components/TaskDetail.vue'

vi.mock('element-plus',()=>({ElMessage:{error:vi.fn(),warning:vi.fn(),success:vi.fn()},ElMessageBox:{}}))
vi.mock('vue-router',()=>({useRoute:()=>({params:{}}),useRouter:()=>({push:vi.fn()})}))

// 只运行各页的真实 setup、计算属性及 watch，避免依赖浏览器布局。
const renderer=createRenderer<object,object>({
 createElement:()=>({}),createText:()=>({}),createComment:()=>({}),setText:()=>{},setElementText:()=>{},
 parentNode:()=>null,nextSibling:()=>null,insert:()=>{},remove:()=>{},patchProp:()=>{}
})
async function mount(component:any,props={}){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'u',name:'测试成员',role:'admin'}
 store.projects=[{id:'a',name:'项目甲'},{id:'b',name:'项目乙'}]
 vi.spyOn(store,'refresh').mockResolvedValue(undefined)
 const app=renderer.createApp({...component,render:()=>h('div')},props)
 app.use(pinia).provide(ssrContextKey,{modules:new Set()})
 app.mount({})
 for(let i=0;i<20;i++)await Promise.resolve()
 await nextTick()
 return {state:(app as any)._instance.setupState,store,app}
}
const ids=(rows:{id:string}[])=>rows.map(row=>row.id)
beforeEach(()=>vi.stubGlobal('fetch',vi.fn(async()=>new Response('[]'))))
afterEach(()=>vi.unstubAllGlobals())

describe('管理页面和工时表的时间排序',()=>{
 it('项目默认最新在前，在分页前按创建时间排列，历史项目按原入库顺序倒排',async()=>{
  const {state,store,app}=await mount(OrganizationPanel)
  const current=Array.from({length:23},(_,i)=>({
   id:String(i+1),name:'内部项目',created_at:'2026-12-'+String(i+1).padStart(2,'0'),status:'active'
  }))
  store.projects=[{id:'z',name:'早期甲'},{id:'a',name:'早期乙',created_at:null},
   ...current,{id:'new',name:'跨区新项目',created_at:'2026-12-22T17:30:00Z',status:'paused'}]
  const original=ids(store.projects)
  state.tab='projects'
  await nextTick()
  expect(ids(state.pagedRows).slice(0,3)).toEqual(['new','23','22'])
  state.page=2
  expect(ids(state.pagedRows)).toEqual(['4','3','2','1','a','z'])
  state.toggleProjectSort()
  expect(state.page).toBe(1)
  expect(ids(state.pagedRows)[0]).toBe('1')
  state.tab='users';await nextTick()
  state.tab='projects';await nextTick()
  expect(ids(state.pagedRows)[0]).toBe('new')
  state.keyword='内部';state.quick='active';await nextTick()
  expect(ids(state.pagedRows)[0]).toBe('23')
  expect(ids(store.projects)).toEqual(original)
  app.unmount()
 })
 it('从项目后页新增成功回到第一页顶部，编辑项目保留原页',async()=>{
  const {state,store,app}=await mount(OrganizationPanel)
  store.projects=Array.from({length:22},(_,i)=>({id:String(i),name:'历史',manager_ids:['u']}))
  state.tab='projects';await nextTick()
  state.page=2
  state.open('projects',store.projects[0])
  await state.save()
  expect(state.page).toBe(2)
  state.open('projects')
  state.form.name='新项目'
  vi.mocked(fetch).mockClear()
  await state.save()
  expect(fetch).not.toHaveBeenCalled()
  state.form.manager_ids=['u']
  await state.save()
  expect(state.page).toBe(1)
  app.unmount()
 })
 it('实施组以实际最新维护时刻排序，跨时区且不改变组内组件顺序',async()=>{
  const {state,app}=await mount(DeploymentsPanel)
  state.rows=[
   {id:'a1',project_id:'a',updated_at:'2026-12-14T01:00:00+08:00'},
   {id:'a2',project_id:'a',updated_at:'2026-12-13T20:00:00Z'},
   {id:'b1',project_id:'b',updated_at:'2026-12-13T19:00:00Z'},
   {id:'empty',project_id:'c'}
  ]
  state.onSortChange({prop:'updated_at',order:'ascending'})
  expect(state.pagedRows.map((r:any)=>r.project_id)).toEqual(['b','a','c'])
  expect(state.pagedRows[1].updated_at).toBe('2026-12-13T20:00:00Z')
  expect(ids(state.pagedRows[1].components)).toEqual(['a1','a2'])
  app.unmount()
 })
 it('导入批次按筛选后的全量排序，回到第一页，取消后恢复原序',async()=>{
  const {state,app}=await mount(ImportsPanel)
  state.batches=Array.from({length:25},(_,i)=>({id:String(i),source_name:'台账',created_at:'2026-12-'+String(i+1).padStart(2,'0')}))
  state.batches.push({id:'hidden',source_name:'其他',created_at:'2026-12-31'})
  state.keyword='台账'
  state.batchPage=2
  state.onSortChange({prop:'created_at',order:'descending'})
  expect(state.batchPage).toBe(1)
  expect(state.batchRows[0].id).toBe('24')
  state.batchPage=2
  expect(ids(state.batchRows)).toEqual(['4','3','2','1','0'])
  state.onSortChange({prop:'created_at',order:null})
  expect(state.batchRows[0].id).toBe('0')
  app.unmount()
 })
 it('组织容量按分钟比较，里程碑、可用性切换时排序复位，起止日期独立排序',async()=>{
  const {state,store,app}=await mount(OrganizationPanel)
  store.users=[{id:'a',weekly_capacity:1200},{id:'b',weekly_capacity:600}]
  state.onSortChange({prop:'weekly_capacity',order:'ascending'})
  expect(ids(state.pagedRows)).toEqual(['b','a'])
  store.milestones=[{id:'a',due_date:null},{id:'b',due_date:'2026-12-12'}]
  state.tab='milestones'
  await nextTick()
  expect(state.tableSort).toBeUndefined()
  state.onSortChange({prop:'due_date',order:'descending'})
  expect(ids(state.pagedRows)).toEqual(['b','a'])
  state.availability=[{id:'a',start_date:'2026-12-10',end_date:'2026-12-14'},{id:'b',start_date:'2026-12-11',end_date:'2026-12-13'}]
  state.tab='availability'
  await nextTick()
  expect(state.tableSort).toBeUndefined()
  state.onSortChange({prop:'end_date',order:'ascending'})
  expect(ids(state.pagedRows)).toEqual(['b','a'])
  state.onSortChange({prop:'start_date',order:'ascending'})
  expect(ids(state.pagedRows)).toEqual(['a','b'])
  app.unmount()
 })
 it('设置中凭证和备份各自排序，永久有效的凭证双向排在末尾',async()=>{
  const {state,app}=await mount(SettingsPanel)
  state.credentials=[{id:'forever',permanent:true,expires_at:null},{id:'early',expires_at:'2026-12-04'},{id:'late',expires_at:'2026-12-18'}]
  state.backups=[{id:'b1',created_at:'2026-12-10'},{id:'b2',created_at:'2026-12-02'}]
  state.onCredentialSortChange({prop:'expires_at',order:'ascending'})
  expect(ids(state.credentialRows)).toEqual(['early','late','forever'])
  state.onCredentialSortChange({prop:'expires_at',order:'descending'})
  state.onBackupSortChange({prop:'created_at',order:'ascending'})
  expect(ids(state.backupRows)).toEqual(['b2','b1'])
  expect(ids(state.credentialRows)).toEqual(['late','early','forever'])
  expect(state.credentialSort.prop).toBe('expires_at')
  app.unmount()
 })
 it('工时按实际分钟与发生日期排序，保留零工时与相同日期的原始顺序',async()=>{
  const {state,app}=await mount(TaskDetail,{id:'task'})
  state.logs=[{id:'a',work_date:'2026-12-13',minutes:600},{id:'b',work_date:'2026-12-14',minutes:90},{id:'c',work_date:'2026-12-13',minutes:0}]
  state.onSortChange({prop:'minutes',order:'ascending'})
  expect(ids(state.logRows)).toEqual(['c','b','a'])
  state.onSortChange({prop:'work_date',order:'descending'})
  expect(ids(state.logRows)).toEqual(['b','a','c'])
  expect(ids(state.logs)).toEqual(['a','b','c'])
  app.unmount()
 })
})
