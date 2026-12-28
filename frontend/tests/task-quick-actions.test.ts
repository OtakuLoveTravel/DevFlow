import {beforeEach,afterEach,describe,expect,it,vi} from 'vitest'
import {createRenderer,h,ssrContextKey,nextTick,ref} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import TasksPanel from '../src/components/TasksPanel.vue'
import TaskDetail from '../src/components/TaskDetail.vue'
import {ElMessage} from 'element-plus'
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn(),info:vi.fn()},ElMessageBox:{}}))
vi.mock('vue-router',()=>({useRoute:()=>({params:{}}),useRouter:()=>({push:vi.fn()})}))
type Node={children:Node[];parent?:Node}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:()=>({children:[]}),createComment:()=>({children:[]}),setText:()=>{},setElementText:()=>{},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
function mount(component:any,props:any={}){const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'u',name:'负责人',role:'member'};store.projects=[{id:'p',name:'项目'}];store.users=[{id:'u',name:'负责人'}];const app=renderer.createApp({...component,render:()=>h('div')},props);app.use(pinia);app.provide(ssrContextKey,{modules:new Set()});app.directive('loading',{});app.mount({children:[]});return {state:(app as any)._instance.setupState,app,store}}
const flush=async()=>{for(let i=0;i<35;i++)await Promise.resolve();await nextTick()}
const writes=()=>vi.mocked(fetch).mock.calls.filter(([,o])=>o?.method&&o.method!=='GET')
const review={id:'review',status:'pending_review',version:3,assignee_id:'v',owner_ids:['u'],title:'待负责人验收',allowed_actions:['accept','reject','edit']}
beforeEach(()=>{vi.restoreAllMocks();vi.stubGlobal('document',{hidden:false});vi.spyOn(globalThis,'fetch').mockImplementation(async path=>new Response(JSON.stringify(String(path)==='/api/v1/tasks/review'?review:[])))})
afterEach(()=>vi.unstubAllGlobals())
describe('个人队列与本人交付',()=>{
 it('按能办、待验收、等待、可认领分开，阻塞不挡下一项，认领成功后能找到任务',async()=>{
  const {state,app}=mount(TasksPanel,{mine:true,createKey:0})
  await flush()
  expect(String(vi.mocked(fetch).mock.calls[0]?.[0])).toContain('include_unassigned=true')
  const own={id:'self',assignee_id:'u',title:'自己做',status:'todo',allowed_actions:['start','submit_own']}
  const free={id:'free',status:'todo',assignee_id:null,version:2,allowed_actions:['claim','claim_start','submit_own']}
  const rows=[review,own,free,{...own,id:'waiting',status:'pending_review',acceptor_id:'v'},
   {...own,id:'dependency',dependency_blocked:true,due_date:'2000-01-01'},
   {...own,id:'reserved',execution_reserved:true},{...own,id:'blocked',blocked_reason:'等客户'},
    {...free,id:'blocked-public',dependency_blocked:true,allowed_actions:['claim']}]
  state.rows=rows
  expect(state.nextAvailable.id).toBe('self')
  expect(state.filteredRows).toHaveLength(6)
  for(const [key,ids] of Object.entries({ready:['self'],waiting:['waiting','dependency','reserved','blocked'],review:['review'],claimable:['free']})){
   state.setQuickFilter(key)
   expect(state.filteredRows.map((r:any)=>r.id).sort()).toEqual(ids.sort())
  }
  expect(state.primaryRowAction(free)).toBe('claim_start')
  expect(state.moreRowActions(free)).toContain('claim')
  expect(state.moreRowActions(free)).toContain('submit_own')
  expect(state.primaryRowAction(rows[4])).toBe('')
  const started={...own,id:'free',status:'in_progress',allowed_actions:['submit','submit_own']}
  vi.mocked(fetch).mockImplementation(async(_path,o)=>Response.json(o?.method==='POST'?started:[started]))
  await state.rowAction(free,'claim_start')
  await flush()
  expect(writes()).toHaveLength(1)
  expect(writes()[0]?.[0]).toBe('/api/v1/tasks/free/claim-start')
  expect(JSON.parse(writes()[0]?.[1]?.body as string)).toMatchObject({expected_version:2,request_id:expect.any(String)})
  expect(state.filteredRows[0]?.id).toBe('free')
  app.unmount()
 })
 it.each(['NOT_FOUND','VERSION_CONFLICT'])('其他人先认领后刷新可认领清单，不重发写请求 %s',async code=>{
  const {state,app}=mount(TasksPanel,{mine:true,createKey:0})
  await flush()
  const row={id:'a',status:'todo',version:2,allowed_actions:['claim_start']}
  const next={...row,id:'b'}
  state.rows=[row,next]
  state.setQuickFilter('claimable')
  vi.mocked(fetch).mockImplementation(async (_path,o)=>o?.method==='POST'
    ?Response.json({code,message:'已不可用'},{status:code==='NOT_FOUND'?404:409}):Response.json([next]))
  await state.rowAction(row,'claim_start')
  await flush()
  expect(writes()).toHaveLength(1)
  expect(state.filteredRows.map((t:any)=>t.id)).toEqual(['b'])
  expect(ElMessage.warning).toHaveBeenCalledWith('任务状态或查看权限已变化，请从最新列表选择下一项')
  app.unmount()
 })
 it('认领并送验时原任务已不可见，关闭过时详情并刷新，不重试也不显示新的领取人',async()=>{
  const row={id:'review',assignee_id:null,status:'todo',version:2,allowed_actions:['claim_start','submit_own']}
  const onChanged=vi.fn(),onClose=vi.fn()
  vi.mocked(fetch).mockImplementation(async(path,o)=>o?.method==='POST'
    ?Response.json({code:'NOT_FOUND',message:'已不可见'},{status:404}):Response.json(String(path)==='/api/v1/tasks/review'?row:[]))
  const {state,app,store}=mount(TaskDetail,{id:'review',initialAction:'submit_own',onChanged,onClose})
  await flush()
  state.actionData.summary='我的交付成果'
  state.actionData.test_evidence='已比对 20 项'
  state.actionData.links_text='https://example.com/list'
  state.actionData.file_ids=['sensitive-file']
  await state.execute('submit_own',state.actionData)
  expect(writes()).toHaveLength(1)
  expect(onChanged).toHaveBeenCalledOnce()
  expect(onClose).toHaveBeenCalledOnce()
  expect(store.recoveredText).toEqual([{summary:'我的交付成果',test_evidence:'已比对 20 项',links_text:'https://example.com/list'}])
  store.clearSession()
  expect(store.recoveredText).toEqual([])
  app.unmount()
 })
 it('同一会话重新打开提交窗口能继续填写，不把文件选择带到另一次交付',async()=>{
  const row={id:'review',status:'in_progress',version:2,assignee_id:'u',allowed_actions:['submit_own','submit']}
  vi.mocked(fetch).mockImplementation(async path=>Response.json(String(path)==='/api/v1/tasks/review'?row:[]))
  const {state,app,store}=mount(TaskDetail,{id:'review',initialAction:'submit_own'})
  await flush()
  Object.assign(state.actionData,{summary:'核对结果',links_text:'https://example.com',file_ids:['f']})
  state.closeAction()
  expect(state.actionName).toBe('')
  await state.beginAction('submit')
  expect(state.actionData).toMatchObject({summary:'核对结果',links_text:'https://example.com',file_ids:[]})
  expect(writes()).toHaveLength(0)
  state.closeAction()
  state.task.version++
  await state.beginAction('submit')
  expect(state.actionData.summary).toBe('')
  expect(store.recoveredText?.[0]?.summary).toBe('核对结果')
  app.unmount()
 })
 it('已有任务的我已做完只打开交付表单，提交后保留链接，不向 AI 授权',async()=>{
  const own={...review,status:'todo',assignee_id:'u',acceptor_id:'v',allowed_actions:['start','submit_own']}
  vi.mocked(fetch).mockImplementation(async path=>Response.json(String(path)==='/api/v1/tasks/review'?own:[]))
  const {state,app,store}=mount(TaskDetail,{id:'review',initialAction:'submit_own'})
  await flush()
  expect(state.actionName).toBe('submit_own')
  expect(state.submitLabel).toBe('提交验收')
  store.users.push({id:'v',name:'张三'})
  expect(state.submitLabel).toBe('提交给张三验收')
  expect(writes()).toHaveLength(0)
  state.actionData.summary='已处理'
  state.actionData.links_text='https://example.org/result'
  await state.execute('submit_own',state.actionData)
  expect(state.receipt).toBe('已送验，等待张三验收')
  expect(ElMessage.success).not.toHaveBeenCalled()
  expect(writes()).toHaveLength(1)
  expect(writes()[0]?.[0]).toBe('/api/v1/tasks/review/submit-own')
  expect(JSON.parse(writes()[0]?.[1]?.body as string)).toMatchObject({summary:'已处理',
   links:[{url:'https://example.org/result'}],expected_version:3,request_id:expect.any(String)})
  app.unmount()
 })
 it('本人也是指定验收人时送验后明确提示仍需单独核对',async()=>{
  const own={...review,status:'todo',assignee_id:'u',acceptor_id:'u',allowed_actions:['start','submit_own']}
  vi.mocked(fetch).mockImplementation(async path=>Response.json(String(path)==='/api/v1/tasks/review'?own:[]))
  const {state,app}=mount(TaskDetail,{id:'review',initialAction:'submit_own'})
  await flush()
  expect(state.submitLabel).toBe('提交验收')
  state.actionData.summary='本人开发，完成验证'
  await state.execute('submit_own',state.actionData)
  expect(state.receipt).toBe('已提交，请核对结果后点「验收通过」')
  expect(ElMessage.success).not.toHaveBeenCalled()
  expect(writes()).toHaveLength(1)
  app.unmount()
 })
})
describe('任务快捷筛选与负责人验收',()=>{
 it('负责人待验收和共同执行分类不混淆，切换快速筛选在分页前生效',async()=>{const {state,app}=mount(TasksPanel,{mine:true,createKey:0});await flush();state.rows=[review,{id:'own',status:'todo',assignee_id:'u'},{id:'collab',status:'in_progress',assignee_id:'v',collaborator_ids:['u']},{id:'manager',status:'pending_review',assignee_id:'v',owner_ids:['other']}];state.page=3;state.setQuickFilter('review');await nextTick();expect(state.page).toBe(1);expect(state.filteredRows.map((r:any)=>r.id)).toEqual(['review']);expect(state.isReviewTask(review)).toBe(true);expect(state.isCollaborating(review)).toBe(false);state.setQuickFilter('execution');expect(new Set(state.filteredRows.map((r:any)=>r.id))).toEqual(new Set(['own','collab']));expect(state.isCollaborating(state.rows[2])).toBe(true);app.unmount()})
 it('指定验收人和多负责人均可筛选，非待验收任务不能误归入',async()=>{const {state,app}=mount(TasksPanel,{mine:true,createKey:0});await flush();state.rows=[{...review,id:'a',owner_ids:['x','u']},{...review,id:'b',owner_ids:[],acceptor_id:'u'},{...review,id:'c',status:'accepted'}];state.setQuickFilter('review');expect(state.filteredRows.map((r:any)=>r.id)).toEqual(['a','b']);app.unmount()})
 it('逾期、阻塞和本人能确认执行的任务与关键词取交集，清除筛选保留全局范围',async()=>{const {state,app,store}=mount(TasksPanel,{createKey:0});await flush();store.projectId='p';store.customerId='c';await flush();state.rows=[{id:'a',title:'登录问题',project_id:'p',customer_id:'c',status:'todo',due_date:'2000-01-01',blocked_reason:'依赖接口',ai_execution_confirmed:false,allowed_actions:['set_ai_execution']},{id:'done',title:'登录完成',project_id:'p',customer_id:'c',status:'accepted',due_date:'2000-01-01'},{id:'b',title:'其他问题',project_id:'p',customer_id:'c',status:'in_progress',due_date:'2000-01-01'}];state.filters.q='登录';state.setQuickFilter('overdue');expect(state.filteredRows.map((r:any)=>r.id)).toEqual(['a']);state.setQuickFilter('blocked');expect(state.filteredRows.map((r:any)=>r.id)).toEqual(['a']);state.setQuickFilter('ai_unconfirmed');expect(state.filteredRows.map((r:any)=>r.id)).toEqual(['a']);await state.resetTaskFilters();expect(store.projectId).toBe('p');expect(store.customerId).toBe('c');expect(state.quickFilter).toBe('all');expect(state.filters.q).toBe('');app.unmount()})
 it('行内验收只打开合法验收弹窗，不写状态；无权限不开放',async()=>{const {state,app}=mount(TasksPanel,{createKey:0});await flush();state.openTaskAction(review,'accept');expect(state.selected).toBe('review');expect(state.selectedAction).toBe('accept');expect(writes()).toHaveLength(0);state.close();state.openTaskAction({...review,id:'forbidden',allowed_actions:[]},'accept');expect(state.selected).toBe('');app.unmount()})
})
describe('行内进度与版本状态',()=>{
 it.each([true,false])('100% 后可以用本次说明准备交付，更新后的权限须再核对 %s',async permitted=>{
  const {state,app,store}=mount(TasksPanel,{mine:true,createKey:0})
  await flush()
  const row={id:'run',assignee_id:'u',status:'in_progress',version:7,progress:40,allowed_actions:['progress','submit_own']}
  const saved={...row,progress:100,version:8,allowed_actions:permitted?row.allowed_actions:['progress']}
  vi.mocked(fetch).mockImplementation(async(_,o)=>Response.json(o?.method==='POST'?saved:[saved]))
  state.openProgress(row)
  Object.assign(state.progressForm,{progress:100,note:'检查 12 张发票'})
  expect(state.canContinueProgress).toBe(true)
  await state.saveProgress(true)
  expect(writes()).toHaveLength(1)
  expect(writes()[0]![0]).toBe('/api/v1/tasks/run/progress')
  if(permitted){
   expect(state.selectedAction).toBe('submit_own')
   expect(store.deliveryText(saved)?.summary).toBe('检查 12 张发票')
  }else expect(state.selectedAction).not.toBe('submit_own')
  app.unmount()
 })
 it('详情进度保存后只打开交付草稿，不自动送验',async()=>{
  let current={id:'review',assignee_id:'u',status:'in_progress',version:7,progress:50,allowed_actions:['progress','submit_own']}
  vi.mocked(fetch).mockImplementation(async(path,o)=>{
   if(o?.method==='POST')current={...current,version:8,progress:100}
   return Response.json(String(path).startsWith('/api/v1/tasks/review/deliveries')||String(path).startsWith('/api/v1/files')?[]:current)
  })
  const {state,app}=mount(TaskDetail,{id:'review',initialAction:'progress'})
  await flush()
  Object.assign(state.actionData,{progress:100,note:'清单比对已完成',blocked_reason:'还缺签字'})
  expect(state.canContinueProgress).toBe(false)
  state.actionData.blocked_reason=''
  expect(state.canContinueProgress).toBe(true)
  await state.execute('progress',state.actionData,true)
  expect(writes()).toHaveLength(1)
  expect(state.actionName).toBe('submit_own')
  expect(state.actionData.summary).toBe('清单比对已完成')
  app.unmount()
 })
 it('成功使用捕获的版本，进度和说明通过专用操作提交',async()=>{const {state,app}=mount(TasksPanel,{createKey:0});await flush();const row={id:'run',status:'in_progress',version:7,progress:40,allowed_actions:['progress']};state.rows=[row];state.openProgress(row);state.progressForm.progress=60;state.progressForm.note='已完成接口适配';await state.saveProgress();const [path,options]=writes()[0]!;expect(path).toBe('/api/v1/tasks/run/progress');expect(JSON.parse(String(options!.body))).toMatchObject({expected_version:7,progress:60,note:'已完成接口适配'});expect(state.progressTask).toBeNull();expect(ElMessage.success).toHaveBeenCalled();app.unmount()})
 it('拒绝无权限及空任务，服务冲突保留输入且不伪改旧行',async()=>{const {state,app}=mount(TasksPanel,{createKey:0});await flush();state.openProgress({id:'x',allowed_actions:[]});expect(state.progressTask).toBeNull();const row={id:'run',version:2,progress:20,allowed_actions:['progress']};state.rows=[row];state.openProgress(row);state.progressForm.progress=50;state.progressForm.note='还需验证';vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({code:'VERSION_CONFLICT',message:'任务已更新'}),{status:409}));await state.saveProgress();expect(state.progressTask.id).toBe('run');expect(state.progressForm.progress).toBe(50);expect(row.progress).toBe(20);expect(ElMessage.success).not.toHaveBeenCalled();expect(ElMessage.error).toHaveBeenCalled();app.unmount()})
 it('进度重复提交只有一个请求；取消和晚返回不污染另一行',async()=>{const {state,app}=mount(TasksPanel,{createKey:0});await flush();state.openProgress({id:'a',version:2,progress:20,allowed_actions:['progress']});let finish!:(r:Response)=>void;vi.mocked(fetch).mockImplementationOnce(async()=>new Promise(resolve=>finish=resolve));const old=state.saveProgress();await state.saveProgress();expect(writes()).toHaveLength(1);state.closeProgress();state.openProgress({id:'b',version:3,progress:30,allowed_actions:['progress']});finish(new Response('{}'));await old;expect(state.progressTask.id).toBe('b');expect(state.progressForm.progress).toBe(30);app.unmount()})
})
describe('详情快捷动作只定位原业务表单',()=>{
 it('等待交付信息读取完成后打开验收，而不是自动发送验收请求',async()=>{const {state,app}=mount(TaskDetail,{id:'review',initialAction:'accept'});await flush();expect(state.actionName).toBe('accept');expect(writes()).toHaveLength(0);app.unmount()})
 it('不允许借initialAction执行开始或无权验收',async()=>{const {state,app}=mount(TaskDetail,{id:'review',initialAction:'start'});await flush();expect(state.actionName).toBe('');expect(writes()).toHaveLength(0);app.unmount()})
})

