import {beforeEach,afterEach,describe,expect,it,vi} from 'vitest'
import {createRenderer,h,ssrContextKey,nextTick,ref} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import {locale} from '../src/i18n'
import TaskDetail from '../src/components/TaskDetail.vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import SettingsPanel from '../src/components/SettingsPanel.vue'
import TaskForm from '../src/components/TaskForm.vue'
import TaskExecutorSelect from '../src/components/TaskExecutorSelect.vue'
import TaskContentForm from '../src/components/TaskContentForm.vue'
import WorkspaceSettings from '../src/components/WorkspaceSettings.vue'
import PersonalReports from '../src/components/PersonalReports.vue'
import DeploymentsPanel from '../src/components/DeploymentsPanel.vue'
import WeeklyReportContent from '../src/components/WeeklyReportContent.vue'
import MetricDetails from '../src/components/MetricDetails.vue'
import ReportsPanel from '../src/components/ReportsPanel.vue'
import Dashboard from '../src/components/Dashboard.vue'
import TasksPanel from '../src/components/TasksPanel.vue'
import AssistantPanel from '../src/components/AssistantPanel.vue'
import {useAssistantLauncher} from '../src/composables/useAssistantLauncher'
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn(),info:vi.fn()},ElMessageBox:{confirm:vi.fn()}}))
vi.mock('vue-router',()=>({useRoute:()=>({params:{}}),useRouter:()=>({push:vi.fn()})}))
type Node={children:Node[];parent?:Node;text?:string}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:text=>({children:[],text}),createComment:()=>({children:[]}),setText:(n,t)=>{n.text=t},setElementText:(n,t)=>{n.text=t},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
function mount(component:any,props:Record<string,any>={},role='member',setupStore?:(store:ReturnType<typeof useWorkspace>)=>void){
 const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'u',name:'张三',role,managed_project_ids:role==='manager'?['p']:[]};store.projects=[{id:'p',name:'项目',manager_ids:['u']},{id:'q',name:'项目二'}];store.teams=[{id:'t',name:'团队'}];store.users=[{id:'u',name:'张三'},{id:'v',name:'李四'}]
 setupStore?.(store)
 const app=renderer.createApp(component.__keepRender?component:{...component,render:()=>h('div')},props);app.provide(ssrContextKey,{modules:new Set()});app.use(pinia);app.directive('loading',{});app.mount({children:[]});return {state:(app as any)._instance.setupState,app,store}
}
const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve();await nextTick()}
const writes=()=>vi.mocked(fetch).mock.calls.filter(([,o])=>o?.method&&o.method!=='GET')
beforeEach(()=>{vi.restoreAllMocks();vi.stubGlobal('document',{hidden:false});vi.spyOn(globalThis,'fetch').mockImplementation(async(path,o)=>new Response(JSON.stringify(String(path)==='/api/v1/tasks/task'?{id:'task',version:7,status:'todo',owner_ids:['u'],allowed_actions:['claim']}:String(path).includes('/reveal')?{password:'private'}:String(path)==='/api/v1/deployments/d'?{id:'d',version:3,project_id:'p',customer_id:'c',project_customer_id:'pc',name:'生产部署',can_edit:true,has_server_password:true}:[])))})
afterEach(()=>{vi.useRealTimers();vi.unstubAllGlobals()})
describe('项目工作流真实组件交互',()=>{
 it('任务表头与筛选共用时间排序，完成时间支持历史日期与验收时间，第三次点击恢复风险优先',async()=>{
  const {state,app}=mount(TasksPanel,{createKey:0})
  await flush()
  state.rows=[
   {id:'open',status:'todo',due_date:'2000-01-01',created_at:'2024-02-01'},
   {id:'archived',status:'accepted',completed_at:'2025-01-03',created_at:'2024-03-01'},
   {id:'new',status:'accepted',accepted_at:'2025-01-01T18:00:00Z',created_at:'2024-01-01'}
  ]
  const original=state.pagedRows.map((r:any)=>r.id)
  state.page=2
  state.sortTaskColumn({prop:'completed_at',order:'ascending'})
  await nextTick()
  expect([state.page,state.sortField,state.sortDirection]).toEqual([1,'completed_at','asc'])
  expect(state.pagedRows.map((r:any)=>r.id)).toEqual(['new','archived','open'])
  state.sortTaskColumn({prop:'completed_at',order:'descending'})
  expect(state.pagedRows.map((r:any)=>r.id)).toEqual(['archived','new','open'])
  state.sortTaskColumn({prop:'created_at',order:'ascending'})
  expect(state.taskOrder).toEqual({prop:'created_at',order:'ascending'})
  state.sortTaskColumn({prop:'created_at',order:null})
  expect(state.sortField).toBe('risk')
  expect(state.pagedRows.map((r:any)=>r.id)).toEqual(original)
  app.unmount()
 })
 it('统计下钻按任务完成时间排序，不沿用上一种明细的列',async()=>{
  const {state,app}=mount(MetricDetails)
  state.open('任务',[{id:'a',accepted_at:'2025-02-01',completed_at:'2025-01-01'},{id:'b',completed_at:'2025-01-02'}],'')
  state.onSortChange({prop:'accepted_at',order:'ascending'})
  expect(state.pagedRows[0].id).toBe('b')
  state.open('任务',[{id:'new',accepted_at:'2025-01-01'}],'')
  expect(state.tableSort).toBeUndefined()
  expect(state.pagedRows[0].id).toBe('new')
  app.unmount()
 })
 it('对话补录直接预览，取消保留输入，不请求模型或擅自忽略附件',async()=>{
  const {state,app}=mount(AssistantPanel)
  await flush()
  const openForm=vi.fn()
  state.recorder={openForm}
  state.input='补任务，昨天已完成修复导出'
  state.project='q'
  state.files=[{id:'file'}]
  await state.send()
  expect(openForm).not.toHaveBeenCalled()
  expect(state.errorText).toContain('附件')
  state.files=[]
  await state.send()
  expect(openForm).toHaveBeenCalledWith('昨天 修复导出',expect.objectContaining({projectId:'q'}))
  expect(state.input).toBe('补任务，昨天已完成修复导出')
  expect(writes()).toHaveLength(0)
  state.recordSaved()
  expect(state.input).toBe('')
  app.unmount()
 })
 it('内网 HTTP 发送助手消息保留请求号重试，换内容或会话后另取请求号',async()=>{
  vi.stubGlobal('crypto',{getRandomValues:crypto.getRandomValues.bind(crypto)})
  const {state,app}=mount(AssistantPanel)
  await vi.waitFor(()=>expect(state.provider).toBe('openai'))
  state.config={providers:[{name:'openai',configured:true,models:['test']}]}
  state.model='test'
  state.current={id:'one'};state.input='整理需求'
  vi.mocked(fetch).mockRejectedValue(new Error('连接中断'))
  await state.send()
  expect(state.input).toBe('整理需求')
  expect(state.errorText).toContain('无法连接服务')
  await state.send()
  state.input='整理交付材料';await state.send()
  state.current={id:'two'};await state.send()
  const ids=writes().map(([,o])=>JSON.parse(String(o?.body)).request_id)
  expect(ids).toHaveLength(4)
  expect(ids[0]).toMatch(/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/)
  expect(ids[0]).toBe(ids[1])
  expect(new Set(ids).size).toBe(3)
  app.unmount()
 })
 it('内网 HTTP 添加多个附件时每行标识独立',async()=>{
  vi.stubGlobal('crypto',{getRandomValues:crypto.getRandomValues.bind(crypto)})
  const {state,app}=mount(TaskForm)
  state.addAttachments([new File(['a'],'需求.txt'),new File(['b'],'附件.txt')])
  expect(new Set(state.attachments.map((item:any)=>item.uid)).size).toBe(2)
  app.unmount()
 })
 it('任务客户下拉列出全部客户，切换项目不清空独立选择',async()=>{const {state,app,store}=mount(TaskForm);await flush();store.customers=[{id:'a',name:'客户甲'},{id:'b',name:'客户乙'}];store.projectCustomers=[{project_id:'p',customer_id:'a'}];expect(state.projectCustomers.map((c:any)=>c.id)).toEqual(['a','b']);state.form.customer_id='b';state.form.project_id='q';await flush();expect(state.form.customer_id).toBe('b');app.unmount()})

 it('永久Agent令牌显式选择且不传天数，轮换沿用有效期模式',async()=>{const {state,app}=mount(SettingsPanel,{},'manager');await flush();state.openCredential();expect(state.credential.permanent).toBe(false);state.credential.permanent=true;Object.assign(state.credential,{name:'永久接入',project_ids:['p']});vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({token:'synthetic-token'})));await state.saveCredential();let body=JSON.parse(String(writes().at(-1)![1]!.body));expect(body.permanent).toBe(true);expect(body).not.toHaveProperty('expires_in_days');vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({token:'synthetic-rotated'})));await state.rotate({id:'credential',name:'永久接入',permanent:true,active:true});body=JSON.parse(String(writes().at(-1)![1]!.body));expect(body).toEqual({});app.unmount()})

 it('截止时间默认倒序且排序在分页前生效，切换创建时间后新任务在前',async()=>{
  const {state,app}=mount(TasksPanel,{createKey:0});await flush();state.rows=[{id:'old',due_date:'2026-12-01',created_at:'2026-11-01'},{id:'new',due_date:'2026-12-10',created_at:'2026-12-10'},{id:'missing',created_at:'2026-12-11'}];expect(state.filteredRows.map((r:any)=>r.id)).toEqual(['new','old','missing']);state.page=3;state.sortField='created_at';await nextTick();expect(state.page).toBe(1);expect(state.sortDirection).toBe('desc');expect(state.pagedRows.map((r:any)=>r.id)).toEqual(['missing','new','old']);state.sortDirection='asc';await nextTick();expect(state.pagedRows[0].id).toBe('old');app.unmount()
 })
 it('任务详情无需再拉取或提交工时，保留文件和交付',async()=>{
  const {state,app}=mount(TaskDetail,{id:'task'})
  await flush()
  const paths=vi.mocked(fetch).mock.calls.map(([path])=>String(path))
  expect(paths.some(p=>p.includes('/deliveries'))).toBe(true)
  expect(paths.some(p=>p.includes('/worklogs'))).toBe(false)
  expect(state.saveWork).toBeUndefined()
  const values={'产品名':'演示','研发人力预估':3,'研发工作量预估（人/天）':1.5,'预计完成时间':'2026-11-15'}
  state.task.fields={source:{raw:{values}}}
  expect(state.sourceValues).toEqual({'产品名':'演示','预计完成时间':'2026-11-15'})
  expect(values['研发工作量预估（人/天）']).toBe(1.5)
  app.unmount()
 })

 it('明细843条仅分页渲染20条，支持翻页、大小变更和新口径回第一页',async()=>{
  const {state,app}=mount(MetricDetails);const rows=Array.from({length:843},(_,i)=>({id:String(i),title:'任务'+i}));state.open('总任务',rows,'全部授权');expect(state.pageSize).toBe(20);expect(state.pagedRows).toHaveLength(20);state.page=2;expect(state.pagedRows[0].id).toBe('20');state.pageSize=100;await nextTick();expect(state.page).toBe(1);expect(state.pagedRows).toHaveLength(100);state.page=4;state.open('空口径',[],'没有数据');expect(state.page).toBe(1);expect(state.pagedRows).toEqual([]);state.open('总任务',rows,'全部授权');state.keyword='任务42';await nextTick();expect(state.page).toBe(1);expect(state.filteredRows).toHaveLength(11);state.keyword='不存在';expect(state.pagedRows).toEqual([]);app.unmount()
 })
 it('总览统计按项目过滤，当前视角的工作清单独立排序与搜索',async()=>{
  const {state,app,store}=mount(Dashboard);await flush()
  store.projects.push({id:'paused',status:'paused'})
  state.tasks=[...Array.from({length:21},(_,i)=>({id:'t'+i,title:'待办'+i,status:'todo',project_id:'p'})),
    {id:'done',status:'accepted'},{id:'paused',project_id:'paused',status:'todo'}]
  expect(state.counts.total).toBe(22);expect(state.counts.todo).toBe(21)
  expect(state.authorizedTasks.some((t:any)=>t.id==='paused')).toBe(false)
  app.unmount()
 })
 it('总览AI仅主动请求，重复点击不重复生成，切换范围丢弃旧结果',async()=>{
  const {state,app,store}=mount(Dashboard);await flush();expect(writes()).toHaveLength(0);await state.generateAnalysis();expect(writes()).toHaveLength(0);state.tasks=[{id:'t',project_id:'p',status:'todo'}];let finish!:(r:Response)=>void;vi.mocked(fetch).mockImplementation(async(path,options)=>options?.method==='POST'?new Promise(resolve=>finish=resolve):new Response('[]'));const running=state.generateAnalysis();state.generateAnalysis();expect(writes()).toHaveLength(1);store.customerId='changed';await flush();expect(state.aiLoading).toBe(false);finish(new Response(JSON.stringify({source:'llm',text:'旧结果'})));await running;expect(state.aiResult).toBeNull();app.unmount()
 })
 it('总览AI取消后允许重试且被取消的结果不能覆盖新分析',async()=>{
  const {state,app}=mount(Dashboard);await flush();state.tasks=[{id:'t',status:'todo'}];let finish!:(r:Response)=>void;vi.mocked(fetch).mockImplementationOnce(async()=>new Promise(resolve=>finish=resolve));const old=state.generateAnalysis();state.cancelAnalysis();expect(state.aiLoading).toBe(false);vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({source:'llm',text:'新分析'})));await state.generateAnalysis();finish(new Response(JSON.stringify({source:'llm',text:'被取消的分析'})));await old;expect(state.aiResult.text).toBe('新分析');app.unmount()
 })
 it('总览关注项去重且不包含已完成阻塞任务，失败可重试',async()=>{
  const {state,app}=mount(Dashboard);await flush();state.tasks=[{id:'a',status:'pending_review',blocked_reason:'受阻',due_date:'2020-01-01'},{id:'done',status:'accepted',blocked_reason:'旧原因'}];expect(state.attention).toHaveLength(1);vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({message:'模型未配置'}),{status:422}));await state.generateAnalysis();expect(state.aiError).toBe('模型未配置');expect(state.aiLoading).toBe(false);vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({source:'llm',text:'新的分析'})));await state.generateAnalysis();expect(state.aiResult.text).toBe('新的分析');app.unmount()
 })
 it('智能助手关闭和跨路由保留已访问状态，旧路由自动打开，不自动发送模型请求',async()=>{
  const currentUser=ref<any>({id:'u',must_change_password:false}),path=ref('/'),replace=vi.fn((p:string)=>{path.value=p});const {state,app}=mount({setup:()=>useAssistantLauncher(()=>currentUser.value,()=>path.value,replace)});state.openAssistant();expect(state.assistantOpen).toBe(true);expect(state.assistantVisited).toBe(true);state.closeAssistant();path.value='/tasks';await nextTick();expect(state.assistantOpen).toBe(false);expect(state.assistantVisited).toBe(true);state.openAssistant();expect(state.assistantVisited).toBe(true);path.value='/assistant';await flush();expect(replace).toHaveBeenCalledWith('/');expect(state.assistantOpen).toBe(true);expect(writes()).toHaveLength(0);currentUser.value={id:'other',must_change_password:true};await nextTick();expect(state.assistantOpen).toBe(false);expect(state.assistantVisited).toBe(false);state.openAssistant();expect(state.assistantOpen).toBe(false);app.unmount()
 })
 it('助手浮窗关闭及跨路由后保留同一组件、输入和已选会话',async()=>{
  const TestPanel={...AssistantPanel,render:()=>h('div')};const wrapper={__keepRender:true,setup(){const path=ref('/tasks'),panel=ref<any>();return {path,panel,...useAssistantLauncher(()=>({id:'u'}),()=>path.value,()=>{})}},render(this:any){return h('div',this.assistantVisited?[h(TestPanel,{ref:'panel',style:{display:this.assistantOpen?'block':'none'}})]:[])}};const {state,app}=mount(wrapper);state.openAssistant();await flush();const instance=state.panel,chat=instance.$.setupState;chat.input='尚未发送的内容';chat.current={id:'conversation',messages:[],drafts:[]};state.closeAssistant();state.path='/reports';await flush();state.openAssistant();await flush();expect(state.panel).toBe(instance);expect(chat.input).toBe('尚未发送的内容');expect(chat.current.id).toBe('conversation');expect(writes()).toHaveLength(0);app.unmount()
 })
 it('部署原始说明只在显式查看时请求，省略附件且关闭立即清除',async()=>{
  const {state,app}=mount(DeploymentsPanel);await flush();await state.open({id:'d',can_edit:true});expect(writes()).toHaveLength(0)
  vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({source:JSON.stringify({file_name:'部署.xlsx',raw_rows:[{说明:'先备份再更新'}],original_file_base64:'SECRET_FILE'})})));await state.viewSource();expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({kind:'source'});expect(state.sourceText).toContain('先备份再更新');expect(state.sourceText).not.toContain('SECRET_FILE');state.sourceOpen=false;await nextTick();expect(state.sourceText).toBe('');app.unmount()
 })
 it('总览0值和项目数字仍能下钻，趋势只列所选周真实完成',async()=>{
  const {state,app}=mount(Dashboard);await flush();const open=vi.fn();state.details={open};state.tasks=[{id:'done',project_id:'p',status:'accepted',completed_at:'2026-12-07'},{id:'other',project_id:'q',status:'todo'}];state.asOf=new Date('2026-12-11T12:00:00+08:00');state.showMetric('paused','已暂停');expect(open.mock.calls.at(-1)![1]).toEqual([]);state.showMetric('total','项目总计','p');expect(open.mock.calls.at(-1)![1].map((t:any)=>t.id)).toEqual(['done']);state.showTrend('2026-12-07','completed');expect(open.mock.calls.at(-1)![1].map((t:any)=>t.id)).toEqual(['done']);app.unmount()
 })
 it('团队和个人选择任意日归一到周一，月报日期保持独立',async()=>{
  const {state,app,store}=mount(ReportsPanel,{},'admin')
  await flush();state.date='2026-12-11';await flush()
  expect(state.params()).toMatchObject({date:'2026-12-07',user_id:'u',report_type:'personal'})
  state.tab='monthly';state.date='2026-10-24';await flush()
  expect(state.params()).toMatchObject({date:'2026-10-01',cadence:'monthly'})
  state.tab='weekly';state.scope='team';await flush()
  expect(state.params()).toEqual({team_id:'t',date:'2026-12-07',report_type:'team',cadence:'weekly'})
  state.date='2026-12-10';expect(state.date).toBe('2026-12-07')
  expect(store.projectId).toBe('');app.unmount()
 })
 it('周报按本周完成标记展示成员任务，旧工时时间不进指标',async()=>{
  const source={subject_user_id:'u',tasks:[{id:'outside-week'}],weekly_totals:{total:2,completed:1,actual_minutes:30},
   task_details:[{id:'a',status:'accepted',completed_this_week:false},{id:'b',status:'accepted',completed_this_week:true}],member_analysis:[]}
  const {state,app}=mount(WeeklyReportContent,{report:source,personal:true})
  const open=vi.fn();state.details={open}
  expect(state.tasks.map((t:any)=>t.id)).toEqual(['a','b'])
  expect(state.totals.total).toBe(2)
  state.drill('completed')
  expect(open.mock.calls.at(-1)![1].map((t:any)=>t.id)).toEqual(['b'])
  expect(state.value('completed',{weekly_totals:{completed:3}})).toBe(3)
  expect(state.displayMetrics.map((m:any)=>m.key)).not.toContain('actual_minutes')
  app.unmount()
 })
 it('客户实施固定客户加载且新增仅允许该客户关联项目，维护人不能改人员授权',async()=>{
  const {state,store,app}=mount(DeploymentsPanel,{customerId:'customer'});await flush();expect(vi.mocked(fetch).mock.calls.some(([p])=>String(p).includes('customer_id=customer'))).toBe(true);store.projectCustomers=[{project_id:'p',customer_id:'customer'}];store.customerId='other';store.projectId='q';await flush();await state.open();expect(state.form.customer_id).toBe('customer');expect(state.form.project_id).toBe('p');Object.assign(state.form,{name:'客户生产',implementation_owner_ids:['u']});await state.save();expect(JSON.parse(String(writes().at(-1)![1]!.body))).toMatchObject({customer_id:'customer',project_id:'p',implementation_owner_ids:['u']});app.unmount()
 })
 it('个人和团队读取指定历史周报，禁止将其他版本误作历史导出',async()=>{
  const {state,app}=mount(ReportsPanel,{},'admin')
  await flush()
  for(const scope of ['personal','team']){
   state.scope=scope
   state.selectSnapshot({snapshot_id:'old-'+scope,start:'2026-12-07'})
   await flush()
   expect(String(vi.mocked(fetch).mock.calls.at(-1)![0])).toContain('snapshot_id=old-'+scope)
   state.report={snapshot:true,snapshot_id:'latest',can_export:true}
   expect(state.canExport).toBe(false)
   state.selectedSnapshot='';await flush()
   expect(String(vi.mocked(fetch).mock.calls.at(-1)![0])).not.toContain('snapshot_id')
  }
  app.unmount()
 })
 it('暂停任务和暂停项目不进入总览指标下钻；远程任务仍可人工认领并带版本切换模式',async()=>{
  const dashboard=mount(Dashboard);await flush();dashboard.store.projects.push({id:'paused-project',status:'paused'});dashboard.state.tasks=[{id:'t',status:'paused',project_id:'p'},{id:'p',status:'accepted',project_id:'paused-project'},{id:'ok',status:'todo',project_id:'p'}];expect(dashboard.state.counts.total).toBe(1);const open=vi.fn();dashboard.state.details={open};dashboard.state.showMetric('total','总量');expect(open.mock.calls.at(-1)![1].map((r:any)=>r.id)).toEqual(['ok']);dashboard.app.unmount()
  const task=mount(TaskDetail,{id:'task'});await flush();task.state.task={id:'task',version:7,status:'todo',execution_mode:'remote',allowed_actions:['claim','set_execution_mode']};expect(task.state.actions).toContain('claim');await task.state.beginAction('set_execution_mode');expect(task.state.actionData.execution_mode).toBe('remote');await task.state.execute('set_execution_mode',{execution_mode:'standard'});expect(JSON.parse(String(writes().at(-1)![1]!.body))).toEqual({execution_mode:'standard',expected_version:7});task.app.unmount()
 })
 it('旧周报保留完成率，并且不提供基于工时的效率入口',()=>{
  const {state,app}=mount(WeeklyReportContent,{report:{weekly_totals:{completion_rate:55,completion_efficiency:50},task_details:[]}})
  expect(state.value('completion_rate')).toBe('55%')
  expect(state.displayMetrics.map((m:any)=>m.key)).not.toContain('completion_efficiency')
  app.unmount()
 })
 it('客户项目实施固定关系且不能创建无客户记录',async()=>{
  const {state,store,app}=mount(DeploymentsPanel,{customerId:'c',projectId:'p',projectCustomerId:'pc'});await flush();store.projectCustomers=[{id:'pc',project_id:'p',customer_id:'c'}];await state.open();Object.assign(state.form,{name:'生产实施'});await state.save();expect(JSON.parse(String(writes().at(-1)![1]!.body))).toMatchObject({project_id:'p',customer_id:'c',project_customer_id:'pc'});app.unmount()
  vi.mocked(fetch).mockClear();const global=mount(DeploymentsPanel);await flush();await global.state.open();global.state.form.name='没有客户';await global.state.save();expect(writes()).toHaveLength(0);global.app.unmount()
 })
 it.each([false,true])('G06 跨页勾选带上快捷项和日期闭区间，个人范围 %s',async mine=>{
  const {state,app,store}=mount(TasksPanel,{createKey:0,mine})
  await flush()
  state.rows=Array.from({length:31},(_,i)=>({id:'row'+i,status:'pending_review',acceptor_id:store.user.id,
   latest_delivery_at:'2026-12-20T16:00:00Z',allowed_actions:['accept','reject']}))
  state.dateField='latest_delivery_at'
  state.dateStart='2026-12-21'
  state.dateEnd='2026-12-21'
  state.setQuickFilter('review')
  await nextTick()
  state.selection=[state.rows[30],state.rows[0]]
  for(const format of ['docx','xlsx']){
   vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({message:'列表已变化'}),{status:404}))
   await state.exportRows(format)
   const params=new URL(String(vi.mocked(fetch).mock.calls.at(-1)![0]),'http://local').searchParams
   expect(params.get('task_ids')).toBe('row30,row0')
   expect(params.get('mine')).toBe(mine?'true':null)
   expect(params.get('quick_filter')).toBe('review')
   expect(params.get('date_field')).toBe('latest_delivery_at')
   expect(params.get('date_start')).toBe('2026-12-21')
   expect(params.get('date_end')).toBe('2026-12-21')
  }
  app.unmount()
 })
 it('我的全部记录导出保留历史范围与勾选顺序',async()=>{
  const {state,app}=mount(TasksPanel,{createKey:0,mine:true})
  await flush()
  state.setMineView('all')
  await flush()
  state.rows=['todo','accepted','paused'].map(status=>({id:status,status,assignee_id:'u'}))
  await nextTick()
  state.selection=[state.rows[2],state.rows[1]]
  vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({message:'测试下载'}),{status:422}))
  await state.exportRows('xlsx')
  const params=new URL(String(vi.mocked(fetch).mock.calls.at(-1)![0]),'http://local').searchParams
  expect(params.get('mine')).toBe('true')
  expect(params.get('mine_history')).toBe('true')
  expect(params.get('task_ids')).toBe('paused,accepted')
  app.unmount()
 })
 it('个人可认领与任务中心待认领分别要求服务端复核原条件',async()=>{
  for(const mine of [true,false]){
   const {state,app}=mount(TasksPanel,{createKey:0,mine})
   await flush()
   state.rows=[{id:'open',status:'todo',assignee_id:null,allowed_actions:['claim','claim_start']}]
   if(mine)state.setQuickFilter('claimable')
   else state.unassigned=true
   await nextTick()
   vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({message:'已变更'}),{status:404}))
   await state.exportRows('docx')
   const params=new URL(String(vi.mocked(fetch).mock.calls.at(-1)![0]),'http://local').searchParams
   expect(params.get('task_ids')).toBe('open')
   expect(params.get(mine?'claimable':'unassigned_only')).toBe('true')
   expect(params.has(mine?'unassigned_only':'claimable')).toBe(false)
   expect(params.has('mine')).toBe(false)
   app.unmount()
  }
 })
 it('待认领导出使用完整筛选结果并清除筛选外选择',async()=>{
  const {state,app}=mount(TasksPanel,{createKey:0});await flush();state.rows=[...Array.from({length:25},(_,i)=>({id:'open'+i,status:'todo',assignee_id:null})),{id:'assigned',status:'todo',assignee_id:'u'}];state.selection=[state.rows[25]];state.unassigned=true;await nextTick();expect(state.selection).toEqual([])
  vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({message:'测试下载'}),{status:422}));await state.exportRows('xlsx');const request=vi.mocked(fetch).mock.calls.at(-1)!;const ids=new URL(String(request[0]),'http://local').searchParams.get('task_ids')!.split(',');expect(ids).toHaveLength(25);expect(ids).not.toContain('assigned');app.unmount()
 })
 it('生成期间切换成员和周次后旧结果不能覆盖，新生成和导出绑定当前主体',async()=>{
  const {state,app,store}=mount(ReportsPanel,{},'admin')
  store.teams=[{id:'t',manager_id:'u',members:[{user_id:'u'},{user_id:'v'}]}]
  await flush()
  state.report={subject_user_id:'u',snapshot:false,can_generate:true}
  let finishA!:(value:Response)=>void,finishB!:(value:Response)=>void
  vi.mocked(fetch).mockImplementation(async(path,options)=>{
   if(options?.method==='POST')return new Promise(resolve=>{
    if(JSON.parse(String(options.body)).user_id==='u')finishA=resolve
    else finishB=resolve
   })
   return new Response(JSON.stringify({subject_user_id:'v',snapshot:false,can_generate:true}))
  })
  const pendingA=state.generate();state.subject='v';state.date='2026-10-12';await flush();await flush()
  expect(state.generating).toBe(false)
  const pendingB=state.generate();expect(state.generating).toBe(true)
  finishA(new Response(JSON.stringify({subject_user_id:'u',snapshot:true})));await pendingA
  expect(state.report?.subject_user_id).not.toBe('u');expect(state.generating).toBe(true)
  await state.exportReport('xlsx')
  expect(vi.mocked(fetch).mock.calls.some(([p])=>String(p).includes('/stage/export'))).toBe(false)
  finishB(new Response(JSON.stringify({subject_user_id:'v',snapshot:true,can_export:true,snapshot_id:'b',start:'2026-10-12'})))
  await pendingB;expect(state.generating).toBe(false);expect(state.report.subject_user_id).toBe('v')
  vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({message:'测试下载'}),{status:422}))
  await state.exportReport('xlsx')
  const exportPath=String(vi.mocked(fetch).mock.calls.at(-1)![0])
  for(const text of ['/stage/export','user_id=v','date=2026-10-12','snapshot_id=b'])expect(exportPath).toContain(text)
  app.unmount()
 })
 it('认领请求带当前版本，失败保留任务且可重试',async()=>{
  const {state,app}=mount(TaskDetail,{id:'task'});await flush();expect(state.actions).toContain('claim')
  vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({code:'VERSION_CONFLICT',message:'任务已变化，请刷新'}),{status:409}))
  await state.execute('claim',{});expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({expected_version:7});expect(state.task.id).toBe('task');expect(state.saving).toBe(false)
  await state.execute('claim',{});expect(writes()).toHaveLength(2);app.unmount()
 })
 it('所有状态设置多负责人时预填已有负责人并保留执行人',async()=>{
  const {state,app}=mount(TaskDetail,{id:'task'},'manager');await flush();state.task.allowed_actions=['set_owners'];await state.beginAction('set_owners');expect(state.actionData.owner_ids).toEqual(['u']);state.actionData.owner_ids.push('v');await state.execute('set_owners',{owner_ids:state.actionData.owner_ids});expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({owner_ids:['u','v'],expected_version:7});app.unmount()
 })
 it('目录全部项目缺失明确；批量只保存本人填入的目录',async()=>{
  const {state,app}=mount(WorkspaceSettings);await flush();expect(state.directoryList.filter((r:any)=>!r.id)).toHaveLength(2);state.editBatch();state.batch[0].local_directory='/my/project';await state.saveBatch();expect(writes()).toHaveLength(1);expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({items:[{project_id:'p',customer_id:null,local_directory:'/my/project'}]});app.unmount()
 })
 it('普通成员自助订阅由服务端只取本人，不传成员或收件邮箱',async()=>{
  vi.mocked(fetch).mockImplementation(async path=>new Response(JSON.stringify(String(path).endsWith('/options')?{personal_team_ids:['t'],team_ids:[]}:[])))
  const {state,app,store}=mount(PersonalReports)
  Object.assign(store.user!,{email:'self@example.org',email_verified:true})
  await flush();await flush();state.edit()
  Object.assign(state.form,{team_id:'t',subject_user_ids:['v'],addresses:'other@example.org'})
  await state.save()
  const body=JSON.parse(String(writes()[0]![1]!.body))
  expect(body).toMatchObject({self_service:true,report_type:'personal',team_id:'t',time:'17:30'})
  expect(body).not.toHaveProperty('recipients')
  expect(body).not.toHaveProperty('subject_user_ids')
  app.unmount()
 })
 it('负责人仍可编辑已有的多人周报订阅',async()=>{
  const {state,app}=mount(PersonalReports,{},'manager');await flush();state.edit({id:'s',report_type:'personal',team_id:'t',subject_user_ids:['u','v'],weekday:3,time:'16:30',enabled:true});await state.save();expect(String(writes()[0]![0])).toBe('/api/v1/report-subscriptions/s');expect(JSON.parse(String(writes()[0]![1]!.body)).subject_user_ids).toEqual(['u','v']);app.unmount()
 })
 it('部署编辑不回写空密码，携带版本且关闭后清除显式查看值',async()=>{
  const {state,app}=mount(DeploymentsPanel,{},'manager');await flush();await state.open({id:'d',can_edit:true});await state.reveal('server');expect(state.revealed.server).toBe('private');await state.save();const request=writes().find(([path])=>String(path)==='/api/v1/deployments/d')!;const body=JSON.parse(String(request[1]!.body));expect(body.expected_version).toBe(3);expect(body).not.toHaveProperty('server_password');expect(state.revealed).toEqual({});app.unmount()
 })
 it('部署人员保存说明时不回写只有项目负责人能修改的关联字段',async()=>{const {state,app}=mount(DeploymentsPanel);await flush();await state.open({id:'d',can_edit:true});state.form.can_manage_deployers=false;await state.save();const body=JSON.parse(String(writes()[0]![1]!.body));expect(body).not.toHaveProperty('deployer_ids');expect(body).not.toHaveProperty('project_id');expect(body).not.toHaveProperty('customer_id');app.unmount()})
 it.each([['工作总览',Dashboard],['任务列表',TasksPanel]])('%s停留三分钟不轮询，手动刷新仍可更新',async(_name,component)=>{
  vi.useFakeTimers();const {state,app}=mount(component,{createKey:0});await flush();vi.mocked(fetch).mockClear();await vi.advanceTimersByTimeAsync(180000);expect(fetch).not.toHaveBeenCalled();await state.load();await flush();expect(fetch).toHaveBeenCalled();app.unmount()
 })
 it('任务待认领筛选只含未分配todo且分页大小变化回第一页',async()=>{
  const {state,app}=mount(TasksPanel,{createKey:0});await flush();state.rows=[{id:'a',status:'todo',assignee_id:null},{id:'b',status:'draft',assignee_id:null},{id:'c',status:'todo',assignee_id:'u'}];state.unassigned=true;await nextTick();expect(state.filteredRows.map((r:any)=>r.id)).toEqual(['a']);state.page=3;state.pageSize=10;await nextTick();expect(state.page).toBe(1);app.unmount()
 })
})


