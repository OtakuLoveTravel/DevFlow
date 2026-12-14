import {t} from '../i18n'
import {computed,ref,toValue,watch,type MaybeRefOrGetter} from 'vue'
import {useKeywordFilter} from './useKeywordFilter'
import {usePagination} from './usePagination'
import type {Row} from '../domain'
export type QuickChoice<T>={value:string;label:string;matches:(row:T)=>boolean}
/** 只筛选调用方已授权且已按项目/客户限缩的数据；数量和列表使用同一输入。 */
export function useQuickFilter<T>(rows:MaybeRefOrGetter<T[]>,choices:()=>QuickChoice<T>[]){
 const quick=ref('all'),available=computed(choices)
 const quickOptions=computed(()=>[{value:'all',label:t('全部'),count:toValue(rows).length},...available.value.map(choice=>({value:choice.value,label:choice.label,count:toValue(rows).filter(choice.matches).length}))])
 const filteredRows=computed(()=>{const choice=available.value.find(option=>option.value===quick.value);return choice?toValue(rows).filter(choice.matches):toValue(rows)})
 watch(()=>available.value.map(option=>option.value).join('|'),()=>{if(quick.value!=='all'&&!available.value.some(option=>option.value===quick.value))quick.value='all'},{flush:'sync'})
 return {quick,quickOptions,filteredRows}
}
export function useQuickKeywordPagination<T extends Row>(rows:MaybeRefOrGetter<T[]>,fields:(row:T)=>unknown[],choices:()=>QuickChoice<T>[]){
 const search=useKeywordFilter(rows,fields),filters=useQuickFilter(search.filteredRows,choices),pagination=usePagination(filters.filteredRows)
 watch([search.keyword,filters.quick],()=>pagination.page.value=1,{flush:'sync'})
 return {keyword:search.keyword,...filters,...pagination}
}
