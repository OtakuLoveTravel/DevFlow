import {ref,shallowRef,onMounted,onUnmounted,watch} from 'vue'
import {Body,Equator,Horizon,Observer} from 'astronomy-engine'
import {api} from './api/client'

interface Weather {at:number;code:number;cloud:number;temperature:number}
export interface OfficeEnvironment{
 city?:string|null;timezone?:string;latitude?:number;longitude?:number
 weather?:Weather|null;offset?:number
}

export function useOfficeEnvironment(ready:()=>boolean){
 const environment=shallowRef<OfficeEnvironment>({})
 let controller:AbortController|undefined, timer:number|undefined
 function stop(){
  window.clearTimeout(timer)
  controller?.abort()
  controller=undefined
 }
 async function refresh(){
  stop()
  if(!ready()||document.hidden)return
  const request=controller=new AbortController()
  const timeout=window.setTimeout(()=>request.abort(),10000)
  let retry=180
  try{
   const data=await api('/office/environment','GET',undefined,{signal:request.signal})
   if(controller!==request||!Number.isFinite(data?.now))return
   const {city,timezone,latitude,longitude,weather,now,refresh_in}=data
   environment.value={city,timezone,latitude,longitude,weather,offset:now-Date.now()}
   retry=Math.max(10,Math.min(900,refresh_in||900))
  }catch{
   // 天气源和工位数据独立。网络异常时延续时钟与日照，不沿用失效天气。
   if(controller===request)environment.value={...environment.value,weather:null}
  }finally{
   window.clearTimeout(timeout)
   if(controller===request)timer=window.setTimeout(refresh,retry*1000)
  }
 }
 watch(ready,ok=>{if(ok)void refresh();else stop()})
 onUnmounted(stop)
 return environment
}

// 同步服务端时差时立即重读时钟，之后按校准过的整秒或整分调度，避免首帧落到上一分钟。
export function useTime(interval:number,offset:()=>number){
 const time=ref(Date.now()+offset())
 let timer:number|undefined
 function tick(){
  window.clearTimeout(timer)
  time.value=Date.now()+offset()
  timer=window.setTimeout(tick,interval-time.value%interval+10)
 }
 onMounted(tick)
 watch(offset,tick)
 onUnmounted(()=>window.clearTimeout(timer))
 return time
}
export function officeTime(utc:number,zone?:string){
 let format:Intl.DateTimeFormat
 try{
  format=new Intl.DateTimeFormat('en-GB',{timeZone:zone,hourCycle:'h23',hour:'2-digit',minute:'2-digit',second:'2-digit'})
 }catch{
  return officeTime(utc)
 }
 const text=format.format(utc)
 const [h,m,s]=text.split(':').map(Number)
 return {text,hour:(h%12+m/60+s/3600)*30,minute:(m+s/60)*6,second:s*6,h,m}
}

// Open-Meteo 使用 WMO 天气代码。晴阴以云量细分，雨雪与雾单独绘制。
export function conditions(code?:number){
 if(code===undefined)return 'unknown'
 if(code===45||code===48)return 'fog'
 if(code>=95)return 'storm'
 if(code>=71&&code<=77||code===85||code===86)return 'snow'
 if(code>=51&&code<=67||code>=80&&code<=82)return 'rain'
 if(code===3)return 'overcast'
 if(code===1||code===2)return 'cloudy'
 return code===0?'clear':'unknown'
}

const limit=(n:number)=>Math.min(1,Math.max(0,n))
export function sunlight(env:OfficeEnvironment,utc:number){
 const {latitude,longitude,timezone}=env
 if(latitude!=null&&longitude!=null){
  const date=new Date(utc)
  const observer=new Observer(latitude,longitude,0)
  const sun=Equator(Body.Sun,date,observer,true,true)
  return Horizon(date,observer,sun.ra,sun.dec,'normal').altitude
 }
 const {h,m}=officeTime(utc,timezone)
 return 60*Math.cos((h+m/60-12)*Math.PI/12)
}

export function environmentAt(env:OfficeEnvironment,utc:number){
 const altitude=sunlight(env,utc)
 const weather=env.weather&&Math.abs(utc/1000-env.weather.at)<=3600?env.weather:null
 const sky=conditions(weather?.code)
 const hazy=['rain','snow','fog','overcast'].includes(sky)
 const cloudy=limit(Math.max((weather?.cloud??0)/100,sky==='storm' ? 1 : hazy ? .85 : 0))
 const night=limit((4-altitude)/12)
 const sunset=limit(1-Math.abs(altitude-2)/12)*(1-cloudy*.83)
 const lamps=limit(Math.max(night*1.2,cloudy*.54,sunset*.55))
 const phase=night>.8?'night':altitude<12?'twilight':'day'
 return {sky,phase,night,sunset,cloudy,lamps,
  style:{'--night':night,'--sunset':sunset,'--cloud':cloudy,'--lamps':lamps,
   '--exposure':1-.46*night-.16*cloudy*(1-night)-.075*sunset}}
}