describe('新建任务附件选择',()=>{
 it('接近上限时重新选中同一附件不占名额，保留第20份同名不同内容的文件',async()=>{
  const save=vi.fn()
  const {state,app}=mount(TaskForm,{onSave:save})
  Object.assign(state.form,{title:'队列容量',customer_id:'c'})
  const csv=(value:string)=>new File([value],'data.csv',{lastModified:1700000000000})
  const first=csv('x,1'),second=csv('x,2')
  state.addAttachments([...Array.from({length:18},(_,i)=>new File(['x'],i+'.txt')),first])
  const checking=state.addAttachments([csv('x,1'),second])
  state.submit()
  expect(save).not.toHaveBeenCalled()
  await checking
  expect(state.attachments).toHaveLength(20)
  expect(state.attachments[18].file).toBe(first)
  expect(state.attachments[19].file).toBe(second)
  await state.addAttachments([csv('x,3')])
  expect(state.attachments).toHaveLength(20)
  state.submit()
  expect(save).toHaveBeenCalledOnce()
  expect(save.mock.calls[0]![1][19].file).toBe(second)
  app.unmount()
 })
 it('关闭建单弹窗后不再启动队列中未开始的文件核对',async()=>{
  const {state,app}=mount(TaskForm)
  const files=['x,1','x,2','x,3'].map(text=>new File([text],'data.csv',{lastModified:1700000000000}))
  const read=vi.spyOn(files[2]!,'arrayBuffer')
  const checking=state.addAttachments(files)
  app.unmount()
  await checking
  expect(read).not.toHaveBeenCalled()
 })
 it('核对同名附件时移除原件不误删剩余文件，读取内容失败也保留待重试的附件',async()=>{
  const {state,app}=mount(TaskForm)
  const csv=()=>new File(['x,1'],'data.csv',{lastModified:1700000000000})
  const first=csv(),second=csv(),unreadable=csv()
  const checking=state.addAttachments([first,second])
  state.removeAttachment(state.attachments[0].uid)
  await checking
  expect(state.attachments).toHaveLength(1)
  expect(state.attachments[0].file).toBe(second)
  vi.spyOn(unreadable,'arrayBuffer').mockRejectedValueOnce(new Error('文件暂不可读'))
  await state.addAttachments([unreadable])
  expect(unreadable.arrayBuffer).toHaveBeenCalledOnce()
  expect(state.attachments.map((row:any)=>row.file)).toEqual([second,unreadable])
  expect(writes()).toHaveLength(0)
  app.unmount()
 })
 it('选择、拖放和粘贴同名同大小同修改时间的不同内容时，保存仍带齐每一份',async()=>{
  const save=vi.fn()
  const {state,app}=mount(TaskForm,{onSave:save})
  Object.assign(state.form,{title:'对照附件',customer_id:'c'})
  const [first,second,third]=['x,1','x,2','x,3'].map(text=>new File([text],'data.csv',{lastModified:1700000000000}))
  const input={files:[first],value:'data.csv'}
  state.selectAttachments({target:input})
  state.dropAttachments({dataTransfer:{files:[second,first]},preventDefault:vi.fn()})
  state.pasteAttachments({clipboardData:{files:[third]},preventDefault:vi.fn()})
  expect(input.value).toBe('')
  expect(state.attachments).toHaveLength(3)
  state.removeAttachment(state.attachments[1].uid)
  state.addAttachments([second])
  state.submit()
  expect(save).toHaveBeenCalledOnce()
  const queue=save.mock.calls[0]![1]
  expect(await Promise.all(queue.map(({file}:{file:File})=>file.text()))).toEqual(['x,1','x,3','x,2'])
  expect(writes()).toHaveLength(0)
  app.unmount()
 })
 it('多文件选择保留本地队列，移除与保存传递不提前写请求',async()=>{
  const {state,app}=mount(TaskForm);await flush();const a=new File(['需求内容'],'需求.md',{type:'text/plain',lastModified:1}),b=new File(['说明'],'说明.txt',{type:'text/plain',lastModified:2});state.addAttachments([a,b]);expect(state.attachments).toHaveLength(2);state.addAttachments([a]);expect(state.attachments).toHaveLength(2);expect(writes()).toHaveLength(0);state.removeAttachment(state.attachments[0].uid);expect(state.attachments.map((row:any)=>row.file.name)).toEqual(['说明.txt']);const save=vi.fn();(app as any)._instance.vnode.props={onSave:save};state.form.title='附件任务';state.form.customer_id='c';state.form.owner_team_id='t';state.submit();expect(save).toHaveBeenCalled();expect(save.mock.calls[0]![1][0].file.name).toBe('说明.txt');app.unmount()
 })
 it('空文件、非法类型、超限文件不进入队列，忙碌时不改队列',async()=>{
  const {state,app}=mount(TaskForm,{busy:true});await flush();state.addAttachments([new File(['x'],'说明.txt')]);expect(state.attachments).toHaveLength(0);app.unmount();const second=mount(TaskForm);await flush();second.state.addAttachments([new File([],'空.txt'),new File(['x'],'脚本.exe'),new File([new Uint8Array(20*1024*1024+1)],'超大.txt')]);expect(second.state.attachments).toHaveLength(0);second.state.addAttachments(Array.from({length:21},(_,i)=>new File(['x'],i+'.txt')));expect(second.state.attachments).toHaveLength(20);second.app.unmount()
 })
})

 it('截图和文件粘贴进入队列，普通文字粘贴保持默认行为，拖放复用同一验证',async()=>{
  const {state,app}=mount(TaskForm);await flush();const image=new File([new Uint8Array([137,80,78,71])],'截图.png',{type:'image/png'}),file=new File(['资料'],'资料.txt'),preventDefault=vi.fn();state.pasteAttachments({clipboardData:{files:[image],items:[]},preventDefault});expect(preventDefault).toHaveBeenCalledOnce();expect(state.attachments[0].file.name).toBe('截图.png');preventDefault.mockClear();state.pasteAttachments({clipboardData:{files:[],items:[{kind:'string',getAsFile:()=>null}]},preventDefault});expect(preventDefault).not.toHaveBeenCalled();state.pasteAttachments({clipboardData:{files:[],items:[{kind:'file',getAsFile:()=>file}]},preventDefault});expect(state.attachments).toHaveLength(2);state.dropAttachments({dataTransfer:{files:[new File(['x'],'拖入.md')]},preventDefault});expect(state.attachments).toHaveLength(3);app.unmount()
 })


