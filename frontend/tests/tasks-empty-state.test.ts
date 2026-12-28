import {afterEach, describe, expect, it, vi} from 'vitest'
import {createRenderer, createSSRApp, h, nextTick, ssrContextKey, unref} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import ElementPlus, {ID_INJECTION_KEY, ZINDEX_INJECTION_KEY} from 'element-plus'
import {useWorkspace} from '../src/stores/workspace'
import TasksPanel from '../src/components/TasksPanel.vue'

vi.mock('vue-router',()=>({useRoute:()=>({params:{}}),useRouter:()=>({push:vi.fn()})}))
afterEach(()=>vi.unstubAllGlobals())

// 渲染真实表格和空状态，避免只检查过滤结果却漏掉 Element Plus 自带的空表格。
async function renderPanel(prepare:(state:any)=>void=()=>{},mine=false){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'member',role:'member',active:true}
 store.projects=[{id:'project',name:'已授权项目',members:[{user_id:'member'}]}]
 let state:any
 const panel={...TasksPanel,setup(props:any,context:any){
  state=(TasksPanel as any).setup(props,context)
  state.loading.value=false
  prepare(state)
  return state
 }}
 const app=createSSRApp(panel,{createKey:0,mine})
 app.use(pinia).use(ElementPlus)
 app.provide(ID_INJECTION_KEY,{prefix:301,current:0})
 app.provide(ZINDEX_INJECTION_KEY,{current:0})
 return {html:await renderToString(app),state,store}
}

function expectOnlyEmpty(html:string){
 expect(html.match(/class="el-empty"/g)).toHaveLength(1)
 for(const marker of ['暂无数据','desktop-tasks','mobile-tasks','table-footer','el-pagination'])expect(html).not.toContain(marker)
}

describe('任务中心的空结果与可执行操作',()=>{
 it.each([true,false])('无授权项目时没有空记录循环或重复建单入口，个人视图 %s',async mine=>{
  const {html}=await renderPanel(s=>{s.store.projects=[]},mine)
  expect(html).toContain('联系项目负责人')
  expect(html).not.toMatch(/查看全部记录|创建第一项任务|筛选与排序/)
 })
 it('暂停无匹配时只显示一处空状态，清空任务筛选保留顶部项目和客户',async()=>{
  vi.stubGlobal('fetch',vi.fn(async()=>new Response('[]')))
  const {html,state,store}=await renderPanel(s=>{
   s.store.projectId='project'
   s.store.customerId='customer'
   s.filters.value.status='paused'
  })
  expectOnlyEmpty(html)
  expect(html).toContain('清空筛选')
  expect(html).not.toContain('创建第一项任务')
  await unref(state.emptyState).action.run()
  expect(state.filters.value.status).toBe('')
  expect([store.projectId,store.customerId]).toEqual(['project','customer'])
 })
 it.each(['关键词','类型','团队','执行人','待认领','快捷条件','我的相关任务'])('%s无匹配时提供清空筛选',async kind=>{
  const {html}=await renderPanel(s=>{
   if(kind==='关键词')s.filters.value.q='不存在的标题'
   if(kind==='类型')s.filters.value.type='bug'
   if(kind==='团队')s.filters.value.team_id='team'
   if(kind==='执行人')s.filters.value.assignee_id='other'
   if(kind==='待认领')s.unassigned.value=true
   if(kind==='快捷条件')s.setQuickFilter('blocked')
   if(kind==='我的相关任务')s.setTaskScope('related')
  })
  expectOnlyEmpty(html)
  expect(html).toContain('清空筛选')
  expect(html).not.toContain('创建第一项任务')
 })
 it('只有顶部范围时提供明确的范围重置操作',async()=>{
  const {html,state,store}=await renderPanel(s=>{s.store.projectId='project';s.store.customerId='customer'})
  expectOnlyEmpty(html)
  expect(html).toContain('清空项目和客户筛选')
  expect(html).not.toContain('创建第一项任务')
  unref(state.emptyState).action.run()
  expect([store.projectId,store.customerId]).toEqual(['',''])
 })
 it('无条件且无任务时，允许创建的成员可以直接打开新建表单',async()=>{
  const {html,state}=await renderPanel()
  expectOnlyEmpty(html)
  expect(html).toContain('创建第一项任务')
  unref(state.emptyState).action.run()
  expect(state.dialog.value).toBe(true)
  const denied=await renderPanel(s=>{s.store.user.active=false})
  expectOnlyEmpty(denied.html)
  expect(denied.html).not.toContain('创建第一项任务')
 })
 it('第一次打开个人列表，有可用项目时可以直接给自己添待办',async()=>{
  const {html,state}=await renderPanel(s=>{
   s.store.projects[0].team_ids=['t']
   s.store.customers=[{id:'customer'}]
  },true)
  expectOnlyEmpty(html)
  expect(html).toContain('添加待办')
  unref(state.emptyState).action.run()
  expect(state.dialog.value).toBe(true)
  expect(state.entryMode.value).toBe('todo')
 })
 it('个人待办为空不等于整个任务中心没有任务',async()=>{
  const {html,state}=await renderPanel(()=>{},true)
  expectOnlyEmpty(html)
  expect(html).not.toContain('创建第一项任务')
  expect(html).toContain('查看全部记录')
  unref(state.emptyState).action.run()
  expect(state.mineView.value).toBe('all')
 })
 it('读取中和读取失败不会把用户引导到创建任务',async()=>{
  const pending=await renderPanel(s=>{s.loading.value=true})
  expect(pending.html).not.toContain('el-empty')
  expect(pending.html).not.toContain('创建第一项任务')
  const failed=await renderPanel(s=>{s.loadFailed.value=true})
  expectOnlyEmpty(failed.html)
  expect(failed.html).toContain('重新加载')
  expect(failed.html).not.toContain('创建第一项任务')
 })
 it('有记录时保留桌面表格、移动卡片和一处分页',async()=>{
  const {html}=await renderPanel(s=>{s.rows.value=[{id:'one',title:'测试任务',status:'todo'}]})
  expect(html).toContain('desktop-tasks')
  expect(html).toContain('mobile-tasks')
  expect(html.match(/class="table-footer"/g)).toHaveLength(1)
  expect(html).toContain('el-pagination')
  expect(html).not.toContain('class="el-empty"')
 })
 it('暂停筛空后清空条件只刷新一次，回到第一页并恢复有数据的列表',async()=>{
  const tasks=Array.from({length:24},(_,i)=>({id:String(i),title:'待开始'+i,status:'todo'}))
  const fetcher=vi.fn(async(url:string)=>new Response(JSON.stringify(url.includes('status=paused')?[]:tasks)))
  vi.stubGlobal('fetch',fetcher)
  const renderer=createRenderer({
   createElement:()=>({}),createText:()=>({}),createComment:()=>({}),patchProp:()=>{},
   setText:()=>{},setElementText:()=>{},parentNode:()=>null,nextSibling:()=>null,insert:()=>{},remove:()=>{}
  })
  const pinia=createPinia()
  useWorkspace(pinia).user={id:'member',role:'member'}
  const app=renderer.createApp({...TasksPanel,render:()=>h('div')},{createKey:0})
  app.use(pinia).provide(ssrContextKey,{modules:new Set()}).directive('loading',{}).mount({})
  const state=(app as any)._instance.setupState
  async function settle(){await nextTick();await vi.waitFor(()=>expect(state.loading).toBe(false))}
  try{
   await settle()
   state.page=2
   expect(state.pagedRows).toHaveLength(4)
   state.filters.status='paused'
   await settle()
   expect(state.pagedRows).toHaveLength(0)
   fetcher.mockClear()
   await state.emptyState.action.run()
   await settle()
   expect(fetcher).toHaveBeenCalledTimes(1)
   expect(state.page).toBe(1)
   expect(state.pagedRows).toHaveLength(20)
  }finally{app.unmount()}
 })
})

