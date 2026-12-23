import {afterEach,beforeEach,expect,it,vi} from 'vitest'
import {createRenderer,createSSRApp,h,nextTick,ssrContextKey} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import {locale} from '../src/i18n'
import Feature01 from '../src/components/Feature01.vue'
import Feature05 from '../src/components/Feature05.vue'
import DeviceManager from '../src/components/DeviceManager.vue'
import {ElMessageBox} from 'element-plus'

vi.mock('element-plus',()=>({ElMessage:{success:vi.fn()},ElMessageBox:{confirm:vi.fn()}}))

function account(role:string){
 const pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'person',role}
 return {pinia,store}
}
const renderer=createRenderer<object,object>({
 createElement:()=>({}),createText:()=>({}),createComment:()=>({}),parentNode:()=>null,nextSibling:()=>null,
 setText:()=>{},setElementText:()=>{},insert:()=>{},remove:()=>{},patchProp:()=>{}
})
function dialog(role:string,target:Record<string,unknown>={id:'t'}){
 const {pinia,store}=account(role)
 const app=renderer.createApp({...DeviceManager,render:()=>h('div')},{tasks:[],target})
 app.provide(ssrContextKey,{modules:new Set()});app.use(pinia);app.mount({})
 return {state:(app as any)._instance.setupState,store,app}
}

beforeEach(()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>Response.json({devices:[],requests:[],options:[],subscriptions:[]})))
})
afterEach(()=>{locale.value='zh-CN';vi.unstubAllGlobals();vi.clearAllMocks()})

it.each(['zh-CN','en-US'] as const)('只读账号可查看本人插件连接，不能管理任务执行设备 %s',async lang=>{
 locale.value=lang
 const {pinia}=account('viewer')
 const plugin=await renderToString(createSSRApp(Feature01).use(pinia))
 const progress=await renderToString(createSSRApp(Feature05).use(pinia))
 expect(plugin).toContain(lang==='zh-CN'?'我的连接':'My connections')
 expect(plugin).not.toMatch(/断开设备|重连和卸载|Disconnect|Reconnect or uninstall|role="alert"/)
 expect(progress).not.toMatch(/管理设备|Manage devices/)
 expect(vi.mocked(fetch).mock.calls.map(([url])=>url)).toEqual(['/api/v1/integrations'])
 const {state,app}=dialog('viewer')
 await state.operate({id:'d'},'resume')
 expect(fetch).toHaveBeenCalledTimes(1)
 app.unmount()
})
it.each(['admin','member'])('%s 保留设备入口，确认时角色已变更则取消写入',async role=>{
 const {pinia}=account(role)
 expect(await renderToString(createSSRApp(Feature05).use(pinia))).toContain('管理设备')
 const {state,store,app}=dialog(role)
 expect(vi.mocked(fetch).mock.calls.map(([url])=>url)).toEqual(['/api/v1/devices','/api/v1/tasks/t'])
 let confirm!:()=>void
 vi.mocked(ElMessageBox.confirm).mockImplementationOnce(()=>new Promise(resolve=>{confirm=()=>resolve('confirm')}))
 const request=state.operate({id:'d'},'disconnect')
 store.user={id:'person',role:'viewer'}
 await nextTick()
 confirm()
 await request
 expect(fetch).toHaveBeenCalledTimes(2)
 expect(state.data).toBeNull()
 expect(state.task).toBeNull()
 app.unmount()
})

it('只允许向当前任务授权的在线执行器派发，确认期间换版本不提交',async()=>{
 const {state,app}=dialog('member',{id:'t',version:4,dispatch_device_ids:['ok','old','paused','offline']})
 const worker={id:'ok',name:'OK',capabilities:['execute'],enabled:true,online:true}
 state.data={devices:[worker,{...worker,id:'old',revoked:true},{...worker,id:'other'},
   {...worker,id:'paused',paused:true},{...worker,id:'offline',online:false}],requests:[]}
 state.task={id:'t',version:4,ai_execution_confirmed:true,status:'todo'}
 expect(state.devices.map((d:any)=>d.id)).toEqual(['ok'])
 let confirm!:()=>void
 vi.mocked(ElMessageBox.confirm).mockImplementationOnce(()=>new Promise(resolve=>{confirm=()=>resolve('confirm')}))
 const request=state.operate(worker,'send')
 state.task={...state.task,version:5}
 confirm()
 await request
 expect(fetch).toHaveBeenCalledTimes(2)
 app.unmount()
})