it('G05 助手区分本次发布、已发布和回收项，重试不会报整批成功',async()=>{
 const {state,app}=mount(AssistantPanel)
 await flush()
 state.current={id:'conv',drafts:['new','published','gone'].map(id=>({id,status:'draft',version:1,title:id}))}
 state.selectedDrafts=['new','published','gone']
 vi.mocked(fetch).mockImplementation(async(_,options)=>new Response(JSON.stringify(
  options?.method==='POST'?[{ok:true,task_id:'new'},{ok:true,already_published:true,task_id:'published'},
   {ok:false,task_id:'gone',code:'TASK_RECYCLED',message:'任务已回收，请先恢复或从选择中移除'}]:{id:'conv',drafts:[]})))
 await state.publishDrafts()
 expect(ElMessage.warning).toHaveBeenCalledWith(expect.stringMatching(/本次发布 1 条，已发布 1 条，未发布 1 条.*恢复/s))
 expect(ElMessage.success).not.toHaveBeenCalledWith('选中草稿已发布')
 expect(state.selectedDrafts).toEqual([])
 app.unmount()
})

it('没有可用模型时输入回车不创建空会话或发送消息',async()=>{
 const {state,app}=mount(AssistantPanel)
 await flush()
 vi.mocked(fetch).mockClear()
 state.config={providers:[{name:'openai',configured:false,models:['test']}]}
 state.project='p';state.team='t';state.input='整理需求'
 await state.send()
 expect(writes()).toHaveLength(0)
 expect(state.input).toBe('整理需求')
 app.unmount()
})

import PlatformReview from '../src/components/PlatformReview.vue'
it('确认页只提交本人输入，不重传业务参数，提交后清空密码',async()=>{
 vi.mocked(fetch).mockResolvedValueOnce(Response.json({action:'users.update',private_fields:['password'],ids:{ident:'other'},body:{role:'member'}}))
 const {state,app}=mount(PlatformReview,{id:'r1'})
 await flush()
 expect(state.ready).toBe(false)
 state.secrets.password='LocalExample123'
 expect(state.ready).toBe(true)
 vi.mocked(fetch).mockResolvedValueOnce(Response.json({status:'done',result:{name:'王五'}}))
 await state.decide('approve')
 expect(state.secrets).toEqual({})
 expect(JSON.parse(String(writes()[0]![1]?.body))).toEqual({decision:'approve',secrets:{password:'LocalExample123'}})
 await state.decide('approve')
 expect(writes()).toHaveLength(1)
 app.unmount()
})

it.each([['member','codex'],['viewer','cursor'],['member','claude']])('本人平台权限由 %s 单独勾选，%s 无项目也能按本人身份连接',async(role,client)=>{
 vi.stubGlobal('location',new URL('https://devflow.example.test'))
 vi.mocked(fetch).mockResolvedValueOnce(Response.json({...pairing,client}))
 const {state,app}=mount(PluginPairing,{device:'test'},role,store=>{store.projects=[];store.projectId=''})
 await flush()
 expect(state.canPlatform).toBe(false)
 state.confirmed=true
 expect(state.allowed).toBe(false)
 state.canPlatform=true
 expect(state.confirmed).toBe(false)
 state.confirmed=true
 expect(state.allowed).toBe(true)
 vi.mocked(fetch).mockResolvedValueOnce(Response.json({status:'approved'}))
 await state.decide('approve')
 expect(JSON.parse(String(writes()[0]![1]?.body))).toEqual({can_platform:true,all_projects:true,project_ids:[],can_create:false,can_dispatch:false,can_work:false,can_read_workspace:false,can_confirm_natively:false,trust_http:false})
 app.unmount()
})

it('平台凭证不带旧的成员和项目限制，不能在任务权限中轮换',async()=>{
 const {state,app}=mount(SettingsPanel,{},'admin')
 await flush()
 state.openCredential()
 Object.assign(state.credential,{name:'本人连接',project_ids:['p'],task_types:['test'],source_file_ids_text:'f'})
 state.accountAccess=true
 await state.saveCredential()
 expect(JSON.parse(String(writes()[0]![1]?.body))).toEqual({name:'本人连接',account_access:true,scopes:['platform:account'],project_ids:[],user_id:'u',permanent:false,expires_in_days:7})
 expect(state.canRotate({active:true,id:'personal',scopes:['platform:account']})).toBe(false)
 app.unmount()
})
it('智能助手创建会话携带客户，读取无客户历史不会沿用上一次客户',async()=>{
 const {state,app,store}=mount(AssistantPanel);await flush();store.customers=[{id:'c',name:'客户甲'}];state.project='p';state.team='t';state.customer='c';state.input='客户需求';vi.mocked(fetch).mockImplementation(async(path,options)=>new Response(JSON.stringify(options?.method==='POST'?{id:'conv',project_id:'p',owner_team_id:'t',customer_id:JSON.parse(String(options.body)).customer_id}:String(path).includes('/conversations/old')?{id:'old',project_id:'p',owner_team_id:'t',customer_id:null,messages:[],runs:[]}:[])));await state.ensureConversation();expect(JSON.parse(String(writes().at(-1)![1]!.body))).toMatchObject({project_id:'p',owner_team_id:'t',customer_id:'c'});await state.select('old');expect(state.customer).toBeNull();state.newConversation();state.customer='';await state.ensureConversation();expect(JSON.parse(String(writes().at(-1)![1]!.body)).customer_id).toBeNull();app.unmount()
})

it('已有会话切换客户同步草稿，失败回退且不发送模型消息',async()=>{
 const {state,app}=mount(AssistantPanel);await flush();state.current={id:'conv',customer_id:null,drafts:[]};state.customer='c';vi.mocked(fetch).mockImplementation(async(path,options)=>new Response(JSON.stringify(options?.method==='PATCH'?{updated_drafts:2,skipped_drafts:0}:{id:'conv',customer_id:'c',drafts:[{id:'draft',customer_id:'c'}]})));await state.changeCustomer();expect(state.current.customer_id).toBe('c');expect(state.current.drafts[0].customer_id).toBe('c');expect(writes().map(([path])=>path)).toEqual(['/api/v1/conversations/conv/context']);state.customer='wrong';vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({message:'客户不可用'}),{status:400}));await state.changeCustomer();expect(state.customer).toBe('c');expect(state.contextBusy).toBe(false);state.sending=true;state.customer='other';await state.changeCustomer();expect(state.customer).toBe('c');app.unmount()
})

it('智能助手只在显式确认后请求创建真实任务，生成建议不走发布接口',async()=>{const {state,app}=mount(AssistantPanel);await flush();state.current={id:'conv',drafts:[{id:'proposal',draft_id:'proposal',staged:true,status:'staged',version:2,title:'建议'}]};state.selectedDrafts=['proposal'];vi.mocked(fetch).mockImplementation(async(path,options)=>new Response(JSON.stringify(options?.method==='POST'?{results:[{ok:true,task_id:'real'}]}:{id:'conv',drafts:[]})));await state.confirmDrafts();const request=writes().at(-1)!;expect(request[0]).toBe('/api/v1/drafts/confirm');expect(JSON.parse(String(request[1]!.body))).toEqual({draft_ids:['proposal'],versions:{proposal:2}});expect(writes().some(([path])=>path==='/api/v1/drafts/publish')).toBe(false);expect(state.selectedDrafts).toEqual([]);app.unmount()})

it('执行人可多选，改派发送全体执行关系；计划仅提交截止时间',async()=>{const form=mount(TaskForm);await flush();form.state.executorIds=['u','v'];expect(form.state.form.assignee_id).toBe('u');expect(form.state.form.collaborator_ids).toEqual(['v']);form.app.unmount();const detail=mount(TaskDetail,{id:'task'});await flush();detail.state.task={id:'task',version:7,status:'todo',assignee_id:'u',collaborator_ids:['v'],allowed_actions:['reassign','reschedule']};await detail.state.beginAction('reassign');expect(detail.state.actionData.assignee_ids).toEqual(['u','v']);await detail.state.execute('reassign',{assignee_ids:['v','u'],reason:'多人共同执行',start_date:'2020-01-01'});expect(JSON.parse(String(writes().at(-1)![1]!.body))).toEqual({assignee_id:'v',collaborator_ids:['u'],reason:'多人共同执行',expected_version:7});detail.state.task={id:'task',version:7,status:'todo'};await detail.state.execute('reschedule',{due_date:'2026-12-15',reason:'确认截止',start_date:'2020-01-01',test_date:'2020-01-01'});expect(JSON.parse(String(writes().at(-1)![1]!.body))).toEqual({due_date:'2026-12-15',reason:'确认截止',expected_version:7});detail.app.unmount()})
it('任务详情不把回收站能力或未知动作渲染为空白按钮',async()=>{const {state,app}=mount(TaskDetail,{id:'task'});await flush();state.task={id:'task',status:'draft',allowed_actions:['publish','discard_draft','set_owners','future_action'],version:1};expect(state.secondaryActions).toEqual(['set_owners']);app.unmount()})
it.each([true,false])('原验收人只读时须明确更换，保留分工=%s',async keepAssignment=>{
 const {state,store,app}=mount(TaskDetail,{id:'task'})
 await flush()
 store.users=[{id:'read',role:'viewer'},{id:'review',role:'member'},{id:'dev',role:'member'}]
 state.task={id:'task',version:9,status:'todo',acceptor_id:'read',acceptor_blocked:true,allowed_actions:['reassign']}
 await state.beginAction('reassign')
 expect(state.actionData.keepAssignment).toBe(true)
 const data={assignee_ids:['dev'],reason:'补签',keepAssignment}
 await state.execute('reassign',{...data,acceptor_id:'read'})
 expect(writes()).toHaveLength(0)
 await state.execute('reassign',{...data,acceptor_id:'review'})
 expect(JSON.parse(String(writes().at(-1)![1]!.body))).toEqual({
  expected_version:9,acceptor_id:'review',reason:'补签',...(keepAssignment?{}:{assignee_id:'dev',collaborator_ids:[]})
 })
 app.unmount()
})