describe('任务中心我的范围和历史记录',()=>{
 it('任务中心与我相关请求task_scope，关键词与项目条件保留',async()=>{const {state,app,store}=mount(TasksPanel,{createKey:0});await flush();store.projectId='p';state.filters.q='关键字';state.setTaskScope('related');await flush();expect(state.taskScope).toBe('related');const url=String(vi.mocked(fetch).mock.calls.filter(([p])=>String(p).startsWith('/api/v1/tasks?')).at(-1)![0]);expect(url).toContain('task_scope=related');expect(url).toContain('q=%E5%85%B3%E9%94%AE%E5%AD%97');expect(url).toContain('project_id=p');app.unmount()})
 it('我的任务默认待处理不传历史，全部记录和已完成显式开启历史',async()=>{const {state,app}=mount(TasksPanel,{mine:true,createKey:0});await flush();expect(state.mineView).toBe('pending');expect(String(vi.mocked(fetch).mock.calls[0]![0])).not.toContain('mine_history');state.setMineView('all');await flush();let url=String(vi.mocked(fetch).mock.calls.at(-1)![0]);expect(url).toContain('mine_history=true');expect(url).not.toContain('status=all');state.setMineView('completed');await flush();url=String(vi.mocked(fetch).mock.calls.at(-1)![0]);expect(url).toContain('mine_history=true');expect(url).toContain('status=accepted');state.setMineView('pending');await flush();url=String(vi.mocked(fetch).mock.calls.at(-1)![0]);expect(url).not.toContain('mine_history');expect(url).not.toContain('status=accepted');app.unmount()})
 it('历史记录不冒充共同执行或当前待验收',async()=>{const {state,app}=mount(TasksPanel,{mine:true,createKey:0});await flush();state.setMineView('all');const row={id:'old',status:'accepted',assignee_id:'v',owner_ids:['other']};expect(state.isCollaborating(row)).toBe(false);expect(state.isReviewTask(row)).toBe(false);expect(state.relationLabel(row)).toBe('历史参与');app.unmount()})
})

