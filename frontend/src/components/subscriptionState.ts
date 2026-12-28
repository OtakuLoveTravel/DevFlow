import {t} from '../i18n'
import {activeRelayStates,relayLabel,relayPhase} from '../desktop'
import type {Row} from '../domain'

export const validCredential=(row:Row,now=Date.now())=>
  row.active!==false && (row.expires_at==null || Date.parse(row.expires_at)>now)
export const executionCredential=(row:Row)=>
  !/^(pair_|oauth_)/.test(row.id||'')&&!row.scopes?.includes('workbench:execute')&&!row.scopes?.includes('platform:account')&&
  ['tasks:read','tasks:claim','tasks:write','results:submit'].every(scope=>row.scopes?.includes(scope))
export const backgroundDevice=(device:Row)=>!device.revoked&&!device.can_work&&device.mode!=='interactive'&&device.capabilities?.includes('execute')
export const availableDevice=(device:Row)=>!!(backgroundDevice(device)&&device.enabled&&device.online&&!device.paused)
export function matchesTask(task:Row,device:Row){
  return availableDevice(device) && (task.dispatch_device_ids===undefined ||
    (Array.isArray(task.dispatch_device_ids)&&task.dispatch_device_ids.includes(device.id)))
}
export function backgroundMode(device:Row){
  if(device.paused)return t('已暂停')
  if(!device.enabled)return t('未启用执行')
  return device.mode==='directed'?t('仅接收指定任务'):t('自动领取')
}

// 设备上报的版本可能来自插件，也可能来自独立安装的后台执行器。
export function connectionKind(device:Row){
  if(!Array.isArray(device.capabilities))return 'unknown'
  if(device.capabilities.includes('execute'))return 'worker'
  return device.capabilities.includes('workbench')?'plugin':'unknown'
}

export function connectionStatus(device:Row){
  if(device.paused)return t('已暂停')
  if(backgroundDevice(device))return backgroundMode(device)
  if(device.can_claim)return t('直接领取和批量送验')
  if(device.can_work)return device.client==='codex'?t('对话处理 · 可按任务授权自动接力'):t('对话处理 · 逐次确认')
  return connectionKind(device)==='plugin'?t('对话插件 · 无执行权限'):t('未上报可用功能')
}

// 只合并当前任务的有效接力与未解除的设备指定。旧交付、旧接力均不能代替任务状态。
export function executionRows(tasks:Row[], devices:Row[], requests:Row[], relays:Row[], now:number):Row[]{
  const names=new Map(devices.filter(d=>!d.revoked).map(row=>[row.id,row.name]))
  const reserved=new Map<string,Row>()
  for(const request of requests){
    if(!['pending','failed','expired'].includes(request.status))continue
    const last=reserved.get(request.task_id)
    if(!last||Date.parse(request.created_at)>Date.parse(last.created_at))reserved.set(request.task_id,request)
  }
  const live=new Map(relays.filter(r=>activeRelayStates.includes(r.state)).map(r=>[r.task_id,r]))
  return tasks.map(task=>{
    if(task.status==='paused')return {...task,phase:'paused'}
    if(['blocked','peer','review'].includes(task.phase))return task
    const claimed=['claimed','running'].includes(task.phase)
    if(claimed&&!(Date.parse(task.lease_expires_at)>now))return {...task,phase:'stale'}
    const relay=live.get(task.id)
    if(relay&&relay.version===task.version){
      if(!(Date.parse(relay.expires_at)>now))return {...task,phase:'stale'}
      const signal=relayPhase(relay,now)
      if(signal==='expired')return {...task,phase:'stale'}
      if(relay.state==='running'){
        const phase=signal==='running'||signal==='claimed'?signal:'relay'
        const label=signal==='claimed'?t('已领取，等待首次进展。'):relayLabel(signal)
        return {...task,phase,relay,lease_expires_at:relay.lease_expires_at||task.lease_expires_at,
          relayLabel:t('Codex 自动接力')+' · '+label}
      }
      return {...task,phase:'relay',relay,relayLabel:relayLabel(signal)}
    }
    if(task.phase==='handoff'||task.handoff_state)return {...task,phase:'handoff'}
    if(claimed)return task
    const request=reserved.get(task.id)
    if(!request)return task.handling==='personal'&&task.phase==='missing'?{...task,phase:'personal',gaps:[]}:task
    const pending=request.status==='pending'&&request.expected_version===task.version&&Date.parse(request.expires_at)>now
    const timedOut=request.status==='expired'||(request.status==='pending'&&Date.parse(request.expires_at)<=now)
    return {...task,request,deviceName:names.get(request.device_id),
      phase:pending?'queued':'dispatchIssue',timedOut}
  })
}
