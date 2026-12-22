import {describe,it,expect} from 'vitest'
import {calendarDay,dayType,dayLabel} from '../src/workCalendar'

describe('工作日历',()=>{
 it.each([
  ['2025-01-26','makeup'],['2025-02-04','holiday'],['2025-06-02','holiday'],
  ['2026-01-04','makeup'],['2026-02-23','holiday'],['2026-09-20','makeup'],
  ['2026-10-10','makeup'],['2026-10-11','rest'],['2026-12-31','work'],
  ['2027-01-01','holiday'],['2027-01-30','rest'],['2027-01-31','makeup'],
  ['2027-02-05','holiday'],['2027-02-13','holiday'],['2027-02-14','makeup'],
  ['2027-05-08','makeup'],['2027-06-09','holiday'],['2027-09-15','holiday'],
  ['2027-09-26','makeup'],['2027-10-07','holiday'],['2027-10-09','makeup'],
  ['2028-01-01','rest'],['2028-01-03','work']
 ])('%s 根据当年安排区分假期、调班和普通周末', (day,kind)=>{
  const value=new Date(day+'T00:00:00')
  expect(calendarDay(value)).toBe(day)
  expect(dayType(day)).toBe(kind)
  expect(dayType(value)).toBe(kind)
 })
 it('日期控件按所在日历的日期读取，跨时区不会把深夜识别为次日',()=>{
  expect(dayType(new Date(2027,0,30,23,59))).toBe('rest')
  expect(dayLabel('makeup',false)).toContain('上班')
  expect(dayLabel('work',false)).toBe('工作日')
  expect(dayLabel('holiday',false)).toContain('休息')
  expect(dayLabel('rest',true)).toBe('Rest day')
 })
})
