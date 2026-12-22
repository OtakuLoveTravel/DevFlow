// 国务院办公厅公布的中国大陆放假调休安排。区间包含首尾，末列为补班日。
// 公告链接和跨年度维护方式见 docs/calendar-and-leave.md。
const mainland:[string,string,string,string,string[]?][]=[
 ['2025-01-01','2025-01-01','元旦','New Year'],
 ['2025-01-28','2025-02-04','春节','Spring Festival',['2025-01-26','2025-02-08']],
 ['2025-04-04','2025-04-06','清明节','Qingming'],
 ['2025-05-01','2025-05-05','劳动节','Labour Day',['2025-04-27']],
 ['2025-05-31','2025-06-02','端午节','Dragon Boat Festival'],
 ['2025-10-01','2025-10-08','国庆中秋','National Day & Mid-Autumn',['2025-09-28','2025-10-11']],
 ['2026-01-01','2026-01-03','元旦','New Year',['2026-01-04']],
 ['2026-02-15','2026-02-23','春节','Spring Festival',['2026-02-14','2026-02-28']],
 ['2026-04-04','2026-04-06','清明节','Qingming'],
 ['2026-05-01','2026-05-05','劳动节','Labour Day',['2026-05-09']],
 ['2026-06-19','2026-06-21','端午节','Dragon Boat Festival'],
 ['2026-09-25','2026-09-27','中秋节','Mid-Autumn Festival'],
 ['2026-10-01','2026-10-07','国庆节','National Day',['2026-09-20','2026-10-10']],
 ['2027-01-01','2027-01-03','元旦','New Year'],
 ['2027-02-05','2027-02-13','春节','Spring Festival',['2027-01-31','2027-02-14']],
 ['2027-04-03','2027-04-05','清明节','Qingming'],
 ['2027-05-01','2027-05-05','劳动节','Labour Day',['2027-05-08']],
 ['2027-06-09','2027-06-09','端午节','Dragon Boat Festival'],
 ['2027-09-15','2027-09-15','中秋节','Mid-Autumn Festival'],
 ['2027-10-01','2027-10-07','国庆节','National Day',['2027-09-26','2027-10-09']]
]
export function systemZone(){
 return Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC'
}
function official(day:string,zone:string){
 if(!['Asia/Shanghai','Asia/Urumqi','Asia/Chongqing','Asia/Chungking','Asia/Harbin','Asia/Kashgar','PRC'].includes(zone))return
 return mainland.find(([start,end,,,days])=>(start<=day&&day<=end)||days?.includes(day))
}

export interface YearCalendar{
 zone:string
 english:boolean
 holidays:Set<string>
 terms:Map<string,string>
 events:Map<string,string[]>
 weekend:number[]
}
export function emptyCalendar(zone:string,english:boolean):YearCalendar{
 return {zone,english,holidays:new Set(),terms:new Map(),events:new Map(),weekend:[6,7]}
}

export type DayType='work'|'rest'|'holiday'|'makeup'

// 日期选择器传入当地日历格的零点。转成 UTC 时间戳会把东半球的日期提前一天。
export function calendarDay(d:Date){
 return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')
}
export function dayType(value:Date|string,zone='Asia/Shanghai',calendar?:YearCalendar):DayType{
 const day=typeof value==='string'?value:calendarDay(value)
 const plan=official(day,zone)
 if(plan)return plan[4]?.includes(day)?'makeup':'holiday'
 if(calendar?.holidays.has(day))return 'holiday'
 const weekday=typeof value==='string'?new Date(day+'T12:00:00Z').getUTCDay():value.getDay()
 return (calendar?.weekend||[6,7]).includes(weekday||7)?'rest':'work'
}
const labels={
 work:['工作日','Workday'],rest:['休息日','Rest day'],
 holiday:['放假休息','Holiday'],makeup:['调休上班','Make-up workday']
}
export function dayLabel(kind:DayType,english:boolean){return labels[kind][english?1:0]}
export function dayMark(kind:DayType,english:boolean){
 return (kind==='work'||kind==='makeup')?(english?'W':'班'):(english?'R':'休')
}

export function projectEvents(day:string,projectId:string,milestones:Record<string,any>[],periods:Record<string,any>[],english:boolean){
 const items:string[]=[]
 for(const milestone of milestones){
  if(milestone.due_date===day&&(!projectId||milestone.project_id===projectId))items.push(milestone.name)
 }
 for(const p of periods){
  if(p.start_date<=day&&day<=p.end_date){
   const kind=p.kind==='vacation'?(english?'Vacation':'休假'):(english?'Leave':'请假')
   items.push(p.user_name+' '+kind)
  }
 }
 return items
}

export function calendarInfo(day:string,calendar:YearCalendar,extra:string[]=[]){
 const {zone,english}=calendar
 const kind=dayType(day,zone,calendar)
 const plan=official(day,zone)
 const term=calendar.terms.get(day)
 const names=calendar.events.get(day)||[]
 const holiday=plan?.[english?3:2]
 const items=[...new Set([...names,term,holiday,...extra].filter((s):s is string=>!!s))]
 const personal=extra[0]?.match(/ (休假|请假|Vacation|Leave)$/)?.[1]
 const caption=term||names[0]||holiday||personal||extra[0]||''
 return {kind,caption,title:[dayLabel(kind,english),...items].join(' · '),more:items.length>1,event:extra.length>0}
}

// 只在日历展示时加载天文算法及节日规则。缓存不包含任何用户或项目数据。
export async function loadCalendar(year:number,zone:string,english:boolean){
 const {populateCalendar}=await import('./calendarEvents')
 return populateCalendar(year,zone,english)
}
