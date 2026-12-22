import {describe,it,expect} from 'vitest'
import {sortTasks} from '../src/domain'
describe('任务日期排序',()=>{
 const rows=[{id:'missing',created_at:'2026-12-11T08:00:00Z'},{id:'later',start_date:'2026-12-10',due_date:'2026-12-11',created_at:'2026-12-10T08:00:00Z'},{id:'first',start_date:'2026-12-01',due_date:'2026-12-13',created_at:'2026-12-09T08:00:00Z'}]
 it('计划开始升序先排序后分页，缺失总在最后，不改变输入',()=>{expect(sortTasks(rows,'start_date','asc').map(t=>t.id)).toEqual(['first','later','missing']);expect(rows[0]!.id).toBe('missing');expect(sortTasks(rows,'start_date','desc').map(t=>t.id)).toEqual(['later','first','missing'])})
 it('计划完成与创建时间可以独立切换方向',()=>{expect(sortTasks(rows,'due_date','asc').map(t=>t.id)).toEqual(['later','first','missing']);expect(sortTasks(rows,'created_at','desc').map(t=>t.id)).toEqual(['missing','later','first'])})
 it('同时间使用稳定次序，非法和空日期均在最后',()=>{expect(sortTasks([{id:'b',start_date:'2026-12-01'},{id:'a',start_date:'2026-12-01'},{id:'c',start_date:'invalid'}],'start_date','asc').map(t=>t.id)).toEqual(['a','b','c']);expect(sortTasks([],'created_at','asc')).toEqual([])})
})
