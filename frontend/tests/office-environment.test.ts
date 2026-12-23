import {expect,it,vi} from 'vitest'
import {createRenderer,nextTick,ref} from 'vue'
import {conditions,environmentAt,officeTime,sunlight,useTime} from '../src/officeEnvironment'

const site={timezone:'Asia/Shanghai',latitude:30.66,longitude:104.07}
const at=(h:number,m=0,s=0)=>Date.UTC(2026,11,23,h,m,s)
const day=at(5),night=at(16)

it('跨整分校时时立即更新表盘和日照，重新对齐整秒，卸载时清理计时器',async()=>{
 vi.useFakeTimers()
 vi.setSystemTime(day-500)
 vi.stubGlobal('window',{setTimeout,clearTimeout})
 const renderer=createRenderer<object,object>({
  createElement:()=>({}),createText:()=>({}),createComment:()=>({}),parentNode:()=>null,nextSibling:()=>null,
  setText:()=>{},setElementText:()=>{},insert:()=>{},remove:()=>{},patchProp:()=>{}
 })
 const offset=ref(0)
 let time:ReturnType<typeof useTime>,light:ReturnType<typeof useTime>
 const app=renderer.createApp({setup(){
  time=useTime(1000,()=>offset.value)
  light=useTime(60000,()=>offset.value)
  return ()=>null
 }})
 try{
  app.mount({})
  vi.advanceTimersByTime(350)
  offset.value=150
  await nextTick()
  expect(time!.value).toBe(day)
  expect(light!.value).toBe(day)
  vi.advanceTimersByTime(1010)
  expect(officeTime(time!.value,site.timezone).text).toBe('13:00:01')
  expect(light!.value).toBe(day)
  expect(vi.getTimerCount()).toBe(2)
  app.unmount()
  expect(vi.getTimerCount()).toBe(0)
 }finally{
  vi.unstubAllGlobals()
  vi.useRealTimers()
 }
})

it('同一时刻按办公室时区走针，分针包含秒数，时针包含分钟和秒数',()=>{
 const wall=officeTime(at(5,15,30),site.timezone)
 expect(wall.text).toBe('13:15:30')
 expect(wall.hour).toBeCloseTo(37.75)
 expect(wall.minute).toBe(93)
 expect(wall.second).toBe(180)
 expect(officeTime(night,site.timezone)).toMatchObject({h:0,minute:0,hour:0,second:0})
 expect(officeTime(day,'America/New_York').text).toBe('00:00:00')
 expect(officeTime(Date.UTC(2026,6,23,5),'America/New_York').text).toBe('01:00:00')
 expect(officeTime(day,'Invalid/Zone')).toEqual(officeTime(day))
})
it('日照由经纬度和日期共同决定，晨昏的亮度连续过渡',()=>{
 expect(sunlight(site,day)).toBeGreaterThan(30)
 expect(sunlight(site,night)).toBeLessThan(-55)
 expect(sunlight(site,Date.UTC(2026,5,23,5))).toBeGreaterThan(sunlight(site,day)+35)
 expect(environmentAt(site,day)).toMatchObject({phase:'day',night:0,lamps:0,sky:'unknown'})
 expect(environmentAt(site,night)).toMatchObject({phase:'night',night:1,lamps:1})
 expect(environmentAt(site,at(10))).toMatchObject({phase:'twilight'})
 const a=environmentAt(site,at(10,2)),b=environmentAt(site,at(10,3))
 expect(b.style['--exposure']).toBeLessThan(a.style['--exposure'])
 expect(a.style['--exposure']-b.style['--exposure']).toBeLessThan(.03)
 expect(environmentAt({timezone:'UTC'},at(12)).phase).toBe('day')
 expect(environmentAt({timezone:'UTC'},at(0)).phase).toBe('night')
})
it('云雾雨雪随天气码变化，过期或缺失天气不伪造实时降水',()=>{
 expect([0,1,2,3,45,48,51,65,71,77,82,85,95,99,undefined].map(conditions)).toEqual([
  'clear','cloudy','cloudy','overcast','fog','fog','rain','rain','snow','snow','rain','snow','storm','storm','unknown'
 ])
 const env={...site,weather:{code:61,at:day/1000,temperature:3,cloud:92}}
 const wet=environmentAt(env,day)
 expect(wet.sky).toBe('rain')
 expect(wet.lamps).toBeGreaterThan(0)
 expect(wet.cloudy).toBe(.92)
 expect(wet.style['--exposure']).toBeLessThan(environmentAt(site,day).style['--exposure'])
 expect(environmentAt(env,day+3601*1000).sky).toBe('unknown')
 expect(environmentAt({...site,weather:null},day).sky).toBe('unknown')
})
