import {beforeEach,afterEach,describe,expect,it,vi} from 'vitest'
import {createRenderer,h,ssrContextKey,nextTick,ref} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import TaskDetail from '../src/components/TaskDetail.vue'
import {ElMessage} from 'element-plus'
import SettingsPanel from '../src/components/SettingsPanel.vue'
import TaskForm from '../src/components/TaskForm.vue'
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
import {useAutoRefresh} from '../src/composables/useAutoRefresh'
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn(),info:vi.fn()},ElMessageBox:{}}))
vi.mock('vue-router',()=>({useRoute:()=>({params:{}}),useRouter:()=>({push:vi.fn()})}))
type Node={children:Node[];parent?:Node;text?:string}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:text=>({children:[],text}),createComment:()=>({children:[]}),setText:(n,t)=>{n.text=t},setElementText:(n,t)=>{n.text=t},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
function mount(component:any,props:Record<string,any>={},role='member'){
 const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'u',name:'张三',role,managed_project_ids:role==='manager'?['p']:[]};store.projects=[{id:'p',name:'项目',manager_ids:['u']},{id:'q',name:'项目二'}];store.teams=[{id:'t',name:'团队'}];store.users=[{id:'u',name:'张三'},{id:'v',name:'李四'}]
 const app=renderer.createApp(component.__keepRender?component:{...component,render:()=>h('div')},props);app.provide(ssrContextKey,{modules:new Set()});app.use(pinia);app.directive('loading',{});app.mount({children:[]});return {state:(app as any)._instance.setupState,app,store}
}
const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve();await nextTick()}
const writes=()=>vi.mocked(fetch).mock.calls.filter(([,o])=>o?.method&&o.method!=='GET')
beforeEach(()=>{vi.restoreAllMocks();vi.stubGlobal('document',{hidden:false});vi.spyOn(globalThis,'fetch').mockImplementation(async(path,o)=>new Response(JSON.stringify(String(path)==='/api/v1/tasks/task'?{id:'task',version:7,status:'todo',owner_ids:['u'],allowed_actions:['claim']}:String(path).includes('/reveal')?{password:'private'}:String(path)==='/api/v1/deployments/d'?{id:'d',version:3,project_id:'p',customer_id:'c',project_customer_id:'pc',name:'生产部署',can_edit:true,has_server_password:true}:[])))})
afterEach(()=>{vi.useRealTimers();vi.unstubAllGlobals()})
describe('项目工作流真实组件交互',()=>{
 it('任务客户下拉列出全部客户，切换项目不清空独立选择',async()=>{const {state,app,store}=mount(TaskForm);await flush();store.customers=[{id:'a',name:'客户甲'},{id:'b',name:'客户乙'}];store.projectCustomers=[{project_id:'p',customer_id:'a'}];expect(state.projectCustomers.map((c:any)=>c.id)).toEqual(['a','b']);state.form.customer_id='b';state.form.project_id='q';await flush();expect(state.form.customer_id).toBe('b');app.unmount()})

 it('永久Agent令牌显式选择且不传天数，轮换沿用有效期模式',async()=>{const {state,app}=mount(SettingsPanel,{},'manager');await flush();state.openCredential();expect(state.credential.permanent).toBe(false);state.credential.permanent=true;Object.assign(state.credential,{name:'永久接入',project_ids:['p']});vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({token:'synthetic-token'})));await state.saveCredential();let body=JSON.parse(String(writes().at(-1)![1]!.body));expect(body.permanent).toBe(true);expect(body).not.toHaveProperty('expires_in_days');vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({token:'synthetic-rotated'})));await state.rotate({id:'credential',name:'永久接入',permanent:true});body=JSON.parse(String(writes().at(-1)![1]!.body));expect(body).toEqual({});app.unmount()})

 it('截止时间默认倒序且排序在分页前生效，切换创建时间后新任务在前',async()=>{
  const {state,app}=mount(TasksPanel,{createKey:0});await flush();state.rows=[{id:'old',due_date:'2026-12-01',created_at:'2026-11-01'},{id:'new',due_date:'2026-12-10',created_at:'2026-12-10'},{id:'missing',created_at:'2026-12-11'}];expect(state.filteredRows.map((r:any)=>r.id)).toEqual(['new','old','missing']);state.page=3;state.sortField='created_at';await nextTick();expect(state.page).toBe(1);expect(state.sortDirection).toBe('desc');expect(state.pagedRows.map((r:any)=>r.id)).toEqual(['missing','new','old']);state.sortDirection='asc';await nextTick();expect(state.pagedRows[0].id).toBe('old');app.unmount()
 })
 it('时间段工时提交完整区间，非法区间保留输入且不写请求',async()=>{
  const {state,app}=mount(TaskDetail,{id:'task'});await flush();state.workDialog=true;Object.assign(state.work,{started_at:'2026-12-11 09:00:00',ended_at:'2026-12-11 08:00:00'});await state.saveWork();expect(writes()).toHaveLength(0);expect(state.workDialog).toBe(true);state.work.ended_at='2026-12-11 11:00:00';await state.saveWork();expect(JSON.parse(String(writes().at(-1)![1]!.body))).toMatchObject({work_date:'2026-12-11',minutes:120,started_at:'2026-12-11T09:00:00+08:00',ended_at:'2026-12-11T11:00:00+08:00'});app.unmount()
 })

 it('明细843条仅分页渲染20条，支持翻页、大小变更和新口径回第一页',async()=>{
  const {state,app}=mount(MetricDetails);const rows=Array.from({length:843},(_,i)=>({id:String(i),title:'任务'+i}));state.open('总任务',rows,'全部授权');expect(state.pageSize).toBe(20);expect(state.pagedRows).toHaveLength(20);state.page=2;expect(state.pagedRows[0].id).toBe('20');state.pageSize=100;await nextTick();expect(state.page).toBe(1);expect(state.pagedRows).toHaveLength(100);state.page=4;state.open('空口径',[],'没有数据');expect(state.page).toBe(1);expect(state.pagedRows).toEqual([]);state.open('总任务',rows,'全部授权');state.keyword='任务42';await nextTick();expect(state.page).toBe(1);expect(state.filteredRows).toHaveLength(11);state.keyword='不存在';expect(state.pagedRows).toEqual([]);app.unmount()
 })
 it('总览待办只展示最新10条，搜索先筛选再截取且排除完成和暂停项目',async()=>{
  const {state,app,store}=mount(Dashboard);await flush();store.projects.push({id:'paused',status:'paused'});state.tasks=[...Array.from({length:21},(_,i)=>({id:'t'+i,title:'待办'+i,status:'todo',project_id:'p',updated_at:`2026-12-${String(i+1).padStart(2,'0')}`})),{id:'done',status:'accepted',updated_at:'2026-12-31'},{id:'paused',project_id:'paused',status:'todo',updated_at:'2026-12-31'}];expect(state.recentPending).toHaveLength(10);expect(state.recentPending[0].id).toBe('t20');state.pendingKeyword='待办0';expect(state.recentPending.map((t:any)=>t.id)).toEqual(['t0']);expect(state.counts.total).toBe(22);app.unmount()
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
  const {state,app}=mount(DeploymentsPanel);await flush();await state.open({id:'d'});expect(writes()).toHaveLength(0)
  vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({source:JSON.stringify({file_name:'部署.xlsx',raw_rows:[{说明:'先备份再更新'}],original_file_base64:'SECRET_FILE'})})));await state.viewSource();expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({kind:'source'});expect(state.sourceText).toContain('先备份再更新');expect(state.sourceText).not.toContain('SECRET_FILE');state.sourceOpen=false;await nextTick();expect(state.sourceText).toBe('');app.unmount()
 })
 it('总览0值和项目数字仍能下钻，趋势只列所选周真实完成',async()=>{
  const {state,app}=mount(Dashboard);await flush();const open=vi.fn();state.details={open};state.tasks=[{id:'done',project_id:'p',status:'accepted',completed_at:'2026-12-07'},{id:'other',project_id:'q',status:'todo'}];state.asOf=new Date('2026-12-11T12:00:00+08:00');state.showMetric('paused','已暂停');expect(open.mock.calls.at(-1)![1]).toEqual([]);state.showMetric('total','项目总计','p');expect(open.mock.calls.at(-1)![1].map((t:any)=>t.id)).toEqual(['done']);state.showTrend('2026-12-07','completed');expect(open.mock.calls.at(-1)![1].map((t:any)=>t.id)).toEqual(['done']);app.unmount()
 })
 it('团队和个人选择任意日归一到周一，周期分析日期保持独立',async()=>{
  const personal=mount(PersonalReports);await flush();personal.state.week='2026-12-11';await flush();expect(personal.state.week).toBe('2026-12-07');expect(personal.state.params().week_start).toBe('2026-12-07');personal.app.unmount();const teamReport=mount(ReportsPanel);await flush();teamReport.state.range=['2026-10-01','2026-12-11'];teamReport.state.weekStart='2026-12-10';await flush();expect(teamReport.state.weekStart).toBe('2026-12-07');expect(teamReport.state.weekParams().week_start).toBe('2026-12-07');expect(teamReport.state.range).toEqual(['2026-10-01','2026-12-11']);teamReport.app.unmount()
 })
 it('周报下钻按本周完成标记并读取成员嵌套指标，个人工时不含他人',async()=>{
  const source={subject_user_id:'u',totals:{total:843},tasks:[{id:'outside-week'}],weekly_totals:{total:2,completed:1,actual_minutes:30,completed_planned_minutes:60,completed_actual_minutes:30},task_details:[{id:'a',status:'accepted',completed_this_week:false},{id:'b',status:'accepted',completed_this_week:true}],worklogs:[{task_id:'b',user_id:'u',minutes:30},{task_id:'b',user_id:'v',minutes:60}],member_analysis:[]};const {state,app}=mount(WeeklyReportContent,{report:source,personal:true});const open=vi.fn();state.details={open};expect(state.tasks.map((t:any)=>t.id)).toEqual(['a','b']);expect(state.totals.total).toBe(2);state.drill('completed');expect(open.mock.calls.at(-1)![1].map((t:any)=>t.id)).toEqual(['b']);state.drill('actual_minutes');expect(open.mock.calls.at(-1)![1]).toEqual([{...source.worklogs[0],source:'manual'}]);expect(state.value('completed',{weekly_totals:{completed:3}})).toBe(3);expect(state.value('completion_efficiency',{actual_minutes:0,completion_efficiency:null})).toContain('无法计算');app.unmount()
 })
 it('日期推算钻取保留来源和个人隔离，送验仅关联手工工时',async()=>{
  const report=mount(WeeklyReportContent,{personal:true,report:{subject_user_id:'u',worklogs:[{id:'derived',source:'date_derived',user_id:'u',minutes:480},{id:'private',source:'date_derived',user_id:'v',minutes:480}]}});const open=vi.fn();report.state.details={open};report.state.drill('actual_minutes');expect(open.mock.calls.at(-1)![1].map((r:any)=>r.id)).toEqual(['derived']);expect(open.mock.calls.at(-1)![1][0].source).toBe('date_derived');report.app.unmount()
  const task=mount(TaskDetail,{id:'task'});await flush();task.state.logs=[{id:'manual',source:'manual',user_id:'u'},{id:'manual:day:2026-12-12',original_worklog_id:'manual',source:'manual',user_id:'u'},{id:'derived',source:'date_derived',user_id:'u'}];await task.state.execute('submit',{summary:'交付',links_text:''});expect(JSON.parse(String(writes().at(-1)![1]!.body)).worklog_ids).toEqual(['manual']);task.app.unmount()
 })
 it('客户实施固定客户加载且新增仅允许该客户关联项目，维护人不能改人员授权',async()=>{
  const {state,store,app}=mount(DeploymentsPanel,{customerId:'customer'});await flush();expect(vi.mocked(fetch).mock.calls.some(([p])=>String(p).includes('customer_id=customer'))).toBe(true);store.projectCustomers=[{project_id:'p',customer_id:'customer'}];store.customerId='other';store.projectId='q';await state.open();expect(state.form.customer_id).toBe('customer');expect(state.form.project_id).toBe('p');Object.assign(state.form,{name:'客户生产',implementation_owner_ids:['u']});await state.save();expect(JSON.parse(String(writes().at(-1)![1]!.body))).toMatchObject({customer_id:'customer',project_id:'p',implementation_owner_ids:['u']});app.unmount()
 })
 it('周报历史按snapshot_id读取且禁止把最新导出误作历史导出',async()=>{
  const personal=mount(PersonalReports);await flush();await flush();await flush();await personal.state.preview('old-personal');expect(String(vi.mocked(fetch).mock.calls.at(-1)![0])).toContain('snapshot_id=old-personal');expect(personal.state.canExport).toBe(false);personal.app.unmount()
  const team=mount(ReportsPanel);await flush();await team.state.loadWeek('old-team');expect(String(vi.mocked(fetch).mock.calls.at(-1)![0])).toContain('snapshot_id=old-team');expect(team.state.canExportWeek).toBe(false);await team.state.loadWeek();expect(team.state.selectedWeekSnapshot).toBe('');team.app.unmount()
 })
 it('暂停任务和暂停项目不进入总览指标下钻；远程任务仍可人工认领并带版本切换模式',async()=>{
  const dashboard=mount(Dashboard);await flush();dashboard.store.projects.push({id:'paused-project',status:'paused'});dashboard.state.tasks=[{id:'t',status:'paused',project_id:'p'},{id:'p',status:'accepted',project_id:'paused-project'},{id:'ok',status:'todo',project_id:'p'}];expect(dashboard.state.counts.total).toBe(1);const open=vi.fn();dashboard.state.details={open};dashboard.state.showMetric('total','总量');expect(open.mock.calls.at(-1)![1].map((r:any)=>r.id)).toEqual(['ok']);dashboard.app.unmount()
  const task=mount(TaskDetail,{id:'task'});await flush();task.state.task={id:'task',version:7,status:'todo',execution_mode:'remote',allowed_actions:['claim','set_execution_mode']};expect(task.state.actions).toContain('claim');await task.state.beginAction('set_execution_mode');expect(task.state.actionData.execution_mode).toBe('remote');await task.state.execute('set_execution_mode',{execution_mode:'standard'});expect(JSON.parse(String(writes().at(-1)![1]!.body))).toEqual({execution_mode:'standard',expected_version:7});task.app.unmount()
 })
 it('完成效率使用累计投入，周内0投入不掩盖累计有效效率',()=>{
  const {state,app}=mount(WeeklyReportContent,{report:{weekly_totals:{actual_minutes:0,completed_actual_minutes:480,completion_efficiency:50},task_details:[]}});expect(state.value('completion_efficiency')).toBe('50.0%');const open=vi.fn();state.details={open};state.drill('completion_efficiency');expect(open.mock.calls.at(-1)![2]).toContain('全生命周期累计');app.unmount()
 })
 it('客户项目实施固定关系且不能创建无客户记录',async()=>{
  const {state,store,app}=mount(DeploymentsPanel,{customerId:'c',projectId:'p',projectCustomerId:'pc'});await flush();store.projectCustomers=[{id:'pc',project_id:'p',customer_id:'c'}];await state.open();Object.assign(state.form,{name:'生产实施'});await state.save();expect(JSON.parse(String(writes().at(-1)![1]!.body))).toMatchObject({project_id:'p',customer_id:'c',project_customer_id:'pc'});app.unmount()
  vi.mocked(fetch).mockClear();const global=mount(DeploymentsPanel);await flush();await global.state.open();global.state.form.name='没有客户';await global.state.save();expect(writes()).toHaveLength(0);global.app.unmount()
 })
 it('待认领导出使用完整筛选结果并清除筛选外选择',async()=>{
  const {state,app}=mount(TasksPanel,{createKey:0});await flush();state.rows=[...Array.from({length:25},(_,i)=>({id:'open'+i,status:'todo',assignee_id:null})),{id:'assigned',status:'todo',assignee_id:'u'}];state.selection=[state.rows[25]];state.unassigned=true;await nextTick();expect(state.selection).toEqual([])
  vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({message:'测试下载'}),{status:422}));await state.exportRows('xlsx');const request=vi.mocked(fetch).mock.calls.at(-1)!;const ids=new URL(String(request[0]),'http://local').searchParams.get('task_ids')!.split(',');expect(ids).toHaveLength(25);expect(ids).not.toContain('assigned');app.unmount()
 })
 it('生成期间切换成员和周次后旧结果不能覆盖，新生成忙碌和导出绑定当前主体',async()=>{
  const {state,app}=mount(PersonalReports,{},'manager');await flush();let finishA!:(value:Response)=>void,finishB!:(value:Response)=>void
  vi.mocked(fetch).mockImplementation(async(path,options)=>{if(options?.method==='POST')return new Promise(resolve=>{if(JSON.parse(String(options.body)).user_id==='u')finishA=resolve;else finishB=resolve});return new Response(JSON.stringify(String(path).includes('/history')?[]:{subject_user_id:'v',snapshot:false}))})
  const pendingA=state.generate();state.subject='v';state.week='2026-10-12';await flush();expect(state.generating).toBe(false);const pendingB=state.generate();expect(state.generating).toBe(true)
  finishA(new Response(JSON.stringify({subject_user_id:'u',snapshot:true})));await pendingA;expect(state.report?.subject_user_id).not.toBe('u');expect(state.generating).toBe(true);await state.exportReport('xlsx');expect(vi.mocked(fetch).mock.calls.some(([p])=>String(p).includes('/personal/export'))).toBe(false)
  finishB(new Response(JSON.stringify({subject_user_id:'v',snapshot:true,week_start:'2026-10-12'})));await pendingB;expect(state.generating).toBe(false);expect(state.report.subject_user_id).toBe('v');vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({message:'测试下载'}),{status:422}));await state.exportReport('xlsx');const exportPath=String(vi.mocked(fetch).mock.calls.at(-1)![0]);expect(exportPath).toContain('/personal/export');expect(exportPath).toContain('user_id=v');expect(exportPath).toContain('week_start=2026-10-12');app.unmount()
 })
 it('认领请求带当前版本，失败保留任务且可重试',async()=>{
  const {state,app}=mount(TaskDetail,{id:'task'});await flush();expect(state.actions).toContain('claim')
  vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({code:'VERSION_CONFLICT',message:'任务已变化，请刷新'}),{status:409}))
  await state.execute('claim',{});expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({expected_version:7});expect(state.task.id).toBe('task');expect(state.saving).toBe(false)
  await state.execute('claim',{});expect(writes()).toHaveLength(2);app.unmount()
 })
 it('所有状态设置多负责人时预填已有负责人并保留执行人',async()=>{
  const {state,app}=mount(TaskDetail,{id:'task'},'manager');await flush();await state.beginAction('set_owners');expect(state.actionData.owner_ids).toEqual(['u']);state.actionData.owner_ids.push('v');await state.execute('set_owners',{owner_ids:state.actionData.owner_ids});expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({owner_ids:['u','v'],expected_version:7});app.unmount()
 })
 it('目录全部项目缺失明确；批量只保存本人填入的目录',async()=>{
  const {state,app}=mount(WorkspaceSettings);await flush();expect(state.missing).toBe(2);state.editBatch();state.batch[0].local_directory='/my/project';await state.saveBatch();expect(writes()).toHaveLength(1);expect(JSON.parse(String(writes()[0]![1]!.body))).toEqual({items:[{project_id:'p',customer_id:null,local_directory:'/my/project'}]});app.unmount()
 })
 it('普通成员订阅强制本人，不传任意收件邮箱',async()=>{
  const {state,app}=mount(PersonalReports);await flush();state.edit();Object.assign(state.form,{team_id:'t',subject_user_ids:['v']});await state.save();const body=JSON.parse(String(writes()[0]![1]!.body));expect(body).toMatchObject({report_type:'personal',team_id:'t',subject_user_ids:['u'],time:'17:30'});expect(body).not.toHaveProperty('recipients');app.unmount()
 })
 it('负责人代订多个成员逐人周报并可编辑原订阅',async()=>{
  const {state,app}=mount(PersonalReports,{},'manager');await flush();state.edit({id:'s',report_type:'personal',team_id:'t',subject_user_ids:['u','v'],weekday:3,time:'16:30',enabled:true});await state.save();expect(String(writes()[0]![0])).toBe('/api/v1/report-subscriptions/s');expect(JSON.parse(String(writes()[0]![1]!.body)).subject_user_ids).toEqual(['u','v']);app.unmount()
 })
 it('部署编辑不回写空密码，携带版本且关闭后清除显式查看值',async()=>{
  const {state,app}=mount(DeploymentsPanel,{},'manager');await flush();await state.open({id:'d'});await state.reveal('server');expect(state.revealed.server).toBe('private');await state.save();const request=writes().find(([path])=>String(path)==='/api/v1/deployments/d')!;const body=JSON.parse(String(request[1]!.body));expect(body.expected_version).toBe(3);expect(body).not.toHaveProperty('server_password');expect(state.revealed).toEqual({});app.unmount()
 })
 it('部署人员保存说明时不回写只有项目负责人能修改的关联字段',async()=>{const {state,app}=mount(DeploymentsPanel);await flush();await state.open({id:'d'});state.form.can_manage_deployers=false;await state.save();const body=JSON.parse(String(writes()[0]![1]!.body));expect(body).not.toHaveProperty('deployer_ids');expect(body).not.toHaveProperty('project_id');expect(body).not.toHaveProperty('customer_id');app.unmount()})
 it('自动刷新可取消，隐藏暂停，卸载清除计时器',async()=>{
  vi.useFakeTimers();const refresh=vi.fn(async()=>{});const {state,app}=mount({setup:()=>useAutoRefresh(refresh)});await vi.advanceTimersByTimeAsync(30000);expect(refresh).toHaveBeenCalledTimes(1);document.hidden=true;await vi.advanceTimersByTimeAsync(30000);expect(refresh).toHaveBeenCalledTimes(1);document.hidden=false;state.autoRefresh=false;await vi.advanceTimersByTimeAsync(30000);expect(refresh).toHaveBeenCalledTimes(1);state.autoRefresh=true;app.unmount();await vi.advanceTimersByTimeAsync(30000);expect(refresh).toHaveBeenCalledTimes(1)
 })
 it('任务待认领筛选只含未分配todo且分页大小变化回第一页',async()=>{
  const {state,app}=mount(TasksPanel,{createKey:0});await flush();state.rows=[{id:'a',status:'todo',assignee_id:null},{id:'b',status:'draft',assignee_id:null},{id:'c',status:'todo',assignee_id:'u'}];state.unassigned=true;await nextTick();expect(state.filteredRows.map((r:any)=>r.id)).toEqual(['a']);state.page=3;state.pageSize=10;await nextTick();expect(state.page).toBe(1);app.unmount()
 })
})


