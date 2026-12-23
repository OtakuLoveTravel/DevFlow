import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import {readFileSync} from 'node:fs'
import {createRenderer,h,ssrContextKey,nextTick} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import {ElMessage} from 'element-plus'
import OrganizationPanel from '../src/components/OrganizationPanel.vue'
import CustomersPanel from '../src/components/CustomersPanel.vue'
import DeploymentsPanel from '../src/components/DeploymentsPanel.vue'
import TimelinePanel from '../src/components/TimelinePanel.vue'
import SettingsPanel from '../src/components/SettingsPanel.vue'
import WorkspaceSettings from '../src/components/WorkspaceSettings.vue'
import ReportsPanel from '../src/components/ReportsPanel.vue'
import PersonalReports from '../src/components/PersonalReports.vue'
import ImportsPanel from '../src/components/ImportsPanel.vue'
import AccountPanel from '../src/components/AccountPanel.vue'
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),warning:vi.fn(),error:vi.fn(),info:vi.fn()},ElMessageBox:{confirm:vi.fn()}}))
type Node={children:Node[];parent?:Node}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:()=>({children:[]}),createComment:()=>({children:[]}),setText:()=>{},setElementText:()=>{},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
const flush=async()=>{for(let i=0;i<22;i++)await Promise.resolve();await nextTick()}
function mount(component:any,props:Record<string,unknown>={},role='admin'){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'u',name:'本人',role};store.users=[{id:'u',name:'本人',active:true,available:true},{id:'v',name:'同事',active:false,available:false}]
 store.projects=[{id:'p',name:'Alpha',status:'active',git_url:'https://example.test/p',manager_ids:['u']},{id:'q',name:'Beta',status:'paused',manager_ids:['v']}]
 store.teams=[{id:'t',name:'团队',manager_id:'u',members:[{user_id:'u'},{user_id:'v'}]}];store.customers=[{id:'c',name:'甲客户'},{id:'d',name:'乙客户'},{id:'unlinked',name:'未关联客户'}]
 store.projectCustomers=[{id:'pc',project_id:'p',customer_id:'c',git_branch:'main'},{id:'qd',project_id:'q',customer_id:'d',git_branch:''}]
 vi.spyOn(store,'refresh').mockResolvedValue(undefined)
 const app=renderer.createApp({...component,render:()=>h('div')},props);app.use(pinia);app.provide(ssrContextKey,{modules:new Set()});app.directive('loading',{});app.mount({children:[]})
 return {state:(app as any)._instance.setupState,store,app}
}
beforeEach(()=>{vi.clearAllMocks();vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify([]))))})
afterEach(()=>vi.unstubAllGlobals())

