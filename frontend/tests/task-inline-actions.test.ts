import {describe,expect,it,vi} from 'vitest'
import {createSSRApp,h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import ElementPlus,{ID_INJECTION_KEY,ZINDEX_INJECTION_KEY} from 'element-plus'
import {useWorkspace} from '../src/stores/workspace'
import TasksPanel from '../src/components/TasksPanel.vue'

vi.mock('vue-router',()=>({useRoute:()=>({params:{}}),useRouter:()=>({push:vi.fn()})}))

const management=['cancel','pause','set_owners','reassign','reschedule','set_ai_execution','edit']
const running={
 id:'run',number:'T-1',title:'核对交付结果',project_id:'p',assignee_id:'u',type:'development',
 status:'in_progress',priority:'urgent',progress:42,allowed_actions:[...management,'progress','submit']
}
const buttons=(html:string)=>[...html.matchAll(/<button\b[^>]*>([\s\S]*?)<\/button>/g)]
 .map(m=>m[1]!.replace(/<[^>]*>/g,'').trim())

async function renderActions(row:Record<string,unknown>,mine=false,expanded=false){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'u',name:'测试成员',role:'member'}
 store.users=[store.user]
 const panel={...TasksPanel,setup(props:any,ctx:any){
  const state=(TasksPanel as any).setup(props,ctx)
  state.expandActions.value=expanded
  state.allColumns.value=expanded
  state.loading.value=false
  state.rows.value=[row]
  if(mine&&!['todo','in_progress','pending_review'].includes(String(row.status)))state.mineView.value='all'
  if(mine&&row.allowed_actions instanceof Array&&row.allowed_actions.includes('claim'))state.quickFilter.value='claimable'
  return state
 }}
 const app=createSSRApp(panel,{createKey:0,mine})
 app.use(pinia).use(ElementPlus)
 app.provide(ID_INJECTION_KEY,{prefix:321,current:0})
 app.provide(ZINDEX_INJECTION_KEY,{current:0})
 // Element Plus 在挂载后构建表格。服务端测试直接渲染两个真实列插槽与进度触发按钮。
 app.component('el-table',{setup(_, {slots}){return ()=>h('section',slots.default?.())}})
 app.component('el-table-column',{setup(_, {attrs,slots}){
  return ()=>['操作','AI自主执行'].includes(String(attrs.label))?slots.default?.({row}):null
 }})
 app.component('el-popover',{inheritAttrs:false,setup(_, {slots}){return ()=>slots.reference?.()}})
 const html=await renderToString(app)
 const card=html.split('mobile-tasks')[1]!.split('</article>')[0]!
 const table=html.split('desktop-tasks')[1]!.split('</section>')[0]!
 const mobile=buttons(card).filter(label=>label!==row.title&&label!=='详情')
 expect(buttons(card)).toContain('详情')
 expect(buttons(table)).toEqual(mobile)
 expect(mobile).not.toContain('更多')
 return {actions:mobile,table,card}
}

