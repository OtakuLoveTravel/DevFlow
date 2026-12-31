import {afterEach,describe,it,expect,vi} from 'vitest'
import {createRenderer,h,ssrContextKey} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import ReportAnalysis from '../src/components/ReportAnalysis.vue'
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn(),info:vi.fn()}}))
type Node={children:Node[];parent?:Node;text?:string}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:text=>({children:[],text}),createComment:()=>({children:[]}),setText:(n,t)=>{n.text=t},setElementText:(n,t)=>{n.text=t},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
afterEach(()=>vi.unstubAllGlobals())
describe('分析报告按任务钻取',()=>{
 it('按授权任务筛选成员和项目，成员明细与主执行人统计一致',()=>{
  vi.stubGlobal('fetch',vi.fn(async()=>new Response('{}')))
  const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'u',name:'甲',role:'manager'};store.projects=[];store.teams=[]
  const app=renderer.createApp({...ReportAnalysis,render:()=>h('div')});app.use(pinia);app.provide(ssrContextKey,{modules:new Set()});app.directive('loading',{});app.mount({children:[]});const state=(app as any)._instance.setupState,open=vi.fn();state.details={open};
  state.summary={tasks:[
   {id:'t1',project_id:'p',assignee_id:'u',status:'in_progress'},
   {id:'t2',project_id:'p',assignee_id:'other',status:'todo'},
   {id:'t3',project_id:'q',assignee_id:'other',status:'draft'}
  ]}
  state.drill('effective','有效任务',{user_id:'u'},'member')
  expect(open.mock.calls[0][1].map((r:any)=>r.id)).toEqual(['t1'])
  state.drill('effective','有效任务',{project_id:'p'},'project')
  expect(open.mock.calls[1][1].map((r:any)=>r.id)).toEqual(['t1','t2'])
  state.summary={closure:{task_ids:{overdue_open:['t1']}},tasks:[
   {id:'t1',status:'todo',due_date:'2020-W53-4'},{id:'t2',status:'todo',due_date:'2020-02-30'}
  ]}
  state.drill('overdue','逾期')
  expect(open.mock.calls[2][1].map((r:any)=>r.id)).toEqual(['t1'])
  app.unmount()
 })
})
