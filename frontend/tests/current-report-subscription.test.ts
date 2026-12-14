import {afterEach, describe, expect, it, vi} from 'vitest'
import {createRenderer, h, nextTick, ssrContextKey} from 'vue'
import {createPinia} from 'pinia'
import {ElMessage} from 'element-plus'
import {useWorkspace} from '../src/stores/workspace'
import PersonalReports from '../src/components/PersonalReports.vue'

vi.mock('element-plus',()=>({ElMessage:{success:vi.fn(),warning:vi.fn(),error:vi.fn()}}))
const renderer=createRenderer<object,object>({
 createElement:()=>({}),createText:()=>({}),createComment:()=>({}),parentNode:()=>null,nextSibling:()=>null,
 setText:()=>{},setElementText:()=>{},insert:()=>{},remove:()=>{},patchProp:()=>{}
})
const response=(data:unknown,status=200)=>new Response(JSON.stringify(data),{status})
const scopes={personal_team_ids:['a','b'],team_ids:['a','b']}
const existing={id:'mine',owner_id:'u',self_service:true,team_id:'b',report_type:'team',cadence:'monthly',
 month_day:31,time:'19:45',enabled:false}
const writes=()=>vi.mocked(fetch).mock.calls.filter(([,init])=>init?.method!=='GET')
const payload=()=>JSON.parse(String(writes()[0][1]?.body))
function mount(props={},rows:unknown[]=[],options=scopes){
 const saved=vi.fn(),pinia=createPinia(),store=useWorkspace(pinia)
 store.user={id:'u',name:'成员甲',role:'manager',email:'me@example.org',email_verified:true}
 store.teams=[{id:'a',name:'团队甲'},{id:'b',name:'团队乙'}]
 vi.stubGlobal('fetch',vi.fn(async(url,init)=>{
  if(init?.method==='GET')return response(String(url).endsWith('/options')?options:rows)
  return response({id:'saved',owner_id:'u',...JSON.parse(init.body)})
 }))
 const app=renderer.createApp({...PersonalReports,render:()=>h('div')},
  {dialogOnly:true,teamId:'b',scope:'team',cadence:'monthly',onSaved:saved,...props})
 app.provide(ssrContextKey,{modules:new Set()})
 app.use(pinia)
 const dialog=app.mount({}) as unknown as {openCurrent:()=>Promise<void>}
 const instance=(app as any)._instance
 return {app,open:()=>dialog.openCurrent(),state:instance.setupState,props:instance.props,saved,store}
}
afterEach(()=>vi.unstubAllGlobals())

