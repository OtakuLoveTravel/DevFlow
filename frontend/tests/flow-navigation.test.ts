import {afterEach,expect,it,vi} from 'vitest'
import {createRenderer,h,ssrContextKey,nextTick} from 'vue'
import {createMemoryHistory,createRouter} from 'vue-router'
import Feature05 from '../src/components/Feature05.vue'
import FlowEditor from '../src/components/FlowEditor.vue'
import {api} from '../src/api/client'
import {locale} from '../src/i18n'

vi.mock('../src/api/client',async original=>({...await original<typeof import('../src/api/client')>(),api:vi.fn()}))
const renderer=createRenderer<any,any>({
 createElement:()=>({}),createText:()=>({}),createComment:()=>({}),setText:()=>{},setElementText:()=>{},
 parentNode:()=>null,nextSibling:()=>null,insert:()=>{},remove:()=>{},patchProp:()=>{}
})
const rows=Array.from({length:10},(_,i)=>({id:'t'+i,project_id:'p',title:'Task '+i,number:'DF-'+i,version:4,status:'todo'}))
const templates=['other','template+2'].map((id,i)=>({id,name:'Workflow '+i,version:i+1,nodes:[],enabled:true}))
const plan={ready:true,project_id:'p',task_id:'t9',template_version:'template+2',task_version:4,gaps:[]}
const link='/feature-05?task=t9&template_version=template%2B2&task_version=4'
function setup(overrides:Record<string,unknown>={},preview:any=plan){
 const posts:any[]=[]
 vi.mocked(api).mockImplementation(async (url,method,body:any)=>{
  if(url.endsWith('list_flows'))return {items:templates}
  if(url==='/execution')return {items:rows}
  if(url.endsWith('preview_flow'))return preview
  if(method==='POST'){
    posts.push(body)
    return body.confirmation?{state:'created'}:{confirmation:'ticket',impact:{task_id:'t9',version:4}}
  }
  return {status:{task_id:url.split('/').pop(),phase:'todo',version:4,policy:{}},templates,manager:true,can_plan:true,...overrides}
 })
 return posts
}
async function mount(component:any,path:string){
 const router=createRouter({history:createMemoryHistory(),routes:['/feature-05','/feature-06'].map(path=>({path,component}))})
 await router.push(path)
 vi.stubGlobal('document',{addEventListener:vi.fn(),removeEventListener:vi.fn()})
 const app=renderer.createApp({...component,render:()=>h('div')},{ctx:{project_id:'p',actor_id:'user',manager:true,members:[]}})
 app.provide(ssrContextKey,{modules:new Set()})
 app.use(router).mount({})
 return {state:(app as any)._instance.setupState,router,app}
}
afterEach(()=>{vi.resetAllMocks();vi.unstubAllGlobals();locale.value='zh-CN'})

it('从试排指定任务和流程版本，独立核对与确认后才创建',async()=>{
 const posts=setup()
 const editor=await mount(FlowEditor,'/feature-06')
 await vi.waitFor(()=>expect(editor.state.root).toBe('t0'))
 editor.state.root='t9'
 editor.state.current='template+2'
 editor.state.open()
 await nextTick()
 editor.state.preview()
 await vi.waitFor(()=>expect(editor.state.executionLink).toBe(link))
 editor.state.name='Edited'
 expect(editor.state.executionLink).toBe('')
 editor.app.unmount()
 const {state,router,app}=await mount(Feature05,link)
 await vi.waitFor(()=>expect(state.target).toBe('template+2'))
 expect(state.selected).toBe('t9')
 expect(state.action).toBe('instantiate')
 expect(state.visible.index).toBe(2)
 expect(state.ticket).toBeNull()
 expect(posts).toEqual([])
 expect(api).toHaveBeenLastCalledWith('/feature-06/preview_flow','POST',{task_id:'t9',project_id:'p',template_version:'template+2'})
 await state.send()
 expect(posts).toHaveLength(1)
 expect(posts[0]).toMatchObject({expected_version:4,action:'instantiate',target:'template+2'})
 expect(posts[0]).not.toHaveProperty('confirmation')
 await state.send(true)
 expect(posts[1]).toEqual({...posts[0],confirmation:'ticket'})
 await vi.waitFor(()=>expect(router.currentRoute.value.fullPath).toBe('/feature-05?task=t9'))
 expect(state.action).toBe('')
 app.unmount()
})

it.each([
 [link, {manager:false},plan],
 [link, {child:true},plan],
 [link, {templates:[templates[0]]},plan],
 [link, {frozen:true},plan],
 [link, {},{...plan,ready:false,gaps:['permission']}],
 [link, {},{...plan,task_id:'t0'}],
 [link, {},{...plan,task_version:5}],
 [link.replace('task_version=4','task_version=3'),{},plan],
 [link+'&template_version=other',{},plan],
 [link.replace('task=t9&',''),{},plan],
 [link.replace('task=t9','task=unavailable'),{},plan],
] as const)('无权限、版本失效、任务不符不预选或写入 %#',async(path,overrides,preview)=>{
 locale.value='en-US'
 const posts=setup(overrides,preview)
 const {state,app}=await mount(Feature05,path)
 await vi.waitFor(()=>expect(state.error).toMatch(/preview|task is unavailable/))
 expect(state.selected).not.toBe('t0')
 expect(state.target).toBe('')
 expect(state.action).toBe('')
 await state.send()
 await state.send(true)
 expect(posts).toEqual([])
 app.unmount()
})

it('切换任务或修改链接后不带入先前模板和确认票据',async()=>{
 const posts=setup()
 const {state,router,app}=await mount(Feature05,link)
 await vi.waitFor(()=>expect(state.target).toBe('template+2'))
 await state.send()
 await router.push(link.replace('template%2B2','old'))
 await vi.waitFor(()=>expect(state.error).toBeTruthy())
 expect(state.ticket).toBeNull()
 await state.choose('t1')
 await vi.waitFor(()=>expect(state.view?.status.task_id).toBe('t1'))
 expect(router.currentRoute.value.query).toEqual({task:'t1'})
 expect(state.target).toBe('')
 expect(posts).toHaveLength(1)
 app.unmount()
})
