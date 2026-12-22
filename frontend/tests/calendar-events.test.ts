import {beforeAll,describe,expect,it} from 'vitest'
import {calendarInfo,dayType,loadCalendar,projectEvents,systemZone,type YearCalendar} from '../src/workCalendar'

describe('日历使用当地时区，不平移任务的自然日',()=>{
 let cn:YearCalendar,us:YearCalendar
 beforeAll(async()=>{
  cn=await loadCalendar(2027,'Asia/Shanghai',false)
  us=await loadCalendar(2027,'America/New_York',true)
 })
 it('调班、假期、节日本日区分，未发布的年份不猜测调休',()=>{
  expect(calendarInfo('2027-01-31',cn).kind).toBe('makeup')
  expect(calendarInfo('2027-01-31',cn).title).toContain('春节')
  expect(calendarInfo('2027-02-05',cn)).toMatchObject({kind:'holiday',caption:'除夕'})
  expect(calendarInfo('2027-02-06',cn).caption).toBe('春节')
  expect(calendarInfo('2027-02-11',cn).caption).toContain('春节')
  expect(calendarInfo('2027-02-20',cn).caption).toBe('元宵节')
  expect(dayType('2029-01-31','Asia/Shanghai')).toBe('work')
  expect(dayType('2027-01-31','America/New_York')).toBe('rest')
  expect(dayType('2027-02-05','Asia/Urumqi')).toBe('holiday')
  expect(systemZone()).toBe(Intl.DateTimeFormat().resolvedOptions().timeZone)
 })
 it('节气按太阳黄经时刻折算，跨当地午夜能落在正确日期',()=>{
  expect(cn.terms.size).toBe(24)
  expect([...cn.terms.keys()].map(x=>x.slice(-2))).toEqual(
   '05 20 04 19 06 21 05 20 06 21 06 21 07 23 08 23 08 23 08 23 07 22 07 22'.split(' '))
  expect(calendarInfo('2027-02-04',cn).title).toContain('立春')
  expect(calendarInfo('2027-02-03',us).title).toContain('Spring')
  expect(calendarInfo('2027-02-04',us).title).not.toContain('Spring')
  expect(calendarInfo('2027-04-05',cn).title).toContain('清明')
 })
 it('纪念日与部分人放假不视为全员放假，国别与显示语言独立',async()=>{
  expect(calendarInfo('2027-06-01',cn)).toMatchObject({kind:'work',caption:'儿童节'})
  expect(calendarInfo('2027-09-10',cn).title).toContain('教师节')
  expect(calendarInfo('2027-12-13',cn).title).toContain('国家公祭日')
  expect(calendarInfo('2027-01-31',us).kind).toBe('rest')
  expect(calendarInfo('2027-02-05',us).kind).toBe('work')
  expect(calendarInfo('2027-07-05',us)).toMatchObject({kind:'holiday'})
  expect(calendarInfo('2027-07-05',us).title).toContain('Independence')
  const ny=await loadCalendar(2027,'America/New_York',false)
  expect(calendarInfo('2027-07-05',ny).kind).toBe('holiday')
  expect(calendarInfo('2027-01-31',ny).kind).toBe('rest')
  const neutral=await loadCalendar(2027,'UTC',false)
  expect(calendarInfo('2027-01-31',neutral).kind).toBe('rest')
  expect(calendarInfo('2027-02-04',neutral).title).toContain('立春')
 })
 it('同日项目里程碑、请休假和节气可以并存，不能带出其他项目或备注',()=>{
  const events=projectEvents('2027-02-04','p',[{project_id:'p',due_date:'2027-02-04',name:'发布'},
   {project_id:'q',due_date:'2027-02-04',name:'其他项目'}],[{user_name:'小吴',user_id:'1',kind:'leave',start_date:'2027-02-03',end_date:'2027-02-04',reason:'私事'}],false)
  const info=calendarInfo('2027-02-04',cn,events)
  for(const name of ['小吴','请假','发布','立春'])expect(info.title).toContain(name)
  expect(info.title).not.toMatch(/私事|其他项目/)
  expect(info.kind).toBe('work')
  expect(info.more).toBe(true)
 })
})
