import {computed,inject,ref,shallowReactive,type Ref} from 'vue'
import {locale} from '../i18n'
import {calendarDay,calendarInfo,dayType,emptyCalendar,loadCalendar,projectEvents,systemZone,type YearCalendar} from '../workCalendar'
import type {useWorkspace} from '../stores/workspace'

const zone=ref(systemZone())
const loaded=shallowReactive(new Map<string,YearCalendar>())
const pending=new Set<string>()
export function refreshCalendarZone(){zone.value=systemZone()}

export function useWorkCalendar(project?:Ref<string|undefined>){
 const store=inject<ReturnType<typeof useWorkspace>|null>('devflow.calendar',null)
 const fallback=computed(()=>emptyCalendar(zone.value,locale.value==='en-US'))
 function calendar(day:string){
  const base=fallback.value,year=Number(day.slice(0,4))
  const key=[year,base.zone,base.english].join('/')
  const ready=loaded.get(key)
  if(ready)return ready
  if(typeof window!=='undefined'&&Number.isInteger(year)&&!pending.has(key)){
   pending.add(key)
   void loadCalendar(year,base.zone,base.english).then(value=>{
    loaded.set(key,value)
   }).catch(()=>{
    // 离线分包未缓存时，日期选择和内置放假表仍可用。下次打开允许重试。
   }).finally(()=>pending.delete(key))
  }
  return base
 }
 const selected=computed(()=>project?.value??store?.projectId??'')
 const personal=computed(()=>{
  if(!store)return []
  const people=store.projects.find(p=>p.id===selected.value)?.members
  if(!people)return store.leavePeriods
  const ids=new Set(people.map((p:{user_id:string})=>p.user_id))
  return store.leavePeriods.filter(p=>ids.has(p.user_id))
 })
 function describe(day:string){
  const year=calendar(day)
  const events=projectEvents(day,selected.value,store?.milestones||[],personal.value,year.english)
  return calendarInfo(day,year,events)
 }
 function kind(date:Date){
  const day=calendarDay(date)
  return dayType(day,zone.value,calendar(day))
 }
 return {describe,kind}
}
