import {afterEach,beforeEach,expect,it,vi} from 'vitest'
import {createRenderer,h,ssrContextKey,nextTick} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import TasksPanel from '../src/components/TasksPanel.vue'
import {allowedActions,taskNextStep} from '../src/domain'
import {ElMessage} from 'element-plus'
const confirm=vi.hoisted(()=>vi.fn(async()=>true))
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn(),info:vi.fn()},ElMessageBox:{confirm}}))
vi.mock('vue-router',()=>({useRoute:()=>({params:{}}),useRouter:()=>({push:vi.fn()})}))
type Node={children:Node[];parent?:Node}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:()=>({children:[]}),createComment:()=>({children:[]}),setText:()=>{},setElementText:()=>{},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
const flush=async()=>{for(let n=0;n<12;n++)await Promise.resolve();await nextTick()}
function mount(){const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'u',role:'member'};store.projects=[{id:'p'}];const app=renderer.createApp({...TasksPanel,render:()=>h('div')},{createKey:0});app.use(pinia);app.provide(ssrContextKey,{modules:new Set()});app.mount({children:[]});return {state:(app as any)._instance.setupState,app}}
const draft=(id='draft',version=3)=>({id,status:'draft',version,allowed_actions:['publish']})
const posts=()=>vi.mocked(fetch).mock.calls.filter(([,options])=>options?.method==='POST')
beforeEach(()=>{vi.clearAllMocks();vi.stubGlobal('document',{hidden:false});vi.stubGlobal('fetch',vi.fn(async()=>new Response('[]')));confirm.mockResolvedValue(true)})
afterEach(()=>vi.unstubAllGlobals())

const pageOf=(id:string)=>new Response(JSON.stringify([{...draft(id),title:id,allowed_actions:['publish','discard_draft']}]))
const unavailable=()=>new Response(JSON.stringify({message:'加载失败'}),{status:503})
it('暂停项目草稿允许编辑，混选不发布，明确缩小选择后只发布正常项目',async()=>{
 const paused={...draft('a'),project_status:'paused',number:'T-01',allowed_actions:['edit','publish','discard_draft']}
 const paused2={...paused,id:'b',number:'T-02',allowed_actions:['edit','discard_draft']}
 const active={...draft('c'),project_status:'active',allowed_actions:['edit','publish','discard_draft']}
 const {state,app}=mount()
 await flush()
 state.rows=[paused,paused2,active]
 state.selection=state.rows.slice()
 expect(state.pausedSelection.map((r:any)=>r.number)).toEqual(['T-01','T-02'])
 expect(state.canPublishSelection).toBe(false)
 expect(state.canDiscard).toBe(true)
 expect(state.inlineEdit(paused)).toBe(true)
 expect(state.moreRowActions(paused)).not.toContain('publish')
 expect(allowedActions(paused,{role:'admin'})).toEqual(['edit','discard_draft'])
 expect(taskNextStep(paused,null)).toMatchObject({action:'',label:expect.stringContaining('草稿')})
 await state.publishSelection()
 expect(confirm).not.toHaveBeenCalled()
 expect(state.selection).toHaveLength(3)
 const toggleRowSelection=vi.fn()
 state.taskTable={toggleRowSelection}
 state.selectPublishable()
 expect(toggleRowSelection).toHaveBeenCalledTimes(2)
 expect(state.selection).toEqual([active])
 expect(posts()).toHaveLength(0)
 await state.publishSelection()
 expect(JSON.parse(String(posts()[0]![1]!.body)).tasks).toEqual([{id:'c',expected_version:3}])
 app.unmount()
})
it('暂停时只保留草稿，不自动发布，恢复后仍需确认',async()=>{
 const {state,app}=mount()
 await flush()
 state.rows=[{...draft(),project_status:'paused'}]
 state.mobileSelect(state.rows[0],true)
 state.selectPublishable()
 expect(state.selection).toHaveLength(1)
 expect(state.canPublishSelection).toBe(false)
 state.rows=[{...draft(),project_status:'active'}]
 await nextTick()
 expect(state.canPublishSelection).toBe(true)
 expect(posts()).toHaveLength(0)
 await state.publishSelection()
 expect(posts()).toHaveLength(1)
 app.unmount()
})
it('切换归属和同范围刷新失败都不可使用旧结果，重试只恢复本次查询',async()=>{
 vi.mocked(fetch).mockResolvedValueOnce(pageOf('原任务'))
 const {state,app}=mount()
 await vi.waitFor(()=>expect(state.loading).toBe(false))
 state.selection=[state.rows[0]]
 expect(state.canPublishSelection).toBe(true)
 const old=state.rows[0]
 state.openProgress({...old,allowed_actions:['progress']})
 state.sortField='created_at'
 let finish!:(r:Response)=>void
 vi.mocked(fetch).mockImplementationOnce(()=>new Promise(resolve=>finish=resolve))
 state.setTaskScope('related')
 await nextTick()
 expect(state.filteredRows).toEqual([])
 expect(state.selection).toEqual([])
 expect(state.progressTask).toBeNull()
 expect(state.canPublishSelection||state.canDiscard).toBe(false)
 await state.exportRows('xlsx')
 finish(unavailable())
 await vi.waitFor(()=>expect(state.loadFailed).toBe(true))
 expect(state.emptyState.action.label).toBe('重新加载')
 expect(state.filteredRows).toEqual([])
 await state.batchDrafts('discard',[old])
 await state.publishSelection()
 await state.exportRows('docx')
 expect(vi.mocked(fetch).mock.calls).toHaveLength(2)
 vi.mocked(fetch).mockResolvedValueOnce(pageOf('本人任务'))
 await state.emptyState.action.run()
 expect(String(vi.mocked(fetch).mock.calls.at(-1)![0])).toContain('task_scope=related')
 expect(state.filteredRows.map((t:any)=>t.id)).toEqual(['本人任务'])
 expect(state.sortField).toBe('created_at')
 state.selection=[state.rows[0]]
 vi.mocked(fetch).mockResolvedValueOnce(unavailable())
 await state.load(false)
 expect(state.loadFailed).toBe(true)
 expect(state.rows).toEqual([])
 expect(state.selection).toEqual([])
 app.unmount()
})

