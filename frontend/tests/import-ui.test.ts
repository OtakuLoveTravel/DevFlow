import {describe,expect,it,vi} from 'vitest'
import {createSSRApp,h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import {createMemoryHistory,createRouter} from 'vue-router'
import ElementPlus,{ID_INJECTION_KEY,ZINDEX_INJECTION_KEY} from 'element-plus'
import App from '../src/App.vue'
import TaskForm from '../src/components/TaskForm.vue'
import AssistantPanel from '../src/components/AssistantPanel.vue'
import ReportsPanel from '../src/components/ReportsPanel.vue'
import AccountPanel from '../src/components/AccountPanel.vue'
import ImportsPanel from '../src/components/ImportsPanel.vue'
import CustomersPanel from '../src/components/CustomersPanel.vue'
import SettingsPanel from '../src/components/SettingsPanel.vue'
import DocumentsPanel from '../src/components/DocumentsPanel.vue'
import PersonalReports from '../src/components/PersonalReports.vue'
import DeploymentsPanel from '../src/components/DeploymentsPanel.vue'
import WorkspaceSettings from '../src/components/WorkspaceSettings.vue'
import {useWorkspace} from '../src/stores/workspace'
async function render(component:any,user:Record<string,any>,props={},projects:any[]=[]){
 const pinia=createPinia(),store=useWorkspace(pinia);store.user=user;store.ready=true;store.projects=projects
 const router=createRouter({history:createMemoryHistory(),routes:[{path:'/:pathMatch(.*)*',component:{render:()=>h('div')}}]});await router.push('/');await router.isReady()
 const app=createSSRApp(component,props);app.use(pinia);app.use(router);app.use(ElementPlus);app.provide(ID_INJECTION_KEY,{prefix:1024,current:0});app.provide(ZINDEX_INJECTION_KEY,{current:0})
 return renderToString(app)
}
describe('导入用户界面',()=>{
 it('新建先填任务主信息，附件限制按需展开',async()=>{
  const html=await render(TaskForm,{id:'u',name:'成员',role:'member'},{},[{id:'p'}])
  expect(html.indexOf('引用 GitHub Issue')).toBeGreaterThan(html.indexOf('完成要求'))
  expect(html).toMatch(/<summary[^>]*>附件要求<\/summary>/)
  expect(html).not.toContain('常规任务不会自动交给AI')
  expect(html.match(/明确工作范围/g)).toHaveLength(1)
 })
 it('未加入项目时直接说明如何开通，不让成员先填一份无法保存的表单',async()=>{
  const html=await render(TaskForm,{id:'u',name:'成员',role:'member'})
  expect(html).toContain('联系项目负责人')
  expect(html).not.toMatch(/执行人（可多选）|任务标题|保存草稿|选择附件|引用 GitHub/)
 })
 it('无客户可选时说明联系管理员，保留内部 Issue 路径',async()=>{
  const html=await render(TaskForm,{id:'u',role:'member'},{},[{id:'p',name:'项目'}])
  expect(html).toContain('暂无可选客户，请联系管理员添加。')
  expect(html).toContain('引用 GitHub Issue')
 })
 it('仅管理员看到模型配置表单，普通成员只能查可用模型',async()=>{
  for(const role of ['member','manager','admin']){
   const html=await render(SettingsPanel,{id:'u',name:'同事',role},{initialTab:'models'})
   if(role==='admin')expect(html).toContain('保存配置')
   else{
    expect(html).toContain('可用模型')
    expect(html).not.toContain('最大并发')
    expect(html).not.toContain('供应商域名允许名单')
   }
  }
 })
 it('助手没有可用模型时可直接手工建单，不显示欢迎宣传和空历史侧栏',async()=>{
  const html=await render(AssistantPanel,{id:'u',role:'member'},{},[{id:'p',name:'项目'}])
  expect(html).not.toContain('把想法整理成清晰的工作')
  expect(html).not.toContain('conversation-sidebar')
  expect(html).toContain('手工新建任务')
  expect(html).toContain('补录已完成')
 })
 it('新建任务精简常用字段全部展开，无标签页或更多设置',async()=>{const html=await render(TaskForm,{id:'u',name:'成员',role:'manager'},{},[{id:'p'}]);for(const label of ['任务标题','所属项目','所属客户','执行人','任务负责人','截止时间','工作说明','完成要求'])expect(html).toContain(label);for(const unused of ['role="tablist"','更多设置','预计开始','预计完成','预计工时','里程碑','应用字段模板','推荐执行人','依赖任务'])expect(html).not.toContain(unused);expect(html).toContain('任务附件');expect(html).toContain('选择附件');expect(html).toContain('粘贴截图或文件');expect(html).toContain('multiple');expect(html).toContain('simple-task-form');expect(html).toContain('compact-form-footer')})
 it('已登录通过顶部助手入口打开对话，不遮挡分页或显示重复菜单',async()=>{const html=await render(App,{id:'u',name:'测试成员',role:'member'});expect(html).toContain('打开任务助手');expect(html).toMatch(/<header[^>]*>(?:(?!<\/header>)[\s\S])*aria-label="打开任务助手"/);expect(html).not.toContain('assistant-launcher');expect(html).toMatch(/aria-label="任务助手"[^>]*style="display:flex;/);expect(html).not.toContain('el-drawer');expect(html).not.toContain('to="/assistant"');expect(html).not.toContain('Agent 助手</span>')})
 it('周期分析首屏加载显示骨架，不将初始空对象当成0统计',async()=>{const html=await render(ReportsPanel,{id:'u',name:'测试成员',role:'member'});expect(html).toContain('el-skeleton');expect(html).not.toContain('任务总计（含草稿取消）');expect(html).not.toContain('0 h')})
 it('首次改密阻挡导航和任务组件，仅提供密码修改和退出',async()=>{
  const html=await render(App,{id:'u',name:'测试成员',username:'测试成员',email:null,must_change_password:true})
  expect(html).toContain('首次登录，请修改临时密码');expect(html).toContain('当前临时密码');expect(html).not.toContain('app-shell');expect(html).not.toContain('assistant-launcher');expect(html).not.toContain('任务中心</span>')
 })
 it('无邮箱账号展示未绑定和本人绑定操作，不造邮箱',async()=>{
  const html=await render(AccountPanel,{id:'u',name:'测试成员',username:'测试成员',email:null})
  expect(html.match(/class="binding-row"/g)).toHaveLength(2);expect(html).toContain('未绑定');expect(html).toContain('申请绑定验证码');expect(html).toContain('确认绑定');expect(html).not.toContain('example.local')
 })
 it('已验证邮箱和修改密码按需展开，不重复显示账号标题',async()=>{
  const html=await render(AccountPanel,{id:'u',name:'成员',email:'verified@example.test',email_verified:true})
  expect(html).toContain('更换邮箱')
  expect(html).not.toContain('我的账号')
  expect(html.match(/<details[ >]/g)).toHaveLength(2)
  expect(html).not.toMatch(/<details[^>]* open/)
 })
 it('空文档、实施和凭证页不显示空表、空筛选和无用翻页',async()=>{
  vi.stubGlobal('window',{location:{origin:'https://example.test'}})
  try{for(const [component,props] of [[DocumentsPanel,{}],[DeploymentsPanel,{}],[SettingsPanel,{initialTab:'mcp'}]] as const){
   const html=await render(component,{id:'u',name:'成员',role:'member'},props)
   expect(html).not.toContain('class="el-table ')
   expect(html).not.toContain('class="el-pagination')
   expect(html).not.toContain('class="quick-filters')
   if(component===SettingsPanel){
    expect(html).toContain('创建凭证')
    expect(html).toContain('手动接入 MCP')
    expect(html).not.toContain('在线 MCP')
    expect(html).not.toContain('搜索凭证、成员、项目或权限')
   }
  }}finally{vi.unstubAllGlobals()}
 })
 it('个人邮箱未验证时只出现一个绑定入口，无禁用的订阅周期按钮',async()=>{
  const html=await render(PersonalReports,{id:'u',role:'member',email_verified:false})
  expect(html).toContain('绑定并验证邮箱')
  expect(html).not.toContain('class="subscribe-actions"')
  expect(html).not.toContain('完成邮箱验证后即可选择')
 })
 it('导入入口明确先预览，不提供清空数据按钮',async()=>{
  const html=await render(ImportsPanel,{id:'admin',role:'admin'})
  expect(html).toContain('上传 Excel 并预览');expect(html).toContain('尚无导入批次');expect(html).not.toContain('清空')
 })
 it('客户和分支默认仅显示列表与新增按钮，关闭状态不展示行内编辑框',async()=>{
  const html=await render(CustomersPanel,{id:'admin',role:'admin'})
  expect(html).toContain('新增客户');expect(html).toContain('新增项目客户分支');expect(html).not.toContain('<form');expect(html).not.toContain('placeholder="例如 customer/main"')
 })
 it('本人目录默认仅显示列表与新增按钮，关闭状态不展示行内编辑框',async()=>{
  const html=await render(WorkspaceSettings,{id:'admin',role:'admin'})
  expect(html).not.toContain('已保存目录及客户覆盖')
  expect(html).not.toContain('el-pagination')
  expect(html).toContain('新增本人目录');expect(html).not.toContain('placeholder="例如 /Users/you/work/project"');expect(html).not.toContain('<form')
 })

})

it('任务助手同时展示可搜索的项目、客户和主责团队选择',async()=>{const html=await render(AssistantPanel,{id:'u',name:'测试成员',role:'member'});for(const label of ['会话所属项目','会话所属客户','会话主责团队'])expect(html).toContain(label);expect(html).toContain('未指定客户')})
