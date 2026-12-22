import {afterEach,beforeEach,expect,it,vi} from 'vitest'
import {createPinia,setActivePinia} from 'pinia'
import {computed} from 'vue'
import {locale,setLocale} from '../src/i18n'
import {useWorkspace} from '../src/stores/workspace'
import {gapLabel,phaseNames} from '../src/automation'

function response(value:unknown){return new Response(JSON.stringify(value),{headers:{'content-type':'application/json'}})}
beforeEach(()=>{setActivePinia(createPinia());locale.value='zh-CN'})
afterEach(()=>{vi.unstubAllGlobals();locale.value='zh-CN'})

it('切换立即更新，旧 bootstrap 晚到不能覆盖已保存语言',async()=>{
 const store=useWorkspace()
 store.user={id:'a',locale:'zh-CN'}
 let resolve!:(v:Response)=>void
 vi.stubGlobal('fetch',vi.fn()
 .mockImplementationOnce(()=>new Promise<Response>(done=>{resolve=done}))
 .mockResolvedValueOnce(response({locale:'en-US'})).mockResolvedValueOnce(response([])))
 const stale=store.refresh()
 const writing=store.changeLocale('en-US')
 expect(locale.value).toBe('en-US')
 await writing
 resolve(response({user:{id:'a',locale:'zh-CN'}}))
 await stale
 expect(store.user?.locale).toBe('en-US')
 expect(locale.value).toBe('en-US')
})

it('保存失败回滚，旧会话延迟失败不覆盖重新登录的偏好',async()=>{
 const store=useWorkspace()
 store.user={id:'a',locale:'zh-CN'}
 let reject!:(e:Error)=>void
 vi.stubGlobal('fetch',vi.fn().mockRejectedValueOnce(new Error('offline'))
 .mockImplementationOnce(()=>new Promise((_done,fail)=>{reject=fail}))
 .mockResolvedValueOnce(response({user:{id:'b',locale:'en-US'}})).mockResolvedValueOnce(response([])))
 await expect(store.changeLocale('en-US')).rejects.toThrow()
 expect(locale.value).toBe('zh-CN')
 const writing=store.changeLocale('en-US')
 store.clearSession()
 await store.enter({id:'b'})
 reject(new Error('offline'))
 await writing
 expect(locale.value).toBe('en-US')
 expect(store.user?.id).toBe('b')
})

it('登录前选择仅保存在本机，重进时优先使用账号偏好',async()=>{
 const store=useWorkspace(),setItem=vi.fn()
 vi.stubGlobal('localStorage',{setItem})
 vi.stubGlobal('fetch',vi.fn().mockResolvedValueOnce(response({user:{id:'a',locale:'zh-CN'}})).mockResolvedValueOnce(response([])))
 await store.changeLocale('en-US')
 expect(fetch).not.toHaveBeenCalled()
 expect(setItem).toHaveBeenCalledWith('devflow.locale','en-US')
 await store.enter({id:'a'})
 expect(locale.value).toBe('zh-CN')
})

it('切换时重新渲染平台诊断与组合权限名',()=>{
 const gap='单个凭证还需授权读取任务、领取任务、回报进度、送验、上传产出、读取任务材料'
 const view=computed(()=>[phaseNames.ready,gapLabel(gap),gapLabel('任务已暂停')])
 expect([phaseNames.ready,phaseNames.missing]).toEqual(['待领取','待补充'])
 expect(view.value[1]).toBe(gap)
 setLocale('en-US')
 expect(view.value.join('')).not.toMatch(/[一-龥]/)
 setLocale('zh-CN')
 expect(view.value[1]).toBe(gap)
})
