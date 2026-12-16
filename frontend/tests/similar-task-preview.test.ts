import {createRenderer,h,ssrContextKey} from 'vue'
import {it,expect,vi} from 'vitest'
import {api} from '../src/api/client'
import Preview from '../src/components/SimilarTaskPreview.vue'

vi.mock('../src/api/client',()=>({api:vi.fn()}))
function mount(){
 type Host={parent?:Host}
 const renderer=createRenderer<Host,Host>({
   createElement:()=>({}),createText:()=>({}),createComment:()=>({}),setText:()=>{},setElementText:()=>{},
   insert:(n,p)=>{n.parent=p},remove:()=>{},patchProp:()=>{},parentNode:n=>n.parent??null,nextSibling:()=>null
 })
 const app=renderer.createApp({...Preview,render:()=>h('div')},{item:{id:'a',number:'TC-A',title:'任务'},project:'p'})
 app.provide(ssrContextKey,{modules:new Set()})
 app.mount({})
 const state=(app as any)._instance.setupState
 return {app,state,mock:vi.mocked(api).mockReset(),toggle:(open:boolean)=>state.toggle({currentTarget:{open}})}
}
const item={id:'a',project_id:'p',title:'新标题'}
it('每次展开按权限读详情，收起清空，权限变化后不复用旧正文',async()=>{
 const {app,state,mock,toggle}=mount()
 try{
   expect(mock).not.toHaveBeenCalled()
   mock.mockResolvedValueOnce(item).mockRejectedValueOnce({status:403})
   await toggle(true)
   expect(mock).toHaveBeenCalledWith('/tasks/a','GET',undefined,{signal:expect.any(AbortSignal)})
   expect(state.task).toEqual(item)
   await toggle(false)
   expect(state.task).toBeUndefined()
   await toggle(true)
   expect(state.task).toBeUndefined()
   expect(state.failure).toBe('unavailable')
 }finally{app.unmount()}
})
it('收起后忽略迟到结果，跨项目和网络错误不渲染详情，重试能恢复',async()=>{
 const {app,state,mock,toggle}=mount()
 try{
   mock.mockResolvedValueOnce(item).mockResolvedValueOnce({...item,project_id:'q'}).mockRejectedValueOnce({status:0}).mockResolvedValueOnce(item)
   const pending=toggle(true)
   await toggle(false)
   await pending
   expect(state.task).toBeUndefined()
   await toggle(true)
   expect(state.failure).toBe('unavailable')
   expect(state.task).toBeUndefined()
   await toggle(false);await toggle(true)
   expect(state.failure).toBe('retry')
   await toggle(false);await toggle(true)
   expect(state.task).toEqual(item)
 }finally{app.unmount()}
})