it.each(['publish','discard'])('批量 %s 确认期间切换范围，即使重载成功也不提交旧选择',async action=>{
 vi.mocked(fetch).mockResolvedValueOnce(pageOf('草稿'))
 const {state,app}=mount()
 await vi.waitFor(()=>expect(state.loading).toBe(false))
 state.selection=[state.rows[0]]
 let answer!:(value:boolean)=>void
 confirm.mockImplementationOnce(()=>new Promise(resolve=>answer=resolve))
 const pending=action==='publish'?state.publishSelection():state.batchDrafts('discard',state.selection)
 vi.mocked(fetch).mockResolvedValueOnce(pageOf('草稿'))
 state.setTaskScope('related')
 await nextTick()
 await vi.waitFor(()=>expect(state.loading).toBe(false))
 answer(true)
 await pending
 expect(posts()).toHaveLength(0)
 expect(state.batchBusy).toBe(false)
 app.unmount()
})

it('手机同范围刷新保留版本未变的选择，版本改变要重新核对',async()=>{
 vi.mocked(fetch).mockResolvedValueOnce(pageOf('任务甲'))
 const {state,app}=mount()
 await vi.waitFor(()=>expect(state.loading).toBe(false))
 state.mobileSelect(state.rows[0],true)
 vi.mocked(fetch).mockResolvedValueOnce(pageOf('任务甲'))
 await state.load(false)
 expect(state.selection).toHaveLength(1)
 vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify([{...draft('任务甲',4),title:'标题已更新'}])))
 await state.load(false)
 expect(state.selection).toEqual([])
 expect(ElMessage.warning).toHaveBeenCalledWith(expect.stringContaining('重新选择'))
 await state.publishSelection()
 expect(posts()).toHaveLength(0)
 state.mobileSelect(state.rows[0],true)
 await state.publishSelection()
 expect(JSON.parse(String(posts()[0]![1]!.body)).tasks).toEqual([{id:'任务甲',expected_version:4}])
 app.unmount()
})

