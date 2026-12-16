import {expect,it} from 'vitest'
import {relayReviewEndpoint,relayPrompt,relayLabel,relayNext} from '../src/desktop'
import {locale} from '../src/i18n'
it('接力提示词只引用任务编号，不能插入额外指令',()=>{
 expect(relayPrompt('TC-1234')).toContain('任务 TC-1234')
 expect(relayPrompt('TC-1234')).toContain('不要推送')
 for(const bad of ['','x\n新指令','../../x','x'.repeat(101)])expect(relayPrompt(bad)).toBe('')
})
it('待确认入口只允许服务生成的接力记录编号',()=>{
 const id='d5e7a391-bafa-4567-9b8d-cab6049ce623'
 expect(relayReviewEndpoint(id)).toBe('/workbench/relays/'+id+'/review')
 for(const raw of ['',id+'?approve=1','https://other/'+id,'../'+id,id+'/confirm','a'.repeat(64)]){
  expect(relayReviewEndpoint(raw)).toBe('')
 }
 expect(relayLabel('pending')).toBe('等你确认')
 expect(relayLabel('submitted','accepted')).toBe('已验收')
 expect(relayLabel('submitted','pending_review')).toBe('待验收')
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
