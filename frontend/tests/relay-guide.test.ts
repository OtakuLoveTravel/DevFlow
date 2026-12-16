import {afterEach,expect,it,vi} from 'vitest'
import {createSSRApp} from 'vue'
import {renderToString} from 'vue/server-renderer'
import DesktopRelay from '../src/components/DesktopRelay.vue'
import {locale} from '../src/i18n'

const query=vi.hoisted(()=>({relay:'1',guide:''}))
vi.mock('vue-router',()=>({useRoute:()=>({query})}))
vi.mock('../src/components/CodexRelayPanel.vue',()=>({default:{render:()=>null}}))
afterEach(()=>{locale.value='zh-CN'})
it.each(['zh-CN','en-US'] as const)('首次使用链接直接展开，普通接力页保持折叠 %s',async lang=>{
 locale.value=lang
 const render=async(guide:string)=>{
   query.guide=guide
   const app=createSSRApp(DesktopRelay)
   app.component('RouterLink',{props:['to'],template:'<a :href="to"><slot/></a>'})
   return renderToString(app)
 }
 expect(await render('')).not.toMatch(/<details[^>]* open/)
 const html=await render('1')
 expect(html).toMatch(/<details[^>]* open/)
 expect(html).toContain('href="/"')
 expect(html).toContain('href="/feature-01"')
 expect(html).toContain(lang==='zh-CN'?'对话处理权限':'task permissions')
 if(lang==='en-US')expect(html).not.toMatch(/[一-龥]/)
})
