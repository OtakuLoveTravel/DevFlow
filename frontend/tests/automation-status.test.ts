import {afterEach,expect,it} from 'vitest'
import {backgroundDevice,backgroundMode,executionRows} from '../src/components/subscriptionState'
import {locale} from '../src/i18n'

afterEach(()=>{locale.value='zh-CN'})
const now=Date.parse('2026-12-16T10:00:00Z'),expires_at=new Date(now+60000).toISOString()
const task={id:'a',version:2,phase:'ready',confirmed:true}
const request={task_id:'a',device_id:'d',expected_version:2,expires_at,status:'pending'}
const relay={task_id:'a',version:2,state:'authorized',expires_at}
it('指定在等待、过期、失败和版本变化时均未执行，解除指定后才可恢复正常领取',()=>{
  const phases=[request,{...request,status:'expired'},{...request,status:'failed'},{...request,expected_version:1},{...request,status:'cancelled'}]
  expect(phases.map(r=>executionRows([task],[],[r],[],now)[0].phase)).toEqual(['queued','dispatchIssue','dispatchIssue','dispatchIssue','ready'])
  expect(executionRows([task],[{id:'d',name:'A'}],[request],[],now+60000)[0]).toMatchObject({deviceName:'A',timedOut:true,phase:'dispatchIssue'})
  expect(executionRows([task],[],[{...request,task_id:'other'}],[],now)[0]).toEqual(task)
})
it('失效领取、旧接力和历史交付不能覆盖当前阶段',()=>{
  for(const phase of ['running','claimed']){
    const row={...task,phase,lease_expires_at:expires_at}
    expect(executionRows([row],[],[],[],now)[0].phase).toBe(phase)
    expect(executionRows([row],[],[],[relay],now+60000)[0].phase).toBe('stale')
  }
  for(const phase of ['review','blocked','peer']){
    expect(executionRows([{...task,phase}],[],[request],[relay],now)[0].phase).toBe(phase)
  }
  expect(executionRows([{...task,status:'paused'}],[],[],[relay],now)[0].phase).toBe('paused')
  expect(executionRows([task],[],[],[{...relay,version:1}],now)[0].phase).toBe('ready')
  expect(executionRows([task],[],[],[{...relay,state:'submitted'}],now)[0].phase).toBe('ready')
  expect(executionRows([task],[],[],[relay],now)[0]).toMatchObject({phase:'relay',relayLabel:'等待自动领取'})
  expect(executionRows([task],[],[],[relay],now+60000)[0].phase).toBe('stale')
})
it('插件在线和具备执行能力均不能代替启用状态',()=>{
  const device={online:true,capabilities:['execute'],enabled:false}
  for(const patch of [{can_work:true},{mode:'interactive'},{revoked:true},{capabilities:['workbench']}]){
    expect(backgroundDevice({...device,...patch})).toBeFalsy()
  }
  expect(backgroundDevice(device)).toBe(true)
  expect(backgroundMode(device)).toBe('未启用执行')
  expect(backgroundMode({...device,enabled:true,mode:'directed'})).toBe('仅接收指定任务')
  locale.value='en-US'
  expect(backgroundMode(device)).not.toMatch(/[一-龥]/)
  expect(executionRows([task],[],[],[relay],now)[0].relayLabel).not.toMatch(/[一-龥]/)
})