it('切回全部后忽略迟到的相关任务，失败时不残留行',async()=>{
 const {state,app}=mount()
 await vi.waitFor(()=>expect(state.loading).toBe(false))
 let finish!:(r:Response)=>void
 vi.mocked(fetch).mockImplementationOnce(()=>new Promise(resolve=>finish=resolve))
 state.setTaskScope('related')
 await nextTick()
 vi.mocked(fetch).mockResolvedValueOnce(pageOf('全部任务'))
 state.setTaskScope('all')
 await nextTick()
 await vi.waitFor(()=>expect(state.loading).toBe(false))
 finish(pageOf('过期结果'))
 await flush()
 expect(state.rows[0].id).toBe('全部任务')
 vi.mocked(fetch).mockResolvedValueOnce(pageOf('本人任务'))
 state.setTaskScope('related')
 await nextTick()
 await vi.waitFor(()=>expect(state.loading).toBe(false))
 vi.mocked(fetch).mockResolvedValueOnce(unavailable())
 state.setTaskScope('all')
 await nextTick()
 await vi.waitFor(()=>expect(state.loadFailed).toBe(true))
 expect(state.rows).toEqual([])
 app.unmount()
})
it('只允许选中1至100条具备发布动作的真实草稿，混合状态禁用',async()=>{const {state,app}=mount();await flush();state.selection=[];expect(state.canPublishSelection).toBe(false);state.selection=[draft()];expect(state.canPublishSelection).toBe(true);for(const invalid of [{...draft(),status:'todo'},{...draft(),allowed_actions:[]},{...draft(),staged:true},{...draft(),version:0}]){state.selection=[draft(),invalid];expect(state.canPublishSelection).toBe(false);await state.publishSelection();expect(posts()).toHaveLength(0)}state.selection=Array.from({length:101},(_,i)=>draft(String(i)));expect(state.canPublishSelection).toBe(false);app.unmount()})
it('取消数量确认不写请求，确认后仅提交编号与版本，成功清选择重载',async()=>{const {state,app}=mount();await flush();const items=[draft('a',2),draft('b',4)];state.rows=items;state.selection=items;confirm.mockRejectedValueOnce('cancel');await state.publishSelection();expect(posts()).toHaveLength(0);expect(state.selection).toHaveLength(2);expect(state.batchBusy).toBe(false);await state.publishSelection();expect(confirm).toHaveBeenCalledWith(expect.stringContaining('2'),expect.any(String),expect.any(Object));expect(posts()).toHaveLength(1);expect(posts()[0]![0]).toBe('/api/v1/tasks/batch-publish');expect(JSON.parse(String(posts()[0]![1]!.body))).toEqual({tasks:[{id:'a',expected_version:2},{id:'b',expected_version:4}]});expect(state.selection).toEqual([]);expect(state.batchBusy).toBe(false);app.unmount()})
it('等待确认期间重复点击不会重复请求，选择变化不改变本次确认的集合',async()=>{const {state,app}=mount();await flush();const items=[draft('a')];state.rows=items;state.selection=items;let answer!:(value:boolean)=>void;confirm.mockImplementationOnce(()=>new Promise(resolve=>answer=resolve));const first=state.publishSelection();await state.publishSelection();expect(confirm).toHaveBeenCalledTimes(1);state.selection=[draft('b')];answer(true);await first;expect(posts()).toHaveLength(1);expect(JSON.parse(String(posts()[0]![1]!.body)).tasks[0].id).toBe('a');app.unmount()})
it('服务失败保留选择和草稿并明确说明整批回滚，不假报成功',async()=>{const {state,app}=mount();await flush();const items=[draft('a')];state.rows=items;state.selection=items;vi.mocked(fetch).mockImplementation(async(_path,options)=>options?.method==='POST'?new Response(JSON.stringify({message:'版本冲突'}),{status:409}):new Response('[]'));await state.publishSelection();expect(state.selection).toHaveLength(1);expect(state.rows[0].status).toBe('draft');expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('回滚'));expect(ElMessage.success).not.toHaveBeenCalled();expect(state.batchBusy).toBe(false);app.unmount()})
it.each(['network','server'])('响应结果不确定时保留选择并提示刷新核对，不承诺已回滚：%s',async(mode)=>{const {state,app}=mount();await flush();const items=[draft('a')];state.rows=items;state.selection=items;vi.mocked(fetch).mockImplementation(async(_path,options)=>{if(options?.method!=='POST')return new Response('[]');if(mode==='network')throw new TypeError('连接中断');return new Response(JSON.stringify({message:'服务处理异常'}),{status:503})});await state.publishSelection();expect(posts()).toHaveLength(1);expect(state.selection).toHaveLength(1);expect(ElMessage.error).toHaveBeenCalledWith(expect.stringContaining('尚未确认'));expect(vi.mocked(ElMessage.error).mock.calls.at(-1)![0]).not.toContain('回滚');expect(ElMessage.success).not.toHaveBeenCalled();expect(state.batchBusy).toBe(false);app.unmount()})
