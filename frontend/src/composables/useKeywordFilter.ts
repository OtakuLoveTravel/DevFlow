import {computed,ref,toValue,watch,type MaybeRefOrGetter} from 'vue'
import {usePagination} from './usePagination'
import type {SortValues} from './tableSort'
import type {Row} from '../domain'

function visibleText(value:unknown):string{
 if(Array.isArray(value))return value.map(visibleText).join(' ')
 return typeof value==='string'||typeof value==='number'||typeof value==='boolean'?String(value):''
}
/** 只检索调用方明确提供的可见值，绝不序列化整行对象或私密字段。 */
export function matchesKeyword(keyword:string,...values:unknown[]){
 const needle=keyword.trim().toLocaleLowerCase()
 return !needle||values.some(value=>visibleText(value).toLocaleLowerCase().includes(needle))
}
export function useKeywordFilter<T>(rows:MaybeRefOrGetter<T[]>,fields:(row:T)=>unknown[]){
 const keyword=ref('')
 const filteredRows=computed(()=>toValue(rows).filter(row=>matchesKeyword(keyword.value,...fields(row))))
 return {keyword,filteredRows}
}
export function useKeywordPagination<T extends Row>(rows:MaybeRefOrGetter<T[]>,fields:(row:T)=>unknown[],values?:SortValues){
 const search=useKeywordFilter(rows,fields),pagination=usePagination(search.filteredRows,values)
 watch(search.keyword,()=>pagination.page.value=1,{flush:'sync'})
 return {...search,...pagination}
}
