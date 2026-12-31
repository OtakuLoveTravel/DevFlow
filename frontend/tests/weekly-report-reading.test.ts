import {describe,it,expect,vi} from 'vitest'
import {readFileSync} from 'node:fs'
import {createRenderer,h,ssrContextKey,nextTick} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import WeeklyReportContent from '../src/components/WeeklyReportContent.vue'
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn(),info:vi.fn()}}))
type Node={children:Node[];parent?:Node;text?:string}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:text=>({children:[],text}),createComment:()=>({children:[]}),setText:(n,t)=>{n.text=t},setElementText:(n,t)=>{n.text=t},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
function mount(report:any,personal=false){const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'u',name:'甲',role:'manager'};store.projects=[{id:'p',name:'项目甲'},{id:'q',name:'项目乙'}];store.users=[{id:'u',name:'张三'}];const app=renderer.createApp({...WeeklyReportContent,render:()=>h('div')},{report,personal});app.provide(ssrContextKey,{modules:new Set()});app.use(pinia);app.mount({children:[]});return{state:(app as any)._instance.setupState,app}}
const source=()=>({subject_user_id:'u',week_start:'2026-12-07',totals:{planning_basis:'person_planned_date_union_v1'},weekly_totals:{total:3,completed:1,actual_minutes:480,completion_efficiency:50,completed_actual_minutes:480,blocked:1},task_details:[{id:'a',project_id:'p',status:'accepted',progress:100,title:'本周交付',completed_this_week:true,period_planned_minutes:120,estimated_minutes:9999},{id:'b',project_id:'p',status:'in_progress',progress:50,title:'接口联调',blocked_reason:'等待确认'},{id:'c',project_id:'q',status:'todo',progress:0,title:'下周接续'},{id:'paused',project_id:'q',status:'paused',progress:100},{id:'cancelled',project_id:'q',status:'cancelled',progress:100}],member_analysis:[{user_id:'u',name:'张三'}],planned_entries:[{task_id:'a',user_id:'u',work_date:'2026-12-07',minutes:120},{task_id:'a',user_id:'v',work_date:'2026-12-07',minutes:240}]})
describe('周报直接阅读与个人团队分流',()=>{
 it('F07 主办、参与和仅代录分别下钻，不混入补录、未完成或其他成员',()=>{
  const {state,app}=mount(source(),true),open=vi.fn()
  state.details={open}
  const row={user_id:'u',task_details:[
   {id:'a',assignee_id:'u',completed_this_week:true},{id:'b',assignee_id:'v',completed_this_week:true},
   {id:'c',assignee_id:'u',completed_this_week:true,recorded_by_self:true},{id:'d',assignee_id:'u'}
  ],recorded_tasks:[{id:'e'}]}
  for(const role of state.contributions)state.drillRole(row,role.key,role.label)
  expect(open.mock.calls.map((args:any[])=>args[1].map((r:any)=>r.id))).toEqual([['a'],['b'],['e']])
  app.unmount()
 })
 it('报告正文、任务说明和来源不再以折叠控件隐藏',()=>{
  for(const file of ['WeeklyReportContent.vue','ReportsPanel.vue','PersonalReports.vue']){
   const text=readFileSync(new URL('../src/components/'+file,import.meta.url),'utf8')
   expect(text).not.toMatch(/<details\b|<summary\b|type="expand"/)
  }
 })
 it('个人显示任务数、完成数、完成率和受阻数，不重复显示仅有本人的成员分析表',()=>{const {state,app}=mount(source(),true);expect(state.displayMetrics.map((m:any)=>m.key)).toEqual(['total','completed','completion_rate','blocked']);expect(state.showMemberAnalysis).toBe(false);app.unmount()})
 it('团队保留完整指标和授权成员分析，不从组织名单补造成员',()=>{const {state,app}=mount({...source(),member_analysis:[]});expect(state.displayMetrics).toHaveLength(4);expect(state.showMemberAnalysis).toBe(true);expect(state.members).toEqual([]);app.unmount()})
 it('总进度及项目进度只使用报告内活动任务，筛选明细不重算整份进度',async()=>{const {state,app}=mount(source());expect(state.overallProgress).toMatchObject({total:3,completed:1,unfinished:2,progress:50});expect(state.projectProgress.map((r:any)=>[r.project_id,r.total,r.progress])).toEqual([['p',2,75],['q',1,0]]);state.projectKeyword='项目乙';await nextTick();expect(state.projectRows).toHaveLength(1);expect(state.overallProgress.total).toBe(3);const open=vi.fn();state.details={open};state.progressDrill('completed');expect(open.mock.calls.at(-1)![1].map((r:any)=>r.id)).toEqual(['a']);app.unmount()})
 it('无任务成员下钻不回退到其他成员或任务负责人的数据',()=>{
  const {state,app}=mount(source()),open=vi.fn()
  state.details={open}
  state.drill('total',{user_id:'missing'})
  expect(open.mock.calls[0][1]).toEqual([])
  state.drill('blocked')
  expect(open.mock.calls[1][1].map((r:any)=>r.id)).toEqual(['b'])
  app.unmount()
 })
})