describe('各业务菜单快捷筛选真实组件',()=>{
 it('组织项目与成员快捷项先与关键词取交集，切换会复位页码',async()=>{
  const {state,store,app}=mount(OrganizationPanel);await flush();state.quick='disabled';expect(state.filteredRows.map((r:any)=>r.id)).toEqual(['v']);state.tab='projects';await nextTick();state.keyword='Alpha';state.page=9;state.quick='paused';await nextTick();expect(state.page).toBe(1);expect(state.keyword).toBe('Alpha');expect(state.filteredRows).toEqual([]);state.quick='mine';expect(state.pagedRows.map((r:any)=>r.id)).toEqual(['p']);store.projectId='q';expect(state.filteredRows).toEqual([]);app.unmount()
 })
 it('客户与分支快捷项保留项目/客户边界和关键词',async()=>{
  const {state,store,app}=mount(CustomersPanel,{mode:'branches'});await flush();state.branchQuick='missing';expect(state.branchRows.map((r:any)=>r.id)).toEqual(['qd']);state.branchKeyword='Beta';state.branchPage=7;state.branchQuick='configured';await nextTick();expect(state.branchPage).toBe(1);expect(state.branchKeyword).toBe('Beta');expect(state.branchRows).toEqual([]);state.branchQuick='all';store.projectId='p';expect(state.branchRows).toEqual([]);store.projectId='';state.customerQuick='unlinked';expect(state.customerRows.map((r:any)=>r.id)).toEqual(['unlinked']);app.unmount()
 })
 it('实施以客户项目档案统计，混合状态不误报全部已部署',async()=>{
  const {state,store,app}=mount(DeploymentsPanel);await flush();state.rows=[{id:'1',project_id:'p',customer_id:'c',name:'服务',status:'deployed',environment:'production',implementation_owner_ids:['u']},{id:'2',project_id:'p',customer_id:'c',name:'网页',status:'failed'},{id:'3',project_id:'q',customer_id:'d',name:'服务',status:'deployed'}];state.keyword='Alpha';state.quick='deployed';expect(state.filteredGroups).toEqual([]);state.page=4;state.quick='mine';await nextTick();expect(state.page).toBe(1);expect(state.filteredGroups).toHaveLength(1);state.quick='pending';expect(state.filteredGroups).toHaveLength(1);store.customerId='d';expect(state.filteredGroups).toEqual([]);app.unmount()
 })
 it('甘特未闭环与本人执行筛选不重新纳入暂停项目',async()=>{
  const {state,app}=mount(TimelinePanel);await flush();state.rows=[{id:'a',project_id:'p',title:'本人任务',status:'todo',assignee_id:'u',due_date:'2000-01-01'},{id:'b',project_id:'p',title:'完成',status:'accepted',assignee_id:'u',due_date:'2000-01-01'},{id:'c',project_id:'q',title:'暂停项目',status:'todo',assignee_id:'u',due_date:'2000-01-01'}];state.quick='overdue';expect(state.filteredRows.map((r:any)=>r.id)).toEqual(['a']);state.keyword='完成';expect(state.filteredRows).toEqual([]);state.quick='all';expect(state.filteredRows.map((r:any)=>r.id)).toEqual(['b']);app.unmount()
 })
 it('MCP快捷计数与列表先按本人隔离，通知正文不进入搜索',async()=>{
  const {state,app}=mount(SettingsPanel,{},'member');await flush();state.credentials=[{id:'a',name:'本人永久',user_id:'u',active:true,permanent:true,expires_at:null},{id:'b',name:'已吊销',user_id:'u',active:false},{id:'foreign',name:'他人永久',user_id:'v',active:true,permanent:true}];state.credentialQuick='permanent';expect(state.credentialRows.map((r:any)=>r.id)).toEqual(['a']);expect(state.credentialQuickOptions[0].count).toBe(1);state.notifications=[{id:'n',status:'failed',subject:'失败提醒',body:'私有正文'},{id:'s',status:'sent',subject:'成功提醒'}];state.notificationQuick='attention';expect(state.notificationRows.map((r:any)=>r.id)).toEqual(['n']);state.notificationKeyword='私有正文';expect(state.notificationRows).toEqual([]);app.unmount()
 })
 it('个人目录待配置/客户覆盖筛选只展示个人已加载数据',async()=>{
  const {state,app}=mount(WorkspaceSettings);await flush()
  state.rows=[{id:'default',project_id:'p',customer_id:null,local_directory:'/work/Alpha'},{id:'customer',project_id:'p',customer_id:'c',local_directory:'/work/Client'}]
  expect(state.directoryRows.map((r:any)=>r.project_id)).toEqual(['p','p','q'])
  state.directoryQuick='missing'
  expect(state.directoryRows.map((r:any)=>r.project_id)).toEqual(['q'])
  state.edit(state.directoryRows[0])
  expect(state.editing).toBe('')
  expect(state.form.project_id).toBe('q')
  state.close()
  state.directoryQuick='customer'
  expect(state.directoryRows.map((r:any)=>r.id)).toEqual(['customer'])
  state.edit(state.directoryRows[0])
  expect(state.editing).toBe('customer')
  expect(state.form).toMatchObject({project_id:'p',customer_id:'c',local_directory:'/work/Client'})
  state.close()
  state.directoryKeyword='Alpha';expect(state.directoryRows).toHaveLength(1)
  state.directoryQuick='default';expect(state.directoryKeyword).toBe('Alpha')
  expect(state.directoryRows.map((r:any)=>r.id)).toEqual(['default'])
  state.rows=state.rows.slice(1)
  state.directoryQuick='missing';state.directoryKeyword=''
  expect(state.directoryRows.map((r:any)=>r.project_id)).toEqual(['q'])
  app.unmount()
 })
 it('个人周报快捷周期保持一周维度，订阅状态独立筛选',async()=>{
  const panel=mount(ReportsPanel);await flush()
  const current=panel.state.date
  panel.state.shiftPeriod(-1)
  expect(Date.parse(current)-Date.parse(panel.state.date)).toBe(7*86400000)
  panel.state.shiftPeriod(1);expect(panel.state.date).toBe(current);panel.app.unmount()
  const {state,app}=mount(PersonalReports);await flush();state.rows=[{id:'a',enabled:true,team_id:'t',subject_user_ids:['u']},{id:'b',enabled:false,team_id:'t',subject_user_ids:['v']}];state.subscriptionQuick='paused';expect(state.subscriptionRows.map((r:any)=>r.id)).toEqual(['b']);state.subscriptionKeyword='本人';expect(state.subscriptionRows).toEqual([]);app.unmount()
 })
 it('导入快捷状态与关键词组合，不触发确认导入',async()=>{
  const {state,app}=mount(ImportsPanel);await flush();state.batches=[{id:'p',status:'preview',source_name:'需求.xlsx'},{id:'a',status:'applied',source_name:'完成.xlsx'}];vi.mocked(fetch).mockClear();state.quick='pending';expect(state.batchRows.map((r:any)=>r.id)).toEqual(['p']);state.keyword='完成';expect(state.batchRows).toEqual([]);expect(fetch).not.toHaveBeenCalled();app.unmount()
 })
})

