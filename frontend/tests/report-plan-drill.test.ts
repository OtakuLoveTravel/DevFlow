import {afterEach,describe,it,expect,vi} from 'vitest'
import {createRenderer,h,ssrContextKey} from 'vue'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import ReportAnalysis from '../src/components/ReportAnalysis.vue'
vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn(),warning:vi.fn(),info:vi.fn()}}))
type Node={children:Node[];parent?:Node;text?:string}
const renderer=createRenderer<Node,Node>({createElement:()=>({children:[]}),createText:text=>({children:[],text}),createComment:()=>({children:[]}),setText:(n,t)=>{n.text=t},setElementText:(n,t)=>{n.text=t},parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p;p.children.push(n)},remove:()=>{},patchProp:()=>{}})
afterEach(()=>vi.unstubAllGlobals())
describe('分析报告预计投入钻取',()=>{
 it('按授权计划记录筛成员和项目，不累加原始估时且不改变总指标',()=>{
  vi.stubGlobal('fetch',vi.fn(async()=>new Response('{}')))
  const pinia=createPinia(),store=useWorkspace(pinia);store.user={id:'u',name:'甲',role:'manager'};store.projects=[];store.teams=[]
  const app=renderer.createApp({...ReportAnalysis,render:()=>h('div')});app.use(pinia);app.provide(ssrContextKey,{modules:new Set()});app.directive('loading',{});app.mount({children:[]});const state=(app as any)._instance.setupState,open=vi.fn();state.details={open};state.summary={totals:{planning_basis:'person_planned_date_union_v1',planned_minutes:360},tasks:[{id:'a',project_id:'p',assignee_id:'u',estimated_minutes:9999},{id:'b',project_id:'q',assignee_id:'v'}],planned_entries:[{task_id:'a',user_id:'u',minutes:120},{task_id:'a',user_id:'v',minutes:120},{task_id:'b',user_id:'u',minutes:120}]}
  state.drill('planned','预计投入',{user_id:'u'},'member');expect(open.mock.calls.at(-1)![1].map((r:any)=>r.task_id)).toEqual(['a','b']);expect(open.mock.calls.at(-1)![3]).toBe('planned')
  state.drill('planned','预计投入',{project_id:'p'},'project');expect(open.mock.calls.at(-1)![1]).toHaveLength(2);expect(open.mock.calls.at(-1)![1].every((r:any)=>r.task_id==='a'&&r.source==='plan_derived')).toBe(true);expect(state.summary.totals.planned_minutes).toBe(360);app.unmount()
 })
})
