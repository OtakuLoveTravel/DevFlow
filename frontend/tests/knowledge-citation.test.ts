import {afterEach,expect,it,vi} from 'vitest'
import {createRenderer,createSSRApp,h,ssrContextKey} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {api} from '../src/api/client'
import KnowledgePanel from '../src/components/KnowledgePanel.vue'
import {locale} from '../src/i18n'

vi.mock('../src/api/client',()=>({api:vi.fn()}))
const ctx={project_id:'p',actor_id:'author',manager:false,teams:[],customers:[],members:[],batches:[]}
const row={id:'case',source_id:'source',source_version:1,version:2,state:'published',title:'Example',number:'S',author:'author'}
const target={id:'target',number:'T1',status:'in_progress',title:'Use solution'}
const rows=[target,{id:'source',number:'S',status:'accepted'},{id:'d',status:'draft'},{id:'c',status:'cancelled'}]
const renderer=createRenderer<any,any>({createElement:()=>({}),createText:()=>({}),createComment:()=>({}),setText:()=>{},setElementText:()=>{},parentNode:()=>null,nextSibling:()=>null,insert:()=>{},remove:()=>{},patchProp:()=>{}})
const mock=vi.mocked(api)
function setup(){
 const data={tasks:rows,entries:[row],denied:false}
 mock.mockImplementation(async url=>{
  if(url.endsWith('search_similar_tasks'))return {items:data.tasks}
  if(url.endsWith('knowledge_feedback'))return {version:1}
  if(url.endsWith('prepare_knowledge')&&data.denied)throw Object.assign(new Error('unavailable'),{status:403})
  return {items:data.entries}
 })
 return data
}
async function mount(){
 const data=setup()
 const app=renderer.createApp({...KnowledgePanel,render:()=>h('div')},{ctx})
 app.provide(ssrContextKey,{modules:new Set()})
 app.mount({})
 const {setupState:state,exposed}= (app as any)._instance
 await vi.waitFor(()=>expect(state.entries).toHaveLength(1))
 return {app,state,exposed,data}
}
afterEach(()=>{locale.value='zh-CN';vi.resetAllMocks()})

it('明确选定同客户任务后才发送编号，无选择时只登记备注',async()=>{
 const {state,app}=await mount()
 await state.toggleCitation(row)
 expect(state.picker.choices).toEqual([target])
 expect(state.picker.task_id).toBe('')
 state.edits.case.note='T1'
 await state.cite(row)
 const sent=()=>mock.mock.calls.filter(([path])=>path.endsWith('knowledge_feedback')).map(c=>c[2])
 expect(sent()[0]).toMatchObject({action:'cite',note:'T1',entry_id:'case'})
 expect(sent()[0]).not.toHaveProperty('task_id')
 await state.toggleCitation(row)
 state.picker.query='T1'
 await state.findTargets(row)
 expect(mock).toHaveBeenLastCalledWith('/feature-06/search_similar_tasks','POST',{query:'T1',project_id:'p',customer_id:null})
 state.picker.task_id='target'
 expect(state.dirty).toBe(true)
 await state.cite(row)
 expect(sent()[1]).toMatchObject({action:'cite',task_id:'target',entry_id:'case'})
 expect(state.dirty).toBe(false)
 app.unmount()
})

it('同项目刷新先隐藏旧结果，网络异常可重试，来源或目标撤权后清除对应内容并提示',async()=>{
 const {state,app,exposed,data}=await mount()
 await state.toggleCitation(row)
 state.picker.task_id='target'
 state.edit(row)
 state.draft.cause='Edited'
 state.edits.case.note='Unsaved'
 mock.mockRejectedValueOnce(new Error('offline'))
 const loading=exposed.refresh()
 expect(state.entries).toEqual([])
 expect(state.tasks).toEqual([])
 expect(state.picker.choices).toEqual([])
 await loading
 expect(state.suspended).toBe(true)
 expect(state.dirty).toBe(true)
 await exposed.refresh()
 expect(state.suspended).toBe(false)
 expect(state.draft.cause).toBe('Edited')
 expect(state.edits.case.note).toBe('Unsaved')
 expect(state.picker.task_id).toBe('target')
 data.tasks=[]
 await exposed.refresh()
 expect(state.picker.task_id).toBe('')
 expect(state.changed).toBe(true)
 expect(state.draft.cause).toBe('Edited')
 data.entries=[]
 data.denied=true
 await exposed.refresh()
 expect(state.entries).toEqual([])
 expect(state.edits).toEqual({})
 expect(state.draft).toBeUndefined()
 expect(state.changed).toBe(true)
 expect(state.dirty).toBe(false)
 app.unmount()
})

it.each(['zh-CN','en-US'] as const)('任务关联选择与仅登记的双语呈现 %s',async lang=>{
 locale.value=lang
 setup()
 const app=createSSRApp({...KnowledgePanel,async setup(props:any,context:any){
  const state=(KnowledgePanel as any).setup(props,context)
  await state.search()
  await state.toggleCitation(row)
  return state
 }},{ctx})
 const html=await renderToString(app)
 expect(html).toContain(lang==='en-US'?'Task using this solution':'用到这个方案的任务')
 expect(html).toContain(lang==='en-US'?'Record without linking a task':'不关联任务，仅登记引用')
 expect(html).toContain('T1 · Use solution')
 if(lang==='en-US')expect(html).not.toMatch(/[一-龥]/)
})