it('操作表单仅传当前动作字段，发布和送验不会携带改派、计划或测试时间',async()=>{
 const {state,app}=mount(TaskDetail,{id:'task'})
 await flush()
 state.task={id:'task',status:'todo',version:3,progress:15,blocked_reason:'等回复',allowed_actions:['progress']}
 await state.beginAction('progress')
 expect(state.actionData).toEqual({progress:15,blocked_reason:'等回复',blocked_until:'',note:''})
 state.task={id:'task',status:'draft',version:4,allowed_actions:['publish']}
 await state.beginAction('publish')
 expect(state.actionData).toEqual({})
 state.task={id:'task',status:'in_progress',version:5,allowed_actions:['submit']}
 await state.beginAction('submit')
 Object.assign(state.actionData,{summary:'复核完成',links_text:'这行是说明'})
 await state.execute('submit',state.actionData)
 expect(writes()).toHaveLength(0)
 expect(state.actionData.summary).toBe('复核完成')
 state.actionData.links_text='https://example.org/check'
 await state.execute('submit',state.actionData)
 expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({
  expected_version:5,summary:'复核完成',test_evidence:'',links:[{kind:'reference',url:'https://example.org/check'}],file_ids:[]
 })
 app.unmount()
})
it('详情编辑草稿只提交实际变化字段，执行方式走专用接口并沿用新版本',async()=>{const {state,app}=mount(TaskDetail,{id:'task'});await flush();state.task={id:'task',status:'draft',version:7,project_id:'p',owner_team_id:'t',execution_mode:'standard',description:'旧说明',fields:{}};vi.mocked(fetch).mockImplementation(async(path,options)=>new Response(JSON.stringify(String(path).endsWith('/set_execution_mode')?{version:8}:{id:'task',status:'draft',version:9})));await state.saveEdit({project_id:'p',owner_team_id:'t',execution_mode:'remote',description:'新说明',fields:{}});const requests=writes();expect(requests.map(([path])=>path)).toEqual(['/api/v1/tasks/task/set_execution_mode','/api/v1/tasks/task']);expect(JSON.parse(String(requests[1]![1]!.body))).toEqual({description:'新说明',expected_version:8});expect(state.edit).toBe(false);app.unmount()})

it('精简任务可直接确认发布，不要求额外填写验收人与交付验收标准',async()=>{const {state,app}=mount(TaskDetail,{id:'task'});await flush();state.task={id:'task',status:'draft',allowed_actions:['publish','edit'],acceptor_id:null,deliverable:'',acceptance_criteria:'',version:7};await state.beginAction('publish');expect(state.edit).toBe(false);expect(state.actionName).toBe('publish');await state.execute('publish',state.actionData);expect(writes().some(([path])=>path==='/api/v1/tasks/task/publish')).toBe(true);app.unmount()})

it('精简表单不回传历史预计日期和手填计划工时',async()=>{let payload:any;const {state,app}=mount(TaskForm,{onSave:(value:any)=>payload=value});await flush();Object.assign(state.form,{title:'精简任务',customer_id:'c',project_id:'p',owner_team_id:'t',start_date:'2026-01-01',test_date:'2026-01-02',review_date:'2026-01-03',release_date:'2026-01-04',estimated_minutes:240});state.submit();expect(payload).toBeDefined();for(const key of ['start_date','test_date','review_date','release_date','estimated_minutes'])expect(payload).not.toHaveProperty(key);app.unmount()})

it('普通成员根据后端任务动作显示草稿编辑与发布能力',async()=>{const {state,app}=mount(TaskDetail,{id:'task'});await flush();state.task={id:'task',status:'draft',owner_ids:['u'],allowed_actions:['edit','publish','set_owners'],version:1};expect(state.manager).toBe(true);expect(state.actions).toContain('publish');app.unmount()})
it('执行人筛选带入请求并在筛选变化后回到第一页',async()=>{const {state,app}=mount(TasksPanel,{createKey:0});await flush();state.page=4;state.filters.assignee_id='v';await flush();expect(state.page).toBe(1);expect(vi.mocked(fetch).mock.calls.some(([url])=>String(url).includes('assignee_id=v'))).toBe(true);state.filters.assignee_id='';await flush();expect(String(vi.mocked(fetch).mock.calls.at(-1)![0])).not.toContain('assignee_id=');app.unmount()})

it('任务中心行内编辑进入同一任务并打开编辑弹窗，普通行点击不强制编辑',async()=>{const {state,app}=mount(TasksPanel,{createKey:0});await flush();state.openEdit({id:'task',status:'todo',allowed_actions:['edit']});expect(state.selected).toBe('task');expect(state.selectedEdit).toBe(true);state.close();state.open({id:'other'});expect(state.selectedEdit).toBe(false);state.openEdit({id:'forbidden',status:'todo',allowed_actions:[]});expect(state.selected).toBe('other');app.unmount()})

it.each([false,true,undefined])('历史限制为 %s 时内容修改不会写入授权字段',async allowed=>{
 const original={id:'task',status:'todo',type:'development',version:7,title:'原任务',priority:'normal',project_id:'p',
   description:'',deliverable:'',acceptance_criteria:'',allowed_actions:['edit','set_ai_execution'],
   fields:allowed===undefined?{}:{agent_execution_allowed:allowed},execution_mode:'standard'}
 const detail=mount(TaskDetail,{id:'task'})
 await flush()
 detail.state.task=original
 let saved:any
 const editor=mount(TaskContentForm,{initial:original,onSave:(row:any)=>saved=row})
 editor.state.form.title='只改标题'
 editor.state.submit()
 expect(saved).not.toHaveProperty('allowAgent')
 detail.state.openAiConfirmation()
 expect(detail.state.aiDialog).toBe(allowed!==false)
 if(allowed===false)await detail.state.saveAiExecution(true)
 detail.state.aiDialog=false
 await detail.state.saveEdit({...saved,allowAgent:true})
 expect(writes()).toHaveLength(1)
 expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({title:'只改标题',expected_version:7})
 editor.app.unmount()
 detail.app.unmount()
})

it('正式任务编辑只提交允许的内容字段，不夹带状态、分工或AI授权',async()=>{const {state,app}=mount(TaskDetail,{id:'task'});await flush();state.task={id:'task',status:'todo',version:7,allowed_actions:['edit'],title:'旧标题',description:'旧说明',ai_execution_confirmed:true,ai_instructions:'原AI说明'};await state.saveEdit({title:'新标题',description:'新说明',due_date:'2026-12-20',status:'accepted',assignee_id:'v',owner_ids:['v'],owner_team_id:'other',execution_mode:'remote',fields:{agent_execution_allowed:true},ai_execution_confirmed:true,ai_instructions:'绕过确认'});const requests=writes();expect(requests).toHaveLength(1);expect(requests[0]![0]).toBe('/api/v1/tasks/task');expect(JSON.parse(String(requests[0]![1]!.body))).toEqual({title:'新标题',description:'新说明',due_date:'2026-12-20',expected_version:7});app.unmount()})

it.each(['development','ticket','bug','requirement','document'])('进行中的 %s 可独立更正项目和客户，保存后同步最近选择并刷新列表',async(type)=>{
 const original={id:'task',status:'in_progress',type,version:7,title:'任务',priority:'normal',project_id:'p',customer_id:'a',description:'',deliverable:'',acceptance_criteria:'',allowed_actions:['edit']}
 const changed=vi.fn()
 const detail=mount(TaskDetail,{id:'task',onChanged:changed})
 await flush()
 detail.state.task=original
 detail.store.recentTaskChoices=[{id:'task',project_id:'p',customer_id:'a'}]
 let saved:any
 const editor=mount(TaskContentForm,{initial:original,onSave:(row:any)=>saved=row})
 const {form,submit}=editor.state
 expect(form).toMatchObject({project_id:'p',customer_id:'a'})
 form.customer_id=undefined
 submit()
 expect(saved.customer_id).toBeNull()
 expect(saved).not.toHaveProperty('project_id')
 form.customer_id='b'
 form.project_id='q'
 await flush()
 submit()
 await detail.state.saveEdit(saved)
 expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({project_id:'q',customer_id:'b',expected_version:7})
 expect(detail.store.recentTaskChoices[0]).toMatchObject({project_id:'q',customer_id:'b'})
 expect(changed).toHaveBeenCalledOnce()
 editor.app.unmount()
 detail.app.unmount()
})

it('AI 确认可直接使用任务要求，远程任务和无权任务仍不可确认',async()=>{
  const {state,app}=mount(TaskDetail,{id:'task'})
  await flush()
  const task={id:'task',status:'todo',version:7,execution_mode:'standard',allowed_actions:['set_ai_execution'],ai_execution_confirmed:false}
  state.task={...task}
  state.openAiConfirmation()
  expect(state.aiDialog).toBe(true)
  const defaultInstructions=state.aiInstructions
  expect(defaultInstructions).toContain('验收标准')
  expect(writes()).toHaveLength(0)
  state.aiInstructions='   '
  await state.saveAiConfirmation()
  expect(writes()).toHaveLength(1)
  expect(JSON.parse(String(writes()[0][1]!.body))).toEqual({expected_version:7,ai_execution_confirmed:true,ai_instructions:defaultInstructions})
  expect(state.aiDialog).toBe(false)
  state.task={...task,execution_mode:'remote'}
  state.openAiConfirmation()
  expect(state.aiDialog).toBe(false)
  state.task={...task,allowed_actions:[]}
  state.openAiConfirmation()
  expect(state.aiDialog).toBe(false)
  app.unmount()
})

it('AI确认单独提交版本和详细说明，失败保留输入，撤销也走专用接口',async()=>{const {state,app}=mount(TaskDetail,{id:'task'});await flush();state.task={id:'task',status:'in_progress',version:7,execution_mode:'standard',allowed_actions:['set_ai_execution'],ai_execution_confirmed:false};state.openAiConfirmation();state.aiInstructions=' 修复扫码登录，保留原登录流程，提交回归测试结果 ';vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({code:'VERSION_CONFLICT',message:'任务已更新'}),{status:409}));await state.saveAiConfirmation();expect(state.aiDialog).toBe(true);expect(state.aiInstructions).toContain('扫码登录');expect(state.task.ai_execution_confirmed).toBe(false);expect(ElMessage.success).not.toHaveBeenCalled();state.task={...state.task,version:8,allowed_actions:['set_ai_execution']};await state.saveAiConfirmation();expect(JSON.parse(String(writes().at(-1)![1]!.body))).toEqual({expected_version:8,ai_execution_confirmed:true,ai_instructions:'修复扫码登录，保留原登录流程，提交回归测试结果'});expect(state.aiDialog).toBe(false);state.task={id:'task',status:'todo',version:9,execution_mode:'standard',allowed_actions:['set_ai_execution'],ai_execution_confirmed:true,ai_instructions:'已有说明'};await state.revokeAiConfirmation();expect(JSON.parse(String(writes().at(-1)![1]!.body))).toEqual({expected_version:9,ai_execution_confirmed:false,ai_instructions:'已有说明'});app.unmount()})

it('列表请求初始编辑时仅打开授权任务，保存关闭后刷新不反复弹出',async()=>{vi.mocked(fetch).mockImplementation(async path=>new Response(JSON.stringify(String(path)==='/api/v1/tasks/task'?{id:'task',status:'todo',version:2,title:'正式任务',allowed_actions:['edit']}:[])));const {state,app}=mount(TaskDetail,{id:'task',initialEdit:true});await flush();expect(state.edit).toBe(true);state.edit=false;await state.load();expect(state.edit).toBe(false);app.unmount()})

it('正式任务精简编辑表单不允许空标题，输出不含任务归属和AI字段',async()=>{let saved:any;const {state,app}=mount(TaskContentForm,{initial:{id:'task',title:'原标题',status:'todo',project_id:'p',assignee_id:'u',ai_execution_confirmed:true,ai_instructions:'旧指令'},onSave:(row:any)=>saved=row});state.form.title=' ';state.submit();expect(saved).toBeUndefined();state.form.title=' 修改后的标题 ';state.submit();expect(saved.title).toBe('修改后的标题');for(const key of ['status','project_id','assignee_id','owner_ids','ai_execution_confirmed','ai_instructions'])expect(saved).not.toHaveProperty(key);app.unmount()})

it('取消AI确认不提交；服务拒绝确认时弹窗和未确认状态保留',async()=>{const {state,app}=mount(TaskDetail,{id:'task'});await flush();state.task={id:'task',status:'todo',version:4,execution_mode:'standard',allowed_actions:['set_ai_execution'],ai_execution_confirmed:false};state.openAiConfirmation();state.aiInstructions='目标与完成要求';state.aiDialog=false;expect(writes()).toHaveLength(0);state.openAiConfirmation();state.aiInstructions='目标与完成要求';vi.mocked(ElMessage.success).mockClear();vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({code:'FORBIDDEN',message:'授权已变化'}),{status:403}));await state.saveAiConfirmation();expect(state.aiDialog).toBe(true);expect(state.task.ai_execution_confirmed).toBe(false);expect(ElMessage.success).not.toHaveBeenCalled();app.unmount()})

it('切换任务使旧详情响应失效，AI确认只能发送当前任务和当前说明',async()=>{let finishOld!:(value:Response)=>void;vi.mocked(fetch).mockImplementation(async path=>String(path)==='/api/v1/tasks/a'?new Promise(resolve=>finishOld=resolve):new Response(JSON.stringify(String(path)==='/api/v1/tasks/b'?{id:'b',version:7,status:'todo',title:'任务B',execution_mode:'standard',allowed_actions:['edit','set_ai_execution'],ai_instructions:'任务B的范围'}:[])));const {state,app}=mount(TaskDetail,{id:'a'});await flush();(app as any)._instance.props.id='b';await flush();expect(state.task.id).toBe('b');finishOld(new Response(JSON.stringify({id:'a',version:7,status:'todo',title:'任务A',allowed_actions:['edit','set_ai_execution'],ai_instructions:'任务A的范围'})));await flush();expect(state.task.id).toBe('b');state.openAiConfirmation();expect(state.aiInstructions).toBe('任务B的范围');await state.saveAiConfirmation();expect(writes().at(-1)![0]).toBe('/api/v1/tasks/b/set_ai_execution');expect(JSON.parse(String(writes().at(-1)![1]!.body)).ai_instructions).toBe('任务B的范围');app.unmount()})

it('跨任务立即清除编辑和AI弹窗，旧附件响应不会覆盖新任务',async()=>{let finishFiles!:(value:Response)=>void;vi.mocked(fetch).mockImplementation(async path=>String(path).includes('/files?task_id=a')?new Promise(resolve=>finishFiles=resolve):new Response(JSON.stringify(String(path)==='/api/v1/tasks/a'?{id:'a',status:'todo',version:1,allowed_actions:['edit','set_ai_execution']}:String(path)==='/api/v1/tasks/b'?{id:'b',status:'todo',version:1,allowed_actions:['edit','set_ai_execution']}:String(path).includes('/files?task_id=b')?[{id:'file-b'}]:[])));const {state,app}=mount(TaskDetail,{id:'a'});await flush();state.edit=true;state.aiDialog=true;state.aiInstructions='旧任务说明';(app as any)._instance.props.id='b';await flush();await flush();expect(state.edit).toBe(false);expect(state.aiDialog).toBe(false);expect(state.aiInstructions).toBe('');expect(state.task.id).toBe('b');expect(state.files).toEqual([{id:'file-b'}]);finishFiles(new Response(JSON.stringify([{id:'file-a'}])));await flush();expect(state.task.id).toBe('b');expect(state.files).toEqual([{id:'file-b'}]);app.unmount()})

it('当前详情与路由任务不一致时，AI确认和撤销均不发请求',async()=>{const {state,app}=mount(TaskDetail,{id:'task'});await flush();state.task={id:'stale-task',version:7,status:'todo',execution_mode:'standard',allowed_actions:['set_ai_execution'],ai_execution_confirmed:true,ai_instructions:'旧说明'};state.aiInstructions='当前输入';await state.saveAiConfirmation();await state.revokeAiConfirmation();expect(writes()).toHaveLength(0);app.unmount()})

it('旧任务确认响应晚返回不得关闭新任务的AI弹窗或覆盖说明',async()=>{let finishConfirm!:(value:Response)=>void;vi.mocked(fetch).mockImplementation(async(path,options)=>String(path)==='/api/v1/tasks/a/set_ai_execution'&&options?.method==='POST'?new Promise(resolve=>finishConfirm=resolve):new Response(JSON.stringify(String(path)==='/api/v1/tasks/a'?{id:'a',version:3,status:'todo',execution_mode:'standard',allowed_actions:['set_ai_execution'],ai_instructions:'A说明'}:String(path)==='/api/v1/tasks/b'?{id:'b',version:3,status:'todo',execution_mode:'standard',allowed_actions:['set_ai_execution'],ai_instructions:'B说明'}:[])));const {state,app}=mount(TaskDetail,{id:'a'});await flush();state.openAiConfirmation();const pending=state.saveAiConfirmation();await flush();(app as any)._instance.props.id='b';await flush();await flush();state.openAiConfirmation();expect(state.aiDialog).toBe(true);expect(state.aiInstructions).toBe('B说明');finishConfirm(new Response('{}'));await pending;await flush();expect(state.aiDialog).toBe(true);expect(state.aiInstructions).toBe('B说明');expect(state.task.id).toBe('b');expect(writes()).toHaveLength(1);expect(writes()[0]![0]).toBe('/api/v1/tasks/a/set_ai_execution');app.unmount()})

