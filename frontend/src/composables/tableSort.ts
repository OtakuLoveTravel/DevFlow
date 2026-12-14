import type {Row} from '../domain'

export type TableOrder = {prop:string; order:'ascending'|'descending'}
export type SortChange = {prop?:string|null; order:TableOrder['order']|null}
export type SortValues = Record<string,(row:Row)=>unknown>

/** 纯日期按业务日零点，带时区的时间按实际时刻比较。工时使用未格式化的分钟数。 */
export function timeValue(value:unknown):number|null{
 if(typeof value==='number')return Number.isFinite(value)?value:null
 if(typeof value!=='string')return null
 const text=value.trim(),day=text.slice(0,10)
 if(!/^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}.*)?$/.test(text))return null
 const midnight=Date.parse(day+'T00:00:00Z')
 if(!Number.isFinite(midnight)||new Date(midnight).toISOString().slice(0,10)!==day)return null
 const instant=text.length===10?midnight-8*3600000:Date.parse(text)
 return Number.isFinite(instant)?instant:null
}

/** 排序只调整展示次序。空值双向排末尾，同一时间保留原次序。 */
export function sortedTableRows<T extends Row>(rows:T[],sort?:TableOrder,values:SortValues={}):T[]{
 if(!sort)return rows
 const {prop,order}=sort
 const read=Object.hasOwn(values,prop)?values[prop]:(row:Row)=>row[prop]
 const direction=order==='ascending'?1:-1
 return rows.map(row=>({row,value:timeValue(read(row))})).sort((a,b)=>{
  if(a.value===null)return b.value===null?0:1
  if(b.value===null)return -1
  return (a.value-b.value)*direction
 }).map(item=>item.row)
}
