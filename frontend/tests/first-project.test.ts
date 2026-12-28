import {createRenderer,h,ssrContextKey} from 'vue'
import {createPinia} from 'pinia'
import {afterEach,expect,it,vi} from 'vitest'
import {useWorkspace} from '../src/stores/workspace'
import FirstProject from '../src/components/FirstProject.vue'

const renderer=createRenderer<object,object>({
 createElement:()=>({}),createText:()=>({}),createComment:()=>({}),parentNode:()=>null,nextSibling:()=>null,
 setText:()=>{},setElementText:()=>{},insert:()=>{},remove:()=>{},patchProp:()=>{}
})
function mount(teams:string[]=[]){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={role:'admin',id:'a'}
 store.teams=teams.map(id=>({id,name:id}))
 const ready=vi.fn()
 const app=renderer.createApp({...FirstProject,render:()=>h('div')},{onReady:ready})
 app.use(pinia).provide(ssrContextKey,{modules:new Set()})
 app.mount({})
 return {store,app,ready,state:(app as any)._instance.setupState}
}
afterEach(()=>vi.unstubAllGlobals())

it('初次设置只需名称，写入失败后沿用原请求号，成功后进入今日计划',async()=>{
 const calls=vi.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(Response.json({id:'p'}))
  .mockResolvedValueOnce(Response.json({user:{id:'a',role:'admin'},projects:[{id:'p',name:'运营'}]}))
 vi.stubGlobal('fetch',calls)
 const {store,app,ready,state}=mount()
 state.name='  运营  '
 await state.create()
 expect(state.error).toBeTruthy()
 expect(ready).not.toHaveBeenCalled()
 await state.create()
 expect(calls.mock.calls[0][0]).toBe('/api/v1/projects/first')
 const body=JSON.parse(calls.mock.calls[0][1].body)
 expect(body).toEqual({name:'运营',create_team:true,request_id:expect.any(String)})
 expect(JSON.parse(calls.mock.calls[1][1].body)).toEqual(body)
 expect(store.projects[0]?.id).toBe('p')
 expect(ready).toHaveBeenCalledOnce()
 app.unmount()
})
it('已有多个团队时明确选择。创建成功后刷新失败，只重试读取',async()=>{
 const {app,state,ready}=mount(['A','B'])
 const calls=vi.fn().mockResolvedValueOnce(Response.json({id:'p'})).mockRejectedValueOnce(new Error('offline'))
   .mockResolvedValueOnce(Response.json({user:{id:'a',role:'admin'},projects:[{id:'p'}]}))
 vi.stubGlobal('fetch',calls)
 state.name='发布'
 await state.create()
 expect(calls).not.toHaveBeenCalled()
 state.team='A'
 await state.create()
 expect(JSON.parse(calls.mock.calls[0][1].body)).toEqual({name:'发布',team_id:'A',request_id:expect.any(String)})
 expect(ready).not.toHaveBeenCalled()
 await state.create()
 expect(calls.mock.calls.filter(c=>c[1].method==='POST')).toHaveLength(1)
 expect(ready).toHaveBeenCalledOnce()
 app.unmount()
})
it('账号切换或已有项目时不能提交快速设置',async()=>{
 const {store,app,state}=mount()
 const calls=vi.fn()
 vi.stubGlobal('fetch',calls)
 state.name='发布'
 store.user={id:'b',role:'member'}
 await state.create()
 store.user={id:'a',role:'admin'}
 store.projects=[{id:'p',name:'已有项目'}]
 await state.create()
 expect(calls).not.toHaveBeenCalled()
 app.unmount()
})
