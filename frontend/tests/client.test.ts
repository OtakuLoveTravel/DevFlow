import { describe, it, expect, vi, beforeEach } from 'vitest'
import { api, ApiError, setCsrfToken, consumeSSE } from '../src/api/client'
import { statusLabel, allowedActions, isOverdue, parseSkills, endExclusive } from '../src/domain'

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
 it('日期区间含结束日，跨月跨年正确转换API右开边界',()=>{expect(endExclusive('2026-12-31')).toBe('2027-01-01');expect(endExclusive('2024-02-29')).toBe('2024-03-01')})
 it('技能标签去重且移除空项',()=>expect(parseSkills(' Python， Vue,Python, ')).toEqual(['Python','Vue']))
})

describe('固定周报快照呈现',()=>{
 it('snapshot 布尔标记不能覆盖周报正文与逐人成果',async()=>{
  const {weeklyReportData}=await import('../src/domain')
  const report={snapshot:true,team_name:'研发一组',by_member:[{user_id:'alice',accepted:2}],tasks:[{id:'task-1',title:'已验收任务'}]}
  expect(weeklyReportData(report)).toEqual(report)
  expect(weeklyReportData(report).by_member).toHaveLength(1)
 })
 it('仅解包实际对象，未生成预览和空结果均正常',async()=>{
  const {weeklyReportData}=await import('../src/domain')
  expect(weeklyReportData({snapshot:false,by_member:[]})).toEqual({snapshot:false,by_member:[]})
  expect(weeklyReportData({data:{team_name:'团队',by_member:[]}})).toEqual({team_name:'团队',by_member:[]})
  expect(weeklyReportData(null)).toEqual({})
 })
})

describe('任务类型字段与人工草稿保护',()=>{
 it('输入一个缺陷字段后，其他标准字段仍然保留',async()=>{
  const {taskFieldDefinitions}=await import('../src/domain')
  expect(taskFieldDefinitions('bug',{}).map(f=>f.key)).toEqual(['environment','steps','expected','actual','impact','verification'])
  expect(taskFieldDefinitions('bug',{steps:'点击保存时失败'}).map(f=>f.key)).toEqual(['environment','steps','expected','actual','impact','verification'])
 })
 it('已有中文字段及自定义键都可见，兼容旧模板',async()=>{
  const {taskFieldDefinitions}=await import('../src/domain')
  const fields=taskFieldDefinitions('bug',{'复现步骤':'打开页面',custom:'补充'})
  expect(fields.some(f=>f.key==='复现步骤')).toBe(true)
  expect(fields.some(f=>f.key==='steps')).toBe(false)
  expect(fields.some(f=>f.key==='verification')).toBe(true)
  expect(fields.some(f=>f.key==='custom')).toBe(true)
 })
 it('人工编辑只提交实际差异，不提交项目归属和只读字段',async()=>{
  const {editableTaskPatch}=await import('../src/domain')
  const previous={id:'t1',project_id:'p1',owner_team_id:'team1',title:'旧标题',description:'原说明',fields:{steps:'重现'},assignee_id:'alice',collaborator_ids:[]}
  const edited={...previous,title:'人工标题',project_id:'p2',fields:{steps:'重现'}}
  expect(editableTaskPatch(previous,edited)).toEqual({title:'人工标题'})
  expect(editableTaskPatch(previous,{...previous,fields:{steps:'人工补充'}})).toEqual({fields:{steps:'人工补充'}})
  expect(editableTaskPatch(previous,previous)).toEqual({})
 })
})

describe('负责人推荐覆盖留痕',()=>{
 it('只查看推荐后通过普通下拉更换负责人，提交仍携带批次编号',async()=>{
  const {applyRecommendationBatch,editableTaskPatch}=await import('../src/domain')
  const form:Record<string,any>={project_id:'p1',assignee_id:'alice'}
  const candidates=applyRecommendationBatch(form,[{user_id:'alice',recommendation_id:'rec-batch-1'}])
  expect(candidates).toHaveLength(1)
  expect(form.assignee_id).toBe('alice')
  form.assignee_id='bob'
  expect(editableTaskPatch({project_id:'p1',assignee_id:'alice'},form)).toEqual({assignee_id:'bob',recommendation_id:'rec-batch-1'})
 })
 it('项目切换清除旧推荐批次和候选，不能跨项目复用',async()=>{
  const {applyRecommendationBatch}=await import('../src/domain')
  const form:Record<string,any>={project_id:'p1',assignee_id:'bob'}
  let candidates=applyRecommendationBatch(form,[{user_id:'alice',recommendation_id:'rec-old'}])
  form.project_id='p2';candidates=applyRecommendationBatch(form,[])
  expect(form).not.toHaveProperty('recommendation_id')
  expect(candidates).toEqual([])
 })
})
