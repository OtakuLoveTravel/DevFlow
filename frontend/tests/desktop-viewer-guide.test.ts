import {createSSRApp,h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {afterEach,expect,it,vi} from 'vitest'
import {locale} from '../src/i18n'
import Feature01 from '../src/components/Feature01.vue'

vi.mock('../src/stores/workspace',()=>({useWorkspace:()=>({user:{id:'sample',role:'viewer'}})}))
vi.mock('../src/api/client',()=>({api:vi.fn(async()=>({}))}))
afterEach(()=>{locale.value='zh-CN'})

it.each(['zh-CN','en-US'] as const)('只读账号可安装插件，查看自己的连接，不能新增订阅 %s',async lang=>{
 locale.value=lang
 const app=createSSRApp(Feature01)
 app.component('RouterLink',{setup:(_,{slots})=>()=>h('a',slots.default?.())})
 const html=await renderToString(app)
 expect(html).toContain(lang==='zh-CN'?'安装插件':'Install a plugin')
 expect(html).toContain(lang==='zh-CN'?'我的连接':'My connections')
 expect(html).toContain('Codex')
 expect(html).not.toMatch(/tasks:read|管理设备|新增订阅|Manage devices|Add subscription|复制对话示例|Copy example/)
 if(lang==='en-US')expect(html).not.toMatch(/[一-龥]/)
})
