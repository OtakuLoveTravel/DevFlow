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
function dialog(role:string){
 const {pinia,store}=account(role)
 const app=renderer.createApp({...DeviceManager,render:()=>h('div')},{tasks:[],target:{id:'t'}})
 app.provide(ssrContextKey,{modules:new Set()});app.use(pinia);app.mount({})
 return {state:(app as any)._instance.setupState,store,app}
}

beforeEach(()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>Response.json({devices:[],requests:[],options:[],subscriptions:[]})))
})
afterEach(()=>{locale.value='zh-CN';vi.unstubAllGlobals();vi.clearAllMocks()})

it.each(['zh-CN','en-US'] as const)('只读账号不请求设备、入口不显示管理、重连或断开操作 %s',async lang=>{
 locale.value=lang
 const {pinia}=account('viewer')
 const plugin=await renderToString(createSSRApp(Feature01).use(pinia))
 const progress=await renderToString(createSSRApp(Feature05).use(pinia))
 expect(plugin).toContain(lang==='zh-CN'?'无法连接插件或管理设备':'cannot connect plugins or manage devices')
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
