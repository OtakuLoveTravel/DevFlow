import {describe,it,expect} from 'vitest'
import {effectScope,ref,nextTick} from 'vue'
import {useQuickFilter,useQuickKeywordPagination} from '../src/composables/useQuickFilters'

describe('场景快捷筛选与关键词、分页组合',()=>{
 it('关键词与快捷项取交集、先筛选再分页、切换不清关键词',async()=>{
  const scope=effectScope();const state=scope.run(()=>useQuickKeywordPagination(ref([{id:'a',name:'接口一',active:true},{id:'b',name:'接口二',active:false},{id:'c',name:'前端',active:true}]),r=>[r.name],()=>[{value:'enabled',label:'已启用',matches:r=>r.active===true},{value:'disabled',label:'已停用',matches:r=>r.active===false}]))!
  state.keyword.value='接口';state.page.value=4;state.quick.value='disabled';await nextTick()
  expect(state.keyword.value).toBe('接口');expect(state.page.value).toBe(1);expect(state.pagedRows.value.map(r=>r.id)).toEqual(['b'])
  expect(state.quickOptions.value.map(o=>o.count)).toEqual([2,1,1]);state.quick.value='all';expect(state.filteredRows.value.map(r=>r.id)).toEqual(['a','b']);scope.stop()
 })
 it('只处理传入授权数据，空集合可复位且不读取私密字段',()=>{
  const scope=effectScope();const state=scope.run(()=>useQuickKeywordPagination(ref([{id:'mine',name:'本人',secret:'不能按此搜索'}]),r=>[r.name],()=>[{value:'none',label:'没有匹配',matches:()=>false}]))!
  state.quick.value='none';expect(state.filteredRows.value).toEqual([]);state.quick.value='all';state.keyword.value='不能按此搜索';expect(state.filteredRows.value).toEqual([]);scope.stop()
 })
 it('切换数据区域时不保留无效快捷项，复位只改变快捷项',async()=>{
  const scope=effectScope();const section=ref('one');const state=scope.run(()=>useQuickFilter(ref([{id:'a'}]),()=>section.value==='one'?[{value:'one',label:'一',matches:()=>true}]:[{value:'two',label:'二',matches:()=>false}]))!
  state.quick.value='one';section.value='two';await nextTick();expect(state.quick.value).toBe('all');expect(state.filteredRows.value).toHaveLength(1);scope.stop()
 })
})
