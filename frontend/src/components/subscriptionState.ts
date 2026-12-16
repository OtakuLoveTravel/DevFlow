import {t} from '../i18n'
import {activeRelayStates,relayLabel} from '../desktop'
import type {Row} from '../domain'

export const backgroundDevice=(device:Row)=>!device.revoked&&!device.can_work&&device.mode!=='interactive'&&device.capabilities?.includes('execute')
export function backgroundMode(device:Row){
  if(device.paused)return t('已暂停')
  if(!device.enabled)return t('未启用执行')
  return device.mode==='directed'?t('仅接收指定任务'):t('自动领取')
}

// 只合并当前任务的有效接力与未解除的设备指定。旧交付、旧接力均不能代替任务状态。
export function executionRows(tasks:Row[], devices:Row[], requests:Row[], relays:Row[], now:number):Row[]{
  const names=new Map(devices.map(row=>[row.id,row.name]))
  const reserved=new Map(requests.filter(r=>['pending','failed','expired'].includes(r.status)).map(r=>[r.task_id,r]))
  const live=new Map(relays.filter(r=>activeRelayStates.includes(r.state)).map(r=>[r.task_id,r]))
  return tasks.map(task=>{
    if(task.status==='paused')return {...task,phase:'paused'}
    if(['blocked','peer','review'].includes(task.phase))return task
    const claimed=['claimed','running'].includes(task.phase)
    if(claimed&&!(Date.parse(task.lease_expires_at)>now))return {...task,phase:'stale'}
    const relay=live.get(task.id)
    if(relay&&relay.version===task.version){
      if(!(Date.parse(relay.expires_at)>now))return {...task,phase:'stale'}
      return {...task,phase:'relay',relay,relayLabel:relayLabel(relay.state)}
    }
    if(claimed)return task
    const request=reserved.get(task.id)
    if(!request)return task
    const pending=request.status==='pending'&&request.expected_version===task.version&&Date.parse(request.expires_at)>now
    const timedOut=request.status==='expired'||(request.status==='pending'&&Date.parse(request.expires_at)<=now)
    return {...task,request,deviceName:names.get(request.device_id),
      phase:pending?'queued':'dispatchIssue',timedOut}
  })
}
