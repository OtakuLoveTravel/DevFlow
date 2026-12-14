import {describe,it,expect} from 'vitest'
import {sortTasks,worklogPayload,effortEntryDescription,effortRule} from '../src/domain'
describe('任务日期排序',()=>{
 const rows=[{id:'missing',created_at:'2026-12-11T08:00:00Z'},{id:'later',start_date:'2026-12-10',due_date:'2026-12-11',created_at:'2026-12-10T08:00:00Z'},{id:'first',start_date:'2026-12-01',due_date:'2026-12-13',created_at:'2026-12-09T08:00:00Z'}]
 it('计划开始升序先排序后分页，缺失总在最后，不改变输入',()=>{expect(sortTasks(rows,'start_date','asc').map(t=>t.id)).toEqual(['first','later','missing']);expect(rows[0]!.id).toBe('missing');expect(sortTasks(rows,'start_date','desc').map(t=>t.id)).toEqual(['later','first','missing'])})
 it('计划完成与创建时间可以独立切换方向',()=>{expect(sortTasks(rows,'due_date','asc').map(t=>t.id)).toEqual(['later','first','missing']);expect(sortTasks(rows,'created_at','desc').map(t=>t.id)).toEqual(['missing','later','first'])})
 it('同时间使用稳定次序，非法和空日期均在最后',()=>{expect(sortTasks([{id:'b',start_date:'2026-12-01'},{id:'a',start_date:'2026-12-01'},{id:'c',start_date:'invalid'}],'start_date','asc').map(t=>t.id)).toEqual(['a','b','c']);expect(sortTasks([],'created_at','asc')).toEqual([])})
})
describe('真实时间段工时',()=>{
 it('区间登记按北京时间计算并兼容跨日，后端仍是计算权威',()=>{expect(worklogPayload({started_at:'2026-12-11 23:00:00',ended_at:'2026-12-12 01:00:00',note:'并行处理'},'interval')).toEqual({work_date:'2026-12-11',minutes:120,note:'并行处理',started_at:'2026-12-11T23:00:00+08:00',ended_at:'2026-12-12T01:00:00+08:00'})})
 it('旧分钟登记不带空区间字段',()=>{expect(worklogPayload({work_date:'2026-12-11',minutes:60,note:'补录',started_at:'旧值'},'duration')).toEqual({work_date:'2026-12-11',minutes:60,note:'补录'})})
 it('缺失、倒序和超过24h区间拒绝提交',()=>{for(const data of [{started_at:'2026-12-11 09:00:00'},{started_at:'2026-12-11 10:00:00',ended_at:'2026-12-11 09:00:00'},{started_at:'2026-12-11 09:00:00',ended_at:'2026-12-12 10:00:00'}])expect(()=>worklogPayload(data,'interval')).toThrow()})
 it('区分精确区间去重、日期推算和旧分钟，未把旧日志说成已精确去重',()=>{expect(effortEntryDescription({source:'manual',interval_precision:'exact',started_at:'2026-12-11T09:00:00+08:00',ended_at:'2026-12-11T11:00:00+08:00',raw_minutes:120,minutes:60})).toContain('分摊');expect(effortEntryDescription({source:'manual',minutes:60})).toContain('无法按区间去重');expect(effortEntryDescription({source:'date_derived',minutes:240})).toContain('日期推算');expect(effortRule.value).toContain('重叠')})
})
