import {afterEach,expect,it,vi} from 'vitest'
import {createRenderer,h,nextTick,ssrContextKey} from 'vue'
import {createPinia} from 'pinia'
import {today,taskNextStep,reportStatusLabel} from '../src/domain'
import {completionIntent,shiftDay,todoDateSuggestion} from '../src/personal'
import {useWorkspace} from '../src/stores/workspace'
import PersonalTaskEntry from '../src/components/PersonalTaskEntry.vue'
import {dispatchStage} from '../src/taskTesting'
import {executionRows} from '../src/components/subscriptionState'

vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),error:vi.fn()}}))
const renderer=createRenderer<object,object>({
 createElement:()=>({}),createText:()=>({}),createComment:()=>({}),parentNode:()=>null,nextSibling:()=>null,
 setText:()=>{},setElementText:()=>{},insert:()=>{},remove:()=>{},patchProp:()=>{}
})
function mount(props={}){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'me',role:'member'}
 store.projects=[{id:'p',name:'示例',team_ids:['one']}]
 store.teams=[{id:'one',name:'主责组'},{id:'two',name:'二组'}]
 const saved=vi.fn(),open=vi.fn()
 const app=renderer.createApp({...PersonalTaskEntry,render:()=>h('div')},{...props,onSaved:saved,onOpen:open})
 app.use(pinia)
 app.provide(ssrContextKey,{modules:new Set()})
 app.mount({})
 return {app,store,state:(app as any)._instance.setupState,saved,open}
}
afterEach(()=>vi.unstubAllGlobals())