describe('任务表单保持精简和保存保护',()=>{
 it('无客户项目优先自己做，团队草稿保留原入口，已保存的草稿或只读账号不能换成本人办理',async()=>{
  const {state,app,store}=mount(TasksPanel,{mine:true,createKey:0})
  store.projects=[{id:'p',name:'内部',team_ids:['team']}]
  await flush()
  state.openNewDraft()
  expect(state.entryMode).toBe('todo')
  expect(state.canSelectEntry).toBe(true)
  await state.cancelDraft()
  store.customers=[{id:'c',name:'客户'}]
  state.openNewDraft()
  expect(state.entryMode).toBe('team')
  state.savedDraft={id:'saved'}
  expect(state.canSelectEntry).toBe(false)
  state.savedDraft=null
  store.user={role:'viewer',id:'v'}
  expect(state.canSelectEntry).toBe(false)
  app.unmount()
 })
 it('正式任务表单保存期间禁用输入，不再增加额外日期字段',async()=>{
  const {readFileSync}=await import('node:fs');const {resolve}=await import('node:path')
  const content=readFileSync(resolve(__dirname,'../src/components/TaskContentForm.vue'),'utf8')
  expect(content).toContain(':disabled="busy"');expect(content).toContain('task-content-grid');expect(content).not.toContain('start_date');expect(content).not.toContain('test_date');expect(content).not.toContain('release_date')
 })
 it('新建任务明确常规任务仍需独立AI确认，不恢复隐藏设置或计划日期',async()=>{
  const {readFileSync}=await import('node:fs');const {resolve}=await import('node:path')
  const content=readFileSync(resolve(__dirname,'../src/components/TaskForm.vue'),'utf8').split('<template>')[1]!
  expect(content).toContain('常规任务，AI 执行需另行授权');expect(content).not.toContain('更多设置');expect(content).not.toContain('预计开始')
 })
})

