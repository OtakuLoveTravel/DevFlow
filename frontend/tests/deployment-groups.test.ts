import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import {createRenderer,h,ssrContextKey,nextTick} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import DeploymentsPanel from '../src/components/DeploymentsPanel.vue'
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn(),info:vi.fn()},ElMessageBox:{}}))
type Node={children:Node[];parent?:Node;text?:string}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:text=>({children:[],text}),createComment:()=>({children:[]}),setText:(n,t)=>{n.text=t},setElementText:(n,t)=>{n.text=t},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
function mount(component:any,props:any={}){const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'u',name:'甲',role:'manager'};store.projects=[{id:'p',name:'Alpha项目',manager_ids:['u']}];store.customers=[{id:'c',name:'Beta客户'}];store.users=[{id:'u',name:'张三'},{id:'v',name:'李四'}];store.teams=[{id:'t',name:'研发部'}];const app=renderer.createApp({...component,render:()=>h('div')},props);app.provide(ssrContextKey,{modules:new Set()});app.use(pinia);app.directive('loading',{});app.mount({children:[]});return{state:(app as any)._instance.setupState,store,app}}
async function flush(){for(let i=0;i<12;i++)await Promise.resolve();await nextTick()}
beforeEach(()=>{vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify([]))))})
afterEach(()=>{vi.unstubAllGlobals()})
describe('客户项目实施档案聚合',()=>{
 it('成员按项目与客户查看组件，只有本人有维护权的组件可打开编辑器',async()=>{
  const {state,store,app}=mount(DeploymentsPanel)
  await flush()
  store.user!.role='member'
  store.projects=[{id:'p',name:'项目',manager_ids:[]}]
  store.projectId='p'
  store.customerId='c'
  await flush()
  const summary={id:'a',project_id:'p',customer_id:'c',can_edit:false,name:'只读组件',notes:'不可搜索的说明'}
  const editable={id:'b',project_id:'p',customer_id:'c',can_edit:true,name:'负责的组件'}
  state.rows=[summary,editable,{...summary,id:'x',customer_id:'other'},{...summary,id:'y',project_id:'other'}]
  expect(state.managedProjects).toEqual([])
  expect(state.filteredGroups).toHaveLength(1)
  const requests=vi.mocked(fetch).mock.calls
  const url=new URL(String(requests.at(-1)![0]),'https://example.test')
  expect(url.searchParams.get('project_id')).toBe('p')
  expect(url.searchParams.get('customer_id')).toBe('c')
  state.openGroup(state.filteredGroups[0])
  expect(state.activeGroup.components.map((r:any)=>r.id)).toEqual(['a','b'])
  state.keyword='不可搜索的说明'
  expect(state.filteredGroups).toHaveLength(0)
  const before=requests.length
  await state.open(summary)
  expect(state.dialog).toBe(false)
  expect(requests).toHaveLength(before)
  expect(state.canEditRow(editable)).toBe(true)
  expect(state.canEditRow(summary)).toBe(false)
  state.rows=[summary]
  expect(state.groupHasEditableRows).toBe(false)
  store.customerId='other'
  await nextTick()
  expect(state.groupOpen).toBe(false)
  app.unmount()
 })
 it('详情返回时维护权已撤销，退回只读档案，不再允许提交或查看原件',async()=>{
  const {state,app}=mount(DeploymentsPanel)
  await flush()
  const row={id:'d',project_id:'p',customer_id:'c',can_edit:true,name:'组件',server_username:'原账号'}
  state.rows=[row]
  vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({id:'d',project_id:'p',customer_id:'c',can_edit:false,name:'组件'})))
  await state.open(row)
  await flush()
  expect(state.dialog).toBe(false)
  expect(state.rows[0]?.server_username).toBeUndefined()
  const before=vi.mocked(fetch).mock.calls.length
  await state.save()
  await state.viewSource()
  await state.reveal('server')
  expect(fetch).toHaveBeenCalledTimes(before)
  app.unmount()
 })
 it('同一客户项目多环境组件归一档案，混合状态且服务器去重，不修改源记录',async()=>{const {state,app}=mount(DeploymentsPanel);await flush();state.rows=[{id:'a',project_id:'p',customer_id:'c',environment:'production',status:'deployed',server_ip:'10.0.0.1',implementation_owner_names:['甲']},{id:'b',project_id:'p',customer_id:'c',environment:'test',status:'deploying',server_ip:'10.0.0.1',implementation_owner_names:['甲','乙']},{id:'c',project_id:'q',customer_id:'c',status:'deployed'}];expect(state.groupedRows).toHaveLength(2);const group=state.groupedRows[0];expect(group.components).toHaveLength(2);expect(group.status_label).toContain('混合');expect(group.server_count).toBe(1);expect(group.implementation_owner_names).toEqual(['甲','乙']);expect(state.rows).toHaveLength(3);app.unmount()})
 it('搜索命中任一授权组件保留完整已授权组，按组分页，清空恢复',async()=>{const {state,app}=mount(DeploymentsPanel);await flush();state.rows=[{id:'a',project_id:'p',customer_id:'c',name:'前端组件',server_ip:'AlphaHost'},{id:'b',project_id:'p',customer_id:'c',name:'后端组件'},{id:'c',project_id:'q',customer_id:'c',name:'其他'}];state.page=2;state.keyword=' alphahost ';await nextTick();expect(state.page).toBe(1);expect(state.filteredGroups).toHaveLength(1);expect(state.filteredGroups[0].components).toHaveLength(2);expect(state.pagedRows).toHaveLength(1);state.keyword='';expect(state.filteredGroups).toHaveLength(2);app.unmount()})
 it('嵌入客户项目严格交集且只使用已加载授权记录，开组不再请求扩大范围',async()=>{const {state,app}=mount(DeploymentsPanel,{projectId:'p',customerId:'c',projectCustomerId:'pair'});await flush();state.rows=[{id:'a',project_id:'p',customer_id:'c',project_customer_id:'pair'},{id:'b',project_id:'p',customer_id:'other',project_customer_id:'other'},{id:'c',project_id:'q',customer_id:'c',project_customer_id:'pair'}];expect(state.groupedRows).toHaveLength(1);const calls=vi.mocked(fetch).mock.calls.length;state.openGroup(state.groupedRows[0]);await nextTick();expect(state.activeGroup.components.map((r:any)=>r.id)).toEqual(['a']);expect(vi.mocked(fetch).mock.calls.length).toBe(calls);app.unmount()})
 it('组内新增固定客户项目且组件名称去掉归档来源后缀',async()=>{const {state,app}=mount(DeploymentsPanel);await flush();state.rows=[{id:'a',project_id:'p',customer_id:'c',project_customer_id:'pair',name:'应用前端 · 部署文档 · Sheet1:12 · abcdef12'}];const group=state.groupedRows[0];state.openGroup(group);await state.open(undefined,group);await nextTick();expect(state.form.project_id).toBe('p');expect(state.form.customer_id).toBe('c');expect(state.form.project_customer_id).toBe('pair');expect(state.fixedPair.id).toBe(group.id);expect(state.componentName(state.rows[0])).toBe('应用前端');app.unmount()})

})
