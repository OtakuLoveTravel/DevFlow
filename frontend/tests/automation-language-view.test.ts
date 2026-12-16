import {afterEach,expect,it,vi} from 'vitest'
import {createPinia} from 'pinia'
import {createSSRApp} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {locale} from '../src/i18n'
import WorkbenchRows from '../src/components/WorkbenchRows.vue'
import LanguageSwitch from '../src/components/LanguageSwitch.vue'

vi.mock('../src/automation',()=>({
 useAutomationData:()=>({value:{items:[{
  title:'登录',number:'A-1',project:'测试项目',id:'task',due_date:'2026-12-16',
  return_reason:'待验收',status:'in_progress',type:'development',
 }],counts:{},as_of:'2026-12-16T00:00:00Z'}})
}))
afterEach(()=>{locale.value='zh-CN'})
it('中英切换后工作台日期和按钮跟随语言，名称和退回原文保持不变',async()=>{
 for(const language of ['en-US','zh-CN'] as const){
  locale.value=language
  const english=language==='en-US'
  const html=await renderToString(createSSRApp(WorkbenchRows,{view:'created'}).use(createPinia()))
  expect(html).toContain(english?'Due 2026-12-16':'2026-12-16 截止')
  for(const text of ['测试项目','登录','待验收'])expect(html).toContain(text)
  if(english)expect(html.replace(/测试项目|登录|待验收/g,'')).not.toMatch(/[一-龥]/)
  const toggle=await renderToString(createSSRApp(LanguageSwitch).use(createPinia()))
  expect(toggle).toContain(english?'简体中文':'English')
 }
})