describe('任务日期筛选',()=>{
 it('已完成列表清空日期保留原来的范围和任务，不请求待办，不提示 AI 未确认',async()=>{
  const fetch=vi.fn(async()=>new Response('[]'))
  vi.stubGlobal('fetch',fetch)
  const {state:s,html}=await renderPanel(s=>{
   s.setMineView('completed')
   s.showFilters.value=true
   s.rows.value=[{id:'done',status:'accepted',title:'上月任务',accepted_at:'2026-11-15',due_date:'2026-11-17'}]
   s.applyDates('month','2026-12-17')
  },true)
  expect(html).toContain('没有符合筛选条件的任务')
  await s.emptyState.value.action.run()
  expect(s.mineView.value).toBe('completed')
  expect(s.dateField.value).toBe('completed_at')
  expect(s.filteredRows.value.map((r:any)=>r.id)).toEqual(['done'])
  expect(s.quickOptions.value.map((r:any)=>r.key)).toEqual(['all'])
  expect(fetch).not.toHaveBeenCalled()
 })
 it('仅在可以操作时展示待确认执行的快捷筛选',async()=>{
  const {state:s}=await renderPanel(s=>{
   s.showFilters.value=true
   s.rows.value=[
    {id:'a',status:'todo',allowed_actions:['set_ai_execution']},
    {id:'b',status:'todo',allowed_actions:[]},
    {id:'c',status:'accepted'},
    {id:'d',status:'todo',execution_mode:'remote',allowed_actions:['set_ai_execution']}]
  })
  expect(s.quickOptions.value.find((r:any)=>r.key==='ai_unconfirmed')?.count).toBe(1)
  s.rows.value=s.rows.value.slice(0,1)
  expect(s.quickOptions.value.some((r:any)=>r.key==='ai_unconfirmed')).toBe(false)
 })
 it.each([false,true])('筛选范围包含首尾两天，并与项目、团队、快捷计数、导出勾选一致，个人视图 %s',async mine=>{
  const {state,html}=await renderPanel(s=>{
   s.showFilters.value=true
   s.rows.value=[
    {id:'a',project_id:'project',owner_team_id:'t',status:'todo',created_at:'2026-06-30T16:00:00Z'},
    {id:'b',project_id:'project',owner_team_id:'t',status:'todo',created_at:'2026-07-02T15:59:59Z'},
    {id:'c',project_id:'project',owner_team_id:'t',status:'todo',created_at:'2026-07-02T16:00:00Z'},
    {id:'d',project_id:'project',owner_team_id:'other',status:'todo',created_at:'2026-07-01'},
    {id:'e',project_id:'project',owner_team_id:'t',status:'todo'}].map(row=>({...row,assignee_id:'member'}))
   s.filters.value.team_id='t'
   s.dateField.value='created_at'
   s.dateStart.value='2026-07-01'
   s.dateEnd.value='2026-07-02'
  },mine)
  expect(html).toMatch(/时间字段/)
  expect(html).toMatch(/开始日期/)
  expect(html).toMatch(/结束日期/)
  expect(state.filteredRows.value.map((row:any)=>row.id).sort()).toEqual(['a','b'])
  expect(state.quickOptions.value[0].count).toBe(2)
  expect(state.activeCriteria.value.join(' ')).toContain('创建时间 2026-07-01 – 2026-07-02')
  state.clearDates()
  expect(state.filteredRows.value).toHaveLength(4)
 })
 it('范围支持只选开始或结束日期、切换送验与完成时间、跨月和按本周筛选',async()=>{
  const {state:s}=await renderPanel()
  s.rows.value=[{id:'a',status:'accepted',due_date:'2026-11-30',latest_delivery_at:'2026-11-25T23:00:00Z',completed_at:'2026-12-02'},
   {id:'b',status:'in_progress',due_date:'2026-12-04',updated_at:'2026-12-06T15:59:59Z'},
   {id:'c',status:'accepted',accepted_at:'2026-12-06T16:00:00Z'}]
  const ids=()=>s.filteredRows.value.map((r:any)=>r.id).sort()
  s.dateEnd.value='2026-11-30'
  expect(ids()).toEqual(['a'])
  s.dateStart.value='2026-12-01'
  expect(ids()).toEqual([])
  s.dateEnd.value=''
  expect(ids()).toEqual(['b'])
  s.applyDates('week','2026-12-03')
  expect(ids()).toEqual(['a','b'])
  s.dateField.value='updated_at'
  expect(ids()).toEqual(['b'])
  s.dateField.value='completed_at'
  expect(ids()).toEqual(['a'])
  s.applyDates('month','2026-12-09')
  expect(ids()).toEqual(['a','c'])
  s.dateField.value='latest_delivery_at'
  expect(ids()).toEqual([])
  s.applyDates('today','2026-11-26')
  expect(ids()).toEqual(['a'])
 })
})

