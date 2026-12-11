import {beforeEach,describe,expect,it,vi} from 'vitest'
import {createPinia,setActivePinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import {allowedActions,statusLabel,editableTaskPatch} from '../src/domain'

describe('导入账号和客户工作区',()=>{
 beforeEach(()=>{setActivePinia(createPinia());vi.restoreAllMocks()})
 it('用户名登录保留首次改密身份，不提前请求受保护业务接口',async()=>{
  const fetcher=vi.spyOn(globalThis,'fetch').mockImplementation(async()=>new Response(JSON.stringify({user:{id:'u',username:'张三',email:null,must_change_password:true},csrf_token:'token'})))
  const store=useWorkspace();await store.login('张三','temporary')
  expect(JSON.parse(String(fetcher.mock.calls[0]![1]!.body))).toEqual({identifier:'张三',password:'temporary'})
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(store.user?.must_change_password).toBe(true)
 })
 it('恢复首次登录会话不因业务接口428退出身份',async()=>{
  const fetcher=vi.spyOn(globalThis,'fetch').mockImplementation(async()=>new Response(JSON.stringify({user:{id:'u',must_change_password:true},csrf_token:'token'})))
  const store=useWorkspace();await store.restore();expect(store.user?.id).toBe('u');expect(store.ready).toBe(true);expect(fetcher).toHaveBeenCalledTimes(1)
 })
 it('暂停与恢复保留明确状态和经理动作',()=>{
  expect(statusLabel('paused')).toBe('已暂停');expect(allowedActions({status:'paused'},{id:'m',role:'manager'})).toContain('resume');expect(allowedActions({status:'in_progress'},{id:'m',role:'manager'})).toContain('pause');expect(allowedActions({status:'paused'},{id:'u',role:'member'})).not.toContain('resume')
 })
 it('客户可以编辑，导入来源字段不可通过普通patch修改',()=>{
  expect(editableTaskPatch({customer_id:'c1',source_status:'原状态'},{customer_id:'c2',source_status:'伪造'})).toEqual({customer_id:'c2'})
 })
})