describe('全局表单和行内状态保护',()=>{
 it('成员行内维护只发送一个字段，403保留旧值，非管理员不能调用',async()=>{
  const {state,store,app}=mount(OrganizationPanel);await flush();vi.mocked(fetch).mockClear();vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({message:'无管理权限'}),{status:403}));await state.updateUserFlag(store.users[0],'available',false);expect(JSON.parse(String(vi.mocked(fetch).mock.calls[0]![1]!.body))).toEqual({available:false});expect(store.users[0]!.available).toBe(true);expect(state.updatingUser).toBe('');store.user!.role='member';vi.mocked(fetch).mockClear();await state.updateUserFlag(store.users[0],'active',false);expect(fetch).not.toHaveBeenCalled();app.unmount()
 })
 it('账号、成员、凭证表单拦截空必填且保存期间不重复提交',async()=>{
  const account=mount(AccountPanel);await flush();vi.mocked(fetch).mockClear();account.state.email='bad';await account.state.request();account.state.token=' ';await account.state.confirm();account.state.password={current:'',next:'short',confirm:'short'};await account.state.changePassword();expect(fetch).not.toHaveBeenCalled();account.app.unmount()
  const settings=mount(SettingsPanel);await flush();vi.mocked(fetch).mockClear();settings.state.openCredential();await settings.state.saveCredential();expect(fetch).not.toHaveBeenCalled();settings.state.saving=true;await settings.state.saveCredential();expect(fetch).not.toHaveBeenCalled();settings.app.unmount()
  const organization=mount(OrganizationPanel);await flush();organization.state.open('projects');organization.state.form.name=' ';vi.mocked(fetch).mockClear();await organization.state.save();expect(fetch).not.toHaveBeenCalled();expect(ElMessage.warning).toHaveBeenCalled();organization.app.unmount()
 })
})


