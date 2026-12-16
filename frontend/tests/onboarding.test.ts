import {describe,it,expect,vi} from 'vitest'
import {entryState, projectMatch, shiftDay, saveLocal, restoreLocal, recognize, moveFocus, safeIntent} from '../src/personal'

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
