// 中国大陆放假调休安排。数据出处和增补方法见 docs/organization-and-login.md。
const holidays=[
 ['2025-01-01','2025-01-01'],['2025-01-28','2025-02-04'],['2025-04-04','2025-04-06'],
 ['2025-05-01','2025-05-05'],['2025-05-31','2025-06-02'],['2025-10-01','2025-10-08'],
 ['2026-01-01','2026-01-03'],['2026-02-15','2026-02-23'],['2026-04-04','2026-04-06'],
 ['2026-05-01','2026-05-05'],['2026-06-19','2026-06-21'],['2026-09-25','2026-09-27'],
 ['2026-10-01','2026-10-07'],
 ['2027-01-01','2027-01-03'],['2027-02-05','2027-02-13'],['2027-04-03','2027-04-05'],
 ['2027-05-01','2027-05-05'],['2027-06-09','2027-06-09'],['2027-09-15','2027-09-15'],
 ['2027-10-01','2027-10-07']
]
const makeup=new Set([
 '2025-01-26','2025-02-08','2025-04-27','2025-09-28','2025-10-11',
 '2026-01-04','2026-02-14','2026-02-28','2026-05-09','2026-09-20','2026-10-10',
 '2027-01-31','2027-02-14','2027-05-08','2027-09-26','2027-10-09'
])
export type DayType='work'|'rest'|'holiday'|'makeup'

// 日期选择器传入当地日历格的零点。转成 UTC 时间戳会把东半球的日期提前一天。
export function calendarDay(d:Date){
 return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')
}
export function dayType(value:Date|string):DayType{
 const day=typeof value==='string'?value:calendarDay(value)
 if(makeup.has(day))return 'makeup'
 if(holidays.some(([start,end])=>start<=day&&day<=end))return 'holiday'
 const weekday=typeof value==='string'?new Date(day+'T12:00:00Z').getUTCDay():value.getDay()
 return weekday===0||weekday===6?'rest':'work'
}
const labels={
 work:['工作日','Workday'],rest:['休息日','Rest day'],
 holiday:['放假休息','Holiday'],makeup:['调休上班','Make-up workday']
}
export function dayLabel(kind:DayType,english:boolean){return labels[kind][english?1:0]}
export function dayMark(kind:DayType,english:boolean){
 return (kind==='work'||kind==='makeup')?(english?'W':'班'):(english?'R':'休')
}
