import {describe,it,expect} from 'vitest'
import {effectScope,ref,nextTick} from 'vue'
import {matchesKeyword,useKeywordFilter,useKeywordPagination} from '../src/composables/useKeywordFilter'

describe('可见字段关键词过滤',()=>{
 it('trim和大小写不敏感，显式可见字段任一匹配，空值和清空恢复',()=>{
  expect(matchesKeyword(' AbC ','项目ABC',null)).toBe(true)
  expect(matchesKeyword('客户',undefined,['甲客户','乙'])).toBe(true)
  expect(matchesKeyword('  ',null)).toBe(true)
  expect(matchesKeyword('secret',{password:'secret'})).toBe(false)
 })
 it('先过滤后分页，搜索与清空都回第一页且不读取私密字段',async()=>{
  const scope=effectScope();const rows=ref(Array.from({length:45},(_,i)=>({id:String(i),name:i===44?'目标 CLIENT':'普通项目',password:'不可搜索的密钥'})))
  const state=scope.run(()=>useKeywordPagination(rows,row=>[row.name]))!
  state.page.value=3;expect(state.pagedRows.value).toHaveLength(5)
  state.keyword.value=' client ';expect(state.page.value).toBe(1);expect(state.filteredRows.value.map(r=>r.id)).toEqual(['44']);expect(state.pagedRows.value[0]?.id).toBe('44')
  state.keyword.value='不可搜索的密钥';expect(state.filteredRows.value).toEqual([])
  state.keyword.value='';await nextTick();expect(state.page.value).toBe(1);expect(state.filteredRows.value).toHaveLength(45)
  scope.stop()
 })
 it('getter数据变化响应式且不修改原列表',()=>{
  const scope=effectScope(),rows=ref([{name:'甲'},{name:'乙'}]);const state=scope.run(()=>useKeywordFilter(()=>rows.value,row=>[row.name]))!
  state.keyword.value='甲';expect(state.filteredRows.value).toEqual([{name:'甲'}]);expect(rows.value).toHaveLength(2)
  rows.value=[{name:'丙'}];expect(state.filteredRows.value).toEqual([]);scope.stop()
 })
})