describe('新建任务附件选择',()=>{
 it('多文件选择保留本地队列，移除与保存传递不提前写请求',async()=>{
  const {state,app}=mount(TaskForm);await flush();const a=new File(['需求内容'],'需求.md',{type:'text/plain',lastModified:1}),b=new File(['说明'],'说明.txt',{type:'text/plain',lastModified:2});state.addAttachments([a,b]);expect(state.attachments).toHaveLength(2);state.addAttachments([a]);expect(state.attachments).toHaveLength(2);expect(writes()).toHaveLength(0);state.removeAttachment(state.attachments[0].uid);expect(state.attachments.map((row:any)=>row.file.name)).toEqual(['说明.txt']);const save=vi.fn();(app as any)._instance.vnode.props={onSave:save};state.form.title='附件任务';state.form.owner_team_id='t';state.submit();expect(save).toHaveBeenCalled();expect(save.mock.calls[0]![1][0].file.name).toBe('说明.txt');app.unmount()
 })
 it('空文件、非法类型、超限文件不进入队列，忙碌时不改队列',async()=>{
  const {state,app}=mount(TaskForm,{busy:true});await flush();state.addAttachments([new File(['x'],'说明.txt')]);expect(state.attachments).toHaveLength(0);app.unmount();const second=mount(TaskForm);await flush();second.state.addAttachments([new File([],'空.txt'),new File(['x'],'脚本.exe'),new File([new Uint8Array(20*1024*1024+1)],'超大.txt')]);expect(second.state.attachments).toHaveLength(0);second.state.addAttachments(Array.from({length:21},(_,i)=>new File(['x'],i+'.txt')));expect(second.state.attachments).toHaveLength(20);second.app.unmount()
 })
})

 it('截图和文件粘贴进入队列，普通文字粘贴保持默认行为，拖放复用同一验证',async()=>{
  const {state,app}=mount(TaskForm);await flush();const image=new File([new Uint8Array([137,80,78,71])],'截图.png',{type:'image/png'}),file=new File(['资料'],'资料.txt'),preventDefault=vi.fn();state.pasteAttachments({clipboardData:{files:[image],items:[]},preventDefault});expect(preventDefault).toHaveBeenCalledOnce();expect(state.attachments[0].file.name).toBe('截图.png');preventDefault.mockClear();state.pasteAttachments({clipboardData:{files:[],items:[{kind:'string',getAsFile:()=>null}]},preventDefault});expect(preventDefault).not.toHaveBeenCalled();state.pasteAttachments({clipboardData:{files:[],items:[{kind:'file',getAsFile:()=>file}]},preventDefault});expect(state.attachments).toHaveLength(2);state.dropAttachments({dataTransfer:{files:[new File(['x'],'拖入.md')]},preventDefault});expect(state.attachments).toHaveLength(3);app.unmount()
 })


