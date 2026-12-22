import {afterEach,describe,expect,it,vi} from 'vitest'
import {createRenderer,createSSRApp,h,nextTick,ssrContextKey} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import ElementPlus,{ID_INJECTION_KEY,ZINDEX_INJECTION_KEY} from 'element-plus'
import {useWorkspace} from '../src/stores/workspace'
import QuickFilters from '../src/components/QuickFilters.vue'
import CustomersPanel from '../src/components/CustomersPanel.vue'
import DeploymentsPanel from '../src/components/DeploymentsPanel.vue'
import TimelinePanel from '../src/components/TimelinePanel.vue'

function workspace(role:string){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'u',name:'同事',role}
 store.users=[{id:'u',name:'同事'},{id:'inactive',name:'历史成员',active:false},{id:'other',name:'其他项目成员'}]
 store.projects=[{id:'p',name:'项目',manager_ids:['u'],members:[{user_id:'u'},{user_id:'inactive'}]}]
 store.customers=[{id:'c',name:'客户'}]
 store.projectCustomers=[{id:'pc',project_id:'p',customer_id:'c',git_branch:'main'}]
 return {pinia,store}
}
async function render(component:any,props:Record<string,string>,role:string){
 const {pinia}=workspace(role)
 const app=createSSRApp(component,props).use(pinia).use(ElementPlus)
 app.provide(ID_INJECTION_KEY,{prefix:1100,current:0}).provide(ZINDEX_INJECTION_KEY,{current:0})
 return renderToString(app)
}
const renderer=createRenderer<object,object>({
 createElement:()=>({}),createText:()=>({}),createComment:()=>({}),setText:()=>{},setElementText:()=>{},
 parentNode:()=>null,nextSibling:()=>null,insert:()=>{},remove:()=>{},patchProp:()=>{}
})
async function mount(component:any){
 vi.stubGlobal('fetch',vi.fn(async()=>new Response('[]')))
 const {pinia,store}=workspace('manager')
 const app=renderer.createApp({...component,render:()=>h('div')})
 app.use(pinia).provide(ssrContextKey,{modules:new Set()}).mount({})
 for(let i=0;i<20;i++)await Promise.resolve()
 await nextTick()
 vi.mocked(fetch).mockClear()
 return {store,app,state:(app as any)._instance.setupState}
}
afterEach(()=>vi.unstubAllGlobals())

it('没有匹配项的标签隐藏，选中后变为零条时仍可切回全部',async()=>{
 const options=[{value:'all',label:'全部',count:3},{value:'todo',label:'需处理',count:2},{value:'error',label:'错误',count:0}]
 const render=(modelValue:string)=>renderToString(createSSRApp(QuickFilters,{options,modelValue}))
 expect(await render('all')).not.toContain('错误')
 const selected=await render('error')
 expect(selected).toContain('错误')
 expect(selected).toContain('全部')
 expect(selected).not.toContain('重置')
})
describe('甘特、实施、客户和分支的列表头',()=>{
 for(const [page,component,mode,filter,action] of [
  ['客户',CustomersPanel,'customers','客户快捷筛选','新增客户'],
  ['分支',CustomersPanel,'branches','分支快捷筛选','新增项目客户分支'],
  ['实施',DeploymentsPanel,'','实施快捷筛选','新增实施配置'],
  ['甘特',TimelinePanel,'','甘特快捷筛选','']
 ] as const){
  it(page+'搜索和操作共享一行，查看者可搜索，空列表不展示筛选',async()=>{
   for(const role of ['manager','viewer']){
    const html=await render(component,mode?{mode}:{},role)
    const header=html.match(/<header [^>]*class="list-page-header"[^>]*>([\s\S]*?)<\/header>/)?.[1]
    if(!['实施','甘特'].includes(page))expect(header).toContain(filter)
    else expect(header).not.toContain(filter)
    expect(header).toContain('list-keyword-input')
    if(action){
     const actions=header?.slice(header.indexOf('list-page-actions'),header.indexOf('quick-filters'))
     expect(actions).toContain('list-keyword-input')
     if(role==='viewer')expect(html).not.toContain(action)
     else expect(actions).toContain(action)
    }
   }
  })
 }
 it('只读角色生效后关闭客户和分支编辑器，旧事件不能写入',async()=>{
  const {store,state,app}=await mount(CustomersPanel)
  state.edit(store.customers[0])
  state.editLink(store.projectCustomers[0])
  expect(state.customerDialog&&state.linkDialog).toBe(true)
  store.user!.role='viewer'
  state.edit(store.customers[0])
  state.editLink(store.projectCustomers[0])
  await state.save()
  await state.saveLink()
  expect(state.customerDialog||state.linkDialog).toBe(false)
  expect(fetch).not.toHaveBeenCalled()
  app.unmount()
 })
 it('实施人员可选停用的项目成员，只读角色不发送详情、凭据或写入请求',async()=>{
  const {store,state,app}=await mount(DeploymentsPanel)
  await state.open()
  expect(state.assignmentsLocked).toBe(false)
  expect(state.projectMembers.map((u:any)=>u.id)).toEqual(['u','inactive'])
  state.editing='d'
  state.form.can_manage_deployers=false
  expect(state.assignmentsLocked).toBe(true)
  Object.assign(state.form,{name:'配置',customer_id:'c',server_password:'test',database_password:'test'})
  store.user!.role='viewer'
  state.rows=[{id:'d',project_id:'p',customer_id:'c',name:'部署组件',server_username:'hidden',notes:'hidden'}]
  state.keyword='hidden'
  expect(state.filteredGroups).toHaveLength(0)
  state.keyword='部署组件'
  expect(state.filteredGroups).toHaveLength(1)
  state.openGroup({id:'group'})
  expect(state.groupOpen).toBe(true)
  await state.open()
  await state.open({id:'d'})
  state.editing='d'
  await state.viewSource()
  await state.reveal('server')
  await state.save()
  expect(state.dialog||state.sourceOpen).toBe(false)
  expect(state.form.server_password||state.form.database_password).toBeFalsy()
  expect(fetch).not.toHaveBeenCalled()
  app.unmount()
 })
})