it('编辑草稿切换执行方式后若已切换任务，不继续向新任务发送PATCH',async()=>{let finishMode!:(value:Response)=>void;vi.mocked(fetch).mockImplementation(async(path,options)=>String(path)==='/api/v1/tasks/a/set_execution_mode'&&options?.method==='POST'?new Promise(resolve=>finishMode=resolve):new Response(JSON.stringify(String(path)==='/api/v1/tasks/a'?{id:'a',version:3,status:'draft',execution_mode:'standard',description:'原说明',allowed_actions:['edit']}:String(path)==='/api/v1/tasks/b'?{id:'b',version:3,status:'draft',execution_mode:'standard',allowed_actions:['edit']}:[])));const {state,app}=mount(TaskDetail,{id:'a'});await flush();const pending=state.saveEdit({execution_mode:'remote',description:'新说明'});await flush();(app as any)._instance.props.id='b';await flush();await flush();finishMode(new Response(JSON.stringify({version:4})));await pending;expect(writes()).toHaveLength(1);expect(writes()[0]![0]).toBe('/api/v1/tasks/a/set_execution_mode');expect(state.task.id).toBe('b');expect(state.task.execution_mode).toBe('standard');app.unmount()})


it('助手建议区仅保留待确认建议与未发布草稿，已发布和已完成任务不再占用空间',async()=>{
 const {state,app}=mount(AssistantPanel);await flush()
 state.current={id:'conv',drafts:[{id:'proposal',staged:true,status:'staged'},{id:'draft',staged:false,status:'draft'},...['todo','in_progress','pending_review','accepted','cancelled'].map(status=>({id:status,staged:false,status}))]}
 expect(state.drafts.map((row:any)=>row.id)).toEqual(['proposal','draft'])
 state.current.drafts=state.current.drafts.filter((row:any)=>!['proposal','draft'].includes(row.id))
 expect(state.drafts).toEqual([]);expect(writes()).toHaveLength(0);app.unmount()
})

it('助手发布时选入暂停项目则保留已选草稿，不自动发布其他项目',async()=>{
 const {state,app}=mount(AssistantPanel);await flush()
 state.current={id:'conv',drafts:[{id:'draft',status:'draft',version:3},{id:'pause',project_status:'paused',status:'draft',version:1}]}
 state.selectedDrafts=['draft','pause']
 await state.publishDrafts()
 expect(writes()).toHaveLength(0)
 expect(state.selectedDrafts).toEqual(['draft','pause'])
 app.unmount()
})
it('助手发布后刷新建议区，混合选择不向接口提交已处理任务',async()=>{
 const {state,app}=mount(AssistantPanel);await flush()
 state.current={id:'conv',drafts:[{id:'draft',status:'draft',version:3},{id:'done',status:'accepted',version:5}]};state.selectedDrafts=['draft','done']
 vi.mocked(fetch).mockImplementation(async(path,options)=>new Response(JSON.stringify(options?.method==='POST'?{results:[{ok:true}]}:{id:'conv',drafts:[{id:'draft',status:'todo'},{id:'done',status:'accepted'}]})))
 await state.publishDrafts();expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({task_ids:['draft'],versions:{draft:3}})
 expect(state.drafts).toEqual([]);expect(state.selectedDrafts).toEqual([])
 await state.publishDrafts();expect(writes()).toHaveLength(1);app.unmount()
})

it('建单附件接受20 MiB，拒绝超限文件与第21个附件',async()=>{
 const {state,app}=mount(TaskForm)
 const limit=20*1024*1024
 state.addAttachments([new File([new Uint8Array(limit+1)],'too-big.csv'),new File([new Uint8Array(limit)],'ok.csv')])
 expect(state.attachments.map((row:any)=>row.file.name)).toEqual(['ok.csv'])
 state.addAttachments(Array.from({length:20},(_,index)=>new File(['a'],index+'.csv')))
 expect(state.attachments).toHaveLength(20)
 expect(state.attachments.at(-1).file.name).toBe('18.csv')
 app.unmount()
})

it('切换类型时隔离新建材料，切回工单仍能继续填写',async()=>{
 let saved:any
 const {state,app}=mount(TaskForm,{onSave:(value:any)=>saved=value})
 Object.assign(state.form,{type:'ticket',title:'导出字段缺失',customer_id:'c',acceptor_id:'v',require_file:true})
 await flush()
 state.form.fields.symptom='本月缺列'
 state.form.type='bug'
 await flush()
 expect(state.form.fields).not.toHaveProperty('symptom')
 state.form.type='ticket'
 await flush()
 state.submit()
 expect(saved).toMatchObject({type:'ticket',acceptor_id:'v',require_file:true,fields:{symptom:'本月缺列'}})
 app.unmount()
})

it('未认领任务上传到本人文件区，提交时才关联至原任务',async()=>{
 const {state,app}=mount(TaskDetail,{id:'task'})
 await flush()
 state.task={id:'task',version:3,status:'todo',require_file:true,allowed_actions:['claim','claim_start','submit_own']}
 await state.beginAction('submit_own')
 vi.mocked(fetch).mockResolvedValueOnce(Response.json({id:'new',filename:'v2.csv',kind:'output',task_id:null}))
 await state.upload({target:{files:[new File(['rows'],'v2.csv')]}},true)
 const body=writes().at(-1)?.[1]?.body as FormData
 expect(body.has('task_id')).toBe(false)
 expect(body.get('kind')).toBe('output')
 expect(state.actionData.file_ids).toEqual(['new'])
 expect(state.actionName).toBe('submit_own')
 app.unmount()
})

describe('交付历史读取失败的附件选择',()=>{
 function openDelivery(action:string){
  const row={id:'task',version:7,status:'in_progress',assignee_id:'u',require_file:true,allowed_actions:[action]}
  let fail=true
  vi.mocked(fetch).mockImplementation(async(path,options)=>{
   const url=String(path)
   if(url==='/api/v1/tasks/task')return Response.json(row)
   if(url.endsWith('/deliveries'))return fail
    ?Response.json({message:'读取失败'},{status:503})
    :Response.json([{version:1,file_ids:['old']}])
   if(url.includes('/files?'))return Response.json([{id:'old',kind:'output',filename:'样表.csv'}])
   if(url==='/api/v1/files'&&options?.method==='POST')return Response.json({id:'new',kind:'output',filename:'样表.csv'})
   return Response.json({...row,status:'pending_review',version:8})
  })
  return {...mount(TaskDetail,{id:'task',initialAction:action}),recover:()=>{fail=false}}
 }
 it.each(['submit','submit_own'])('%s 历史未核实时必传文件不能空交，同名新文件独立送验',async name=>{
  const {state,app}=openDelivery(name)
  await vi.waitFor(()=>expect(state.detailReady).toBe(true))
  expect(state.deliveryLoadError).toBe(true)
  expect(state.fileVersionLabel('old')).toBe('交付版本未核实')
  expect(state.outputFiles).toHaveLength(1)
  expect(state.actionData.file_ids).toEqual([])
  state.actionData.summary='本次提交'
  await state.execute(name,state.actionData)
  expect(writes()).toHaveLength(0)
  await state.upload({target:{files:[new File(['data'],'样表.csv')]}},true)
  await state.execute(name,state.actionData)
  const [path,options]=writes().at(-1)!
  expect(String(path)).toBe('/api/v1/tasks/task/'+(name==='submit'?'submit':'submit-own'))
  expect(JSON.parse(String(options?.body))).toMatchObject({summary:'本次提交',file_ids:['new']})
  app.unmount()
 })
 it('重新核实历史不丢失本轮输入和新附件，已有文件仍允许主动复用',async()=>{
  const {state,app,recover}=openDelivery('submit')
  await vi.waitFor(()=>expect(state.detailReady).toBe(true))
  state.actionData.summary='保存说明'
  await state.upload({target:{files:[new File(['data'],'样表.csv')]}},true)
  expect(state.fileVersionLabel('new')).toBe('本次上传')
  recover()
  const original=locale.value
  try{
   locale.value='en-US'
   await state.retryDeliveryHistory()
  }finally{locale.value=original}
  expect(state.deliveryLoadError).toBe(false)
  expect(state.loadFailures).toEqual([])
  expect(state.actionData).toMatchObject({summary:'保存说明',file_ids:['new']})
  expect(state.fileVersions('old')).toBe('v1')
  state.actionData.file_ids=['old']
  await state.execute('submit',state.actionData)
  expect(JSON.parse(String(writes().at(-1)![1]?.body)).file_ids).toEqual(['old'])
  app.unmount()
 })
 it('首次送验历史确认为空时仍可自动选择未交付的文件',async()=>{
  const {state,app}=mount(TaskDetail,{id:'task'})
  await vi.waitFor(()=>expect(state.detailReady).toBe(true))
  state.task={id:'task',version:1,status:'in_progress',allowed_actions:['submit']}
  state.files=[{id:'first',kind:'output'}]
  state.deliveries=[]
  await state.beginAction('submit')
  expect(state.actionData.file_ids).toEqual(['first'])
  app.unmount()
 })
})

it('在送验窗口上传新成果，保留说明并选中本版文件，历史文件不自动复用',async()=>{
 const {state,app}=mount(TaskDetail,{id:'task'})
 await flush()
 state.task={id:'task',version:3,status:'in_progress',require_file:true,allowed_actions:['submit']}
 state.files=[{id:'old',kind:'output'}]
 state.deliveries=[{version:1,file_ids:['old']}]
 await state.beginAction('submit')
 state.actionData.summary='补齐第二版记录'
 expect(state.actionData.file_ids).toEqual([])
 vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({id:'new',filename:'v2.csv',kind:'output',task_id:'task'})))
 await state.upload({target:{files:[new File(['rows'],'v2.csv')]}},true)
 expect(state.actionData.file_ids).toEqual(['new'])
 expect(state.actionData.summary).toBe('补齐第二版记录')
 expect(state.actionName).toBe('submit')
 app.unmount()
})

describe('详情暂停、继续与终止',()=>{
 function detail(status:string,allowed_actions:string[],initialAction='',events:any[]=[],dates:Record<string,string>={}){
  const task={id:'task',version:12,status,allowed_actions,fields:{_paused_from:'pending_review'},...dates}
  vi.mocked(fetch).mockImplementation(async path=>new Response(JSON.stringify(
   String(path)==='/api/v1/tasks/task'?task:String(path).endsWith('/events')?events:[])))
  return mount(TaskDetail,{id:'task',initialAction})
 }
 it('查看普通任务和更新进展不取活动记录，首次打开后复用，刷新时重取',async()=>{
  const {state,app}=detail('in_progress',['progress'],'progress',[{action:'progress'}])
  const requests=()=>vi.mocked(fetch).mock.calls.filter(([url])=>String(url).endsWith('/events'))
  await vi.waitFor(()=>expect(state.detailReady).toBe(true))
  expect(requests()).toHaveLength(0)
  expect(state.actionName).toBe('progress')
  state.tab='events'
  await vi.waitFor(()=>expect(state.events).toHaveLength(1))
  state.tab='overview';await nextTick()
  state.tab='events';await flush()
  expect(requests()).toHaveLength(1)
  await state.load()
  expect(requests()).toHaveLength(2)
  expect(writes()).toHaveLength(0)
  app.unmount()
 })
 it('暂停状态可继续或终止，定位详情不会自动继续',async()=>{
  vi.useFakeTimers({toFake:['Date']})
  vi.setSystemTime(new Date('2026-12-31T16:05:00Z'))
  const {state,app}=detail('paused',['resume','cancel'],'resume',[{action:'pause',details:{reason:'等待确认'}}],{start_date:'2026-12-05',due_date:'2026-12-09'})
  await vi.waitFor(()=>expect(state.detailReady).toBe(true))
  expect(state.next.action).toBe('resume')
  expect(state.phaseReason).toBe('等待确认')
  expect(state.secondaryActions).not.toContain('cancel')
  expect(state.labels.resume).toBe('继续任务')
  expect(writes()).toHaveLength(0)
  expect(state.actionName).toBe('resume')
  expect(state.actionData).toMatchObject({start_date:'2027-01-01',due_date:'2027-01-05'})
  for(const [start_date,due_date] of [['','2027-01-05'],['2027-01-01',''],['2026-12-31','2027-01-05'],['2027-01-06','2027-01-05']]){
   Object.assign(state.actionData,{start_date,due_date})
   await state.execute('resume',state.actionData)
   expect(state.actionName).toBe('resume')
   expect(writes()).toHaveLength(0)
  }
  Object.assign(state.actionData,{start_date:'2027-01-02',due_date:'2027-01-07'})
  await state.execute('resume',state.actionData)
  expect(writes()).toHaveLength(1)
  expect(writes()[0]![0]).toBe('/api/v1/tasks/task/resume')
  expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({expected_version:12,start_date:'2027-01-02',due_date:'2027-01-07'})
  app.unmount()
 })
 it.each([['2026-12-18','2026-12-18'],['2026-12-10','2026-12-14'],['','2026-12-14']])('无完整原排期，从详情继续任务时按原截止日 %s 带出有效日期',async (oldDue,newDue)=>{
  vi.useFakeTimers({toFake:['Date']})
  vi.setSystemTime(new Date('2026-12-14T04:00:00Z'))
  const {state,app}=detail('paused',['resume'],'',[],{due_date:oldDue})
  await vi.waitFor(()=>expect(state.detailReady).toBe(true))
  await state.beginAction('resume')
  expect(writes()).toHaveLength(0)
  expect(state.actionName).toBe('resume')
  expect(state.actionData).toMatchObject({start_date:'2026-12-14',due_date:newDue})
  app.unmount()
 })
 it.each(['pause','cancel'])('%s 仅打开确认窗口，提交时拒绝空白原因并携带当前版本',async action=>{
  const {state,app}=detail('in_progress',['pause','cancel'],action)
  await vi.waitFor(()=>expect(state.detailReady).toBe(true))
  expect(state.actionName).toBe(action)
  expect(state.secondaryActions).not.toContain(action)
  state.actionData.reason='   '
  await state.execute(action,state.actionData)
  expect(writes()).toHaveLength(0)
  expect(state.actionName).toBe(action)
  state.actionData.reason='  需求已变更  '
  await state.execute(action,state.actionData)
  expect(writes()).toHaveLength(1)
  expect(writes()[0]![0]).toBe('/api/v1/tasks/task/'+action)
  expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({expected_version:12,reason:'需求已变更'})
  app.unmount()
 })
 it('终止后显示终止原因，不能再次终止、暂停或继续',async()=>{
  const {state,app}=detail('cancelled',[],'cancel',[
   {action:'pause',details:{reason:'等待回复'}},{action:'cancel',details:{reason:'客户已撤回'}}])
  await vi.waitFor(()=>expect(state.detailReady).toBe(true))
  expect(state.phaseReason).toBe('客户已撤回')
  expect(state.next.label).toBe('已终止')
  expect(state.actionName).toBe('')
  for(const action of ['pause','cancel','resume'])await state.beginAction(action)
  expect(state.actionName).toBe('')
  expect(writes()).toHaveLength(0)
  app.unmount()
 })
})

