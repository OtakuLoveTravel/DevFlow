import { afterEach, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'
import { locale } from '../src/i18n'
import { useAutomationData, clientSummary, dispatchLabel, subscriptionPrompt } from '../src/automation'

afterEach(() => {vi.unstubAllGlobals();locale.value='zh-CN'})

it('任务确认、手工进展、历史回报都不能证明客户端正在运行', () => {
  expect(clientSummary([{phase:'ready', confirmed:true, progress:80}])).toContain('未知')
  expect(clientSummary([{phase:'missing', last_report:{created_at:'2026-12-13T10:00:00Z'}}])).toContain('未知')
  expect(clientSummary([{phase:'claimed', lease_expires_at:'2099-12-15T04:00:00Z'}])).toContain('已领取')
  expect(clientSummary([{phase:'running', lease_expires_at:'2099-12-15T04:00:00Z'}])).toContain('执行中')
})

it('只输出已配置的订阅地址，要求本人启用且不带入凭证', () => {
  expect(subscriptionPrompt(null)).toBe('')
  const prompt = subscriptionPrompt('https://devflow.test/agent-subscription')
  expect(prompt).toContain('https://devflow.test/agent-subscription')
  expect(prompt).toContain('首次订阅直接启用')
  expect(prompt).toContain('本人')
  expect(prompt).toContain('无需逐个绑定项目')
  expect(prompt).toContain('退回后自动返工')
  expect(subscriptionPrompt('https://devflow.test/agent-subscription','claude')).not.toContain('单独授权')
})

it('投递提示区分缺配置、未验证、重试、结果未知和已发送', () => {
  expect(dispatchLabel({status:'preview', error:'发件账号未配置'})).toBe('未配置')
  expect(dispatchLabel({status:'preview', error:'收件地址未验证'})).toBe('未验证')
  expect(dispatchLabel({status:'uncertain'})).toBe('待核对')
  expect(dispatchLabel({status:'retry'})).toContain('重试')
  expect(dispatchLabel({status:'sent'})).toBe('已发送')
  expect(dispatchLabel({status:'failed'})).toContain('失败')
})

it('切换范围或登录账号立即清空旧数据，旧请求不会覆盖新范围，失败可重试', async () => {
  const replies: ((value:Response)=>void)[] = []
  vi.stubGlobal('fetch', () => new Promise<Response>(resolve => replies.push(resolve)))
  const path = ref('/automation?project_id=p1'), user = ref('alice')
  const scope = effectScope()
  const data = scope.run(() => useAutomationData<string[]>(() => path.value, () => user.value))!
  try {
    path.value = '/automation?project_id=p2'
    await nextTick()
    expect(replies).toHaveLength(2)
    replies[1](Response.json(['新项目']))
    await vi.waitFor(() => expect(data.value.value).toEqual(['新项目']))
    replies[0](Response.json(['旧项目']))
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(data.value.value).toEqual(['新项目'])
    user.value = 'bob'
    await nextTick()
    expect(data.value.value).toBeNull()
    replies[2](Response.json({message:'服务异常'}, {status:503}))
    await vi.waitFor(() => expect(data.error.value).toBe('服务异常'))
    const retry = data.refresh()
    replies[3](Response.json(['新账号']))
    await retry
    expect(data.value.value).toEqual(['新账号'])
    expect(data.error.value).toBe('')
  } finally {
    scope.stop()
  }
})

it.each(['codex','claude','codebuddy'] as const)('为 %s 生成独立的订阅说明', client => {
  const prompt = subscriptionPrompt('https://devflow.test/agent-subscription', client)
  expect(prompt).toContain('--client '+client)
  expect(prompt).toContain(client==='codex'?'项目 ID':'--home ~/.'+client+'/skills')
  expect(prompt).toContain('https://devflow.test/agent-subscription')
  expect(subscriptionPrompt(null,client)).toBe('')
})

it.each(['zh-CN','en-US'] as const)('复制的指令区分首次和更新，写明客户端、独立文件与密钥边界 %s',lang=>{
  locale.value=lang
  for(const client of ['codex','claude','codebuddy'] as const){
    const text=subscriptionPrompt('https://tasks.example/agent-subscription',client)
    expect(text).toContain('--update')
    expect(text).toContain('--client '+client)
    expect(text).toContain(lang==='zh-CN'?'不要在对话中发送密钥':'Keep the key out of chat')
    expect(text.match(/https:\/\/tasks.example\/agent-subscription/g)).toHaveLength(1)
    if(lang==='en-US')expect(text).not.toMatch(/[一-龥]/)
  }
})
