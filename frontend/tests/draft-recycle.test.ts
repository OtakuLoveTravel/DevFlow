import {beforeEach,afterEach,it,expect,vi} from 'vitest'
import {createRenderer,h,ssrContextKey,nextTick} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import TaskDetail from '../src/components/TaskDetail.vue'
import TasksPanel from '../src/components/TasksPanel.vue'
const confirm=vi.hoisted(()=>vi.fn(async()=>true))
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn(),info:vi.fn()},ElMessageBox:{confirm}}))
vi.mock('vue-router',()=>({useRoute:()=>({params:{}}),useRouter:()=>({push:vi.fn()})}))
type Node={children:Node[];parent?:Node}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:()=>({children:[]}),createComment:()=>({children:[]}),setText:()=>{},setElementText:()=>{},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve();await nextTick()}
function mount(component:any=TasksPanel, props:Record<string,any>={createKey:0},role='admin'){const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'u',role};store.projects=[{id:'p',name:'项目'}];const app=renderer.createApp({...component,render:()=>h('div')},props);app.use(pinia);app.provide(ssrContextKey,{modules:new Set()});app.mount({children:[]});return {state:(app as any)._instance.setupState,app}}
beforeEach(()=>{vi.stubGlobal('document',{hidden:false});vi.stubGlobal('fetch',vi.fn(async()=>new Response('[]')));confirm.mockResolvedValue(true)})
afterEach(()=>vi.unstubAllGlobals())
it('普通草稿保留在列表，批量删除仅可选择具有权限的未发布草稿',async()=>{const {state,app}=mount();await flush();const draft={id:'draft',status:'draft',version:3,allowed_actions:['discard_draft']},published={id:'formal',status:'todo',version:2,allowed_actions:[]};state.rows=[draft,published];expect(state.filteredRows).toHaveLength(2);state.selection=[draft];expect(state.canDiscard).toBe(true);state.selection=[draft,published];expect(state.canDiscard).toBe(false);await state.batchDrafts('discard',state.selection);expect(vi.mocked(fetch).mock.calls.some(([,options])=>options?.method==='POST')).toBe(false);app.unmount()})
it('批量回收带行版本且只在产品确认后写入，取消不发请求',async()=>{const {state,app}=mount();await flush();const draft={id:'draft',status:'draft',version:3,allowed_actions:['discard_draft']};state.rows=[draft];confirm.mockRejectedValueOnce('cancel');await state.batchDrafts('discard',[draft]);expect(vi.mocked(fetch).mock.calls.some(([,o])=>o?.method==='POST')).toBe(false);vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({updated:1,tasks:[]})));await state.batchDrafts('discard',[draft]);const write=vi.mocked(fetch).mock.calls.find(([,o])=>o?.method==='POST')!;expect(String(write[0])).toBe('/api/v1/tasks/batch-drafts');expect(JSON.parse(String(write[1]!.body))).toEqual({action:'discard',tasks:[{id:'draft',expected_version:3}]});app.unmount()})

it('已发布任务删除取消不写，确认按版本软删除，单条恢复不会被当作草稿',async()=>{
 const {state,app}=mount();await flush()
 const row={id:'live',status:'in_progress',version:3,title:'自建',allowed_actions:['discard_task']}
 const posted=()=>vi.mocked(fetch).mock.calls.filter(([,o])=>o?.method==='POST').map(([url,o])=>[url,JSON.parse(String(o!.body))])
 confirm.mockRejectedValueOnce('cancel')
 await state.rowAction(row,'discard_task');await flush()
 expect(posted()).toEqual([])
 await state.rowAction(row,'discard_task');await flush()
 expect(posted()).toEqual([['/api/v1/tasks/live/discard_task',{expected_version:3}]])
 await state.rowAction({...row,version:4,status:'cancelled',allowed_actions:['restore_task']},'restore_task');await flush()
 expect(posted()[1]).toEqual(['/api/v1/tasks/live/restore_task',{expected_version:4}])
 app.unmount()
})

it('详情中的只读成员可补充自建草稿材料，删除前确认，删除后关闭详情并刷新列表',async()=>{
 const changed=vi.fn(),close=vi.fn()
 const {state,app}=mount(TaskDetail,{id:'mine',onChanged:changed,onClose:close},'viewer')
 await flush()
 state.task={id:'mine',status:'draft',title:'草稿',version:2,allowed_actions:['edit','discard_draft']}
 await flush()
 expect(state.canAddInputs).toBe(true)
 expect(state.uploadKind).toBe('source')
 expect(state.discardAction).toBe('discard_draft')
 state.task={...state.task,status:'todo',version:3,allowed_actions:[]}
 expect(state.canAddInputs).toBe(false)
 expect(state.discardAction).toBeUndefined()
 await state.discardCurrent()
 state.task={...state.task,allowed_actions:['edit','discard_task']}
 confirm.mockRejectedValueOnce('cancel')
 await state.discardCurrent()
 expect(close).not.toHaveBeenCalled()
 const posted=()=>vi.mocked(fetch).mock.calls.filter(([,o])=>o?.method==='POST')
 expect(posted()).toHaveLength(0)
 await state.discardCurrent()
 expect(posted().map(([url,o])=>[url,JSON.parse(String(o!.body))])).toEqual([['/api/v1/tasks/mine/discard_task',{expected_version:3}]])
 expect(changed).toHaveBeenCalledOnce()
 expect(close).toHaveBeenCalledOnce()
 app.unmount()
})
