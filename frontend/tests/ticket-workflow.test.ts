import {describe,expect,it} from 'vitest'
import {createSSRApp} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import ElementPlus,{ID_INJECTION_KEY,ZINDEX_INJECTION_KEY} from 'element-plus'
import DeliveryEvidence from '../src/components/DeliveryEvidence.vue'
import TaskForm from '../src/components/TaskForm.vue'
import {useWorkspace} from '../src/stores/workspace'
import {types,taskFieldDefinitions,taskNextStep,deliveryFiles,relatedDraft,publicationRecipients} from '../src/domain'

describe('五类工作单',()=>{
 it('G04 送验前有负责人可接收时继续办理，已送验无人接收时提示主管核对',()=>{
  const row={status:'in_progress',assignee_id:'worker',acceptor_id:'reader',acceptor_blocked:true,allowed_actions:['submit','reassign']}
  expect(taskNextStep({...row,review_recipient_missing:true},null).action).toBe('reassign')
  expect(taskNextStep({...row,review_recipient_missing:false},null).action).toBe('submit')
  const pending={status:'pending_review',acceptor_id:'reader',review_recipient_missing:true,allowed_actions:['reject','accept']}
  expect(taskNextStep(pending,null)).toMatchObject({action:'deliveries',responsible:'',label:expect.stringContaining('主管')})
 })
 it('工单表单补充来源、现象、影响及期望回复，可指定验收人和必交文件',async()=>{
  const pinia=createPinia(),store=useWorkspace(pinia)
  store.user={id:'u'};store.projects=[{id:'p',team_ids:['a','b']}];store.teams=[{id:'a'},{id:'b'}]
  const app=createSSRApp(TaskForm,{initial:{type:'ticket'}})
  app.use(pinia);app.use(ElementPlus);app.provide(ID_INJECTION_KEY,{prefix:1024,current:0});app.provide(ZINDEX_INJECTION_KEY,{current:0})
  const html=await renderToString(app)
  for(const label of ['主责团队','验收人','必须上传','问题来源','问题现象','影响范围','期望回复']) expect(html).toContain(label)
  expect(html).not.toContain('复现步骤')
  expect(types.ticket).toBe('工单')
  expect(taskFieldDefinitions('bug').map(f=>f.key)).toContain('environment')
 })
 it('关联草稿只带上下文，绝不沿用材料、AI授权和执行人',()=>{
  const source={id:'src',project_id:'p',customer_id:'c',owner_team_id:'b',type:'ticket',title:'私有内容',source_file_ids:['secret'],fields:{source:'secret'},ai_execution_confirmed:true,assignee_id:'u'}
  expect(relatedDraft(source)).toEqual({related_task_id:'src',project_id:'p',customer_id:'c',owner_team_id:'b',type:'bug'})
 })
 it('发布时列出实际通知对象，待认领时不群发',()=>{
  expect(publicationRecipients({assignee_id:'u',collaborator_ids:['v','u'],acceptor_id:'a'})).toEqual(['u','v'])
  expect(publicationRecipients({collaborator_ids:['v']})).toEqual([])
 })
})
describe('任务详情的下一步与逐版验收',()=>{
 const running={status:'in_progress',allowed_actions:['submit','progress'],assignee_id:'u'}
 const returned={version:2,reviews:[{result:'reject',reason:'需补充对照'}]}
 it('受阻优先更新进展，退回后显示原因与补交入口',()=>{
  expect(taskNextStep({...running,blocked_reason:'待联调'},null)).toMatchObject({action:'progress',responsible:'u',reason:'待联调'})
  expect(taskNextStep(running,returned)).toMatchObject({action:'submit',responsible:'u',reason:'需补充对照'})
 })
 it('送验后先查看本版结果，审批仍需单独操作',()=>{
  expect(taskNextStep({...running,status:'pending_review',acceptor_id:'a',allowed_actions:['accept','reject']},{version:3})).toMatchObject({action:'deliveries',responsible:'a'})
 })
 it('待其他人验收时只让执行人查看，不提示他验收',()=>{
  const step=taskNextStep({...running,status:'pending_review',acceptor_id:'a',allowed_actions:[]},{version:3})
  expect(step).toMatchObject({action:'deliveries',responsible:'a',label:'已送验，等待验收'})
 })
 it('只读者不能执行状态操作，已完成时不再提示退回',()=>{
  expect(taskNextStep({...running,allowed_actions:[]},returned).action).toBe('')
  expect(taskNextStep({...running,status:'accepted',allowed_actions:[]},returned).reason).toBe('')
 })
 it('验收只展示本次提交的可见产出，排除未选择的历史文件',()=>{
  const latest={id:'new',kind:'output'}
  expect(deliveryFiles({file_ids:['new','hidden','src']},[latest,{id:'old',kind:'output'},{id:'src',kind:'source'}])).toEqual([latest])
 })
})

it('按版本展示提交、验证、验收人与退回理由，排除历史产出和无效链接',async()=>{
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.users=[{id:'executor',name:'张三'},{id:'reviewer',name:'李四'}]
 const app=createSSRApp(DeliveryEvidence,{
  delivery:{version:1,created_by:'executor',summary:'已解决',test_evidence:'样例通过',links:['https://example.local','javascript:alert(1)'],file_ids:['a'],reviews:[{result:'reject',reason:'漏列',reviewer_id:'reviewer'}]},
  files:[{id:'a',kind:'output',filename:'第一版.csv'},{id:'b',kind:'output',filename:'其他版.csv'}]
 })
 app.use(pinia);app.use(ElementPlus);app.provide(ID_INJECTION_KEY,{prefix:1024,current:0});app.provide(ZINDEX_INJECTION_KEY,{current:0})
 const html=await renderToString(app)
 for(const label of ['张三','李四','退回','漏列','样例通过','第一版.csv','https://example.local'])expect(html).toContain(label)
 expect(html).not.toContain('其他版.csv')
 expect(html).not.toContain('href="javascript:')
})

it('交付审校区分执行方说明、自动提示及未记录，不把审校当作验收通过',async()=>{
 for(const note of [null,'  ','已核对 <原件>']){
  const app=createSSRApp(DeliveryEvidence,{
   delivery:{version:1,delivery_review:note,delivery_review_hints:['交付说明可能残留对话用语']},
   files:[]
  })
  app.use(createPinia())
  const html=await renderToString(app)
  expect(html).toContain('执行方自述')
  expect(html).toContain(note?.trim()?'已核对 &lt;原件&gt;':'未记录')
  expect(html).toContain('交付说明可能残留对话用语')
  expect(html).not.toContain('验收通过')
 }
})

it('交付说明与证据相同时只展示一遍，保留独立证据与审校提醒',async()=>{
 for(const evidence of ['验证说明','另附验证步骤']){
  const app=createSSRApp(DeliveryEvidence,{delivery:{version:1,summary:'验证说明',test_evidence:evidence},files:[]})
  app.use(createPinia())
  const html=await renderToString(app)
  expect(html.match(/验证说明/g)).toHaveLength(1)
  expect(html).toContain(evidence)
  expect(html).not.toContain('执行方自述')
 }
})