describe('任务搜索与按需筛选',()=>{
 it.each([false,true])('默认保留搜索、常用状态和范围，开关内仍有完整筛选，个人视图 %s',async mine=>{
  const {html}=await renderPanel(s=>{
   s.rows.value=[{id:'a',status:'todo',title:'示例',assignee_id:'member'}]
  },mine)
  expect(html).toContain('搜索标题或编号')
  expect(html).toContain('aria-controls="task-filters"')
  expect(html).not.toMatch(/草稿仅保存|平铺行内操作|显示全部列|清除筛选|AI未确认|执行人筛选/)
  if(mine){
   const text=html.replace(/<[^>]+>/g,'')
   expect(text).toContain('现在能做 1')
   expect(text).toContain('待我验收 0')
   expect(text).toContain('可认领 0')
  }else expect(html.replace(/<[^>]+>/g,'')).not.toContain('待我验收 0')
  const expanded=await renderPanel(s=>{s.showFilters.value=true;s.sortField.value='due_date'},mine)
  for(const label of ['任务状态','全部类型','全部团队','执行人筛选','任务排序字段','任务排序方向','显示全部列']){
   expect(expanded.html).toContain(label)
  }
  expect(expanded.html.includes('待认领')).toBe(!mine)
 })
 it('待认领与数量使用同一组数据，收起筛选后仍能看见生效条件并清空',async()=>{
  const {html,state}=await renderPanel(s=>{
    s.unassigned.value=true
    s.rows.value=[{id:'1',title:'未领',status:'todo'},{id:'2',title:'已领',status:'todo',assignee_id:'member'}]
  })
  expect(unref(state.quickOptions).find((q:any)=>q.key==='all').count).toBe(1)
  expect(html).toContain('待认领')
  expect(html).toContain('清除筛选')
 })
})
