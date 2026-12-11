import {beforeEach,describe,expect,it,vi} from 'vitest'
import {createRenderer,h,nextTick,ssrContextKey} from 'vue'
import {createPinia} from 'pinia'
import CustomersPanel from '../src/components/CustomersPanel.vue'
import WorkspaceSettings from '../src/components/WorkspaceSettings.vue'
import {useWorkspace} from '../src/stores/workspace'
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn()}}))
type Node={children:Node[];parent?:Node;text?:string}
const renderer=createRenderer<Node,Node>({
 createElement:()=>({children:[]}),createText:text=>({children:[],text}),createComment:()=>({children:[]}),
 setText:(node,text)=>{node.text=text},setElementText:(node,text)=>{node.text=text},parentNode:node=>node.parent||null,nextSibling:()=>null,
 insert:(node,parent)=>{node.parent=parent;parent.children.push(node)},remove:()=>{},patchProp:()=>{}
})
function mount(component:any){
 const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'admin',role:'admin'};store.projects=[{id:'p',name:'项目'}];store.customers=[{id:'c',name:'客户'}];store.projectCustomers=[{id:'pc',project_id:'p',customer_id:'c',git_branch:'main'}]
 // 使用内存宿主执行真实组件setup、生命周期和交互函数；弹窗初始渲染另由SSR测试覆盖。
 const app=renderer.createApp({...component,render:()=>h('div')});app.provide(ssrContextKey,{modules:new Set()});app.use(pinia);app.directive('loading',{})

 app.mount({children:[]});return {state:(app as any)._instance.setupState,app,store}
}
const writes=()=>vi.mocked(fetch).mock.calls.filter(([,options])=>options?.method&&options.method!=='GET')
beforeEach(()=>{vi.restoreAllMocks();vi.spyOn(globalThis,'fetch').mockImplementation(async(path,options)=>new Response(JSON.stringify(String(path).endsWith('/bootstrap')?{user:{id:'admin'},projects:[{id:'p',name:'项目'}],customers:[{id:'c',name:'客户'}],project_customers:[{project_id:'p',customer_id:'c'}]}:[])))})
describe('维护编辑弹窗',()=>{
 it('客户新增与编辑均在弹窗内，取消不请求接口且不修改列表对象',async()=>{
  const {state,app,store}=mount(CustomersPanel)
  expect(state.customerDialog).toBe(false);state.edit();expect(state.customerDialog).toBe(true)
  state.form.name='未保存';state.closeCustomer();expect(state.customerDialog).toBe(false);expect(writes()).toHaveLength(0)
  const row=store.customers[0]!;state.edit(row);expect(state.form.name).toBe('客户');state.form.name='未保存编辑';state.closeCustomer();expect(row.name).toBe('客户');expect(writes()).toHaveLength(0);app.unmount()
 })
 it('客户分支编辑预填正确，新增清空前次值，取消不保存',async()=>{
  const {state,app,store}=mount(CustomersPanel);state.editLink(store.projectCustomers[0]);expect(state.linkDialog).toBe(true);expect(state.link.git_branch).toBe('main')
  state.link.git_branch='cancelled';state.closeLink();expect(store.projectCustomers[0]!.git_branch).toBe('main');expect(writes()).toHaveLength(0)
  state.editLink();expect(state.link.git_branch).toBe('');expect(state.link.customer_id).toBe('');app.unmount()
 })
 it('保存失败保留客户输入，重试成功关闭并刷新，等待期间不能重复保存',async()=>{
  const {state,app}=mount(CustomersPanel);state.edit();state.form.name='新增客户'
  vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({code:'VALIDATION_ERROR',message:'保存失败'}),{status:422}))
  await state.save();expect(state.customerDialog).toBe(true);expect(state.form.name).toBe('新增客户')
  let finish!:(value:Response)=>void;vi.mocked(fetch).mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve}))
  const pending=state.save();await state.save();expect(writes()).toHaveLength(2);expect(state.saving).toBe(true)
  finish(new Response('{}'));await pending;expect(state.customerDialog).toBe(false);expect(state.saving).toBe(false);expect(vi.mocked(fetch).mock.calls.some(([path])=>String(path).endsWith('/bootstrap'))).toBe(true);app.unmount()
 })
 it('本人目录弹窗编辑预填且取消不保存，成功写入后关闭并重新读取本人目录',async()=>{
  const {state,app}=mount(WorkspaceSettings);await nextTick();const row={id:'w',project_id:'p',customer_id:'c',local_directory:'/my/work'}
  expect(state.dialog).toBe(false);state.edit(row);expect(state.dialog).toBe(true);expect(state.form.local_directory).toBe('/my/work');state.form.local_directory='/cancel';state.close();expect(row.local_directory).toBe('/my/work');expect(writes()).toHaveLength(0)
  state.edit();expect(state.form.local_directory).toBe('');Object.assign(state.form,{project_id:'p',local_directory:'/my/new'})
  await state.save();expect(state.dialog).toBe(false);expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({project_id:'p',customer_id:null,local_directory:'/my/new'});app.unmount()
 })
 it('分支保存失败保留弹窗和输入，成功按原项目客户更新后关闭',async()=>{
  const {state,app,store}=mount(CustomersPanel);state.editLink(store.projectCustomers[0]);state.link.git_branch='release/customer'
  vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({message:'分支保存失败'}),{status:422}));await state.saveLink();expect(state.linkDialog).toBe(true);expect(state.link.git_branch).toBe('release/customer')
  await state.saveLink();expect(state.linkDialog).toBe(false);const request=writes()[1]!;expect(String(request[0])).toBe('/api/v1/projects/p/customers/c');expect(request[1]!.method).toBe('PATCH');expect(JSON.parse(String(request[1]!.body))).toEqual({customer_id:'c',git_branch:'release/customer'});app.unmount()
 })
 it('本人目录保存失败保留输入，保存中关闭和重复提交均无效',async()=>{
  const {state,app}=mount(WorkspaceSettings);await nextTick();state.edit();state.form.local_directory='/my/work'
  vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({message:'目录保存失败'}),{status:422}));await state.save();expect(state.dialog).toBe(true);expect(state.form.local_directory).toBe('/my/work')
  let finish!:(value:Response)=>void;vi.mocked(fetch).mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve}));const pending=state.save();state.close();await state.save();expect(state.dialog).toBe(true);expect(writes()).toHaveLength(2)
  finish(new Response('{}'));await pending;expect(state.dialog).toBe(false);app.unmount()
 })

})
