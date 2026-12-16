import {describe,it,expect} from 'vitest'
import {createSSRApp,h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import {createMemoryHistory,createRouter} from 'vue-router'
import ElementPlus,{ID_INJECTION_KEY,ZINDEX_INJECTION_KEY} from 'element-plus'
import {useWorkspace} from '../src/stores/workspace'
import ReportsPanel from '../src/components/ReportsPanel.vue'
import PersonalReports from '../src/components/PersonalReports.vue'

async function render(component:any,role='member',props={},verified=true){
 const pinia=createPinia(), store=useWorkspace(pinia)
 store.user={id:'u',name:'王宇',role,email:'me@example.org',email_verified:verified}
 store.teams=[{id:'team',name:'研发',manager_id:'v',members:[{user_id:'u',role:'member'},{user_id:'v',role:'manager'}]}]
 store.users=[store.user,{id:'v',name:'李明'}]
 const router=createRouter({history:createMemoryHistory(),routes:[{path:'/:pathMatch(.*)*',component:{render:()=>h('div')}}]})
 await router.push('/')
 const app=createSSRApp(component,props)
 app.use(pinia);app.use(router);app.use(ElementPlus);app.provide(ID_INJECTION_KEY,{prefix:1024,current:0});app.provide(ZINDEX_INJECTION_KEY,{current:0})
 return renderToString(app)
}
describe('报告阅读与范围',()=>{
 it('周月报共用一个日期定位器，成员不显示团队报告或代选成员',async()=>{
  const html=await render(ReportsPanel)
  for(const label of ['个人报告','工作记录','周报','月报','日报','周期分析','邮件订阅','导出 Word'])expect(html).toContain(label)
  expect(html).not.toContain('团队报告')
  expect(html).not.toContain('报告成员')
  expect(html.match(/el-date-editor--week\b/g)).toHaveLength(1)
  expect(html).not.toContain('el-date-editor--date')
  expect(html).toContain('周一至周日')
  expect(html).not.toContain('任务总计（含草稿取消）')
 })
 it('管理角色不能查看未负责团队的团队报告，有权限才显示入口',async()=>{
  expect(await render(ReportsPanel,'manager')).not.toContain('团队报告')
  expect(await render(ReportsPanel,'admin')).toContain('团队报告')
 })
 it('未验证邮箱直接引导到本人账号，界面不接受任意收件地址',async()=>{
  const html=await render(PersonalReports,'member',{},false)
  expect(html).toContain('/settings?tab=account')
  expect(html).toContain('验证邮箱')
  expect(html).not.toContain('主管收件邮箱')
 })
 it('Word 风正文先总结，完成项按项目分节，原因和计划直接可见',async()=>{
  const stage={summary:'本期验收订单导出，退款接口尚待确认。',totals:{total:2,completed:1,unfinished:1,progress:50},
   sections:{
    completed:[{project_id:'p',project_name:'订单系统',points:['验收通过并交付。'],task_ids:['a']}],
    unfinished:[{project_id:'q',project_name:'售后中心',points:['退款审核已推进至 60%，接口字段待确认。'],task_ids:['b']}],
    next_plan:[{project_id:'q',project_name:'售后中心',points:['继续推进退款审核。'],task_ids:['b']}]
   },completed:[],unfinished:[],next_plan:[]}
  const {default:ReportPaper}=await import('../src/components/ReportPaper.vue')
  const report={stage,subject_user_name:'王宇',team_name:'研发',report_type:'personal',cadence:'monthly',start:'2024-02-01',end:'2024-03-01',cutoff:'2024-03-01T10:00:00+08:00'}
  const text=(await render(ReportPaper,'member',{report})).replace(/<[^>]*>/g,'').replace(/\s/g,'')
  expect(text).toContain('王宇的月报')
  expect(text).toContain('2月29日')
  expect(text).toMatch(/本期验收订单导出.*本月完成工作.*一、订单系统.*验收通过并交付。.*未完成工作与原因.*60%，接口字段待确认。.*下月工作计划.*售后中心.*继续推进退款审核。/)
  expect(text).not.toContain('本周')
  expect(text).toContain('完成率50%')
 })
})

it('switches report controls and dates without translating user content',async()=>{
 const {locale}=await import('../src/i18n')
 const {periodLabel,cadenceNames}=await import('../src/reportCenter')
 const previous=locale.value
 try{
  locale.value='en-US'
  const html=await render(ReportsPanel)
  expect(html).toContain('Personal report')
  expect(html).not.toContain('Team report')
  expect(html).toContain('Export Word')
  expect(cadenceNames.weekly).toBe('Weekly report')
  expect(periodLabel('2024-02-01','2024-03-01')).toContain('Feb 29')
  const {default:ReportPaper}=await import('../src/components/ReportPaper.vue')
  const report={stage:{summary:'本周完成工作',sections:{},totals:{}},subject_user_name:'王宇',report_type:'personal',cadence:'monthly',start:'2024-02-01',end:'2024-03-01'}
  const paper=await render(ReportPaper,'member',{report})
  expect(paper).toContain('王宇')
  expect(paper).toContain('本周完成工作')
  locale.value='zh-CN'
  expect(cadenceNames.weekly).toBe('周报')
 }finally{locale.value=previous}
})