it('智能助手创建会话携带客户，读取无客户历史不会沿用上一次客户',async()=>{
 const {state,app,store}=mount(AssistantPanel);await flush();store.customers=[{id:'c',name:'客户甲'}];state.project='p';state.team='t';state.customer='c';state.input='客户需求';vi.mocked(fetch).mockImplementation(async(path,options)=>new Response(JSON.stringify(options?.method==='POST'?{id:'conv',project_id:'p',owner_team_id:'t',customer_id:JSON.parse(String(options.body)).customer_id}:String(path).includes('/conversations/old')?{id:'old',project_id:'p',owner_team_id:'t',customer_id:null,messages:[],runs:[]}:[])));await state.ensureConversation();expect(JSON.parse(String(writes().at(-1)![1]!.body))).toMatchObject({project_id:'p',owner_team_id:'t',customer_id:'c'});await state.select('old');expect(state.customer).toBeNull();state.newConversation();state.customer='';await state.ensureConversation();expect(JSON.parse(String(writes().at(-1)![1]!.body)).customer_id).toBeNull();app.unmount()
})

it('已有会话切换客户同步草稿，失败回退且不发送模型消息',async()=>{
 const {state,app}=mount(AssistantPanel);await flush();state.current={id:'conv',customer_id:null,drafts:[]};state.customer='c';vi.mocked(fetch).mockImplementation(async(path,options)=>new Response(JSON.stringify(options?.method==='PATCH'?{updated_drafts:2,skipped_drafts:0}:{id:'conv',customer_id:'c',drafts:[{id:'draft',customer_id:'c'}]})));await state.changeCustomer();expect(state.current.customer_id).toBe('c');expect(state.current.drafts[0].customer_id).toBe('c');expect(writes().map(([path])=>path)).toEqual(['/api/v1/conversations/conv/context']);state.customer='wrong';vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({message:'客户不可用'}),{status:400}));await state.changeCustomer();expect(state.customer).toBe('c');expect(state.contextBusy).toBe(false);state.sending=true;state.customer='other';await state.changeCustomer();expect(state.customer).toBe('c');app.unmount()
})