describe('验收快捷入口材料读取边界',()=>{
 it('交付请求尚未返回时不能打开验收，返回后使用本任务材料',async()=>{let deliver!:(r:Response)=>void;vi.mocked(fetch).mockImplementation(async path=>String(path)==='/api/v1/tasks/review/deliveries'?new Promise(resolve=>deliver=resolve):new Response(JSON.stringify(String(path)==='/api/v1/tasks/review'?review:[])));const {state,app}=mount(TaskDetail,{id:'review',initialAction:'accept'});await flush();expect(state.actionName).toBe('');await state.beginAction('accept');expect(state.actionName).toBe('');deliver(new Response(JSON.stringify([{id:'d',version:4,summary:'真实交付'}])));await flush();expect(state.actionName).toBe('accept');expect(state.latestDelivery.summary).toBe('真实交付');expect(writes()).toHaveLength(0);app.unmount()})
 it('交付索引失败不冒充没有交付记录，也不开放验收表单',async()=>{vi.mocked(fetch).mockImplementation(async path=>String(path)==='/api/v1/tasks/review/deliveries'?new Response(JSON.stringify({message:'读取交付失败'}),{status:503}):new Response(JSON.stringify(String(path)==='/api/v1/tasks/review'?review:[])));const {state,app}=mount(TaskDetail,{id:'review',initialAction:'accept'});await flush();expect(state.actionName).toBe('');expect(ElMessage.error).toHaveBeenCalled();await state.beginAction('accept');expect(state.actionName).toBe('');expect(writes()).toHaveLength(0);app.unmount()})
})

