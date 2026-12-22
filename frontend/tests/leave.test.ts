import {describe,it,expect,vi,afterEach} from 'vitest'
import {leaveLabel,memberLabel,overlapsLeave} from '../src/leave'
import {testingMembers,dispatchTest} from '../src/taskTesting'
import {createPinia} from 'pinia'
import {useWorkspace} from '../src/stores/workspace'
import {setLocale} from '../src/i18n'

const period={user_id:'alice',kind:'vacation',start_date:'2027-01-30',end_date:'2027-02-01',user_name:'张三',reason:'私人备注'}
const person={id:'alice',name:'张三'}
const source={id:'t',version:4,project_id:'p',allowed_actions:['dispatch_test']}
afterEach(()=>{vi.unstubAllGlobals();setLocale('zh-CN')})

describe('请休假和派测',()=>{
 it('按整个任务日期范围提示，含两个端点，已结束、无关成员和备注均不显示',()=>{
  expect(overlapsLeave(period,'2027-01-12','2027-01-30')).toBe(true)
  expect(overlapsLeave(period,'2027-02-01','2027-02-01')).toBe(true)
  expect(overlapsLeave(period,'2027-02-02','2027-02-04')).toBe(false)
  const label=memberLabel(person,[period],{start_date:'2027-01-01',due_date:'2027-01-31'},'2027-01-01')
  expect(label).toContain('张三 · 休假')
  expect(label).toContain('01-30')
  expect(label).not.toContain('私人备注')
  expect(memberLabel(person,[period],{},'2027-02-03')).toBe('张三')
  expect(memberLabel({id:'other',name:'王五'},[period],{},'2027-02-01')).toBe('王五')
  expect(memberLabel(person,[period],{due_date:'2027-02-04'},'2027-01-01')).toContain('休假')
  expect(leaveLabel('leave')).toBe('请假')
  setLocale('en-US')
  expect(leaveLabel('vacation')).toBe('Vacation')
 })
 it('项目成员假期中可选，不会把别的项目成员或只读账号列作测试人',()=>{
  const roster=[{...person,role:'member'},{id:'x',role:'viewer'},{id:'z',role:'admin'}]
  const project={id:'p',members:[{user_id:'alice'},{user_id:'x'}]}
  expect(testingMembers(roster,project).map(u=>u.id)).toEqual(['alice'])
  expect(testingMembers(roster,undefined)).toEqual([])
 })
 it('直接派发仅提交版本，指定人选只带人和日期，客户端不复制原单',async()=>{
  const api=vi.fn(async()=>new Response(JSON.stringify({ticket:{id:'ticket',status:'todo'}})))
  vi.stubGlobal('fetch',api)
  expect((await dispatchTest({...source,description:'原单'})).ticket.id).toBe('ticket')
  expect(api).toHaveBeenCalledWith('/api/v1/tasks/t/dispatch-test',expect.objectContaining({
   method:'POST',body:JSON.stringify({expected_version:4})
  }))
  await dispatchTest(source,'alice','2027-01-30')
  expect(api).toHaveBeenCalledWith('/api/v1/tasks/t/dispatch-test',expect.objectContaining({
   body:JSON.stringify({expected_version:4,assignee_id:'alice',due_date:'2027-01-30'})
  }))
 })
 it('刷新和换账号时清理上个账号的假期',async()=>{
  const store=useWorkspace(createPinia())
  vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify({user:{id:'me'},leave_periods:[period]}))))
  await store.refresh()
  expect(store.leavePeriods).toEqual([period])
  store.clearSession()
  expect(store.leavePeriods).toEqual([])
 })
})
