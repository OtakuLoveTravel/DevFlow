import {afterEach,expect,it} from 'vitest'
import {createSSRApp,h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {locale} from '../src/i18n'
import OffboardingImpact,{type Impact} from '../src/components/OffboardingImpact.vue'

afterEach(()=>{locale.value='zh-CN'})
const render=(impact:Impact)=>renderToString(createSSRApp({render:()=>h(OffboardingImpact,{impact})}))
const base:Impact={credentials:[],devices:[],leases:[],relays:[],dispatches:[],accounts:[],notifications:[],subscriptions:[]}
it('没有待撤销记录时不显示空的详情入口',async()=>{
 expect(await render(base)).not.toContain('summary')
})
it('按临时编号核对设备、派单和邮件，不把停用授权当作设备停机',async()=>{
 const data:Impact={...base,credentials:[{delegated:true,project_count:1}],
  devices:[{client:'codex',mode:'interactive',credential:1}],
  leases:[{credential:1,task_number:'TC-55'}],dispatches:[{task_number:'TC-55',device:1,status:'failed'}],
  relays:[{device:1,status:'ready'}],accounts:[{verified:true}],
  notifications:[{sender:1,count:2,status:'pending'}]}
 const zh=await render(data)
 expect(zh).toContain('设备 1 · Codex · 对话执行 · 凭证 1')
 expect(zh).toContain('派单 · TC-55 · 设备 1 · 失败')
 expect(zh).toContain('邮件 × 2 · 待处理 · 发信账号 1')
 expect(zh).toContain('不在本次移交任务中')
 expect(zh).toContain('无法停止')
 locale.value='en-US'
 const en=await render(data)
 expect(en).toContain('Dispatch · TC-55 · Device 1 · Failed')
 expect(en).toContain('Issued for others')
 expect(en).not.toMatch(/[\u4e00-\u9fff]/)
})
