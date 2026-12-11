import {beforeEach,afterEach,it,expect,vi} from 'vitest'
import {createRenderer,h,ssrContextKey,nextTick} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import TasksPanel from '../src/components/TasksPanel.vue'
const confirm=vi.hoisted(()=>vi.fn(async()=>true))
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn(),info:vi.fn()},ElMessageBox:{confirm}}))
vi.mock('vue-router',()=>({useRoute:()=>({params:{}}),useRouter:()=>({push:vi.fn()})}))
type Node={children:Node[];parent?:Node}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:()=>({children:[]}),createComment:()=>({children:[]}),setText:()=>{},setElementText:()=>{},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve();await nextTick()}
function mount(){const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'u',role:'admin'};store.projects=[{id:'p',name:'项目'}];const app=renderer.createApp({...TasksPanel,render:()=>h('div')},{createKey:0});app.use(pinia);app.provide(ssrContextKey,{modules:new Set()});app.mount({children:[]});return {state:(app as any)._instance.setupState,app}}
beforeEach(()=>{vi.stubGlobal('document',{hidden:false});vi.stubGlobal('fetch',vi.fn(async()=>new Response('[]')));confirm.mockResolvedValue(true)})
afterEach(()=>vi.unstubAllGlobals())
it('普通草稿保留在列表，批量删除仅可选择具有权限的未发布草稿',async()=>{const {state,app}=mount();await flush();const draft={id:'draft',status:'draft',version:3,allowed_actions:['discard_draft']},published={id:'formal',status:'todo',version:2,allowed_actions:[]};state.rows=[draft,published];expect(state.filteredRows).toHaveLength(2);state.selection=[draft];expect(state.canDiscard).toBe(true);state.selection=[draft,published];expect(state.canDiscard).toBe(false);await state.batchDrafts('discard',state.selection);expect(vi.mocked(fetch).mock.calls.some(([,options])=>options?.method==='POST')).toBe(false);app.unmount()})
it('批量回收带行版本且只在产品确认后写入，取消不发请求',async()=>{const {state,app}=mount();await flush();const draft={id:'draft',status:'draft',version:3,allowed_actions:['discard_draft']};confirm.mockRejectedValueOnce('cancel');await state.batchDrafts('discard',[draft]);expect(vi.mocked(fetch).mock.calls.some(([,o])=>o?.method==='POST')).toBe(false);vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({updated:1,tasks:[]})));await state.batchDrafts('discard',[draft]);const write=vi.mocked(fetch).mock.calls.find(([,o])=>o?.method==='POST')!;expect(String(write[0])).toBe('/api/v1/tasks/batch-drafts');expect(JSON.parse(String(write[1]!.body))).toEqual({action:'discard',tasks:[{id:'draft',expected_version:3}]});app.unmount()})
