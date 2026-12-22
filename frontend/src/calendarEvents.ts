import {SearchSunLongitude} from 'astronomy-engine'
import {getTimezone} from 'countries-and-timezones'
import Holidays from 'date-holidays'
import {emptyCalendar} from './workCalendar'

const terms=[
 ['小寒','Minor Cold'],['大寒','Major Cold'],['立春','Start of Spring'],['雨水','Rain Water'],
 ['惊蛰','Awakening of Insects'],['春分','Spring Equinox'],['清明','Qingming'],['谷雨','Grain Rain'],
 ['立夏','Start of Summer'],['小满','Grain Buds'],['芒种','Grain in Ear'],['夏至','Summer Solstice'],
 ['小暑','Minor Heat'],['大暑','Major Heat'],['立秋','Start of Autumn'],['处暑','End of Heat'],
 ['白露','White Dew'],['秋分','Autumn Equinox'],['寒露','Cold Dew'],['霜降','Frost Descent'],
 ['立冬','Start of Winter'],['小雪','Minor Snow'],['大雪','Major Snow'],['冬至','Winter Solstice']
]

function weekends(country:string){
 // 新旧浏览器分别暴露 getWeekInfo() 和 weekInfo。
 const region=new Intl.Locale('und-'+country) as Intl.Locale & {
  getWeekInfo?:()=>{weekend:number[]},weekInfo?:{weekend:number[]}
 }
 return region.getWeekInfo?.().weekend||region.weekInfo?.weekend||[6,7]
}

export function populateCalendar(year:number,zone:string,english:boolean){
 const data=emptyCalendar(zone,english)
 if(!Number.isInteger(year)||year<1000||year>9999)return data
 const local=new Intl.DateTimeFormat('en-CA',{year:'numeric',month:'2-digit',day:'2-digit',timeZone:zone})
 for(const [index,labels] of terms.entries()){
  // 每年小寒起，从太阳视黄经 285° 开始每隔 15° 一个节气。
  const term=SearchSunLongitude((285+index*15)%360,new Date(Date.UTC(year,0,1+index*15)),24)
  if(term)data.terms.set(local.format(term.date),labels[english?1:0])
 }
 const country=getTimezone(zone)?.countries[0]
 if(!country)return data
 data.weekend=weekends(country)
 const rules=new Holidays(country,{
  timezone:zone,languages:english?['en']:['zh','en'],types:['public','observance']
 })
 for(const item of rules.getHolidays(year)){
  // 节气按发生时刻换算。保留同一农历规则派生的独立纪念日。
  if(country==='CN'&&item.rule.endsWith('solarterm'))continue
  const day=item.date.slice(0,10)
  if(!item.name||!day.startsWith(String(year)+'-'))continue
  // 国内只采纳公告提供的整段假期，避免将儿童节、半天假、旧的调休推算视作全天放假。
  if(country!=='CN'&&item.type==='public'&&item.date.endsWith('00:00:00')){
   data.holidays.add(day)
  }
  const labels=data.events.get(day)||[]
  if(!labels.includes(item.name))labels.push(item.name)
  data.events.set(day,labels)
 }
 return data
}
