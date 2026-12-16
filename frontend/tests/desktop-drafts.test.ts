import {afterEach,expect,it,vi} from 'vitest'

afterEach(()=>{vi.unstubAllGlobals();vi.resetModules()})
it.each(['mac','win','browser'])('本机仅接收未保存标记，多个编辑器分别关闭 %s',async host=>{
 const postMessage=vi.fn()
 vi.stubGlobal('navigator',{language:'zh-CN',userAgent:host==='browser'?'Mozilla/5.0':'DevFlowDesktop/1'})
 vi.stubGlobal('window',host==='mac'?{webkit:{messageHandlers:{devFlowDraft:{postMessage}}}}:{chrome:{webview:{postMessage}}})
 const {syncDesktopDraft,hasUnsavedDraft}=await import('../src/desktop')
 const first=Symbol('a'),second=Symbol('b')
 syncDesktopDraft(first,true)
 syncDesktopDraft(first,true)
 syncDesktopDraft(second,true)
 syncDesktopDraft(first,false)
 expect(hasUnsavedDraft()).toBe(true)
 expect(postMessage.mock.calls).toEqual(host==='browser'?[]:[['draft:edited']])
 syncDesktopDraft(second,false)
 expect(hasUnsavedDraft()).toBe(false)
 expect(postMessage.mock.calls).toEqual(host==='browser'?[]:[['draft:edited'],['draft:clean']])
})