describe('从当前报告订阅本人邮箱',()=>{
 it('挂载和取消不写入，明确确认后才新建，排除代设、其他账号、团队、范围与周期',async()=>{
  const {app,open,state,saved}=mount({},[
   {...existing,self_service:false},{...existing,owner_id:'someone'},{...existing,team_id:'a'},
   {...existing,report_type:'personal'},{...existing,cadence:'weekly'}
  ])
  await nextTick()
  expect(fetch).not.toHaveBeenCalled()
  await open()
  expect(fetch).toHaveBeenCalledTimes(2)
  expect(state.editing).toBe('')
  expect(state.form).toMatchObject({team_id:'b',cadence:'monthly',report_type:'team',month_day:0,time:'17:30'})
  state.dialog=false
  await state.save()
  expect(writes()).toHaveLength(0)
  await open()
  Object.assign(state.form,{time:'18:30',addresses:'other@example.org',subject_user_ids:['other']})
  await state.save()
  expect(writes()).toHaveLength(1)
  expect(writes()[0][1]?.method).toBe('POST')
  expect(payload()).toEqual({team_id:'b',cadence:'monthly',report_type:'team',weekday:4,month_day:0,time:'18:30',
   self_service:true,enabled:true})
  expect(saved).toHaveBeenCalledWith(expect.objectContaining({id:'saved',team_id:'b',time:'18:30'}))
  expect(state.dialog).toBe(false)
  app.unmount()
 })
 it('已暂停时明确恢复原订阅，不为同一范围新增记录',async()=>{
  const {app,open,state,saved}=mount({},[{...existing,id:'legacy',self_service:false},existing])
  await open()
  expect(state.editing).toBe('mine')
  expect(state.form).toMatchObject({time:'19:45',month_day:31})
  expect(state.resuming).toBe(true)
  expect(writes()).toHaveLength(0)
  await Promise.all([state.save(),state.save()])
  expect(writes()).toHaveLength(1)
  expect(writes()[0][0]).toBe('/api/v1/report-subscriptions/mine')
  expect(writes()[0][1]?.method).toBe('PATCH')
  expect(payload()).toMatchObject({enabled:true,time:'19:45',month_day:31})
  expect(saved).toHaveBeenCalledTimes(1)
  app.unmount()
 })
 it.each(['weekly','daily'])('本人 %s 调整时锁定当前团队和范围，拒绝表单串值',async cadence=>{
  const {app,open,state}=mount({scope:'personal',cadence},[{...existing,report_type:'personal',cadence,enabled:true}])
  await open()
  state.form.team_id='a'
  await state.save()
  expect(writes()).toHaveLength(0)
  Object.assign(state.form,{team_id:'b',time:'08:05'})
  await state.save()
  expect(writes()[0][1]?.method).toBe('PATCH')
  expect(payload()).toMatchObject({report_type:'personal',team_id:'b',cadence,time:'08:05'})
  await open()
  state.form.enabled=false
  await state.save()
  expect(JSON.parse(String(writes()[1][1]?.body))).toMatchObject({team_id:'b',cadence,enabled:false})
  app.unmount()
 })
 it('未验证、未获授权和缺少团队都不能改为订阅首个可用团队',async()=>{
  const {app,open,state,store,props}=mount({},[existing],{...scopes,team_ids:['a']})
  store.user!.email_verified=false
  await open()
  expect(state.dialog).toBe(true)
  expect(fetch).not.toHaveBeenCalled()
  await state.save()
  store.user!.email_verified=true
  await open()
  expect(state.currentError).toContain('权限')
  await state.save()
  props.teamId=''
  await open()
  expect(state.currentError).toContain('团队')
  await state.save()
  expect(writes()).toHaveLength(0)
  app.unmount()
 })
 it('读取失败不能当作未订阅，重试取回原记录，保存失败可重试，发信受阻单独提示',async()=>{
  const {app,open,state,saved}=mount({},[existing])
  vi.mocked(fetch).mockResolvedValueOnce(response({message:'订阅读取失败'},503))
  await open()
  expect(state.loadError).toBe('订阅读取失败')
  await state.save()
  expect(writes()).toHaveLength(0)
  await open()
  vi.mocked(fetch).mockResolvedValueOnce(response({message:'暂时无法写入'},503))
  await state.save()
  expect(state.saveError).toBe('暂时无法写入')
  expect(state.dialog).toBe(true)
  expect(saved).not.toHaveBeenCalled()
  const blocked={...existing,enabled:true,status:'blocked',last_error:'团队发信邮箱不可用'}
  vi.mocked(fetch).mockResolvedValueOnce(response(blocked))
  await state.save()
  expect(saved).toHaveBeenCalledWith(blocked)
  expect(ElMessage.warning).toHaveBeenCalledWith(expect.stringContaining('发信邮箱不可用'))
  expect(ElMessage.success).not.toHaveBeenCalled()
  app.unmount()
 })
 it('权限读取失败和并发新增冲突均可重新读取，重试后仍需确认才修改',async()=>{
  const {app,open,state,saved}=mount()
  vi.mocked(fetch).mockResolvedValueOnce(response([])).mockResolvedValueOnce(response({message:'权限暂不可用'},503))
  await open()
  expect(state.optionsError).toBe('权限暂不可用')
  await state.save()
  expect(writes()).toHaveLength(0)
  await open()
  vi.mocked(fetch).mockResolvedValueOnce(response({code:'SUBSCRIPTION_EXISTS',message:'此报告已订阅'},409))
  await state.save()
  expect(state.currentError).toBe('此报告已订阅')
  expect(saved).not.toHaveBeenCalled()
  vi.mocked(fetch).mockResolvedValueOnce(response([existing]))
  await open()
  expect(state.editing).toBe('mine')
  expect(writes()).toHaveLength(1)
  await state.save()
  expect(writes()[1][1]?.method).toBe('PATCH')
  app.unmount()
 })
 it('切换期间的旧响应不覆盖新范围，卸载后的保存响应不再通知父组件',async()=>{
  const {app,open,state,props,saved}=mount()
  let settle!:(r:Response)=>void
  vi.mocked(fetch).mockReturnValueOnce(new Promise(resolve=>settle=resolve))
  const old=open()
  props.teamId='a'
  await open()
  settle(response([existing]))
  await old
  expect(state.rows).toEqual([])
  expect(state.editing).toBe('')
  expect(state.form.team_id).toBe('a')
  vi.mocked(fetch).mockReturnValueOnce(new Promise(resolve=>settle=resolve))
  const saving=state.save()
  app.unmount()
  settle(response({id:'old'}))
  await saving
  expect(saved).not.toHaveBeenCalled()
  expect(ElMessage.success).not.toHaveBeenCalled()
 })
})