it('只读主办提示改选，允许明确把关闭登录的共同执行人设为主执行人，保留其余分工',async()=>{
 const users=[{id:'read',role:'viewer'},{id:'offline',active:false,role:'member'},{id:'another',role:'member'}]
 let updated:string[]|undefined
 const {state,app}=mount(TaskExecutorSelect,{users,task:{},primaryId:'read',modelValue:['read','offline','another'],'onUpdate:modelValue':(ids:string[])=>updated=ids})
 expect(state.warning).toContain('只读')
 expect(state.candidates.map((u:any)=>u.id)).toEqual(['offline','another'])
 expect(updated).toBeUndefined()
 state.choosePrimary('read')
 expect(updated).toBeUndefined()
 state.choosePrimary('offline')
 expect(updated).toEqual(['offline','read','another'])
 app.unmount()
})
it('主办为空可保留可办协作人待认领，全只读时提示，改派给只读成员不发请求',async()=>{
 const users=[{id:'read',role:'viewer'},{id:'v',role:'member'}]
 for(const ids of [[],['v'],['read','v'],['read']]){
  const picker=mount(TaskExecutorSelect,{users,task:{},primaryId:'',modelValue:ids})
  if(ids.length===1&&ids[0]==='read')expect(picker.state.warning).toContain('只读')
  else expect(picker.state.warning).toBe('')
  picker.app.unmount()
 }
 let saved:any
 const form=mount(TaskForm,{initial:{id:'draft',project_id:'p',owner_team_id:'t',title:'待认领',assignee_id:null,collaborator_ids:['v']},onSave:(body:any)=>saved=body})
 form.state.form.title='保留待认领'
 form.state.submit()
 expect(saved).toMatchObject({assignee_id:null,collaborator_ids:['v']})
 form.state.executorIds=['v','u']
 form.state.submit()
 expect(saved).toMatchObject({assignee_id:null,collaborator_ids:['v','u']})
 form.app.unmount()
 const {state,store,app}=mount(TaskDetail,{id:'task'})
 await flush()
 store.users=users
 state.task={id:'task',version:7,status:'todo',assignee_id:'v',allowed_actions:['reassign']}
 await state.execute('reassign',{assignee_ids:['read','v'],reason:'换人'})
 expect(writes()).toHaveLength(0)
 expect(ElMessage.warning).toHaveBeenCalledWith(expect.stringContaining('只读'))
 app.unmount()
})
it('只读主办的存量任务可筛选交接，关闭登录的正常分工及历史项不纳入',async()=>{
 const {state,app}=mount(TasksPanel,{createKey:0})
 await flush()
 state.rows=[{id:'old',status:'in_progress',assignment_blocked:true,assignee_id:'read'},
 {id:'ok',status:'todo',assignee_id:'offline'},{id:'new',status:'draft',assignment_blocked:true,allowed_actions:['publish','edit']},
 {id:'past',status:'accepted',assignee_id:'read'}]
 expect(state.quickOptions.find((i:any)=>i.key==='handover')?.count).toBe(1)
 state.setQuickFilter('handover')
 expect(state.pagedRows.map((r:any)=>r.id)).toEqual(['old'])
 expect(state.moreRowActions(state.rows[2])).not.toContain('publish')
 expect(state.inlineEdit(state.rows[2])).toBe(true)
 app.unmount()
})
it('只读成员跨项目建单，默认由该项目负责人验收，停用登录仍可选人', async()=>{
 let saved:any
 const {state,store,app}=mount(TaskForm,{onSave:(body:any)=>saved=body},'viewer')
 store.users=[store.user!,{id:'v',name:'项目主管',active:false,role:'member'},{id:'outside',name:'组外成员'}]
 store.projects=[{id:'p',members:[]},{id:'q',manager_ids:['v'],members:[{user_id:'v',role:'manager'}],team_ids:['t']}]
 state.form.project_id='q';state.form.title='自建需求';state.form.customer_id='c';await flush()
 expect(state.projectUsers.map((u:any)=>u.id)).toEqual(['v'])
 expect(state.form.owner_ids).toEqual(['v'])
 state.submit()
 expect(saved.acceptor_id).toBe('v')
 app.unmount()
})
it('验收人排除只读角色、保留停用成员，负责人是只读时默认找项目负责人',async()=>{
 let saved:any
 const {state,app,store}=mount(TaskForm,{onSave:(body:any)=>saved=body},'admin')
 store.users=[store.user!,{id:'read',name:'查看人',role:'viewer'},{id:'lead',name:'项目经理',active:false,role:'member'}]
 store.projects=[{id:'q',manager_ids:['read','lead'],members:[{user_id:'read'},{user_id:'lead'}],team_ids:['t']}]
 Object.assign(state.form,{project_id:'q',title:'验收人检查',customer_id:'c',owner_ids:['read']})
 await flush()
 expect(state.projectOwners.map((u:any)=>u.id)).toContain('u')
 expect(state.acceptors.map((u:any)=>u.id)).toEqual(['u','lead'])
 expect(state.defaultAcceptor).toBe('项目经理')
 state.submit()
 expect(saved.acceptor_id).toBe('lead')
 app.unmount()
})
it('只读成员即便是原执行人也不能在详情上传交付，深链不能打开代理凭证编辑',async()=>{
 const {state,app}=mount(TaskDetail,{id:'task'},'viewer');await flush()
 state.task={id:'task',status:'in_progress',assignee_id:'u',allowed_actions:[]}
 expect(state.canWork).toBe(false)
 app.unmount()
 const settings=mount(SettingsPanel,{initialTab:'mcp'},'viewer')
 expect(settings.state.tab).toBe('account')
 settings.app.unmount()
})
it('只读成员能在任务中心查看已删除任务，不出现可越权的执行按钮',async()=>{
 const {state,app,store}=mount(TasksPanel,{createKey:0},'viewer')
 store.projects=[{id:'q',name:'未直接授权'}];await flush()
 expect(state.canManageRecycle).toBe(true)
 await state.openRecycled();await flush()
 expect(vi.mocked(fetch).mock.calls.some(([url])=>String(url).includes('include_published=true'))).toBe(true)
 expect(state.moreRowActions({id:'v',status:'todo',allowed_actions:[]})).toEqual([])
 app.unmount()
})

it('取消删除个人目录不写入，确认后只删除对应配置',async()=>{
 const {state,app}=mount(WorkspaceSettings)
 await flush()
 const row={id:'mine',project_id:'p',local_directory:'/dev/test'}
 vi.mocked(ElMessageBox.confirm).mockRejectedValueOnce('cancel')
 await state.remove(row)
 expect(writes()).toHaveLength(0)
 vi.mocked(ElMessageBox.confirm).mockResolvedValueOnce('confirm')
 await state.remove(row)
 expect(writes()).toHaveLength(1)
 expect(writes()[0]?.[0]).toEqual('/api/v1/workspaces/mine')
 expect(writes()[0]?.[1]?.method).toBe('DELETE')
 app.unmount()
})
it('订阅补目录时按项目与客户读取最新路径，读取失败不打开空表覆盖已有值',async()=>{
 const entry={project_id:'p',customer_id:'c'}
 const setup=(s:any)=>{s.customers=[{id:'c'}];s.projectCustomers=[entry]}
 vi.mocked(fetch).mockResolvedValueOnce(Response.json([
  {id:'default',project_id:'p',local_directory:'/default'},
  {id:'matched',...entry,local_directory:'/specific'}
 ]))
 const current=mount(WorkspaceSettings,{entry},'member',setup)
 await vi.waitFor(()=>expect(current.state.dialog).toBe(true))
 expect(current.state.form.local_directory).toBe('/specific')
 expect(current.state.editing).toBe('matched')
 expect(writes()).toHaveLength(0)
 current.app.unmount()
 vi.mocked(fetch).mockResolvedValueOnce(new Response('',{status:503}))
 const onDismiss=vi.fn()
 const fail=mount(WorkspaceSettings,{entry,onDismiss},'member',setup)
 await vi.waitFor(()=>expect(onDismiss).toHaveBeenCalledOnce())
 expect(fail.state.dialog).toBe(false)
 fail.app.unmount()
})
it('仅新建任务预填唯一可选客户，保留主动清空、已有任务和多客户选择',async()=>{
 const setup=(store:any)=>{store.customers=[{id:'only',name:'唯一客户'}]}
 const create=mount(TaskForm,{},'member',setup)
 expect(create.state.form.customer_id).toBe('only')
 create.state.form.customer_id=null
 create.state.form.project_id='q'
 await flush()
 expect(create.state.form.customer_id).toBeNull()
 create.app.unmount()
 const edit=mount(TaskForm,{initial:{id:'edit',project_id:'p',customer_id:null}},'member',setup)
 expect(edit.state.form.customer_id).toBeNull()
 edit.app.unmount()
 const many=mount(TaskForm,{},'member',store=>{store.customers=[{id:'a'},{id:'b'}]})
 expect(many.state.form.customer_id).toBeNull()
 many.app.unmount()
})
it('关联 GitHub Issue 时去掉唯一客户的自动预填，内部草稿不误挂到客户名下',()=>{
 const save=vi.fn()
 const {state,app}=mount(TaskForm,{onSave:save},'member',store=>{store.customers=[{id:'only'}]})
 state.form.title='已有标题'
 const url='https://github.com/example/devflow/issues/73'
 expect(state.form.customer_id).toBe('only')
 state.attachIssue({kind:'issue',url:'无效链接'})
 expect(state.form.customer_id).toBe('only')
 state.attachIssue({kind:'issue',url,title:'外部标题',criteria:'能打开'})
 expect(state.form.customer_id).toBeNull()
 state.submit()
 expect(save.mock.calls[0]?.[0]).toMatchObject({
  customer_id:null,title:'已有标题',acceptance_criteria:'能打开',fields:{github_issue_url:url}
 })
 state.form.customer_id='only'
 state.attachIssue({kind:'issue',url})
 expect(state.form.customer_id).toBe('only')
 app.unmount()
})

it('关联 Issue 的内部草稿改为缺陷后仍可无客户保存，类型材料保持隔离',async()=>{
 const save=vi.fn()
 const {state,app}=mount(TaskForm,{onSave:save},'member',store=>{store.customers=[{id:'only'}]})
 const url='https://github.com/example/devflow/issues/2'
 state.form.title='保留手填标题'
 state.form.fields.design='开发方案'
 state.attachIssue({kind:'issue',url:url+'?from=issue',title:'外部标题',criteria:'支持导出'})
 state.form.type='bug'
 await nextTick()
 state.form.fields.symptom='缺列'
 state.submit()
 expect(save).toHaveBeenCalledOnce()
 expect(save.mock.calls[0]![0]).toMatchObject({
  type:'bug',customer_id:null,title:'保留手填标题',acceptance_criteria:'支持导出'
 })
 expect(save.mock.calls[0]![0].fields).toEqual({github_issue_url:url,symptom:'缺列'})
 app.unmount()
})

it('手选客户的草稿换绑 Issue 再切回原类型，保存最新来源且不恢复已清除的旧链接',async()=>{
 const save=vi.fn()
 const {state,app}=mount(TaskForm,{onSave:save},'member',store=>{store.customers=[{id:'only'}]})
 const base='https://github.com/example/devflow/issues/'
 state.form.title='核对来源'
 state.selectCustomer('only')
 state.form.fields.design='开发方案'
 state.attachIssue({kind:'issue',url:base+'2'})
 state.form.type='bug'
 await nextTick()
 state.form.fields.symptom='复现步骤'
 state.submit()
 expect(save.mock.calls[0]![0]).toMatchObject({customer_id:'only',fields:{github_issue_url:base+'2'}})
 state.attachIssue({kind:'issue',url:base+'3'})
 state.form.type='development'
 await nextTick()
 state.submit()
 expect(save.mock.calls[1]![0].customer_id).toBe('only')
 expect(save.mock.calls[1]![0].fields).toEqual({design:'开发方案',github_issue_url:base+'3'})
 delete state.form.fields.github_issue_url
 state.form.type='bug'
 await nextTick()
 expect(state.form.fields).toEqual({symptom:'复现步骤'})
 app.unmount()
})

it('引用 Issue 保留筛选指定、上次选择、手选和原草稿的客户',()=>{
 const issue={kind:'issue',url:'https://github.com/example/devflow/issues/73'}
 const setup=(store:any)=>{store.customers=[{id:'only'}]}
 const selected=mount(TaskForm,{},'member',store=>{setup(store);store.customerId='only'})
 const recent=mount(TaskForm,{},'member',store=>{
  setup(store)
  store.recentTaskChoices=[{id:'last',project_id:'p',customer_id:'only'}]
 })
 const draft=mount(TaskForm,{initial:{id:'draft',customer_id:'only'}},'member',setup)
 const manual=mount(TaskForm,{},'member',setup)
 manual.state.selectCustomer('only')
 for(const {state,app} of [selected,recent,draft,manual]){
  state.attachIssue(issue)
  expect(state.form.customer_id).toBe('only')
  app.unmount()
 }
})
it('创建任务须选客户，清空选择后不能保存',async()=>{
 const save=vi.fn()
 const {state,app}=mount(TaskForm,{onSave:save})
 await flush()
 Object.assign(state.form,{title:'新建任务',project_id:'p',owner_team_id:'t',owner_ids:['u'],customer_id:null})
 state.submit()
 expect(save).not.toHaveBeenCalled()
 state.form.customer_id='c'
 state.submit()
 expect(save.mock.calls[0]![0].customer_id).toBe('c')
 state.form.customer_id=''
 state.submit()
 expect(save).toHaveBeenCalledTimes(1)
 app.unmount()
})

import AutomationPanel from '../src/components/AutomationPanel.vue'
it('订阅缺项按原任务打开操作，保留项目、客户与列表筛选',async()=>{
 const {state,app}=mount(AutomationPanel)
 await flush()
 const row={id:'task',project_id:'p',customer_id:'customer',customer:'客户'}
 state.data={tasks:[],projects:[{id:'p',name:'项目',can_manage:true}]}
 state.phase='missing'
 for(const action of ['edit','set_execution_mode','set_ai_execution','resume','deliveries']){
   state.repair(action,row)
   expect(state.selection).toEqual({id:'task',action})
 }
 state.repair('workspace',row)
 expect(state.entry).toMatchObject({project_id:'p',customer_id:'customer'})
 state.repair('credential',row)
 expect(state.issueFor).toEqual({projectId:'p'})
 state.repair('branch',row)
 expect(state.projectEdit).toMatchObject({projectId:'p',customerId:'customer'})
 expect(state.phase).toBe('missing')
 expect(writes()).toHaveLength(0)
 app.unmount()
})
it('凭证已存在但缺少操作权限时打开凭证管理，不重复签发',async()=>{
 const {state,app}=mount(AutomationPanel)
 await flush()
 state.repair('credential',{project_id:'p',gaps:['单个凭证还需授权领取执行、上传产出']})
 expect(state.settings).toBe('mcp')
 expect(state.issueFor).toBeUndefined()
 expect(writes()).toHaveLength(0)
 app.unmount()
})

it('订阅页维护项目只提交 Git 地址，普通成员不能打开无权维护的分支',async()=>{
 const {state,app,store}=mount(AutomationPanel)
 await flush()
 store.refresh=vi.fn()
 state.data={tasks:[],projects:[{id:'p',name:'项目',can_manage:false}]}
 state.repair('branch',{project_id:'p',customer_id:'c'})
 expect(state.projectEdit).toBeUndefined()
 state.data={tasks:[],projects:[{id:'p',name:'项目',can_manage:true}]}
 state.repair('repository',{project_id:'p'})
 state.projectEdit.value='https://example.test/project.git'
 await state.saveProject()
 const [url,init]=writes()[0]!
 expect(url).toBe('/api/v1/projects/p')
 expect(JSON.parse(String(init?.body))).toEqual({git_url:'https://example.test/project.git'})
 app.unmount()
})

it('助手切换模型后仅重试一次，隐藏失败空消息并保留部分回复与附件',async()=>{
 const {state,app}=mount(AssistantPanel)
 await flush()
 const conv={id:'c',provider:'openai',model:'old',runs:[{id:'r',provider:'openai',model:'denied',status:'error'}],
   messages:[{role:'user',content:'需求'},{role:'assistant',content:' '},{role:'assistant',content:'部分内容'},{role:'assistant',file_ids:['file']}]}
 vi.mocked(fetch).mockImplementation(async(path)=>new Response(JSON.stringify(String(path).endsWith('/retry')?{run_id:'new'}:conv)))
 await state.select('c')
 expect(state.messages).toHaveLength(3)
 expect(state.model).toBe('denied')
 state.config={providers:[{name:'openai',configured:true,models:['available']}]}
 await state.retry()
 expect(writes()).toHaveLength(0)
 state.model='available'
 await Promise.all([state.retry(),state.retry()])
 expect(writes()).toHaveLength(1)
 expect(JSON.parse(String(writes()[0][1]?.body))).toEqual({provider:'openai',model:'available'})
 app.unmount()
})

it('连续建单和新会话带入本人上次选择，原任务和手动输入保持不变',async()=>{
 const setup=(store:ReturnType<typeof useWorkspace>)=>{
  store.customers=[{id:'a'},{id:'b'}]
  store.rememberTask({id:'first',created_by:'u',project_id:'p',customer_id:'a'})
  store.rememberTask({id:'second',created_by:'u',project_id:'q',customer_id:'b'})
 }
 const task=mount(TaskForm,{},'member',setup)
 expect(task.state.form).toMatchObject({project_id:'q',customer_id:'b',title:''})
 task.state.form.customer_id='a'
 task.store.forgetTasks(['second'])
 await flush()
 expect(task.state.form).toMatchObject({project_id:'q',customer_id:'a'})
 expect(task.store.taskDefaults).toEqual({project_id:'p',customer_id:'a'})
 task.app.unmount()
 const edit=mount(TaskForm,{initial:{id:'edit',project_id:'p',customer_id:null}},'member',setup)
 expect(edit.state.form).toMatchObject({project_id:'p',customer_id:null})
 edit.app.unmount()
 const assistant=mount(AssistantPanel,{},'member',setup)
 await flush()
 expect([assistant.state.project,assistant.state.customer]).toEqual(['q','b'])
 assistant.state.project='p';assistant.state.customer='a'
 assistant.state.newConversation()
 expect([assistant.state.project,assistant.state.customer]).toEqual(['q','b'])
 assistant.app.unmount()
})

