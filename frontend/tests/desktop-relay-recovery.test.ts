import {afterEach, expect, it, vi} from 'vitest'
import {createRenderer, nextTick, h, reactive, ssrContextKey, compile} from 'vue'
import {locale} from '../src/i18n'
import CodexRelayPanel from '../src/components/CodexRelayPanel.vue'
import raw from '../src/components/CodexRelayPanel.vue?raw'
import {parse} from 'vue/compiler-sfc'
import {api} from '../src/api/client'

vi.mock('vue-router',()=>({useRoute:()=>({query:{relay:'1'}})}))
const workspace=reactive({user:{id:'example'},users:[]})
vi.mock('../src/stores/workspace',()=>({useWorkspace:()=>workspace}))
vi.mock('../src/api/client',()=>({api:vi.fn()}))

// 用无浏览器的 Vue 渲染器检查按钮和实际可见内容，所有请求均来自内存。
type Node={tag:string,text:string,props:Record<string,any>,children:Node[],parent?:Node}
const node=(tag='',text=''):Node=>({tag,text,props:{},children:[]})
const remove=(n:Node)=>{
 if(n.parent)n.parent.children=n.parent.children.filter(child=>child!==n)
}
const renderer=createRenderer<Node,Node>({
 createElement:tag=>node(tag),createComment:()=>node(),createText:text=>node('',text),
 setText:(n,text)=>{n.text=text},setElementText:(n,text)=>{n.children=[];n.text=text},
 insert(n,p,anchor){remove(n);n.parent=p;p.children.splice(anchor?p.children.indexOf(anchor):p.children.length,0,n)},
 remove,patchProp(n,key,_,value){n.props[key]=value},
 parentNode:n=>n.parent||null,nextSibling:n=>n.parent?.children[n.parent.children.indexOf(n)+1]||null,
})
const all=(n:Node):Node[]=>[n,...n.children.flatMap(all)]
const content=(n:Node)=>all(n).map(c=>c.text).join('')
const sample={title:'测试报告',number:'TC-91',task_id:'t',relay_id:'r',state:'running',expires_at:'2026-12-20T00:00:00Z'}
let dispose:(()=>void)|undefined
async function mount(onRevoked=vi.fn()){
 vi.useFakeTimers()
 vi.stubGlobal('window',Object.assign(new EventTarget(),{setTimeout,clearTimeout,setInterval,clearInterval,confirm:()=>true}))
 vi.stubGlobal('document',Object.assign(new EventTarget(),{hidden:false}))
 const render=compile(parse(raw).descriptor.template!.content)
 const panel={...CodexRelayPanel,render,setup(props:any,ctx:any){
  return {...(CodexRelayPanel as any).setup(props,ctx)}
 }}
 const root=node(),app=renderer.createApp(panel,{standalone:true,onRevoked})
 app.provide(ssrContextKey,{modules:new Set()})
 for(const c of ['RouterLink','ElIcon','ArrowDown','Search','Refresh'])app.component(c,(_,ctx)=>h('span',ctx.slots.default?.()))
 app.mount(root)
 dispose=()=>app.unmount()
 await vi.advanceTimersByTimeAsync(0)
 return {text:()=>content(root),async click(label:string){
  const button=all(root).find(n=>n.tag==='button'&&content(n).includes(label))
  expect(button,label).toBeDefined()
  await button!.props.onClick({})
  await vi.advanceTimersByTimeAsync(0)
 }}
}
afterEach(()=>{dispose?.();dispose=undefined;vi.useRealTimers();vi.unstubAllGlobals();vi.resetAllMocks();locale.value='zh-CN'})

it('撤销失败后，刷新可以恢复记录和可操作按钮',async()=>{
 vi.mocked(api).mockResolvedValue([sample]).mockResolvedValueOnce([sample]).mockRejectedValueOnce(new Error('测试服务暂不可用'))
 const panel=await mount()
 await panel.click('撤销接力')
 expect(panel.text()).toContain('测试服务暂不可用')
 await panel.click('刷新')
 expect(panel.text()).toContain(sample.title)
 expect(panel.text()).toContain('撤销接力')
 expect(panel.text()).not.toContain('测试服务暂不可用')
})

it('独立页初始为空，短暂断网后自动看到首个确认请求，切换语言保留标题',async()=>{
 vi.mocked(api).mockResolvedValue([{...sample,state:'pending'}]).mockResolvedValueOnce([]).mockRejectedValueOnce(new Error('离线'))
 const panel=await mount()
 expect(panel.text()).not.toContain(sample.title)
 await vi.advanceTimersByTimeAsync(90000)
 expect(panel.text()).toContain('查看并确认')
 locale.value='en-US'
 await nextTick()
 expect(panel.text()).toContain(sample.title)
 expect(panel.text().replace(sample.title,'')).not.toMatch(/[一-龥]/)
 dispose?.();dispose=undefined
 const calls=vi.mocked(api).mock.calls.length
 await vi.advanceTimersByTimeAsync(90000)
 expect(vi.mocked(api)).toHaveBeenCalledTimes(calls)
})

it('切换身份后，旧请求的迟到响应不能覆盖当前记录',async()=>{
 let finish!:(rows:unknown[])=>void
 const delayed=new Promise<unknown[]>(resolve=>{finish=resolve})
 vi.mocked(api).mockResolvedValueOnce(delayed).mockResolvedValue([{...sample,title:'新账号任务'}])
 const panel=await mount()
 workspace.user.id='new-user'
 await vi.advanceTimersByTimeAsync(0)
 expect(panel.text()).toContain('新账号任务')
 finish([sample])
 await vi.advanceTimersByTimeAsync(0)
 expect(panel.text()).not.toContain(sample.title)
 expect(panel.text()).toContain('新账号任务')
})

it('接力页在后台停止刷新，恢复可见时读取最新记录',async()=>{
 vi.mocked(api).mockResolvedValueOnce([]).mockResolvedValue([sample])
 const panel=await mount()
 Object.assign(document,{hidden:true})
 document.dispatchEvent(new Event('visibilitychange'))
 await vi.advanceTimersByTimeAsync(90000)
 expect(api).toHaveBeenCalledTimes(1)
 Object.assign(document,{hidden:false})
 document.dispatchEvent(new Event('visibilitychange'))
 await vi.advanceTimersByTimeAsync(0)
 expect(panel.text()).toContain(sample.title)
})

it('仅在撤销成功后通知父页，即使子页重读失败也不重提撤销',async()=>{
 const notify=vi.fn()
 vi.mocked(api).mockResolvedValueOnce([sample]).mockRejectedValueOnce(new Error('未撤销'))
  .mockResolvedValueOnce({}).mockRejectedValueOnce(new Error('重读失败'))
 const panel=await mount(notify)
 await panel.click('撤销接力')
 expect(notify).not.toHaveBeenCalled()
 await panel.click('撤销接力')
 expect(notify).toHaveBeenCalledTimes(1)
 expect(panel.text()).toContain('重读失败')
 expect(panel.text()).not.toContain('撤销接力')
 expect(vi.mocked(api).mock.calls.filter(([,method])=>method==='POST')).toHaveLength(2)
})
