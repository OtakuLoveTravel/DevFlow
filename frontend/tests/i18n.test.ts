import {afterEach,expect,it,vi} from 'vitest'
import {chooseLocale,desktopLocale,locale,setLocale,t} from '../src/i18n'
import {api,stream} from '../src/api/client'

afterEach(()=>{vi.unstubAllGlobals();locale.value='zh-CN'})
it('优先使用有效偏好，按浏览器候选顺序匹配语言，未知值回退中文',()=>{
 expect(chooseLocale('zh-CN',['en'])).toBe('zh-CN')
 expect(chooseLocale('invalid',['fr','en-GB'])).toBe('en-US')
 expect(chooseLocale(null,['zh-HK','en'])).toBe('zh-CN')
 expect(chooseLocale(null,['de'])).toBe('zh-CN')
})
it('首次打开采用受支持的桌面偏好，之后尊重用户选择',()=>{
 for(const lang of ['zh-CN','en-US']){
  expect(desktopLocale('Mozilla/5.0 DevFlowDesktop/1 DevFlowLocale/'+lang+' Safari')).toBe(lang)
  expect(desktopLocale('DevFlowDesktop/1 DevFlowLocale/'+lang)).toBe(lang)
 }
 for(const bad of ['DevFlowLocale/en-US','DevFlowDesktop/11 DevFlowLocale/zh-CN','DevFlowDesktop/1 DevFlowLocale/en-US2']){
  expect(desktopLocale(bad)).toBeUndefined()
 }
 expect(chooseLocale('zh-CN',['en-US'])).toBe('zh-CN')
})
it('存储不可写时仍可切换，未知词条和占位符内容保持原样',()=>{
 vi.stubGlobal('localStorage',{setItem(){throw new Error('blocked')}})
 setLocale('en-US')
 expect(t('登录')).toBe('Sign in')
 expect(t('未知{value}',{value:'$&{value}'})).toBe('未知$&{value}')
 expect(t('constructor')).toBe('constructor')
 setLocale('zh-CN')
 expect(t('登录')).toBe('登录')
})
it('普通请求和流请求使用相同的当前语言',async()=>{
 const fetch=vi.fn(async (_url:string,_options:RequestInit)=>new Response('{}'))
 vi.stubGlobal('fetch',fetch)
 setLocale('en-US')
 await api('/bootstrap')
 await stream('/stream',()=>{})
 for(const [,options] of fetch.mock.calls)expect(new Headers(options.headers).get('Accept-Language')).toBe('en-US')
})

it('跨模块词条统一且保留全部插值参数',()=>{
 const catalogs=import.meta.glob<Record<string,string>>('../src/i18n/*.json',{eager:true,import:'default'})
 const seen=new Set<string>()
 const placeholders=(value:string)=>(value.match(/\{\w+\}/g)||[]).sort()
 for(const catalog of Object.values(catalogs)){
  for(const [key,value] of Object.entries(catalog)){
   expect(seen.has(key),key).toBe(false)
   seen.add(key)
   expect(value.trim(),key).not.toBe('')
   expect(placeholders(value),key).toEqual(placeholders(key))
  }
 }
 expect(seen.has('登录')).toBe(true)
})
