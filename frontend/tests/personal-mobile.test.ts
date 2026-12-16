import {beforeEach,afterEach,it,expect,vi} from 'vitest'
import {createRenderer,h,ssrContextKey,nextTick} from 'vue'
import PersonalMobile from '../src/components/PersonalMobile.vue'
import {api} from '../src/api/client'
vi.mock('vue-router',()=>({useRouter:()=>({})}))
vi.mock('../src/components/TaskDetail.vue',()=>({default:{}}))
vi.mock('../src/api/client',()=>({api:vi.fn()}))
const client=vi.mocked(api)
type Node={parent?:Node}
const renderer=createRenderer<Node,Node>({
 createElement:()=>({}),createText:()=>({}),createComment:()=>({}),setText:()=>{},setElementText:()=>{},
 parentNode:n=>n.parent||null,nextSibling:()=>null,insert:(n,p)=>{n.parent=p},remove:()=>{},patchProp:()=>{}
})
function mount(){
 const change=vi.fn()
 const app=renderer.createApp({...PersonalMobile,render:()=>h('div')},{task:{id:'t',version:4},online:true,onChanged:change})
 app.provide(ssrContextKey,{modules:new Set()})
 app.mount({})
 const instance=(app as any)._instance
 return {app,change,state:instance.setupState,props:instance.props}
}
beforeEach(()=>{
 vi.stubGlobal('navigator',{onLine:true})
 client.mockReset().mockImplementation(async path=>path.endsWith('/events')?[]:{id:'t',version:4})
})
afterEach(()=>vi.unstubAllGlobals())
const posts=()=>client.mock.calls.filter(([,method])=>method==='POST')
it('核对后才发送回复，防重复点击，保留版本',async()=>{
 const {app,state}=mount()
 state.message=' test '
 await state.send()
 state.review()
 expect(posts()).toHaveLength(0)
 await Promise.all([state.send(),state.send()])
 expect(posts()).toHaveLength(1)
 expect(posts()[0]?.[2]).toMatchObject({text:'test',expected_version:4})
 expect(state.message).toBe('')
 app.unmount()
})
it('确认前断网丢弃照片和确认，保留未发送的本页回复',async()=>{
 const {app,state,props}=mount()
 state.message='keep'
 state.file=new File(['photo'],'x.jpg',{type:'image/jpeg'})
 state.review(true)
 expect(state.pending.photo.name).toBe('x.jpg')
 props.online=false
 await nextTick()
 expect(state.file).toBeUndefined()
 expect(state.pending).toBeUndefined()
 props.online=true
 await nextTick()
 await state.send()
 expect(posts()).toHaveLength(0)
 expect(state.message).toBe('keep')
 app.unmount()
})
it('照片提交前发现任务更新时要求重新核对',async()=>{
 const {app,state,change}=mount()
 state.file=new File(['photo'],'x.jpg',{type:'image/jpeg'})
 state.review(true)
 client.mockResolvedValueOnce({id:'t',version:5})
 await state.send()
 expect(posts()).toHaveLength(0)
 expect(change).toHaveBeenCalledOnce()
 expect(state.pending).toBeUndefined()
 app.unmount()
})
it('离开旧账号后迟到的版本核对不能触发写入',async()=>{
 const {app,state}=mount()
 state.message='test'
 state.review()
 const sending=state.send()
 app.unmount()
 await sending
 expect(posts()).toHaveLength(0)
})
it('核对后上传照片到选中任务，不发送输入区未确认的回复',async()=>{
 const {app,state}=mount()
 state.message='private draft'
 state.file=new File(['photo'],'x.jpg',{type:'image/jpeg'})
 state.review(true)
 expect(posts()).toHaveLength(0)
 await state.send()
 expect(posts()).toHaveLength(1)
 const [path,,body]=posts()[0]!
 expect(path).toBe('/files')
 expect((body as FormData).get('task_id')).toBe('t')
 expect((body as FormData).get('kind')).toBe('output')
 expect((body as FormData).get('file')).toBeInstanceOf(File)
 expect(state.file).toBeUndefined()
 expect(state.message).toBe('private draft')
 app.unmount()
})