describe('工作列表默认呈现顺序与筛选',()=>{
 it('有风险的工作在首屏，显式按日期排序可覆盖，关键词变化回首页',async()=>{
   const {state,app}=mount(TasksPanel,{createKey:0})
   await flush()
   state.rows=[{id:'future',title:'后续',status:'todo',assignee_id:'u',due_date:'2099-01-01'},
     {id:'past',title:'追踪问题',status:'todo',assignee_id:'u',due_date:'2000-01-01'}]
   expect(state.pagedRows[0].id).toBe('past')
   state.sortField='due_date'
   await flush()
   expect(state.pagedRows[0].id).toBe('future')
   state.page=3
   state.filters.q='追踪'
   await flush()
   expect(state.pagedRows[0].id).toBe('past')
   app.unmount()
 })
 it('带关键词查过服务端后修改搜索，只恢复一次本地候选集',async()=>{
   const {app,state}=mount(TasksPanel,{createKey:0})
   await flush()
   state.filters.q='用户'
   await state.load()
   vi.mocked(fetch).mockClear()
   for(const q of ['用','用例','用例管理','']){state.filters.q=q;await flush()}
   const urls=vi.mocked(fetch).mock.calls.map(([url])=>String(url))
   expect(urls).toEqual(['/api/v1/tasks'])
   app.unmount()
 })
 it('列表详情返回保留当前分页和过滤条件，刷新不清空',async()=>{
   const {state,app}=mount(TasksPanel,{mine:true,createKey:0})
   await flush()
   state.rows=Array.from({length:24},(_,index)=>({id:String(index),status:'in_progress',assignee_id:'u'}))
   state.setQuickFilter('execution')
   state.page=2
   state.open(state.rows[22])
   state.close()
   expect(state.page).toBe(2)
   expect(state.quickFilter).toBe('execution')
   app.unmount()
 })
})

