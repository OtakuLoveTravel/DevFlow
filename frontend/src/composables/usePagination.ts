import {computed,ref,shallowRef,watch,type Ref} from 'vue'
import {clampPage,type Row} from '../domain'
import {sortedTableRows,type TableOrder,type SortChange,type SortValues} from './tableSort'
export function usePagination(rows:Ref<Row[]>,values:SortValues={}){
 const page=ref(1),pageSize=ref(20)
 const tableSort=shallowRef<TableOrder>()
 const orderedRows=computed(()=>sortedTableRows(rows.value,tableSort.value,values))
 const pagedRows=computed(()=>orderedRows.value.slice((page.value-1)*pageSize.value,page.value*pageSize.value))
 function onSortChange({prop,order}:SortChange){
  tableSort.value=prop&&order?{prop,order}:undefined
  page.value=1
 }
 function resetSort(){onSortChange({order:null})}
 watch(pageSize,()=>page.value=1)
 watch(()=>rows.value.length,()=>page.value=clampPage(page.value,rows.value.length,pageSize.value))
 return {page,pageSize,pagedRows,tableSort,onSortChange,resetSort}
}
