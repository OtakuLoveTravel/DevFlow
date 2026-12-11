import { describe, it, expect, vi, beforeEach } from 'vitest'
import { api, ApiError, setCsrfToken, consumeSSE } from '../src/api/client'
import { statusLabel, allowedActions, isOverdue, parseSkills } from '../src/domain'

describe('HTTP 客户端', () => {
 beforeEach(() => { vi.restoreAllMocks(); setCsrfToken('csrf-test') })
 it('在写操作中携带会话及 CSRF，保留结构化结果', async () => {
  const fetcher = vi.spyOn(globalThis,'fetch').mockResolvedValue(new Response(JSON.stringify({id:'t1',version:2}),{status:200}))
  const result = await api('/tasks','POST',{title:'任务'})
  expect(result.version).toBe(2)
  const options = fetcher.mock.calls[0]![1]!
  expect(options.credentials).toBe('include')
  expect(new Headers(options.headers).get('X-CSRF-Token')).toBe('csrf-test')
 })
 it('冲突错误保留错误码，不能被当作成功', async () => {
  vi.spyOn(globalThis,'fetch').mockResolvedValue(new Response(JSON.stringify({code:'VERSION_CONFLICT',message:'任务已被修改'}),{status:409}))
  await expect(api('/tasks/t1','PATCH',{})).rejects.toMatchObject({code:'VERSION_CONFLICT',status:409})
 })
 it('非 JSON 服务器错误也产生可读错误',async () => {
  vi.spyOn(globalThis,'fetch').mockResolvedValue(new Response('bad gateway',{status:502}))
  await expect(api('/tasks')).rejects.toBeInstanceOf(ApiError)
 })
 it('分段 SSE、中文及多行 data 都能恢复为完整事件',async () => {
  const chunks=['event: text_delta\ndata: {"text":"你','好"}\n\nevent: complete\ndata: {"ok":true}\n\n']
  const stream = new ReadableStream({start(c){chunks.forEach(t=>c.enqueue(new TextEncoder().encode(t)));c.close()}})
  const received:any[]=[]
  await consumeSSE(new Response(stream), x=>received.push(x))
  expect(received).toEqual([{event:'text_delta',data:{text:'你好'},id:undefined},{event:'complete',data:{ok:true},id:undefined}])
 })
})
describe('任务状态呈现',()=>{
 it('只提供角色允许的状态动作',()=>{
  expect(allowedActions({status:'todo',assignee_id:'a'}, {id:'a',role:'member'})).toContain('start')
  expect(allowedActions({status:'pending_review',acceptor_id:'b'}, {id:'a',role:'member'})).not.toContain('accept')
  expect(allowedActions({status:'pending_review',acceptor_id:'a'}, {id:'a',role:'member'})).toContain('accept')
 })
 it('取消和验收不计逾期，无日期不计逾期',()=>{
  expect(isOverdue({status:'cancelled',due_date:'2020-01-01'})).toBe(false)
  expect(isOverdue({status:'in_progress',due_date:'2020-01-01'})).toBe(true)
  expect(isOverdue({status:'todo'})).toBe(false)
  expect(statusLabel('pending_review')).toBe('待验收')
 })
 it('技能标签去重且移除空项',()=>expect(parseSkills(' Python， Vue,Python, ')).toEqual(['Python','Vue']))
})
