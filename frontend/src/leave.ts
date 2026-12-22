import {t} from './i18n'
import {calendarDay} from './workCalendar'
import type {Row} from './domain'

export function leaveLabel(kind:string){return kind==='vacation'?t('休假'):t('请假')}
export function overlapsLeave(period:Row,start:string,end:string){
 return period.start_date<=end&&period.end_date>=start
}

export function leaveRange(period:Row,today=calendarDay(new Date())){
 const short=(value:string)=>value.slice(0,4)===today.slice(0,4)?value.slice(5):value
 return short(period.start_date)+(period.start_date===period.end_date?'':' – '+short(period.end_date))
}

export function memberLabel(person:Row,periods:Row[],task:Row={},today=calendarDay(new Date())){
 // 未指定计划时看今天。已开始和逾期的任务仍要提示今天的假期。
 const start=task.start_date&&task.start_date>today?task.start_date:today
 const end=task.due_date&&task.due_date>start?task.due_date:start
 const relevant=periods.filter(p=>p.user_id===person.id&&overlapsLeave(p,start,end))
 return [person.name,...relevant.map(p=>leaveLabel(p.kind)+' '+leaveRange(p,today))].join(' · ')
}
