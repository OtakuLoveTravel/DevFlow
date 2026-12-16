import {afterEach,expect,it,vi} from 'vitest'
import {createSSRApp} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {locale} from '../src/i18n'
import QuickDraft from '../src/components/QuickDraft.vue'
import {api} from '../src/api/client'

vi.mock('../src/stores/workspace',()=>({useWorkspace:()=>({user:{id:'member',role:'member'},projects:[{name:'项目一',id:'p1'}],templates:[]})}))
vi.mock('../src/api/client',()=>({api:vi.fn()}))
afterEach(()=>{locale.value='zh-CN';vi.unstubAllGlobals();vi.resetAllMocks()})

const raw='明天下班前修复导出列顺序，张三处理，李四验收'
const task={title:'修复导出列顺序',description:raw,type:'bug',project_id:'p1',owner_team_id:'t',priority:'normal',acceptor_id:'c',due_date:'2027-01-01'}
const options={members:[{id:'a',name:'张三'},{id:'b',name:'张三'},{id:'c',name:'李四'}],types:[{id:'bug'}],teams:[{id:'t',name:'Team'}]}
it.each(['zh-CN','en-US'] as const)('快速建单先核对原文、日期、重名候选和相似项，明确确认后仅提交草稿 %s',async lang=>{
 locale.value=lang
 vi.stubGlobal('navigator',{onLine:true})
 const mock=vi.mocked(api)
 mock.mockResolvedValueOnce(options).mockResolvedValueOnce({task,candidates:{assignee_id:['a','b']},
   similar:[{id:'other',number:'TC-12',title:'修复导出列顺序错误'}]}).mockResolvedValueOnce([]).mockResolvedValueOnce({items:[{id:'new',status:'draft'}]})
 let state:any
 const app=createSSRApp({...QuickDraft,async setup(props:any,context:any){
  state=(QuickDraft as any).setup(props,context)
  expect(state.project.value).toBe('p1')
  state.raw.value=raw
  state.prepare()
  await vi.waitFor(()=>expect(state.rows.value).toHaveLength(1))
  return state
 }})
 const html=await renderToString(app)
 for(const label of [raw,'2027-01-01','张三 · a','张三 · b','TC-12','修复导出列顺序错误',lang==='zh-CN'?'匹配到多人，请选择':'Multiple matches. Choose a person.'])expect(html).toContain(label)
 expect(state.rows.value[0].assignee_id).toBeUndefined()
 expect(mock).toHaveBeenCalledTimes(2)
 state.submit()
 expect(mock).toHaveBeenCalledTimes(2)
 state.rows.value[0].assignee_id='b'
 state.review()
 await vi.waitFor(()=>expect(state.preview.value).toBe(true))
 expect(mock).toHaveBeenCalledTimes(3)
 state.submit()
 await vi.waitFor(()=>expect(state.created.value).toHaveLength(1))
 const [url,method,body]=mock.mock.calls[3]
 expect([url,method]).toEqual(['/today/drafts','POST'])
 expect(body).toMatchObject({confirmed:true,tasks:[{...task,assignee_id:'b'}]})
 expect(JSON.stringify(body)).not.toContain('TC-12')
 expect(JSON.stringify(body)).not.toContain('candidates')
})

it('速记初始值与自动建议不触发离开提示，编辑、撤回、关闭和保存按编辑器独立同步',async()=>{
 const {createRenderer,h,ssrContextKey}=await import('vue')
 const desktop=await import('../src/desktop')
 const sync=vi.spyOn(desktop,'syncDesktopDraft')
 const confirm=vi.fn(()=>false)
 vi.stubGlobal('window',{confirm})
 vi.stubGlobal('navigator',{onLine:true})
 const mock=vi.mocked(api)
 mock.mockResolvedValueOnce(options).mockResolvedValueOnce({task})
     .mockResolvedValueOnce([]).mockResolvedValueOnce({items:[{id:'new',status:'draft'}]})
 const render=createRenderer<object,object>({
  createElement:()=>({}),createText:()=>({}),createComment:()=>({}),setText:()=>{},setElementText:()=>{},
  insert:()=>{},remove:()=>{},patchProp:()=>{},parentNode:()=>null,nextSibling:()=>null
 })
 const close=vi.fn()
 const app=render.createApp({...QuickDraft,render:()=>h('div')},{source:{text:raw},onClose:close})
 app.provide(ssrContextKey,{modules:new Set()})
 const component=app.mount({}) as any
 const state=(app as any)._instance.setupState
 try{
  expect(component.dirty).toBe(false)
  state.prepare()
  expect(component.busy).toBe(true)
  await vi.waitFor(()=>expect(component.busy).toBe(false))
  expect(component.dirty).toBe(false)
  expect(sync).not.toHaveBeenCalled()
  state.rows[0].title='改动'
  expect(component.dirty).toBe(true)
  state.close()
  expect(confirm).toHaveBeenCalledOnce()
  expect(close).not.toHaveBeenCalled()
  state.rows[0].title=task.title
  expect(component.dirty).toBe(false)
  state.rows[0].assignee_id='a'
  expect(component.dirty).toBe(true)
  state.review()
  await vi.waitFor(()=>expect(state.preview).toBe(true))
  state.submit()
  await vi.waitFor(()=>expect(state.created).toHaveLength(1))
  expect(component.dirty).toBe(false)
  state.close()
  expect(confirm).toHaveBeenCalledOnce()
  expect(close).toHaveBeenCalledOnce()
  expect(sync.mock.calls.map(c=>c[1])).toEqual([true,false,true,false])
  expect(new Set(sync.mock.calls.map(c=>c[0])).size).toBe(1)
 }finally{
  app.unmount()
  expect(sync).toHaveBeenLastCalledWith(expect.any(Symbol),false)
  sync.mockRestore()
 }
})
