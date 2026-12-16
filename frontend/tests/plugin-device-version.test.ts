import {afterEach,expect,it,vi} from 'vitest'
import {createSSRApp,h,shallowRef} from 'vue'
import {renderToString} from 'vue/server-renderer'
import PluginInstall from '../src/components/PluginInstall.vue'
import {locale} from '../src/i18n'
import {useAutomationData} from '../src/automation'

vi.mock('../src/stores/workspace',()=>({useWorkspace:()=>({user:{id:'synthetic'}})}))
vi.mock('../src/automation',()=>({useAutomationData:vi.fn()}))
afterEach(()=>{vi.resetAllMocks();vi.unstubAllGlobals();locale.value='zh-CN'})

const plugin={client:'codex',version:'2.1.4',signature:{fingerprint:'test'},prompt:'install'}
const device={id:'chat',client:'codex',name:'My Codex',version:'2.1.1',capabilities:['workbench'],online:true,can_work:true}
const runner={...device,id:'worker',name:'Background',version:'2.0.0',capabilities:['execute','preflight','delivery'],can_work:false,enabled:true}
async function render(devices:unknown[],client='codex'){
 vi.stubGlobal('location',{origin:'https://example.invalid',protocol:'https:'})
 vi.mocked(useAutomationData).mockReturnValue({value:shallowRef({devices}),error:shallowRef(''),refresh:vi.fn()} as any)
 const app=createSSRApp({...PluginInstall,setup(props:any,ctx:any){
  const state=(PluginInstall as any).setup(props,ctx)
  state.manifest.value=new Map([[client,{...plugin,client}]])
  state.verified.value=true
  return state
 }},{client})
 app.component('RouterLink',{render(){return h('a',this.$slots.default?.())}})
 return renderToString(app)
}

it.each(['zh-CN','en-US'] as const)('同一客户端分别列出交互插件和后台执行器，仅交互旧版提示换会话 %s',async lang=>{
 locale.value=lang
 const html=await render([device,runner])
 const en=lang==='en-US'
 expect(html).toContain(en?'Available package v2.1.4':'可安装插件 v2.1.4')
 expect(html).toContain(en?'Last plugin report 2.1.1':'交互插件最近上报 2.1.1')
 expect(html).toContain(en?'Background worker version 2.0.0':'后台执行器版本 2.0.0')
 expect(html.match(/class="version-note"/g)).toHaveLength(1)
 expect(html).toContain(en?'restart Codex':'重启 Codex')
 expect(html).toContain(en?'no need to pair again':'无需重新配对')
 expect(html.split('Background ·').at(-1)).not.toContain('version-note')
})
it('后台执行器、未知能力、无报告、撤权、同版及新版不出现旧插件提示',async()=>{
 for(const row of [runner,{...device,capabilities:undefined},{...device,capabilities:['workbench','execute']},
   {...device,version:''},{...device,version:'2.1.4'},{...device,version:'2.10.0'},{...device,version:'unknown'},{...device,revoked:true}]){
  expect(await render([row])).not.toContain('version-note')
 }
 expect(await render([{...device,revoked:true}])).not.toContain(device.name)
 expect(await render([{...device,client:'claude'}],'claude')).not.toContain('重启 Codex')
})
