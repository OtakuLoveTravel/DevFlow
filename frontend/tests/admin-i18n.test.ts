import {it, expect, afterEach} from 'vitest'
import {locale} from '../src/i18n'
import {dispatchLabel, subscriptionPrompt, clientSummary} from '../src/automation'
afterEach(()=>{locale.value='zh-CN'})
it('translates delivery states and prompts without changing protocol values',()=>{
  locale.value='en-US'
  expect(dispatchLabel({status:'sent'})).toBe('Sent')
  expect(dispatchLabel({status:'preview',error:'未配置'})).toBe('Not configured')
  expect(clientSummary([])).toBe('Current activity unknown')
  expect(subscriptionPrompt('https://example.org/订阅')).toContain('https://example.org/订阅')
  expect(subscriptionPrompt(null)).toBe('')
  locale.value='zh-CN'
  expect(dispatchLabel({status:'sent'})).toBe('已发送')
})