it('大型 Office 文档与 PDF 可作为附件，其他文件保留原限制',async()=>{
 const {state,app}=mount(TaskForm)
 const files=['manual.DOCX','table.xlsx','slides.pptx','extra.pdf','other.txt'].map(name=>({name,size:80*1024*1024,lastModified:0} as File))
 state.addAttachments(files)
 expect(state.attachments.map((row:any)=>row.file.name)).toEqual(files.slice(0,4).map(file=>file.name))
 app.unmount()
})

it('订阅分段按本人完整列表计数，筛选不写入任务或凭证',async()=>{
 const {state,app}=mount(AutomationPanel)
 await flush()
 state.data={tasks:[{id:'a',phase:'ready'},{id:'b',phase:'review'},{id:'c',phase:'review'}],projects:[]}
 state.phase='ready'
 expect(state.filters.filter((s:any)=>s.key&&s.count).map((s:any)=>[s.key,s.count])).toEqual([['ready',1],['review',2]])
 expect(state.filtered.map((row:any)=>row.id)).toEqual(['a'])
 expect(writes()).toHaveLength(0)
 app.unmount()
})

import PluginPairing from '../src/components/PluginPairing.vue'
import {verifyManifest,pluginNames} from '../src/pluginInstall'

it('校验五端安装包来源，拒绝重复客户端、跨站链接和无效摘要',()=>{
 const origin='https://tasks.example.org'
 const plugins=Object.keys(pluginNames).map(client=>({
  client,name:client,url:origin+'/agent-subscription/plugins/'+(client==='claude'?'claude.mcpb':client+'.zip'),
  subscription_url:origin+'/agent-subscription/plugins/'+client+'/SKILL.md',
  signature_url:origin+'/agent-subscription/plugins/'+client+'/signature.json',
  signature:{algorithm:'Ed25519',fingerprint:'a'.repeat(64)},
  sha256:'7'.repeat(64),version:'1.1.0',command:'node -e',windows_command:'node -e',prompt:'subscribe'
 }))
 const check=(list:any[])=>verifyManifest({base_url:origin,plugins:list},origin)
 expect(check(plugins).size).toBe(5)
 expect(check(plugins).get('cursor')?.url).toBe(origin+'/agent-subscription/plugins/cursor.zip')
 const ide=plugins.find(item=>item.client==='codebuddy-ide')!
 const sidecar={name:'workbench.vsix',url:origin+'/agent-subscription/plugins/codebuddy-ide/workbench.vsix',
   version:ide.version,sha256:'a'.repeat(64),signature:ide.signature}
 expect(check([{...ide,sidecar}]).get('codebuddy-ide')?.sidecar).toEqual(sidecar)
 for(const patch of [{url:'https://other.example.org/workbench.vsix'},{name:'other.vsix'},
   {signature:{...ide.signature,fingerprint:'b'.repeat(64)}},{sha256:''}]){
   expect(()=>check([{...ide,sidecar:{...sidecar,...patch}}])).toThrow()
 }
 expect(()=>check([...plugins,plugins[0]])).toThrow()
 for(const patch of [{url:'https://other.example.org/plugin.zip'},{client:'unknown'},{subscription_url:'//other'},{signature_url:'https://example.net/sig'},{signature:null},{sha256:''},{command:''}]){
  expect(()=>check([{...plugins[0],...patch}])).toThrow()
 }
})

const pairing={client:'codex',user_code:'1234-ABCD',status:'pending',expires_in:600}
it('私网授权必须选择项目并核对风险，禁止重复提交，凭证领取后停止轮询',async()=>{
 vi.useFakeTimers()
 vi.stubGlobal('location',new URL('http://192.168.0.12:18016'))
 const grant=vi.mocked(fetch).mockResolvedValueOnce(Response.json(pairing))
 const {state,app}=mount(PluginPairing,{device:'abc'})
 await flush()
 expect(state.projects).toEqual([])
 state.confirmed=true
 expect(state.allowed).toBe(false)
 state.projects=['p','q']
 expect(state.allowed).toBe(false)
 state.trustHttp=true
 expect(state.confirmed).toBe(false)
 state.confirmed=true
 expect(state.allowed).toBe(true)
 grant.mockResolvedValueOnce(Response.json({status:'approved'}))
 await Promise.all([state.decide('approve'),state.decide('approve'),state.decide('deny')])
 expect(writes().length).toBe(1)
 expect(writes()[0]![0]).toBe('/api/v1/plugin-pairing/abc/approve')
 expect(JSON.parse(String(writes()[0]![1]?.body))).toEqual({project_ids:['p','q'],can_create:false,can_dispatch:false,can_work:false,can_read_workspace:false,can_confirm_natively:false,trust_http:true})
 grant.mockResolvedValueOnce(Response.json({...pairing,status:'connected'}))
 await vi.advanceTimersByTimeAsync(3000)
 expect(state.grant.status).toBe('connected')
 await vi.advanceTimersByTimeAsync(10000)
 expect(grant).toHaveBeenCalledTimes(3)
 app.unmount()
})

it('授权默认仅当前项目，过期关闭，拒绝无需勾选或传入项目',async()=>{
 vi.useFakeTimers()
 vi.stubGlobal('location',new URL('https://tasks.example.org'))
 for(const expire of [true,false]){
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({...pairing,expires_in:1}))
  const {state,app}=mount(PluginPairing,{device:'test'},'member',store=>{store.projectId='q'})
  await flush()
  expect(state.projects).toEqual(['q'])
  if(expire){
   state.confirmed=true
   await vi.advanceTimersByTimeAsync(1100)
   expect(state.grant.status).toBe('expired')
   await state.decide('approve')
   expect(writes()).toHaveLength(0)
  }else{
   vi.mocked(fetch).mockResolvedValueOnce(Response.json({status:'denied'}))
   await state.decide('deny')
   expect(writes()[0]![0]).toBe('/api/v1/plugin-pairing/test/deny')
   expect(writes()[0]![1]?.body).toBe('{}')
   expect(state.grant.status).toBe('denied')
  }
  app.unmount()
 }
})

import IntentConfirmation from '../src/components/IntentConfirmation.vue'
import TaskPrerequisites from '../src/components/TaskPrerequisites.vue'
import TaskPrerequisiteReplacement from '../src/components/TaskPrerequisiteReplacement.vue'
import {editableTaskPatch,taskNextStep} from '../src/domain'
import {waitReason} from '../src/workbench'

describe('R02 替换终止前置',()=>{
 const downstream=()=>({id:'down',version:3,status:'in_progress',project_id:'p',can_replace_dependency:true,
  dependency_ids:['old','environment'],dependency_tasks:[
   {id:'old',number:'T1',status:'cancelled'},{id:'environment',number:'T2',status:'todo'}]})
 const candidate={id:'new',version:9,status:'todo',project_id:'p'}
 it('仅选同项目尚未关联的有效替代单，确认前不可提交，失败不丢输入且重试沿用请求号',async()=>{
  const onChanged=vi.fn()
  const {state,app}=mount(TaskPrerequisiteReplacement,{task:downstream(),onChanged},'manager')
  expect(fetch).not.toHaveBeenCalled()
  vi.mocked(fetch).mockResolvedValueOnce(Response.json([candidate,...[
   {id:'down'},{id:'old'},{id:'environment'},{id:'other',project_id:'q'},{status:'draft'},
   {status:'cancelled'},{recorded_by_self:true},{stage_stale:true},{dependency_round_blocked:true},{version:0}
  ].map((changes,i)=>({...candidate,id:'ref'+i,...changes}))]))
  await state.open()
  expect(state.options.map((r:any)=>r.id)).toEqual(['new'])
  expect(state.terminated.map((r:any)=>r.id)).toEqual(['old'])
  state.oldId='old';state.newId='new';state.reason='  脱敏样表的列序和范围一致  '
  await state.save()
  expect(writes()).toHaveLength(0)
  state.confirmed=true
  vi.mocked(fetch).mockRejectedValueOnce(new Error('offline'))
  await state.save()
  expect(state.error).toBeTruthy()
  expect(state.visible).toBe(true)
  expect(state.reason.trim()).toBe('脱敏样表的列序和范围一致')
  expect(onChanged).not.toHaveBeenCalled()
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({id:'down',version:4}))
  await Promise.all([state.save(),state.save()])
  expect(writes()).toHaveLength(2)
  expect(writes()[1]![0]).toBe('/api/v1/tasks/down/replace-dependency')
  expect(writes()[1]![1]!.body).toEqual(writes()[0]![1]!.body)
  expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({
   old_dependency_id:'old',new_dependency_id:'new',expected_version:3,replacement_version:9,
   reason:'脱敏样表的列序和范围一致',request_id:expect.any(String)})
  expect(onChanged).toHaveBeenCalledTimes(1)
  expect(state.visible).toBe(false)
  app.unmount()
 })
 it.each([
  [{can_replace_dependency:false},'主管'],[{status:'pending_review'},'退回'],[{project_status:'paused'},'暂停'],
  [{execution_reserved:true},'停机'],[{workflow_stage:'test'},'交接'],[{assignment_blocked:true},'改派']
 ] as const)('不能替换时只说明当前可见的下一步 %o',async(changes,tip)=>{
  const {state,app}=mount(TaskPrerequisiteReplacement,{task:{...downstream(),...changes}},'manager')
  expect(state.hint).toContain(tip)
  await state.open()
  expect(state.visible).toBe(false)
  expect(fetch).not.toHaveBeenCalled()
  app.unmount()
 })
 it('不可见前置时不查询候选，也不显示变更原因及旧单号',async()=>{
  const {state,app}=mount(TaskPrerequisiteReplacement,{task:{...downstream(),has_hidden_dependencies:true,
   dependency_replacements:[{reason:'受限说明',old_number:'hidden'}]}},'manager')
  await state.open()
  expect(fetch).not.toHaveBeenCalled()
  expect(state.history).toEqual([])
  expect(state.hint).toBe('')
  app.unmount()
 })
 it('关闭后忽略迟到的候选，切换账号不允许继续提交',async()=>{
  const {state,app,store}=mount(TaskPrerequisiteReplacement,{task:downstream()},'manager')
  let complete!:(r:Response)=>void
  vi.mocked(fetch).mockImplementationOnce(()=>new Promise(resolve=>complete=resolve))
  const pending=state.open()
  state.close()
  complete(Response.json([candidate]))
  await pending
  expect(state.options).toEqual([])
  vi.mocked(fetch).mockResolvedValueOnce(Response.json([candidate]))
  await state.open()
  state.oldId='old';state.newId='new';state.reason='目标不变';state.confirmed=true
  store.user={id:'other',role:'member'}
  await state.save()
  expect(writes()).toHaveLength(0)
  app.unmount()
 })
})
describe('R01 前置轮次',()=>{
 it('展开后仅提供可见同项目候选，勾选绑定一项，移除时同步解除该项',async()=>{
  const onChange=vi.fn()
  const task={id:'draft',status:'draft',project_id:'p',dependency_ids:['a','b'],strict_dependency_ids:['a']}
  const {state,app}=mount(TaskPrerequisites,{task,onChange})
  expect(fetch).not.toHaveBeenCalled()
  vi.mocked(fetch).mockResolvedValueOnce(Response.json([
   task,{id:'a',project_id:'p'},{id:'b',project_id:'p'}, {id:'hidden',project_id:'q'},
   {id:'old',project_id:'p',stage_stale:true},{id:'logged',project_id:'p',recorded_by_self:true},
   {id:'cancelled',project_id:'p',status:'cancelled'}
  ]))
  await state.load()
  expect(vi.mocked(fetch).mock.calls[0]?.[0]).toBe('/api/v1/tasks?project_id=p')
  expect(state.options.map((item:any)=>item.id)).toEqual(['a','b'])
  state.toggleRound('b',true)
  expect(onChange).toHaveBeenLastCalledWith(['a','b'],['a','b'])
  state.choose(['b'])
  expect(onChange).toHaveBeenLastCalledWith(['b'],[])
  expect(editableTaskPatch(task,{...task,strict_dependency_ids:[]})).toEqual({dependency_ids:['a','b'],strict_dependency_ids:[]})
  app.unmount()
 })
 it('隐藏关系禁止改选，编辑正文不会回写可见子集',async()=>{
  const task={status:'draft',project_id:'p',has_hidden_dependencies:true,dependency_ids:['a'],strict_dependency_ids:['a']}
  const onChange=vi.fn()
  const {state,app}=mount(TaskPrerequisites,{task,onChange})
  await state.load()
  state.toggleRound('a',false)
  state.choose([])
  expect(fetch).not.toHaveBeenCalled()
  expect(onChange).not.toHaveBeenCalled()
  expect(editableTaskPatch(task,{title:'更新',dependency_ids:[],strict_dependency_ids:[]})).toEqual({title:'更新'})
  app.unmount()
 })
 it('普通轮次提醒不阻塞，指定同版成果失效时需重新交接',()=>{
  const task={status:'todo',assignee_id:'u',allowed_actions:['start'],dependency_round_changed:true}
  expect(waitReason(task)).toBe('')
  expect(taskNextStep(task,null).action).toBe('start')
  const blocked={...task,dependency_blocked:true,dependency_round_blocked:true}
  expect(waitReason(blocked)).toContain('交接')
  expect(taskNextStep(blocked,null).action).toBe('')
 })
it('F07 代录要核对来源和原因，保留同版代录选择',async()=>{
  const {state,app}=mount(TaskDetail,{id:'task'})
  await flush()
  state.task={id:'task',version:10,status:'in_progress',assignee_id:'other',record_candidates:['other'],allowed_actions:['submit_own']}
  state.detailReady=true
  state.deliveries=[]
  await state.beginAction('submit_own')
  state.setRecording(true)
  state.actionData.summary='现场回单'
  await state.execute('submit_own',state.actionData)
  expect(writes()).toHaveLength(0)
  Object.assign(state.actionData.record_for,{source:'记录23',reason:'现场离线'})
  state.closeAction()
  await state.beginAction('submit_own')
  await state.execute('submit_own',state.actionData)
  expect(JSON.parse(String(writes()[0]?.[1]?.body)).record_for).toEqual({worker_id:'other',participated:false,source:'记录23',reason:'现场离线'})
  app.unmount()
 })
 it('F07 验收本版需分别确认代录与本轮材料',async()=>{
  const {state,app}=mount(TaskDetail,{id:'task'})
  await flush()
  state.task={id:'task',version:10,status:'pending_review',has_strict_dependencies:true,allowed_actions:['accept']}
  state.detailReady=true
  state.deliveries=[{id:'v2',version:2,attribution:{mode:'proxy'}}]
  await state.beginAction('accept')
  await state.execute('accept',{round_evidence_confirmed:true})
  await state.execute('accept',{attribution_confirmed:true})
  expect(writes()).toHaveLength(0)
  await state.execute('accept',{attribution_confirmed:true,round_evidence_confirmed:true})
  expect(JSON.parse(String(writes()[0]?.[1]?.body))).toMatchObject({delivery_id:'v2',attribution_confirmed:true,round_evidence_confirmed:true})
  app.unmount()
 })


 it('F11 主管保留本版原归属必须核对交付并填理由',async()=>{
  const {state,app}=mount(TaskDetail,{id:'task'})
  await flush()
  state.task={id:'task',version:10,status:'pending_review',allowed_actions:['retain_delivery'],
   handover_delivery_id:'v2',handover_checkpoint_id:'change'}
  state.detailReady=true
  state.deliveries=[{id:'v1',version:1}]
  await state.beginAction('retain_delivery')
  await state.execute('retain_delivery',{reason:'已核实'})
  state.deliveries=[{id:'v2',version:2}]
  await state.execute('retain_delivery',{reason:' '})
  expect(writes()).toHaveLength(0)
  await state.execute('retain_delivery',{reason:'已核实'})
  expect(JSON.parse(String(writes()[0]?.[1]?.body))).toEqual({reason:'已核实',delivery_id:'v2',expected_version:10,checkpoint_id:'change'})
  app.unmount()
 })
 it('验收清单不默认确认同版，重新打开要求重新核对，提交绑定当前交付',async()=>{
  const {state,app}=mount(TaskDetail,{id:'task'})
  await flush()
  state.task={id:'task',version:10,status:'pending_review',has_strict_dependencies:true,allowed_actions:['accept','reject']}
  state.detailReady=true
  state.deliveries=[{id:'v1',version:1},{id:'v2',version:2}]
  await state.beginAction('accept')
  await state.execute('accept',state.actionData)
  expect(writes()).toHaveLength(0)
  state.actionData.round_evidence_confirmed=true
  state.closeAction()
  await state.beginAction('accept')
  expect(state.actionData.round_evidence_confirmed).toBeFalsy()
  state.actionData.round_evidence_confirmed=true
  await state.execute('accept',state.actionData)
  expect(JSON.parse(String(writes()[0]?.[1]?.body))).toMatchObject({delivery_id:'v2',delivery_version:2,expected_version:10,round_evidence_confirmed:true})
  app.unmount()
 })
 it('插件验收确认页同样需人工核对，换交付后取消原勾选',async()=>{
  const item={id:'abc',task_id:'task',task:{id:'task',version:4,has_strict_dependencies:true},expected_version:4,
   action:'accept',delivery_id:'v1',delivery:{id:'v1'}}
  vi.mocked(fetch).mockResolvedValueOnce(Response.json(item))
  const {state,app}=mount(IntentConfirmation,{intent:'abc'})
  await flush()
  await state.confirm()
  expect(writes()).toHaveLength(0)
  state.roundConfirmed=true
  expect(state.canSubmit).toBe(true)
  state.item={...item,delivery_id:'v2',delivery:{id:'v2'}}
  await nextTick()
  expect(state.canSubmit).toBe(false)
  state.roundConfirmed=true
  await state.confirm()
  expect(JSON.parse(String(writes()[0]?.[1]?.body))).toEqual({round_evidence_confirmed:true})
  app.unmount()
 })
})
import WorkbenchRows from '../src/components/WorkbenchRows.vue'
import DeviceManager from '../src/components/DeviceManager.vue'

