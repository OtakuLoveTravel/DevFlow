import {afterEach,expect,it,vi} from 'vitest'
import {createRenderer,createSSRApp,h,ssrContextKey} from 'vue'
import {createPinia} from 'pinia'
import {renderToString} from 'vue/server-renderer'
import ElementPlus,{ID_INJECTION_KEY,ZINDEX_INJECTION_KEY} from 'element-plus'
import {locale} from '../src/i18n'
import {useWorkspace} from '../src/stores/workspace'
import BackupSettings from '../src/components/BackupSettings.vue'
import BackupRestoreDialog from '../src/components/BackupRestoreDialog.vue'
import MobileInstall from '../src/components/MobileInstall.vue'

const android='Mozilla/5.0 (Linux; Android 14) Chrome/130 Mobile Safari/537.36'
const iphone='Mozilla/5.0 (iPhone) Version/18.0 Mobile/15E148 Safari/604.1'
function browser(ua:string,small=true,touch=true,standalone=false,ios=false){
 const media=new Map<string,EventTarget&{matches:boolean}>()
 const values=new Map<string,string>()
 const sessionStorage={getItem:(key:string)=>values.get(key),setItem:(key:string,value:string)=>values.set(key,value)}
 const target=Object.assign(new EventTarget(),{sessionStorage,matchMedia:(q:string)=>{
   const item=Object.assign(new EventTarget(),{matches:q.includes('width')?small:q.includes('pointer')?touch:standalone})
   media.set(q,item)
   return item
 }})
 vi.stubGlobal('navigator',{userAgent:ua,standalone:ios})
 vi.stubGlobal('window',target)
 return {target,media}
}
afterEach(()=>{vi.unstubAllGlobals();locale.value='zh-CN'})

it.each(['zh-CN','en-US'] as const)('手机菜单无安装事件时只提示可选的手动路径 %s',async lang=>{
 locale.value=lang
 for(const ua of [android,iphone]){
  browser(ua)
  const html=await renderToString(createSSRApp(MobileInstall))
  expect(html).toContain('<summary')
  expect(html).not.toMatch(/<button|<a |<input/)
  expect(html).toContain(ua===iphone?'Safari':lang==='zh-CN'?'浏览器菜单':'browser menu')
  if(lang==='en-US')expect(html).not.toMatch(/[一-龥]/)
 }
})
it('桌面、小窗、触屏电脑、大屏、应用内浏览器及独立运行时不显示安装提示',async()=>{
 for(const args of [
  ['Windows Chrome',true,true], [android,false,true],[android,true,false],[android,true,true,true],
  [iphone,true,true,false,true], [android+' DevFlowDesktop/1'], [iphone+' MicroMessenger']
 ] as const){
  browser(...args)
  expect(await renderToString(createSSRApp(MobileInstall))).not.toContain('mobile-install')
 }
})
it('手机原生安装优先，失败后展开帮助，屏幕变化与已安装事件生效，卸载移除监听',async()=>{
 const {target,media}=browser(android)
 const renderer=createRenderer<any,any>({createElement:()=>({}),createText:()=>({}),createComment:()=>({}),setText:()=>{},setElementText:()=>{},parentNode:()=>null,nextSibling:()=>null,insert:()=>{},remove:()=>{},patchProp:()=>{}})
 const app=renderer.createApp({...MobileInstall,render:()=>h('div')})
 app.provide(ssrContextKey,{modules:new Set()})
 app.mount({})
 const state=(app as any)._instance.setupState
 const prompt=vi.fn().mockRejectedValue(new Error('Unavailable'))
 const offer=()=>target.dispatchEvent(Object.assign(new Event('beforeinstallprompt',{cancelable:true}),{prompt}))
 expect(offer()).toBe(false)
 expect(state.offered).toBeTruthy()
 await state.install()
 expect(state.failed).toBe(true)
 expect(state.offered).toBeUndefined()
 const width=[...media.entries()].find(([key])=>key.includes('width'))![1]
 width.matches=false; width.dispatchEvent(new Event('change'))
 expect(state.visible).toBe(false)
 expect(offer()).toBe(true)
 width.matches=true; width.dispatchEvent(new Event('change'))
 expect(state.visible).toBe(true)
 expect(offer()).toBe(false)
 target.dispatchEvent(new Event('appinstalled'))
 expect(state.visible).toBe(false)
 expect(state.offered).toBeUndefined()
 app.unmount()
 expect(offer()).toBe(true)
 expect(await renderToString(createSSRApp(MobileInstall))).not.toContain('mobile-install')
})

it.each(['zh-CN','en-US'] as const)('管理员备份入口和对话框区分在线试恢复与停服切换 %s',async lang=>{
 locale.value=lang
 const pinia=createPinia()
 useWorkspace(pinia).user={id:'admin',role:'admin'}
 const row={id:'backup-1',created_at:'2026-12-14T07:00:00Z',files:0,imports:0}
 const app=createSSRApp({...BackupSettings,setup(props:any,context:any){
  const state=(BackupSettings as any).setup(props,context)
  state.latest.value=row
  state.selectedId.value=row.id
  return state
 }})
 app.use(pinia).use(ElementPlus)
 app.provide(ID_INJECTION_KEY,{prefix:712,current:0})
 app.provide(ZINDEX_INJECTION_KEY,{current:0})
 const html=await renderToString(app)
 expect(html).toContain(lang==='zh-CN'?'隔离试恢复':'Test restore in isolation')
 expect(html).toContain(lang==='zh-CN'?'正式切换需管理员另行停服操作':'stop the service before switching')
 expect(html).not.toMatch(/恢复备份|Restore backup/)
 const dialog=createSSRApp(BackupRestoreDialog,{backupId:row.id,createdAt:row.created_at}).use(pinia)
 dialog.component('ElDialog',{render(){return h('article',this.$slots.default?.())}})
 dialog.component('ElButton',{render(){return h('button',this.$slots.default?.())}})
 const body=await renderToString(dialog)
 expect(body).toContain(lang==='zh-CN'?'校验并试恢复':'Verify and test restore')
 expect(body).toContain(lang==='zh-CN'?'当前数据不会切换':'Live data is untouched')
 expect(body).toContain(lang==='zh-CN'?'正式切换需管理员停服操作':'stop the service before switching')
})
