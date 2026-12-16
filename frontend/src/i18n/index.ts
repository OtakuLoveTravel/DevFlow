import {ref} from 'vue'

export type Locale = 'zh-CN' | 'en-US'
const key = 'devflow.locale'
const catalogs = import.meta.glob<Record<string,string>>('./*.json', {eager:true, import:'default'})
const english:Record<string,string> = Object.assign(Object.create(null), ...Object.values(catalogs))

export function chooseLocale(saved:string|null, languages:readonly string[]):Locale {
 if(saved==='zh-CN'||saved==='en-US')return saved
 for(const language of languages){
  const primary=language.toLowerCase().split('-')[0]
  if(primary==='en')return 'en-US'
  if(primary==='zh')return 'zh-CN'
 }
 return 'zh-CN'
}

export function desktopLocale(ua:string):Locale|undefined {
 return ua.match(/\bDevFlowDesktop\/1 DevFlowLocale\/(zh-CN|en-US)(?:\s|$)/)?.[1] as Locale|undefined
}

function initialLocale():Locale {
 if(typeof window==='undefined')return 'zh-CN'
 let saved=null
 try{saved=localStorage.getItem(key)}catch{/* 隐私模式仍可按浏览器语言显示 */}
 return chooseLocale(saved??desktopLocale(navigator.userAgent||'')??null,navigator.languages?.length?navigator.languages:[navigator.language])
}
export const locale=ref<Locale>(initialLocale())
export function setLocale(value:Locale){
 locale.value=value
 try{localStorage.setItem(key,value)}catch{/* 禁用存储时仅当前页面生效 */}
}

// 中文原文即键。只对开发者提供的模板做一次插值，不解析变量中的内容。
export function t(source:string,values?:Record<string,unknown>):string {
 const template=locale.value==='en-US' ? english[source]??source : source
 return values ? template.replace(/\{(\w+)\}/g,(match,key)=>Object.hasOwn(values,key)?String(values[key]):match) : template
}
