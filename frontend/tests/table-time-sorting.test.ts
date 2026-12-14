import {describe,expect,it} from 'vitest'
import {ref} from 'vue'
import {timeValue,sortedTableRows} from '../src/composables/tableSort'
import {useKeywordPagination} from '../src/composables/useKeywordFilter'
import type {Row} from '../src/domain'

describe('表格时间排序',()=>{
 it('自然日按北京时间零点与带时区的实际时刻比较，跨年和无效日期可区分',()=>{
  expect(timeValue('2025-01-01')).toBe(timeValue('2024-12-31T16:00:00Z'))
  expect(timeValue('2025-01-01T02:00:00+08:00')).toBeLessThan(timeValue('2024-12-31T20:00:00Z')!)
  for(const v of [null,undefined,'','永久','2025-02-29','2025-13-01',Infinity,'invalid'])expect(timeValue(v)).toBeNull()
 })
 it('空值双向置底，相同日期顺序稳定，工时按数字而非显示字符串比较',()=>{
  const rows=[{id:'missing'},{id:'b',v:120},{id:'a',v:120},{id:'zero',v:0},{id:'bad',v:'—'},{id:'c',v:75}]
  expect(sortedTableRows(rows,{prop:'v',order:'ascending'}).map(r=>r.id)).toEqual(['zero','c','b','a','missing','bad'])
  expect(sortedTableRows(rows,{prop:'v',order:'descending'}).map(r=>r.id)).toEqual(['b','a','c','zero','missing','bad'])
  expect(rows[0].id).toBe('missing')
 })
 it('选时间列对全部筛选结果排序，再回首页，清除排序恢复原序且各表互相独立',()=>{
  const rows=ref<Row[]>(Array.from({length:30},(_,i)=>({id:i,title:i%2?'任务':'其他',
   completed_at:'2026-11-'+String(i+1).padStart(2,'0')})))
  rows.value[1].accepted_at='2026-12-01'
  const left=useKeywordPagination(rows,row=>[row.title],{accepted_at:r=>r.accepted_at||r.completed_at})
  const right=useKeywordPagination(rows,row=>[row.title])
  left.keyword.value='任务'
  left.pageSize.value=10
  left.page.value=2
  left.onSortChange({prop:'accepted_at',order:'descending'})
  expect(left.page.value).toBe(1)
  expect(left.pagedRows.value.map(r=>r.id)).toEqual([1,29,27,25,23,21,19,17,15,13])
  expect(right.pagedRows.value[0].id).toBe(0)
  left.onSortChange({prop:'accepted_at',order:'ascending'})
  expect(left.pagedRows.value[0].id).toBe(3)
  left.onSortChange({prop:'accepted_at',order:null})
  expect(left.pagedRows.value[0].id).toBe(1)
  expect(left.tableSort.value).toBeUndefined()
 })
})
