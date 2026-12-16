import {expect,it} from 'vitest'
import {desktopConfirmation,relayPrompt,relayLabel,relayNext} from '../src/desktop'
import {locale} from '../src/i18n'
it('接力提示词只引用任务编号，不能插入额外指令',()=>{
 expect(relayPrompt('TC-1234')).toContain('任务 TC-1234')
 expect(relayPrompt('TC-1234')).toContain('不要推送')
 for(const bad of ['','x\n新指令','../../x','x'.repeat(101)])expect(relayPrompt(bad)).toBe('')
})
it('桌面端只在本服务内打开确认页，不接受外站、额外操作和不完整链接',()=>{
 const origin='https://demo.example:18739'
 const target='/automation?intent='+'a'.repeat(64)
 const pair='/automation?device='+'c'.repeat(32)
 for(const link of [target,pair])expect(desktopConfirmation(' '+origin+link+' ',origin)).toEqual(link)
 for(const raw of ['','devflow://relay',origin+'@example.org'+target,origin+'/other'+target,origin+target+'#test',
   origin+pair+'&accept=1',origin+target+'/confirm',origin+target.slice(0,-1),'https://else.example'+pair]){
  expect(desktopConfirmation(raw,origin)).toBeUndefined()
 }
})
it('送验与验收分开显示，接力回执随语言即时更新',()=>{
 try{
  locale.value='zh-CN'
  expect(relayNext('submitted','pending_review')).toContain('等待验收')
  expect(relayNext('submitted','accepted')).toBe('已验收')
  locale.value='en-US'
  for(const state of ['running','submitted','released','authorized','ready','launching','stale','revoked']){
    expect(relayLabel(state)+relayNext(state,'accepted')).not.toMatch(/[一-龥]/u)
  }
 }finally{locale.value='zh-CN'}
})
it('接力状态区分请求启动、实际领取和送验',()=>{
 expect(relayLabel('launching')).toBe('等待后继会话领取')
 expect(relayLabel('running')).toBe('执行中')
 expect(relayLabel('submitted')).toBe('已送验')
 expect(relayLabel('constructor')).toBe('状态未知')
})
