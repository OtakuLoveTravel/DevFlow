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

it('按任务状态区分送验、验收和退回，展开能阅读完整证据，保留原文',async()=>{
 const summary='完整交付原文'.repeat(60)
 const delivery={version:2,created_at:'2026-12-16T00:10:00Z',summary,test_evidence:'验证原文',
  reviews:[{result:'accept',reviewer_id:'reviewer',created_at:'2026-12-16T00:30:00Z'}]}
 const {useWorkspace}=await import('../src/stores/workspace')
 for(const language of ['zh-CN','en-US'] as const){
  locale.value=language
  const {t}=await import('../src/i18n')
  const pinia=createPinia()
  useWorkspace(pinia).users=[{id:'reviewer',name:'Reviewer'}]
  const original=await import('../src/automation')
  const stub=vi.spyOn(original,'useAutomationData')
  try{
   for(const status of ['pending_review','accepted','in_progress']){
    stub.mockReturnValue({value:{items:[{id:'t',status,title:'Test',type:'development',delivery,return_reason:'意见原文',
      allowed_actions:status==='accepted'?['return_accepted']:[]}],counts:{},as_of:'2026-12-16T01:00:00Z'}} as any)
    const html=await renderToString(createSSRApp(WorkbenchRows,{view:status==='in_progress'?'created':'review'}).use(pinia))
    expect(html).toContain(summary)
    expect(html).toContain('验证原文')
    expect(html).toContain('意见原文')
    if(status==='accepted'){
     expect(html).toContain('Reviewer')
     expect(html).toContain('2026-12-16 08:30:00')
     expect(html).toContain(t('验收后退回'))
     expect(html).not.toContain(t('已完成'))
    }else{
     expect(html).not.toContain('Reviewer')
     expect(html).not.toContain(t('验收后退回'))
    }
    if(language==='en-US')expect(html.replaceAll(summary,'').replaceAll('验证原文','').replaceAll('意见原文','')).not.toMatch(/[一-龥]/)
   }
  }finally{stub.mockRestore()}
 }
})