describe('暂停、重新排期与终止任务',()=>{
 const paused={id:'paused',status:'paused',due_date:'2000-01-01',allowed_actions:['resume','cancel','edit']}
 it('暂停期间不会逾期，已暂停的项目也不触发逾期提示',async()=>{
   const {isOverdue,allowedActions,statusLabel}=await import('../src/domain')
   expect(isOverdue(paused)).toBe(false)
   expect(isOverdue({...paused,status:'todo',project_status:'paused'})).toBe(false)
   expect(allowedActions({status:'paused'},{id:'admin',role:'admin'})).toEqual(expect.arrayContaining(['resume','cancel']))
   expect(statusLabel('cancelled')).toBe('已终止')
 })
 it('继续和终止均须二次确认，不提前提交，无权限不显示',async()=>{
   const {state,app}=mount(TasksPanel,{createKey:0})
   await flush()
   expect(state.primaryRowAction(paused)).toBe('resume')
   expect(state.rowActionLabels.cancel).toBe('终止任务')
   expect(state.moreRowActions({...paused,status:'todo',allowed_actions:['pause','cancel']})).toEqual(expect.arrayContaining(['pause','cancel']))
   for(const action of ['resume','cancel']){
     state.rowAction(paused,action)
     expect(state.selectedAction).toBe(action)
     state.close()
     state.rowAction({...paused,allowed_actions:[]},action)
     expect(state.selected).toBe('')
   }
   expect(writes()).toHaveLength(0)
   app.unmount()
 })
 it('我的任务查看暂停或终止时切换到全部记录，切回待办能清除历史状态',async()=>{
   const {state,app}=mount(TasksPanel,{mine:true,createKey:0})
   for(const value of ['paused','cancelled']){
     state.filters.status=value
     await flush()
     expect(state.mineView).toBe('all')
     expect(String(vi.mocked(fetch).mock.calls.at(-1)![0])).toContain('mine_history=true')
     state.setMineView('pending')
     await flush()
     expect(state.filters.status).toBe('')
   }
   app.unmount()
 })
 it('登出时清除上个账号的范围和工作区',async()=>{
   const {store,app}=mount(TasksPanel,{createKey:0})
   store.projectId='p';store.customerId='c'
   await store.logout()
   expect([store.projectId,store.customerId,store.projects.length]).toEqual(['','',0])
   expect(store.ready).toBe(true)
   app.unmount()
 })
})