it('只从清楚的截止用语或独立日期指令给出建议，处理跨年、闰年和无效日期',()=>{
 const today='2026-12-31'
 for(const text of ['核对账单，明天截止','核对账单 @明天','核对账单 due tomorrow','核对账单 @tomorrow',
                     '核对账单 截止 2027-01-01','核对账单，2027-01-01 截止。']){
   expect(todoDateSuggestion(text,today)).toEqual({title:'核对账单',day:'2027-01-01'})
 }
 expect(todoDateSuggestion('确认清单 @后天','2028-02-27')?.day).toBe('2028-02-29')
 for(const text of ['昨天 已经核对清单','明天开会','核对 2027-01-01 的账单','是不是明天截止？','今天截止',
   '整理账单 @2027-02-30','收件人 abc@tomorrow','取消明天截止','账单，昨天截止','账单，明天截止，后天截止',
   '账单，2025-01-01截止','任务，明天截止，另有更新','两项\n任务，明天截止']){
   expect(todoDateSuggestion(text,today)).toBeUndefined()
 }
})
it('选择截止日或改为补录时沿用已填内容，撤销能恢复原文',async()=>{
 const calls=vi.fn()
 vi.stubGlobal('fetch',calls)
 const {app,state}=mount({todo:true,inline:true})
 state.readTitle('核对清单，明天截止')
 state.form.type='requirement'
 state.form.summary='对照订单'
 expect(state.form.due_date).toBe('')
 state.applyDue()
 expect(state.form).toMatchObject({title:'核对清单',due_date:shiftDay(today(),1)})
 state.undoDue()
 expect(state.form).toMatchObject({title:'核对清单，明天截止',due_date:''})
 state.readTitle('昨天已完成了核对清单')
 const draft=state.forRecord()
 const other=mount()
 other.state.openForm(draft.title,draft.context)
 expect(other.state.form).toMatchObject({title:'核对清单',completed_on:shiftDay(today(),-1),project_id:'p',owner_team_id:'one',type:'requirement',summary:'对照订单'})
 expect(state.form.title).toBe('昨天已完成了核对清单')
 expect(calls).not.toHaveBeenCalled()
 other.app.unmount()
 app.unmount()
})
it('在添加待办时已写完工作，只建议改为补录。采用后在同一窗口核对，返回不丢任务日期',async()=>{
 const calls=vi.fn(async()=>Response.json({id:'logged',recorded_by_self:true,completed_at:shiftDay(today(),-1)}))
 vi.stubGlobal('fetch',calls)
 const {app,state,saved}=mount({todo:true})
 state.openForm()
 for(const text of ['处理完了吗？','明天完成检查','昨天的账单','补任务，昨天未完成核对','已完成 TC-7A00991A27']){
  state.readTitle(text)
  expect(state.canConvert).toBe(false)
 }
 const raw='昨天已完成了核对清单'
 state.readTitle(raw)
 state.form.summary='24 条记录'
 state.form.due_date=shiftDay(today(),1)
 expect(state.canConvert).toBe(true)
 expect(state.form.title).toBe(raw)
 expect(state.isTodo).toBe(true)
 state.convertCompleted()
 expect(state.isTodo).toBe(false)
 expect(state.form).toMatchObject({title:'核对清单',completed_on:shiftDay(today(),-1),summary:'24 条记录'})
 state.returnToTodo()
 expect(state.isTodo).toBe(true)
 expect(state.form).toMatchObject({title:raw,due_date:shiftDay(today(),1)})
 expect(calls).not.toHaveBeenCalled()
 state.convertCompleted()
 await state.save()
 expect(calls).toHaveBeenCalledOnce()
 const [path,init]=calls.mock.calls[0] as unknown as [string,RequestInit]
 expect(path).toBe('/api/v1/tasks/record-completed')
 expect(JSON.parse(String(init.body))).toEqual({title:'核对清单',summary:'24 条记录',completed_on:shiftDay(today(),-1),
  type:'development',project_id:'p',owner_team_id:'one',request_id:expect.any(String)})
 expect(saved).toHaveBeenCalledOnce()
 state.openForm()
 expect(state.isTodo).toBe(true)
 expect(state.form.title).toBe('')
 app.unmount()
})
it('新建弹窗内从自己做到补录再返回，保留原文，区分截止日与实际完成日',async()=>{
 const {app,state}=mount({todo:true,embedded:true})
 expect(state.visible).toBe(true)
 state.readTitle('昨天已完成了核对清单')
 state.form.due_date=shiftDay(today(),2)
 state.changeKind(false)
 expect(state.form.completed_on).toBe(shiftDay(today(),-1))
 expect(state.form.title).toBe('核对清单')
 state.changeKind(true)
 expect(state.form.title).toBe('昨天已完成了核对清单')
 expect(state.form.due_date).toBe(shiftDay(today(),2))
 app.unmount()
})
it('空计划的首条待办只填标题，周报里的昨天保留原文，不推断截止日期或已经完成',async()=>{
 const calls=vi.fn().mockRejectedValueOnce(new Error('lost')).mockResolvedValueOnce(Response.json({id:'ok',status:'todo'}))
 vi.stubGlobal('fetch',calls)
 const {app,state,saved}=mount({todo:true,inline:true})
 expect(state.form.project_id).toBe('p')
 state.readTitle('昨天 完成的工作整理成周报',true)
 expect(state.dirty).toBe(true)
 await state.save()
 expect(state.error).toBeTruthy()
 expect(state.form.title).toBe('昨天 完成的工作整理成周报')
 await state.save()
 expect(calls.mock.calls[0][0]).toBe('/api/v1/tasks/add-todo')
 const body=JSON.parse(calls.mock.calls[0][1].body)
 expect(body).toEqual({title:'昨天 完成的工作整理成周报',project_id:'p',owner_team_id:'one',type:'development',request_id:expect.any(String)})
 expect(JSON.parse(calls.mock.calls[1][1].body)).toEqual(body)
 expect(saved).toHaveBeenCalledOnce()
 expect(state.dirty).toBe(false)
 app.unmount()
})
it('本人待办不猜选项目、客户或团队，允许明确填写截止日',async()=>{
 const calls=vi.fn(async(...args:any[])=>Response.json({id:'new',status:'todo'}))
 vi.stubGlobal('fetch',calls)
 const {app,store,state}=mount({todo:true})
 store.projects.push({id:'second',name:'第二项目',team_ids:['one','two']})
 state.openForm('跟进第二项目')
 expect(state.form.project_id).toBe('')
 await state.save()
 state.chooseProject('second')
 await state.save()
 expect(calls).not.toHaveBeenCalled()
 state.form.owner_team_id='two'
 state.form.due_date='2026-12-31'
 await state.save()
 expect(JSON.parse(calls.mock.calls[0]![1].body)).toMatchObject({title:'跟进第二项目',project_id:'second',owner_team_id:'two',due_date:'2026-12-31'})
 app.unmount()
})
it('没有关联团队或是只读账号时，无效的待办不能发出',async()=>{
 const calls=vi.fn()
 vi.stubGlobal('fetch',calls)
 const {app,store,state}=mount({todo:true})
 store.projects[0]!.team_ids=[]
 state.openForm('整理文档')
 await state.save()
 expect(state.missingTeam).toBe(true)
 store.user={id:'reader',role:'viewer'}
 state.openForm('整理文档')
 expect(state.allowed).toBe(false)
 await state.save()
 expect(calls).not.toHaveBeenCalled()
 app.unmount()
})

