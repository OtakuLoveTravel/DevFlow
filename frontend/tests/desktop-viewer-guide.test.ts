import {createSSRApp} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {afterEach,expect,it,vi} from 'vitest'
import {locale} from '../src/i18n'
import Feature01 from '../src/components/Feature01.vue'

vi.mock('../src/stores/workspace',()=>({useWorkspace:()=>({user:{id:'sample',role:'viewer'}})}))
vi.mock('../src/api/client',()=>({api:vi.fn(async()=>({}))}))
afterEach(()=>{locale.value='zh-CN'})

it.each(['zh-CN','en-US'] as const)('只读账号可查看设备，隐藏无法完成的插件安装和新增订阅 %s',async lang=>{
 locale.value=lang
 const html=await renderToString(createSSRApp(Feature01))
 expect(html).toContain(lang==='zh-CN'?'只读账号':'read-only access')
 expect(html).toContain(lang==='zh-CN'?'我的设备':'My devices')
 expect(html).not.toMatch(/Codex|tasks:read|安装前核对|Install a plugin|复制对话示例|Copy example/)
 if(lang==='en-US')expect(html).not.toMatch(/[一-龥]/)
})
