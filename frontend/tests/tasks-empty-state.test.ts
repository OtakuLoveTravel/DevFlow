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

describe('常驻任务搜索栏',()=>{
 it.each([false,true])('搜索和筛选在首屏同一栏展示，个人视图 %s',async mine=>{
  const {html}=await renderPanel(s=>{s.sortField.value='due_date'},mine)
  const bar=html.split('role="search"')[1].split('task-scope-controls')[0]
  for(const label of ['搜索标题或编号','任务状态','全部类型','全部团队','执行人筛选','任务排序字段','任务排序方向']){
   expect(bar).toContain(label)
  }
  expect(bar).not.toContain('task-extra')
  expect(bar.includes('待认领')).toBe(!mine)
 })
})