it('只有明确补录已完事项的短句才预填表单，保留标题内部日期',()=>{
 expect(completionIntent('补录已完成：昨天 修复导出')).toBe('昨天 修复导出')
 expect(completionIntent('帮我补任务，昨天已经完成了数据校验')).toBe('昨天 数据校验')
 expect(completionIntent('请帮我补一个已完成的任务：修复导出')).toBe('修复导出')
 expect(completionIntent('补个任务：修复导出，昨天已经完成了。')).toBe('昨天 修复导出')
 expect(completionIntent('我前天做完了系统巡检，帮我补录一下')).toBe('前天 系统巡检')
 expect(completionIntent('补任务，数据核对，已完成')).toBe('数据核对')
 expect(completionIntent('补录，2026-12-11 做完了 修复 2026-12-10 的数据')).toBe('2026-12-11 修复 2026-12-10 的数据')
 expect(completionIntent('补录已完成')).toBe('')
 for(const text of ['查已完成的补录','补任务，明天完成测试','补录未完成事项','帮我做完这个任务','我已完成了修复',
  '补录已完成需要哪些资料？','补录已完成 TC-3B9F251ACC','补录已完成\n两项','补录已完成，提醒我下周发布',
  '补任务，核对数据，还没做完','我已完成了报表吗，帮我补录一下','补任务，已经完成了什么','补任务，如何标记为已完成',
  '补录已完成的任务有哪些','昨天已完成月报，请帮我补任务并提交审核','补任务，核对数据，明天完成'])
   expect(completionIntent(text)).toBeUndefined()
})

it('补录只带入可信的会话范围，非法日期不能保存',async()=>{
 const calls=vi.fn()
 vi.stubGlobal('fetch',calls)
 const {app,state,store}=mount()
 store.projects.push({id:'q',name:'第二项目',team_ids:['one','two']})
 state.openForm('2026-02-30 修复导出',{projectId:'q',teamId:'two',customerId:'missing'})
 expect(state.form).toMatchObject({project_id:'q',owner_team_id:'two',customer_id:'',title:'修复导出'})
 await state.save()
 expect(calls).not.toHaveBeenCalled()
 expect(state.error).not.toBe('')
 app.unmount()
})

it('补录逐字键入时不抢改输入框，编辑结束再整理标题与日期',()=>{
 const {app,state}=mount()
 state.openForm()
 const text='昨天已完成了核对导出表'
 for(const char of text)state.readTitle(state.form.title+char)
 expect(state.form.title).toBe(text)
 expect(state.form.completed_on).toBe(today())
 state.readTitle(state.form.title,true)
 expect(state.form.title).toBe('核对导出表')
 expect(state.form.completed_on).toBe(shiftDay(today(),-1))
 app.unmount()
})

it('只写完成日期时保留日期并要求补齐工作内容，不会生成“昨天”一单',async()=>{
 const calls=vi.fn()
 vi.stubGlobal('fetch',calls)
 const {app,state}=mount()
 for(const text of ['昨天','昨天，','昨天已完成了','补任务，昨天已经做完了','昨天   ']){
  state.openForm(text)
  await state.save()
  expect(state.form).toMatchObject({title:'',completed_on:shiftDay(today(),-1)})
  expect(state.error).toBe('请填写完成的工作')
 }
 expect(calls).not.toHaveBeenCalled()
 app.unmount()
})

it('日期属于工作内容时不拆开，自动拆分错误可以还原之前的日期和原文',()=>{
 const earlier=shiftDay(today(),-4)
 const {app,state}=mount({day:earlier})
 state.openForm('昨天的账单漏了一项')
 expect(state.form).toMatchObject({title:'昨天的账单漏了一项',completed_on:earlier})
 state.readTitle('昨天已完成了核对导出表',true)
 expect(state.canRestoreTitle).toBe(true)
 state.restoreTitle()
 state.finishTitle()
 expect(state.form).toMatchObject({title:'昨天已完成了核对导出表',completed_on:earlier})
 expect(state.canRestoreTitle).toBe(false)
 state.readTitle('前天 处理退单',true)
 state.form.completed_on=today()
 expect(state.canRestoreTitle).toBe(false)
 state.restoreTitle()
 expect(state.form).toMatchObject({title:'处理退单',completed_on:today()})
 state.openForm('前天 修复异常')
 state.readTitle('核对清单',false)
 expect(state.canRestoreTitle).toBe(false)
 state.reset()
 expect(state.canRestoreTitle).toBe(false)
 app.unmount()
})

it('没有模型时可向补录表单直接粘贴整句，预览就能核对日期和标题',async()=>{
 const calls=vi.fn()
 vi.stubGlobal('fetch',calls)
 const {app,state}=mount()
 state.openForm()
 state.readTitle('补个任务：送验前检查，昨天已经做完了')
 expect(state.form.title).toBe('送验前检查')
 expect(state.form.completed_on).toBe(shiftDay(today(),-1))
 expect(calls).not.toHaveBeenCalled()
 app.unmount()
})