it('已验收退回依据权限、原因和最新交付，兼容已核实无交付的历史任务',async()=>{
 for(const withDelivery of [true,false]){
  const {state,app}=mount(TaskDetail,{id:'task'})
  await flush()
  state.task={id:'task',version:8,status:'accepted',allowed_actions:[]}
  state.detailReady=true
  state.deliveries=withDelivery?[{id:'v1',version:1},{id:'v2',version:2}]:[]
  await state.execute('return_accepted',{reason:'不允许'})
  state.task.allowed_actions=['return_accepted']
  await state.execute('return_accepted',{reason:'   '})
  state.deliveryLoadError=true
  await state.execute('return_accepted',{reason:'未成功读取'})
  expect(writes()).toHaveLength(withDelivery?0:1)
  state.deliveryLoadError=false
  await state.beginAction('return_accepted')
  expect(state.actionName).toBe('return_accepted')
  await state.execute('return_accepted',{reason:' 修正交付 ',delivery_id:'v1'})
  const [path,init]=writes().at(-1)!
  expect(path).toBe('/api/v1/tasks/task/return_accepted')
  expect(JSON.parse(String(init?.body))).toEqual({expected_version:8,delivery_id:withDelivery?'v2':null,reason:'修正交付'})
  app.unmount()
 }
})

import AgentCredentialPermissions from '../src/components/AgentCredentialPermissions.vue'
import {agentScopes,agentScopeNames} from '../src/agentCredentialScopes'

it('对话处理仅在配对时单独授权，与派发及草稿权限无关',async()=>{
 vi.stubGlobal('location',new URL('https://tasks.example.org'))
 vi.mocked(fetch).mockResolvedValueOnce(Response.json(pairing))
 const {state,app}=mount(PluginPairing,{device:'test'},'member',store=>{store.projectId='p'})
 await flush()
 expect(state.canWork).toBe(false)
 state.canWork=true
 state.confirmed=true
 vi.mocked(fetch).mockResolvedValueOnce(Response.json({status:'approved'}))
 await state.decide('approve')
 expect(JSON.parse(String(writes()[0]![1]?.body))).toEqual({project_ids:['p'],can_create:false,can_dispatch:false,can_work:true,can_read_workspace:false,can_confirm_natively:false,trust_http:false})
 app.unmount()
})

it('管理界面只读显示对话处理凭证，禁止自行授予或移除对话权限',async()=>{
 expect(agentScopes).not.toContain('workbench:execute')
 expect(agentScopeNames['workbench:execute']).toBeTruthy()
 for(const paired of [true,false]){
  const scopes=paired?['workbench:execute','tasks:read']:['tasks:read']
  const {state,app}=mount(AgentCredentialPermissions,{credential:{id:'key',active:true,scopes}})
  state.open()
  expect(state.paired).toBe(paired)
  state.selected=paired?['tasks:read']:['tasks:read','workbench:execute']
  await state.save()
  expect(writes()).toHaveLength(0)
  app.unmount()
 }
})

it('在此对话处理每次需用户确认，核对链接，确认不传其他权限或启动后台任务',async()=>{
 const item={id:'abc',task_id:'task',task:{id:'task',version:4},expected_version:4,action:'start_here'}
 vi.mocked(fetch).mockResolvedValueOnce(Response.json({...item,id:'def'}))
 const {state,app}=mount(IntentConfirmation,{intent:'abc'})
 await flush()
 await state.confirm()
 expect(writes()).toHaveLength(0)
 state.item=item
 expect(state.canSubmit).toBe(true)
 expect(writes()).toHaveLength(0)
 await Promise.all([state.confirm(),state.confirm()])
 expect(writes()).toHaveLength(1)
 expect(writes()[0]![0]).toBe('/api/v1/workbench/intents/abc/confirm')
 expect(writes()[0]![1]?.body).toBe('{}')
 app.unmount()
})

it('无交付的历史待验和已验收任务允许确认，仅原接口明确返回双 null 才接受',async()=>{
 for(const action of ['accept','reject','return_accepted']){
  const item={id:'abc',task_id:'task',task:{id:'task',version:4},expected_version:4,action}
  vi.mocked(fetch).mockResolvedValueOnce(Response.json(item))
  const {state,app}=mount(IntentConfirmation,{intent:'abc'})
  await flush()
  state.input='历史资料'
  expect(state.canSubmit).toBeFalsy()
  state.item={...item,delivery:null,delivery_id:null}
  expect(state.noDelivery).toBe(true)
  state.input=''
  expect(state.canSubmit).toBe(action==='accept')
  state.input='已核对历史资料'
  expect(state.canSubmit).toBe(true)
  app.unmount()
 }
})

it('人工操作意图校验任务与交付版本，提交前不写入，重复确认仅发一次',async()=>{
 const item={id:'abc',task_id:'task',task:{id:'task',version:4},expected_version:4,
   delivery_id:'d2',delivery:{id:'d1'},action:'return_accepted'}
 vi.mocked(fetch).mockResolvedValueOnce(Response.json(item))
 const {state,app}=mount(IntentConfirmation,{intent:'abc'})
 await flush()
 expect(state.canSubmit).toBeFalsy()
 state.item={...item,delivery:{id:'d2'}}
 expect(state.canSubmit).toBeFalsy()
 state.input='修改说明'
 state.item={...state.item,expected_version:3}
 expect(state.canSubmit).toBeFalsy()
 state.item={...state.item,expected_version:4}
 expect(state.canSubmit).toBe(true)
 expect(writes()).toHaveLength(0)
 await Promise.all([state.confirm(),state.confirm()])
 expect(writes()).toHaveLength(1)
 expect(writes()[0]![0]).toBe('/api/v1/workbench/intents/abc/confirm')
 expect(JSON.parse(String(writes()[0]![1]?.body))).toEqual({reason:'修改说明'})
 app.unmount()
})

it('验收按已验收和待验收分别查询，项目、客户和编号查询变更后重置游标',async()=>{
 const {state,app}=mount(WorkbenchRows,{view:'review'},'member',store=>{store.projectId='p';store.customerId='c'})
 await flush()
 expect(state.path).toContain('view=review&phase=review')
 state.cursors=['old']
 state.phase='completed'
 state.term=' TC-12 '
 state.search()
 await flush()
 expect(state.path).toBe('/workbench?project_id=p&customer_id=c&view=review&phase=completed&q=TC-12')
 expect(writes()).toHaveLength(0)
 app.unmount()
})

it('离线、暂停、吊销、无执行能力的设备不派发，暂停后仅发一次管理动作',async()=>{
 const {state,app}=mount(DeviceManager,{tasks:[]})
 await flush()
 const device={id:'dev',online:true,enabled:true,capabilities:['execute']}
 expect(state.available(device)).toBe(true)
 for(const patch of [{online:false},{paused:true},{revoked:true},{capabilities:[]},{enabled:false},{mode:'interactive'},{can_work:true}]){
   expect(state.available({...device,...patch})).toBe(false)
 }
 await Promise.all([state.operate(device,'pause'),state.operate(device,'pause')])
 expect(writes()).toHaveLength(1)
 expect(writes()[0]![0]).toBe('/api/v1/devices/dev/pause')
 app.unmount()
})

it('后台订阅经本人勾选即可复制，换客户端、关闭设置或刷新都会清空确认',async()=>{
 const {state,app}=mount(AutomationPanel,{preview:'codebuddy'})
 await flush()
 state.data={tasks:[{phase:'ready'},{phase:'missing'},{phase:'review'}],projects:[],subscription_url:'https://example.test/agent-subscription'}
 expect(state.client).toBe('codebuddy')
 expect(state.guide).toBe(true)
 expect(state.prompt).toBe('')
 state.consent=true
 expect(state.prompt).toContain('--client codebuddy')
 state.client='claude'
 expect(state.prompt).toBe('')
 expect(state.consent).toBe(false)
 state.consent=true
 expect(state.prompt).toContain('--client claude')
 state.guide=false
 expect(state.prompt).toBe('')
 state.guide=true
 expect(state.consent).toBe(false)
 state.consent=true
 state.data={...state.data,subscription_url:'https://other.test/agent-subscription'}
 expect(state.prompt).toBe('')
 expect(writes()).toHaveLength(0)
 app.unmount()
})

it('验收和创建视图不查询后台任务、设备或接力，不保留上个视图的启用状态',async()=>{
 const {state,app}=mount(AutomationPanel,{initialView:'review'})
 await flush()
 expect(fetch).not.toHaveBeenCalled()
 state.view='execute'
 await flush()
 expect(vi.mocked(fetch).mock.calls.map(([url])=>url)).toEqual([
  '/api/v1/automation','/api/v1/devices','/api/v1/workbench/relays'
 ])
 state.guide=true
 state.consent=true
 state.view='created'
 await flush()
 await state.reload()
 expect(state.guide).toBe(false)
 expect(state.consent).toBe(false)
 expect(fetch).toHaveBeenCalledTimes(3)
 app.unmount()
})

it('本人可以给已有 Codex 配对增减直接领取和批量送验权限，其他授权保持原样',async()=>{
 const scopes=['tasks:read','workbench:execute','workbench:decide']
 const credential={id:'pair_abc',name:'DevFlow · codex',user_id:'u',active:true,scopes}
 expect(agentScopes).not.toContain('workbench:claim')
 for(const [i,owner] of ['u','v'].entries()){
  const {state,app}=mount(AgentCredentialPermissions,{credential:{...credential,user_id:owner}})
  state.open()
  expect(state.canDelegate).toBe(i===0)
  state.selected=[...scopes,'workbench:claim']
  await state.save()
  app.unmount()
 }
 expect(writes()).toHaveLength(1)
 expect(JSON.parse(String(writes()[0]![1]?.body))).toEqual({expected_scopes:scopes,scopes:[...scopes,'workbench:claim']})
 const {state,app}=mount(AgentCredentialPermissions,{credential:{...credential,scopes:[...scopes,'workbench:claim']}})
 state.open()
 expect(state.selected).toContain('workbench:claim')
 state.selected=[...scopes]
 await state.save()
 expect(JSON.parse(String(writes()[1]![1]?.body))).toEqual({expected_scopes:[...scopes,'workbench:claim'],scopes})
 app.unmount()
})

it('已有 Codex 一次开通全部任务权限，保留原项目和现有权限',async()=>{
 const scopes=['tasks:read','workbench:execute','workbench:author']
 const credential={id:'pair_mine',name:'DevFlow · codex',active:true,user_id:'u',scopes}
 const {state,app}=mount(AgentCredentialPermissions,{credential})
 state.open()
 state.selectAll()
 await state.save()
 const payload=JSON.parse(String(writes()[0]![1]?.body))
 expect(payload.expected_scopes).toEqual(scopes)
 expect(payload.scopes.sort()).toEqual([...scopes,'tasks:create','tasks:dispatch','workspace:read','workbench:decide','workbench:claim'].sort())
 app.unmount()
})

it('Codex 配对时单独选择直接领取和批量送验，不附带验收授权',async()=>{
 vi.stubGlobal('location',new URL('https://tasks.example.org'))
 vi.mocked(fetch).mockResolvedValueOnce(Response.json(pairing))
 const {state,app}=mount(PluginPairing,{device:'test'},'member',store=>{store.projectId='p'})
 await flush()
 expect(state.canClaim).toBe(false)
 state.canWork=true
 state.canClaim=true
 state.confirmed=true
 vi.mocked(fetch).mockResolvedValueOnce(Response.json({status:'approved'}))
 await state.decide('approve')
 const payload=JSON.parse(String(writes()[0]![1]?.body))
 expect(payload.can_claim).toBe(true)
 expect(payload.can_decide).toBeUndefined()
 app.unmount()
})

it('Codex 单独勾选直接发布和编辑权限',async()=>{
 vi.stubGlobal('location',new URL('http://192.168.0.12:18016'))
 vi.mocked(fetch).mockResolvedValueOnce(Response.json(pairing))
 const {state,app}=mount(PluginPairing,{device:'test'},'member',store=>{store.projectId='p'})
 await flush()
 expect(state.canAuthor).toBe(false)
 state.canWork=true
 state.canAuthor=true
 state.confirmed=true
 state.trustHttp=true
 vi.mocked(fetch).mockResolvedValueOnce(Response.json({status:'approved'}))
 await state.decide('approve')
 const payload=JSON.parse(String(writes()[0]![1]?.body))
 expect(payload.can_author).toBe(true)
 expect(payload.can_decide).toBeUndefined()
 app.unmount()
})

it.each(['codex','claude','codebuddy-ide','codebuddy','cursor'])('%s 全选当前项目只提交可见的固定项目，保持默认只读',async client=>{
 vi.stubGlobal('location',new URL('https://tasks.example.org'))
 vi.mocked(fetch).mockResolvedValueOnce(Response.json({...pairing,client}))
 const {state,store,app}=mount(PluginPairing,{device:'test'},'member',store=>{store.projectId='p'})
 await flush()
 state.confirmed=true
 state.toggleProjects()
 expect(state.confirmed).toBe(false)
 expect(state.projects).toEqual(['p','q'])
 state.toggleProjects()
 expect(state.projects).toEqual([])
 state.toggleProjects()
 store.projects.push({id:'r',name:'新加入的项目'})
 state.confirmed=true
 vi.mocked(fetch).mockResolvedValueOnce(Response.json({status:'approved'}))
 await state.decide('approve')
 expect(JSON.parse(String(writes()[0]![1]?.body))).toEqual({
   project_ids:['p','q'],can_create:false,can_dispatch:false,can_work:false,
   can_read_workspace:false,can_confirm_natively:false,trust_http:false
 })
 app.unmount()
})

it('取消对话处理后不保留直接操作授权，修改范围后须重新核对',async()=>{
 vi.stubGlobal('location',new URL('https://tasks.example.org'))
 vi.mocked(fetch).mockResolvedValueOnce(Response.json(pairing))
 const {state,app}=mount(PluginPairing,{device:'test'},'member',store=>{store.projectId='p'})
 await flush()
 state.canWork=true
 state.canDecide=state.canAuthor=state.canClaim=true
 state.confirmed=true
 state.canWork=false
 expect(state.allowed).toBe(false)
 state.canWork=true
 expect([state.canDecide,state.canAuthor,state.canClaim]).toEqual([false,false,false])
 await state.decide('approve')
 expect(writes()).toHaveLength(0)
 app.unmount()
})

it('Codex 全部委托动态覆盖新增项目，保留本人核对和手工选择',async()=>{
 vi.stubGlobal('location',new URL('http://192.168.0.12:18016'))
 vi.mocked(fetch).mockResolvedValueOnce(Response.json(pairing))
 const {state,app}=mount(PluginPairing,{device:'test'},'member',store=>{store.projectId='p'})
 await flush()
 expect(state.allAccess).toBe(false)
 state.allAccess=true
 expect(state.allowed).toBe(false)
 state.confirmed=true
 expect(state.allowed).toBe(false)
 state.allAccess=false
 expect(state.projects).toEqual(['p'])
 expect(state.canWork).toBe(false)
 state.allAccess=true
 state.trustHttp=true
 expect(state.allowed).toBe(false)
 state.confirmed=true
 vi.mocked(fetch).mockResolvedValueOnce(Response.json({status:'approved'}))
 await state.decide('approve')
 expect(JSON.parse(String(writes()[0]![1]?.body))).toEqual({all_projects:true,project_ids:[],can_create:true,can_dispatch:true,can_work:true,can_decide:true,can_author:true,can_claim:true,can_read_workspace:true,can_confirm_natively:false,trust_http:true})
 app.unmount()
})