it('智能助手只在显式确认后请求创建真实任务，生成建议不走发布接口',async()=>{const {state,app}=mount(AssistantPanel);await flush();state.current={id:'conv',drafts:[{id:'proposal',draft_id:'proposal',staged:true,status:'staged',version:2,title:'建议'}]};state.selectedDrafts=['proposal'];vi.mocked(fetch).mockImplementation(async(path,options)=>new Response(JSON.stringify(options?.method==='POST'?{results:[{ok:true,task_id:'real'}]}:{id:'conv',drafts:[]})));await state.confirmDrafts();const request=writes().at(-1)!;expect(request[0]).toBe('/api/v1/drafts/confirm');expect(JSON.parse(String(request[1]!.body))).toEqual({draft_ids:['proposal'],versions:{proposal:2}});expect(writes().some(([path])=>path==='/api/v1/drafts/publish')).toBe(false);expect(state.selectedDrafts).toEqual([]);app.unmount()})

it('执行人可多选，改派发送全体执行关系；计划仅提交截止时间',async()=>{const form=mount(TaskForm);await flush();form.state.executorIds=['u','v'];expect(form.state.form.assignee_id).toBe('u');expect(form.state.form.collaborator_ids).toEqual(['v']);form.app.unmount();const detail=mount(TaskDetail,{id:'task'});await flush();detail.state.task={id:'task',version:7,status:'todo',assignee_id:'u',collaborator_ids:['v']};await detail.state.beginAction('reassign');expect(detail.state.actionData.assignee_ids).toEqual(['u','v']);await detail.state.execute('reassign',{assignee_ids:['v','u'],reason:'多人共同执行',start_date:'2020-01-01'});expect(JSON.parse(String(writes().at(-1)![1]!.body))).toEqual({assignee_id:'v',collaborator_ids:['u'],reason:'多人共同执行',expected_version:7});detail.state.task={id:'task',version:7,status:'todo'};await detail.state.execute('reschedule',{due_date:'2026-12-15',reason:'确认截止',start_date:'2020-01-01',test_date:'2020-01-01'});expect(JSON.parse(String(writes().at(-1)![1]!.body))).toEqual({due_date:'2026-12-15',reason:'确认截止',expected_version:7});detail.app.unmount()})
it('任务详情不把回收站能力或未知动作渲染为空白按钮',async()=>{const {state,app}=mount(TaskDetail,{id:'task'});await flush();state.task={id:'task',status:'draft',allowed_actions:['publish','discard_draft','set_owners','future_action'],version:1};expect(state.secondaryActions).toEqual(['set_owners']);app.unmount()})
it('详情编辑草稿只提交实际变化字段，执行方式走专用接口并沿用新版本',async()=>{const {state,app}=mount(TaskDetail,{id:'task'});await flush();state.task={id:'task',status:'draft',version:7,project_id:'p',owner_team_id:'t',execution_mode:'standard',description:'旧说明',fields:{}};vi.mocked(fetch).mockImplementation(async(path,options)=>new Response(JSON.stringify(String(path).endsWith('/set_execution_mode')?{version:8}:{id:'task',status:'draft',version:9})));await state.saveEdit({project_id:'p',owner_team_id:'t',execution_mode:'remote',description:'新说明',fields:{}});const requests=writes();expect(requests.map(([path])=>path)).toEqual(['/api/v1/tasks/task/set_execution_mode','/api/v1/tasks/task']);expect(JSON.parse(String(requests[1]![1]!.body))).toEqual({description:'新说明',expected_version:8});expect(state.edit).toBe(false);app.unmount()})

