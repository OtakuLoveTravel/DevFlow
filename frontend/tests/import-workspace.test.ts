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

describe('导入草稿应用模板',()=>{
 it('数组模板保留来源、暂停状态和历史人员，不覆盖已填写的业务字段',async()=>{
  const {applyTaskTemplate}=await import('../src/domain')
  const source={batch_id:'batch',raw:{values:{需求:'原始说明'}}},original={source,_paused_from:'todo',testers:['tester'],signers:['signer'],scope:'人工填写',obsolete:'旧模板字段'}
  const result=applyTaskTemplate(original,[{key:'scope',default:'默认范围'},{key:'output',default:'新增默认值'}])
  expect(result).toEqual({source,_paused_from:'todo',testers:['tester'],signers:['signer'],scope:'人工填写',output:'新增默认值'})
  expect(original).toHaveProperty('obsolete','旧模板字段')
 })
 it('对象模板保留空的系统字段，不能从模板注入或覆盖系统内容',async()=>{
  const {applyTaskTemplate}=await import('../src/domain')
  expect(applyTaskTemplate({source:null,testers:[],signers:[],_paused_from:'in_progress'},{source:'伪造',testers:['other'],scope:'模板范围'})).toEqual({source:null,testers:[],signers:[],_paused_from:'in_progress',scope:'模板范围'})
  expect(applyTaskTemplate({},[{key:'source',default:{raw:'伪造'}},{key:'scope',default:'默认'}])).toEqual({scope:'默认'})
 })
})

describe('登录和退出时的请求隔离',()=>{
 beforeEach(()=>{setActivePinia(createPinia());vi.restoreAllMocks()})
 it('初始化已含完整成员与项目关联时，刷新只补读本人工作区',async()=>{
  const data={user:{id:'u'},projects:[{id:'one',created_at:'2026-12-14',members:[],team_ids:[],customer_links:[]}],teams:[{id:'t',members:[]}]}
  const seen:string[]=[]
  vi.spyOn(globalThis,'fetch').mockImplementation(async path=>{
   seen.push(String(path))
   return new Response(JSON.stringify(String(path).endsWith('/bootstrap')?data:[]))
  })
  const store=useWorkspace()
  await store.refresh()
  expect(seen).toEqual(['/api/v1/bootstrap','/api/v1/workspaces'])
  expect(store.projects).toEqual(data.projects)
  expect(store.teams).toEqual(data.teams)
 })
 it('上一个账号的迟到刷新不会恢复旧身份及项目',async()=>{
  let finish!:(r:Response)=>void
  vi.spyOn(globalThis,'fetch').mockImplementation(async path=>String(path).endsWith('/bootstrap')?
   new Promise(resolve=>finish=resolve):new Response('[]'))
  const store=useWorkspace()
  store.user={id:'old'};store.ready=true
  const late=store.refresh()
  await store.logout()
  finish(new Response(JSON.stringify({user:{id:'old'},users:[{id:'old'}]})))
  await late
  expect(store.user).toBeNull()
  expect(store.users).toEqual([])
 })
 it('新账号的范围加载完成前不挂载业务页，失败时不沿用原工作区',async()=>{
  const store=useWorkspace()
  store.ready=true;store.workspaces=[{id:'private'}];store.projectId='old'
  let mounted=false
  vi.spyOn(globalThis,'fetch').mockImplementation(async path=>{
    if(String(path).endsWith('/bootstrap'))mounted=!!store.user&&store.ready
    if(String(path).endsWith('/workspaces'))return new Response('',{status:503})
    return new Response(JSON.stringify(String(path).endsWith('/login')||String(path).endsWith('/bootstrap')?{user:{id:'new'}}:[]))
  })
  await store.login('new','temporary')
  expect(mounted).toBe(false)
  expect(store.user?.id).toBe('new')
  expect(store.workspaces).toEqual([])
  expect(store.projectId).toBe('')
 })
})

describe('项目和客户的个人常用选择',()=>{
 beforeEach(()=>{setActivePinia(createPinia());vi.restoreAllMocks()})
 it('最近一次在最前，其余按频次和最近使用排序，原始列表与全局筛选不变',()=>{
  const store=useWorkspace()
  store.user={id:'u'}
  store.projects=['a','b','c','d','e'].map(id=>({id}))
  store.customers=['1','2','3'].map(id=>({id}))
  for(const [i,project] of ['b','b','b','a','d','c'].entries()){
   store.rememberTask({id:String(i),created_by:'u',project_id:project,customer_id:project==='c'?'3':project==='b'?'2':'1'})
  }
  expect(store.projectOptions.map(p=>p.id)).toEqual(['c','b','d','a','e'])
  expect(store.customerOptions.map(c=>c.id)).toEqual(['3','2','1'])
  expect(store.projects[0].id).toBe('a')
  expect([store.projectId,store.customerId]).toEqual(['',''])
  expect(store.taskDefaults).toEqual({project_id:'c',customer_id:'3'})
  store.projectId='b'
  expect(store.taskDefaults).toEqual({project_id:'b',customer_id:'2'})
  store.projectId='';store.customerId='1'
  expect(store.taskDefaults).toEqual({project_id:'d',customer_id:'1'})
  store.clearSession()
  expect(store.recentTaskChoices).toEqual([])
 })
 it('刷新后从本人历史回填，重复保存不计两次，过期权限和其他账号不影响默认值',async()=>{
  const store=useWorkspace()
  const recent={id:'t',project_id:'q',customer_id:'c'}
  const data={user:{id:'u'},projects:[{id:'p'},{id:'q'}],customers:[{id:'c'}],recent_task_choices:[recent]}
  vi.spyOn(globalThis,'fetch').mockImplementation(async path=>new Response(JSON.stringify(String(path).endsWith('/bootstrap')?data:[])))
  await store.refresh()
  store.rememberTask({...recent,created_by:'u'})
  store.rememberTask({id:'other',project_id:'p',created_by:'other'})
  expect(store.recentTaskChoices).toHaveLength(1)
  expect(store.taskDefaults).toEqual({project_id:'q',customer_id:'c'})
  store.projects=[{id:'p'}]
  expect(store.taskDefaults).toEqual({project_id:'p',customer_id:null})
 })
})