it('单项目一行即可补录，日期按完成日，断线重试只有一个编号',async()=>{
 const calls=vi.fn().mockRejectedValueOnce(new Error('lost')).mockResolvedValueOnce(Response.json({id:'ok',recorded_by_self:true}))
 vi.stubGlobal('fetch',calls)
 const {app,state,saved}=mount()
 state.openForm('昨天 修复名单导出')
 await state.save()
 expect(state.visible).toBe(true)
 await state.save()
 expect(calls).toHaveBeenCalledTimes(2)
 expect(calls.mock.calls[0][0]).toBe('/api/v1/tasks/record-completed')
 const body=JSON.parse(calls.mock.calls[0][1].body)
 expect(body).toEqual({title:'修复名单导出',completed_on:shiftDay(today(),-1),type:'development',
   project_id:'p',owner_team_id:'one',request_id:expect.any(String)})
 expect(JSON.parse(calls.mock.calls[1][1].body)).toEqual(body)
 expect(saved).toHaveBeenCalledOnce()
 expect(state.visible).toBe(false)
 app.unmount()
})

it('多团队不猜，发现已有工作保留输入，并能打开原单',async()=>{
 const calls=vi.fn(async()=>Response.json({code:'EXISTING_WORK',message:'同名',details:{task_id:'old',number:'TC-A'}},{status:409}))
 vi.stubGlobal('fetch',calls)
 const {app,store,state,open}=mount()
 store.projects[0]!.team_ids=['one','two']
 state.openForm('整理 2026-12-01 的记录')
 await state.save()
 expect(calls).not.toHaveBeenCalled()
 state.form.owner_team_id='two'
 await state.save()
 expect(state.form.title).toBe('整理 2026-12-01 的记录')
 expect(state.form.completed_on).toBe(today())
 expect(state.duplicate.task_id).toBe('old')
 state.openExisting()
 expect(open).toHaveBeenCalledWith('old')
 expect(calls).toHaveBeenCalledTimes(1)
 app.unmount()
})

it('切换账号不会把补录内容带给下一位登录人',async()=>{
 const {app,store,state}=mount()
 state.openForm('保密条目')
 store.user={id:'other',role:'member'}
 await nextTick()
 expect(state.visible).toBe(false)
 expect(state.form.title).toBe('')
 app.unmount()
})

it('测试转运维需要明确确认通过，交接不复制原任务材料或 AI 授权',async()=>{
 const calls=vi.fn(async()=>Response.json({ticket:{id:'next'}}))
 vi.stubGlobal('fetch',calls)
 const row={id:'a',version:3,description:'私密记录',ai_execution_confirmed:true}
 await expect(dispatchStage(row,'operations','me')).rejects.toThrow()
 expect(calls).not.toHaveBeenCalled()
 await dispatchStage(row,'operations','me',undefined,true)
 await dispatchStage(row,'development')
 expect(calls).toHaveBeenCalledWith('/api/v1/tasks/a/dispatch-operations',expect.objectContaining({
  method:'POST',body:JSON.stringify({expected_version:3,assignee_id:'me',test_passed:true})
 }))
 expect(calls).toHaveBeenCalledWith('/api/v1/tasks/a/dispatch-development',expect.objectContaining({
  method:'POST',body:JSON.stringify({expected_version:3})
 }))
})

it('统计明细标明本人补录，普通完成保留原状态名称',()=>{
 expect(reportStatusLabel({status:'accepted',recorded_by_self:true})).toBe('本人补录 · 未经评审')
 expect(reportStatusLabel({status:'accepted'})).toBe('已完成')
})

it('本人未委托 AI 的任务可以直接开始，已退回上游不能推荐旧任务',()=>{
 const row={id:'u',status:'todo',assignee_id:'me',phase:'missing',handling:'personal',
  allowed_actions:['start','submit_own'],gaps:['请本人确认 AI 自主执行']}
 expect(executionRows([row],[],[],[],Date.now())[0]).toMatchObject({phase:'personal',gaps:[]})
 expect(taskNextStep(row,null).action).toBe('start')
 expect(taskNextStep({...row,stage_stale:true},null).action).toBe('')
 expect(taskNextStep({...row,recorded_by_self:true,status:'accepted'},null).label).toContain('本人补录')
})

it('团队交付待协调时保留上游变更原因和交付核对入口',()=>{
 const row={status:'pending_review',stage_stale:true,allowed_actions:['reject']}
 for(const signal of [{needs_coordination:true},{phase:'coordination'}]){
  const next=taskNextStep({...row,...signal},null)
  expect(next.action).toBe('deliveries')
  expect(next.label).toContain('待协调')
  expect(next.label).toContain('上游已变更')
  expect(next.label).not.toContain('验收通过')
 }
 expect(taskNextStep({...row,needs_coordination:true,project_status:'paused'},null).action).toBe('')
})
