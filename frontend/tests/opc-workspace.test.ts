import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest'
import {createPinia, setActivePinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import {api, download} from '../src/api/client'
import {beginPage, modeFor, retirePage} from '../src/workspaceBoundary'

const me={id:'alice',name:'成员甲',role:'member',csrf_token:'cookie-one'}
const space={id:'one',owner_id:'alice',name:'甲的工作室',timezone:'Asia/Shanghai',version:1,status:'active'}
const home={owner_id:me.id,space,enabled:true,customers:[{id:'a',name:'同名客户'}],device_busy:true}
const response=(v:unknown)=>new Response(JSON.stringify(v))
const calls=()=>vi.mocked(fetch).mock.calls.map(([url])=>String(url))
beforeEach(()=>{
 setActivePinia(createPinia())
 beginPage('team')
 vi.stubGlobal('fetch',vi.fn(async path=>{
  if(String(path).endsWith('/auth/me'))return response(me)
  if(String(path).endsWith('/opc/space'))return response(home)
  return response({user:me,projects:[{id:'team-project'}],customers:[{id:'team-customer'}]})
 }))
})
afterEach(()=>{beginPage('team');vi.unstubAllGlobals()})

describe('团队与个人工作空间',()=>{
 it('只有明确的个人地址才进入个人模式，团队旧链接和首页继续可用',async()=>{
  expect(modeFor('/opc')).toBe('opc')
  for(const path of ['/','/mine','/tasks/old','/reports','/opc-other','/tasks/opc'])expect(modeFor(path)).toBe('team')
  const store=useWorkspace()
  await store.restore()
  expect(calls()).toEqual(['/api/v1/auth/me','/api/v1/bootstrap'])
  expect(store.mode).toBe('team')
  expect(store.projects[0]?.id).toBe('team-project')
 })
 it('个人页不拉取团队数据，清空上页的草稿和筛选，拒绝原团队表单及下载',async()=>{
  const store=useWorkspace()
  store.user=me
  store.projectId='old';store.customerId='old';store.teamId='old'
  store.rememberDelivery({id:'old',version:1},{summary:'团队提交草稿'})
  expect(store.deliveryEdits.size).toBe(1)
  await store.restore('opc')
  expect(calls()).toEqual(['/api/v1/auth/me','/api/v1/opc/space'])
  expect(store.mode).toBe('opc')
  expect(store.opcHome?.space?.id).toBe('one')
  expect(store.projects).toEqual([]);expect(store.customers).toEqual([])
  expect(store.projectId+store.teamId+store.customerId).toBe('')
  expect(store.deliveryEdits.size).toBe(0)
  expect(store.user?.csrf_token).toBeUndefined()
  expect(new Headers(vi.mocked(fetch).mock.calls[1]![1]?.headers).get('X-DevFlow-Account')).toBe('alice')
  await expect(api('/tasks','POST',{project_id:'old'})).rejects.toMatchObject({name:'AbortError'})
  await expect(download('/files/team/download')).rejects.toMatchObject({name:'AbortError'})
  expect(calls()).toHaveLength(2)
 })
 it('标签切换或重新登录后忽略迟到的数据和延迟提交',async()=>{
  const store=useWorkspace()
  await store.restore('opc')
  let finish!:(r:Response)=>void
  vi.mocked(fetch).mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve}))
  const pending=store.refresh()
  await store.restore('team')
  finish(response(home))
  await pending
  expect(store.opcHome).toBeNull()
  expect(store.projects[0]?.id).toBe('team-project')
  await expect(api('/opc/spaces/one/customers','POST',{name:'旧表单'})).rejects.toMatchObject({name:'AbortError'})
  retirePage()
  await expect(api('/tasks','POST',{})).rejects.toMatchObject({name:'AbortError'})
  expect(calls().some(p=>p.includes('claim')||p.includes('notification'))).toBe(false)
 })
 it('试点撤销、所属账号不符或迟到的请求都不能恢复个人内容',async()=>{
  const store=useWorkspace()
  await store.restore('opc')
  let finish!:(r:Response)=>void
  vi.mocked(fetch).mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve}))
  const late=store.refresh()
  vi.mocked(fetch).mockResolvedValueOnce(response({enabled:false,space:null}))
  await store.refresh()
  finish(response(home))
  await late
  expect(store.opcHome).toBeNull()
  expect(JSON.stringify(store.$state)).not.toContain('同名客户')
  vi.mocked(fetch).mockResolvedValueOnce(response({...home,owner_id:'bob'}))
  await store.refresh()
  expect(store.opcHome).toBeNull()
 })
 it('离开页面前已经返回响应头的文件也不能触发下载',async()=>{
  await useWorkspace().restore('team')
  let finish!:(r:Blob)=>void
  vi.mocked(fetch).mockResolvedValueOnce({ok:true,blob:()=>new Promise(resolve=>{finish=resolve})} as Response)
  const pending=download('/files/team/download')
  await vi.waitFor(()=>expect(finish).toBeTypeOf('function'))
  retirePage()
  finish(new Blob(['旧资料']))
  await expect(pending).rejects.toMatchObject({name:'AbortError'})
 })
})

it('保存个人配置只提醒其他标签页，本页编辑器保持打开',async()=>{
 const {listenForChange,broadcastChange}=await import('../src/workspaceBoundary')
 const buses=new Set<Channel>()
 class Channel{
  onmessage?:(event:{data:unknown})=>void
  constructor(){buses.add(this)}
  postMessage(value:unknown){for(const bus of buses)if(bus!==this)bus.onmessage?.({data:value})}
  close(){buses.delete(this)}
 }
 vi.stubGlobal('window',{BroadcastChannel:Channel})
 beginPage('opc','alice')
 const local=vi.fn(),other=vi.fn()
 const stop=listenForChange(local)
 const peer=new Channel()
 peer.onmessage=other
 broadcastChange('personal')
 expect(local).not.toHaveBeenCalled()
 expect(other).toHaveBeenCalledWith({data:'personal'})
 peer.postMessage('personal')
 expect(local).toHaveBeenCalledWith('personal')
 stop();peer.close()
 expect(buses.size).toBe(0)
})