describe('发信路由原子保存与异步保护',()=>{
 it('弹窗在忙时锁定表单、取消、右上角、遮罩和ESC入口',()=>{
  const source=readFileSync(new URL('../src/components/SettingsPanel.vue',import.meta.url),'utf8');const dialog=source.slice(source.indexOf('<el-dialog class="compact-editor-dialog" align-center :model-value="!!routing"'),source.indexOf('</el-dialog>',source.indexOf(':model-value="!!routing"')));
  for(const guard of [':close-on-click-modal="false"',':close-on-press-escape="!saving"',':show-close="!saving"',':before-close="beforeCloseRoute"',':disabled="saving" @submit.prevent="saveRoute"',':disabled="saving" @click="closeRoute"'])expect(dialog).toContain(guard)
 })
 it('延迟响应期间禁止关闭、改账号和重复保存，使用捕获的账号与两个选择一次PATCH',async()=>{
  const {state,app}=mount(SettingsPanel);await flush();state.openRoute({id:'mail-a',email:'a@test'});state.routeForm.team_id='t';state.routeForm.project_id='p';vi.mocked(fetch).mockClear()
  let complete!:(response:Response)=>void;vi.mocked(fetch).mockImplementationOnce(()=>new Promise(resolve=>{complete=resolve}))
  const pending=state.saveRoute();await flush();expect(state.saving).toBe(true);const done=vi.fn();state.beforeCloseRoute(done);expect(done).not.toHaveBeenCalled();state.closeRoute();state.openRoute({id:'mail-b',email:'b@test'});expect(state.routing.id).toBe('mail-a')
  state.routeForm.team_id='other';state.routeForm.project_id='q';await state.saveRoute();expect(fetch).toHaveBeenCalledTimes(1)
  const [url,options]=vi.mocked(fetch).mock.calls[0]!;expect(url).toBe('/api/v1/mail-accounts/mail-a');expect(JSON.parse(String(options!.body))).toEqual({set_default_team_id:'t',project_id:'p'})
  complete(new Response('{}'));await pending;expect(fetch).toHaveBeenCalledTimes(1);expect(state.saving).toBe(false);expect(ElMessage.success).toHaveBeenCalledWith(expect.stringContaining('团队与项目路由'));app.unmount()
 })
 it('原子PATCH被拒绝时保留两项选择及弹窗，不误报部分成功',async()=>{
  const {state,app}=mount(SettingsPanel);await flush();state.openRoute({id:'mail-a'});state.routeForm.team_id='t';state.routeForm.project_id='p';vi.mocked(fetch).mockClear();vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({message:'无权设置项目发件账号'}),{status:403}))
  await state.saveRoute();expect(fetch).toHaveBeenCalledTimes(1);expect(state.routing.id).toBe('mail-a');expect(state.routeForm).toMatchObject({team_id:'t',project_id:'p'});expect(state.routeError).toContain('均未保存');expect(ElMessage.success).not.toHaveBeenCalled();app.unmount()
 })
 it('网络结果不确定时保留输入并要求核对，不谎称整体未保存',async()=>{
  const {state,app}=mount(SettingsPanel);await flush();state.openRoute({id:'mail-a'});state.routeForm.team_id='t';state.routeForm.project_id='p';vi.mocked(fetch).mockRejectedValueOnce(new TypeError('offline'))
  await state.saveRoute();expect(state.routeError).toContain('结果未确认');expect(state.routeError).not.toContain('均未保存');expect(state.routing.id).toBe('mail-a');expect(state.routeForm.project_id).toBe('p');app.unmount()
 })
 it('保存成功后刷新失败只提示列表未更新，不把已提交路由说成保存失败',async()=>{
  const {state,store,app}=mount(SettingsPanel);await flush();state.openRoute({id:'mail-a'});state.routeForm.team_id='t';vi.mocked(store.refresh).mockRejectedValueOnce(new Error('refresh unavailable'));vi.mocked(fetch).mockResolvedValueOnce(new Response('{}'))
  await state.saveRoute();expect(state.routing).toBe(null);expect(ElMessage.success).toHaveBeenCalledWith(expect.stringContaining('团队路由'));expect(ElMessage.warning).toHaveBeenCalledWith(expect.stringContaining('路由已保存'));expect(ElMessage.error).not.toHaveBeenCalled();app.unmount()
 })
})
