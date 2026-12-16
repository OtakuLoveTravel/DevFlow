import {describe,it,expect,vi} from 'vitest'
import {draftPreset,entryState, projectMatch, shiftDay, saveLocal, restoreLocal, recognize, moveFocus, safeIntent} from '../src/personal'

describe('个人工作台',()=>{
 it('首次、跳过、老用户及无权限、空项目',()=>{
  expect(entryState('',0,1,false)).toBe('new')
  expect(entryState('skip',0,1,false)).toBe('skip')
  expect(entryState('',1,1,false)).toBe('existing')
  expect(entryState('',0,0,false)).toBe('noProject')
  expect(entryState('',0,0,true)).toBe('readOnly')
 })
 it('同名项目需手选，跨年与移动排序保持稳定',()=>{
  const projects=[{id:'a',name:'Test'},{id:'b',name:'Test'}]
  expect(projectMatch(projects,'Test bug','a')).toBe('')
  expect(projectMatch(projects,'No project specified','a')).toBe('a')
  expect(projectMatch(projects.slice(0,1),'Test bug')).toBe('a')
  expect(shiftDay('2026-12-31',1)).toBe('2027-01-01')
  expect(moveFocus(['a','b','c'],'a',2)).toEqual(['b','c','a'])
 })
 it('离线草稿只在同一登录会话解密',async()=>{
  const store=new Map<string,string>()
  const storage={getItem:(k:string)=>store.get(k)??null,setItem:(k:string,v:string)=>store.set(k,v)}
  await saveLocal(storage,'token-1','private-example')
  expect(JSON.stringify([...store])).not.toContain('private-example')
  expect(await restoreLocal(storage,'token-1')).toBe('private-example')
  expect(await restoreLocal(storage,'token-2')).toBe('')
 })
 it('禁用云语音，识别不可用时允许手工输入',()=>{
  const fail=vi.fn()
  expect(recognize({},'zh-CN',vi.fn(),fail)).toBeUndefined()
  expect(fail).toHaveBeenCalled()
 })
 it('确认链接拒绝跨域和过期链接',()=>{
  expect(safeIntent('https://other.test/automation?intent=abc','https://local.test')).toBe('')
  expect(safeIntent('/automation?intent=abc','https://local.test',1)).toBe('')
  expect(safeIntent('/automation?intent=abc','https://local.test')).toBe('/automation?intent=abc')
 })
})

it('只启用本地识别，设备拒绝后走文本回退',()=>{
  const fail=vi.fn(),append=vi.fn()
  class SpeechRecognition {
    processLocally=false
    start(){throw new Error('permission denied')}
  }
  recognize({SpeechRecognition},'zh-CN',append,fail)
  expect(fail).toHaveBeenCalledOnce()
  expect(append).not.toHaveBeenCalled()
})

it('切换登录后旧的加密保存不可覆盖当前会话的草稿',async()=>{
  const store=new Map<string,string>()
  const storage={getItem:(k:string)=>store.get(k)??null,setItem:(k:string,v:string)=>store.set(k,v)}
  await saveLocal(storage,'next','new')
  let current=true
  const pending=saveLocal(storage,'old','stale',()=>current)
  current=false
  await pending
  expect(await restoreLocal(storage,'next')).toBe('new')
})

it('收起后丢弃迟到的语音结果和取消错误',()=>{
  const append=vi.fn(),fail=vi.fn(),abort=vi.fn()
  let engine:any
  class SpeechRecognition {
    processLocally=false
    start(){engine=this}
    abort=abort
  }
  const recorder=recognize({SpeechRecognition},'zh-CN',append,fail)
  expect(engine.processLocally).toBe(true)
  engine.onresult({results:[[{transcript:'initial'}]]})
  recorder?.abort()
  recorder?.abort()
  engine.onresult({results:[[{transcript:'late'}]]})
  engine.onerror()
  expect(append).toHaveBeenCalledExactlyOnceWith('initial')
  expect(abort).toHaveBeenCalledOnce()
  expect(fail).not.toHaveBeenCalled()
})

it('跨日拖放丢弃失效项，项目名称匹配忽略大小写',()=>{
  expect(moveFocus(['a','b'],'stale',1)).toEqual(['a','b'])
  expect(moveFocus(['a','b'],'b',-1)).toEqual(['a','b'])
  expect(projectMatch([{id:'one',name:'MyProject'}],'myproject issue')).toBe('one')
})

it('研发与实施视图只推荐项目允许的草稿类型',()=>{
  const types=[{id:'development'},{id:'ticket'}]
  expect(draftPreset('development',types)).toBe('development')
  expect(draftPreset('delivery',types)).toBe('ticket')
  expect(draftPreset('delivery',types.slice(0,1))).toBe('')
  expect(draftPreset('personal',types)).toBe('')
})
