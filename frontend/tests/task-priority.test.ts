import {describe, expect, it, vi} from 'vitest'
import {createSSRApp, h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import ElementPlus, {ID_INJECTION_KEY, ZINDEX_INJECTION_KEY} from 'element-plus'
import {priorities} from '../src/domain'
import {riskOrder} from '../src/workbench'
import {useWorkspace} from '../src/stores/workspace'
import PriorityBadge from '../src/components/PriorityBadge.vue'
import TasksPanel from '../src/components/TasksPanel.vue'
import RoleWorkbench from '../src/components/RoleWorkbench.vue'
import TaskContentForm from '../src/components/TaskContentForm.vue'
import TaskForm from '../src/components/TaskForm.vue'

vi.mock('vue-router',()=>({useRoute:()=>({params:{}}),useRouter:()=>({push:vi.fn()})}))
const levels=['urgent','high','normal','low']
const tasks=levels.map((priority,i)=>({
 id:String(i),title:'交付项'+i,project_id:'p',status:'todo',assignee_id:'u',
 type:'development',priority,due_date:'2035-03-01',progress:0,allowed_actions:[]
}))
async function render(component:any,props:Record<string,unknown>){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'u',name:'成员',role:'member'}
 store.projects=[{id:'p',name:'示例项目'}]
 store.teams=[{id:'t',name:'研发'}]
 store.users=[store.user]
 const app=createSSRApp(component,props)
 app.use(pinia).use(ElementPlus)
 app.component('RouterLink',{render:()=>h('a')})
 app.provide(ID_INJECTION_KEY,{prefix:321,current:0})
 app.provide(ZINDEX_INJECTION_KEY,{current:0})
 return renderToString(app)
}

describe('任务优先级',()=>{
 it.each(levels)('%s 显示枚举中文与对应数量的实心刻度',async priority=>{
  const html=await renderToString(h(PriorityBadge,{priority}))
  expect(html).toContain('data-priority="'+priority+'"')
  expect(html).toContain('aria-label="优先级 '+priorities[priority]+'"')
  expect(html).toContain(priorities[priority])
  expect(html.match(/fill-opacity="1"/g)).toHaveLength(4-levels.indexOf(priority))
 })
 it('未知或缺失的值不冒充已知优先级',async()=>{
  for(const priority of [undefined,null,'invalid','constructor']){
   const html=await renderToString(h(PriorityBadge,{priority}))
   expect(html).toContain('未设置')
   expect(html).not.toContain('fill-opacity="1"')
  }
 })
 it.each([true,false])('任务中心与我的任务的移动卡片均呈现四个优先级，mine=%s',async mine=>{
  const panel={...TasksPanel,setup(props:any,ctx:any){
   const state=(TasksPanel as any).setup(props,ctx)
   state.loading.value=false
   state.rows.value=tasks
   return state
  }}
  const html=await render(panel,{mine,createKey:0})
  const mobile=html.split('mobile-tasks')[1]!.split('desktop-tasks')[0]!
  for(const priority of levels)expect(mobile).toContain('data-priority="'+priority+'"')
 })
 it('工作总览显示所有级别，不改变优先级与风险的顺序',async()=>{
  const html=await render(RoleWorkbench,{tasks:[...tasks].reverse(),asOf:new Date('2030-01-01T02:00:00Z'),loading:false})
  const list=[...html.matchAll(/data-priority="(\w+)"/g)].map(m=>m[1])
  expect(list).toEqual(levels)
  const overdue={...tasks[3]!,id:'expired',due_date:'2029-12-01'}
  expect(riskOrder([...tasks,overdue],'2030-01-01')[0]).toBe(overdue)
 })
 it('新建默认中，编辑保留已有高优先级',async()=>{
  const create=await render(TaskForm,{})
  const edit=await render(TaskContentForm,{initial:tasks[1]})
  expect(create).toContain('data-priority="normal"')
  expect(edit).toContain('data-priority="high"')
 })
})