it('行内 AI 确认按权限打开最新说明，取消不写入，提交携带详情版本',async()=>{
 const row={...review,project_id:'p',allowed_actions:['set_ai_execution']}
 const panel=mount(TasksPanel,{createKey:0})
 await flush()
 const {state}=panel
 for(const restricted of [{project_status:'paused'},{allowed_actions:[]},{execution_mode:'remote'},{agent_execution_reason:'execution_disabled'}]){
  state.openTaskAction({...row,...restricted},'set_ai_execution')
  expect(state.selected).toBe('')
 }
 state.openTaskAction(row,'set_ai_execution')
 expect(state.selected).toBe(row.id)
 expect(state.selectedAction).toBe('set_ai_execution')
 vi.mocked(fetch).mockImplementation(async path=>new Response(JSON.stringify(String(path)==='/api/v1/tasks/review'?{...row,version:5,ai_instructions:'最新说明'}:[])))
 const detail=mount(TaskDetail,{id:state.selected,initialAction:state.selectedAction})
 await flush()
 expect(detail.state.aiDialog).toBe(true)
 expect(detail.state.aiInstructions).toBe('最新说明')
 detail.state.aiDialog=false
 expect(writes()).toHaveLength(0)
 detail.state.openAiConfirmation()
 detail.state.aiInstructions=' 核对报表 '
 await detail.state.saveAiConfirmation()
 expect(writes()).toHaveLength(1)
 expect(JSON.parse(String(writes()[0]![1]?.body))).toEqual({expected_version:5,ai_execution_confirmed:true,ai_instructions:'核对报表'})
 expect(detail.state.aiDialog).toBe(false)
 detail.app.unmount()
 panel.app.unmount()
})