describe.each([false,true])('任务行操作 mine=%s',mine=>{
 it('兼容旧接口并让本人办理两个入口在桌面与手机都可见',async()=>{
  const row={...running,status:'todo',assignee_id:null,allowed_actions:['claim_start','submit_own','claim','set_ai_execution']}
  const {card,table}=await renderActions(row,mine)
  for(const fragment of [card,table]){
   const [primary,extra]=fragment.split('<details')
   expect(primary).toContain('我来做')
   expect(primary).toContain('我已做完')
   expect(extra).toContain('仅认领')
   expect(extra).toContain('交给 AI')
  }
 })
 it('常用操作直接可见，更多操作可展开，也可一次性平铺',async()=>{
  const direct=await renderActions(running,mine)
  const expanded=await renderActions(running,mine,true)
  for(const fragment of [direct.table,direct.card]){
   const [primary,extra]=fragment.split(/<details[^>]+class="row-disclosure"/)
   expect(primary).toContain('提交验收')
   expect(primary).toContain('更新进展')
   expect(primary).not.toContain('编辑')
   expect(extra).toContain('编辑')
   expect(primary).not.toContain('终止任务')
   expect(extra).toContain('更多操作')
   expect(extra).toContain('终止任务')
  }
  expect(expanded.actions).toEqual(direct.actions)
  for(const fragment of [expanded.table,expanded.card])expect(fragment).not.toContain('更多操作')
 })
 it('只剩可选 AI 授权的送验单以查看交付为主，保留更多操作中的授权入口',async()=>{
   const item=await renderActions({...running,status:'pending_review',allowed_actions:['set_ai_execution']},mine)
   for(const fragment of [item.table,item.card]){
     const [primary,extra]=fragment.split('<details')
     expect(primary).toContain('查看交付')
     expect(primary).not.toContain('交给 AI')
     expect(extra).toContain('交给 AI')
   }
 })
 it('待验收的退回与已验收的验收后退回均在折叠区外，按权限互斥',async()=>{
  for(const [status,action,label] of [['pending_review','reject','退回'],['accepted','return_accepted','验收后退回']]){
   const result=await renderActions({...running,status,allowed_actions:[...management,action]},mine)
   for(const fragment of [result.table,result.card]){
    const labels=buttons(fragment.split('<details')[0]!)
    expect(labels).toContain(label)
    expect(labels).not.toContain(label==='退回'?'验收后退回':'退回')
   }
  }
 })
 it('权限最多的工作项按固定顺序呈现九个入口，AI 确认不重复',async()=>{
  const {actions,table,card}=await renderActions(running,mine)
  expect(actions).toEqual(['提交验收','更新进展','编辑','交给 AI','调整截止','改派','负责人','暂停任务','终止任务'])
  expect(table).not.toContain('未确认')
  expect((await renderActions(running,mine,true)).table).toContain('本人办理')
  expect(card).toContain('data-priority="urgent"')
  for(const part of [card,table])expect(part).toMatch(/<button[^>]*el-button--danger[^>]*>[^]*?终止任务/)
 })
 it('待开始和待认领显示各自的入口，工时与测试记录留在详情',async()=>{
  const todo=await renderActions({...running,status:'todo',allowed_actions:[...management,'worklog','start','progress']},mine)
  expect(todo.actions).toEqual(['开始做','更新进展','编辑','交给 AI','调整截止','改派','负责人','暂停任务','终止任务'])
  const [common,tools]=todo.card.split('<details')
  expect(common).toContain('开始做')
  expect(common).not.toContain('更新进展')
  expect(tools).toContain('更新进展')
  const open=await renderActions({...running,status:'todo',assignee_id:null,allowed_actions:['claim']},mine)
  expect(open.actions).toEqual(['认领'])
 })
 it('待验收、受阻、已暂停与草稿不丢失专属动作',async()=>{
  const review=await renderActions({...running,status:'pending_review',ai_execution_confirmed:true,
   allowed_actions:[...management,'accept','reject']},mine)
  expect(review.actions).toEqual(['验收','退回','编辑','修改 AI','调整截止','改派','负责人','暂停任务','终止任务'])
  expect(review.table).toContain('已确认')
  const blocked=await renderActions({...running,blocked_reason:'待核对'},mine)
  expect(blocked.actions.slice(0,3)).toEqual(['处理阻塞','编辑','提交验收'])
  expect(blocked.card).toContain('待核对')
  const queued=await renderActions({...running,status:'todo',blocked_reason:'等样表',allowed_actions:['progress','start']},mine)
  expect(queued.actions).toEqual(['处理阻塞'])
  const paused=await renderActions({...running,status:'paused',allowed_actions:['resume','cancel','edit']},mine)
  expect(paused.actions).toEqual(['继续任务','编辑','终止任务'])
  const draft=await renderActions({...running,status:'draft',allowed_actions:['publish','edit']},mine)
  expect(draft.actions).toEqual(['编辑','发布'])
 })
 it('严格遵守任务权限以及远程、暂停项目和执行策略限制',async()=>{
  for(const scope of [{execution_mode:'remote'},{project_status:'paused'},{agent_execution_reason:'execution_disabled'}]){
   const {actions}=await renderActions({...running,...scope,allowed_actions:['set_ai_execution','progress']},mine)
   expect(actions).toEqual(['更新进展'])
  }
  const {actions,table}=await renderActions({...running,allowed_actions:[]},mine)
  expect(actions).toEqual([])
  expect(table).toContain('—')
 })
})

it('只读成员自建的任务在桌面和手机直接显示删除入口，确认发布仍独立',async()=>{
 const draft=await renderActions({...running,status:'draft',allowed_actions:['edit','publish','discard_draft']})
 expect(draft.actions).toEqual(['编辑','发布','删除草稿'])
 const formal=await renderActions({...running,status:'todo',allowed_actions:['edit','discard_task']})
 expect(formal.actions).toEqual(['编辑','删除任务'])
})
