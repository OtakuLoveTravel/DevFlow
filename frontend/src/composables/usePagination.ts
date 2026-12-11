import {computed,ref,watch,type Ref} from 'vue'
import {clampPage,type Row} from '../domain'
export function usePagination(rows:Ref<Row[]>){
 const page=ref(1),pageSize=ref(20)
 const pagedRows=computed(()=>rows.value.slice((page.value-1)*pageSize.value,page.value*pageSize.value))
 watch(pageSize,()=>page.value=1)
 watch(()=>rows.value.length,()=>page.value=clampPage(page.value,rows.value.length,pageSize.value))
 return {page,pageSize,pagedRows}
}