it('精简任务可直接确认发布，不要求额外填写验收人与交付验收标准',async()=>{const {state,app}=mount(TaskDetail,{id:'task'});await flush();state.task={id:'task',status:'draft',allowed_actions:['publish','edit'],acceptor_id:null,deliverable:'',acceptance_criteria:'',version:7};await state.beginAction('publish');expect(state.edit).toBe(false);expect(state.actionName).toBe('publish');await state.execute('publish',state.actionData);expect(writes().some(([path])=>path==='/api/v1/tasks/task/publish')).toBe(true);app.unmount()})

it('精简表单不回传历史预计日期和手填计划工时',async()=>{let payload:any;const {state,app}=mount(TaskForm,{onSave:(value:any)=>payload=value});await flush();Object.assign(state.form,{title:'精简任务',project_id:'p',owner_team_id:'t',start_date:'2026-01-01',test_date:'2026-01-02',review_date:'2026-01-03',release_date:'2026-01-04',estimated_minutes:240});state.submit();expect(payload).toBeDefined();for(const key of ['start_date','test_date','review_date','release_date','estimated_minutes'])expect(payload).not.toHaveProperty(key);app.unmount()})

it('普通成员根据后端任务动作显示草稿编辑与发布能力',async()=>{const {state,app}=mount(TaskDetail,{id:'task'});await flush();state.task={id:'task',status:'draft',owner_ids:['u'],allowed_actions:['edit','publish','set_owners'],version:1};expect(state.manager).toBe(true);expect(state.actions).toContain('publish');app.unmount()})
it('执行人筛选带入请求并在筛选变化后回到第一页',async()=>{const {state,app}=mount(TasksPanel,{createKey:0});await flush();state.page=4;state.filters.assignee_id='v';await flush();expect(state.page).toBe(1);expect(vi.mocked(fetch).mock.calls.some(([url])=>String(url).includes('assignee_id=v'))).toBe(true);state.filters.assignee_id='';await flush();expect(String(vi.mocked(fetch).mock.calls.at(-1)![0])).not.toContain('assignee_id=');app.unmount()})
