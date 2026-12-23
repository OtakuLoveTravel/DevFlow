<script setup lang="ts">
import {computed,ref,onScopeDispose} from 'vue'
import {ElMessageBox,ElMessage} from 'element-plus'
import {api} from '../api/client'
import {useWorkspace} from '../stores/workspace'
import {locale,t} from '../i18n'
import {fmtDate,type Row} from '../domain'
import {availableDevice,backgroundDevice,connectionKind,connectionStatus,matchesTask} from './subscriptionState'
import {useAutomationData} from '../automation'

const props=defineProps<{target?:Row;tasks?:Row[];embedded?:boolean}>()
const emit=defineEmits<{close:[];changed:[]}>()
const store=useWorkspace()
const access=computed(()=>store.user?.role==='viewer'?undefined:store.user?.id)
const {value:data,error,loading,refresh}=useAutomationData<{devices:Row[];requests:Row[]}>(()=>'/devices',()=>access.value)
const {value:task,error:taskError,refresh:refreshTask,loading:taskLoading}=useAutomationData<Row>(()=>props.target?'/tasks/'+props.target.id:'',()=>access.value)
const active=computed(()=>props.embedded?[]:data.value?.requests?.filter(r=>['pending','expired','failed'].includes(r.status)&&(!props.target||r.task_id===props.target.id))||[])
const busy=ref(false)
const failure=ref('')
const labels=computed<Record<string,string>>(()=>({
  pause:t('暂停领取'),resume:t('恢复领取'),automatic:t('切换为自动领取'),directed:t('仅接收指定任务'),
  disconnect:t('断开设备'),cancel:t('取消指定'),send:t('指定此设备')
}))
const status=computed<Record<string,string>>(()=>({
  pending:t('等待设备预检与领取'),failed:t('预检失败'),expired:t('请求超时')
}))
const connected=computed(()=>(data.value?.devices||[]).filter(d=>!d.revoked))
const names=computed(()=>new Map(connected.value.map(device=>[device.id,device.name])))
const titles=computed(()=>new Map(props.tasks?.map(row=>[row.id,row.title])))
const stale=computed(()=>props.target?.version!=null&&task.value&&props.target.version!==task.value.version)
async function reload(){
  failure.value=''
  if(!props.target)return refresh()
  emit('changed')
  await Promise.all([refresh(),refreshTask()])
}
const canSend=computed(()=>!!access.value&&!stale.value&&task.value&&task.value.id===props.target?.id&&Number.isInteger(task.value.version)&&
  task.value.ai_execution_confirmed&&!task.value.blocked_reason&&['todo','in_progress'].includes(task.value.status)&&
  !active.value.some(r=>r.status==='pending'&&!r.reason))
const available=availableDevice
const devices=computed(()=>connected.value.filter(d=>!props.target||matchesTask(props.target,d)))
const ids=new Map<string,string>()
function requestId(device:Row){
  const key=device.id+':'+task.value?.version
  if(!ids.has(key))ids.set(key,Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join(''))
  return ids.get(key)
}
let disposed=false
onScopeDispose(()=>{disposed=true})
async function operate(row:Row,action:string){
  const owner=access.value
  if(!owner||busy.value||!Object.hasOwn(labels.value,action)||disposed)return
  if(row.can_work&&['automatic','directed','send'].includes(action))return
  const version=task.value?.version
  const taskId=props.target?.id
  const eligible=()=>canSend.value&&version===task.value?.version&&taskId===props.target?.id&&
    devices.value.some(d=>d.id===row.id&&available(d))
  if(action==='send'&&!eligible())return
  busy.value=true
  failure.value=''
  try{
    const confirm=action==='disconnect'?t('会吊销此设备凭证并终止相关租约。请确认没有正在执行的工作。'):
      action==='pause'&&row.can_claim?t('暂停将终止此插件的所有对话执行租约，恢复后可按委托重新领取。'):
      action==='pause'&&row.can_work?t('暂停将终止此插件的所有对话执行租约，恢复后须重新确认任务。'):
      action==='automatic'?t('设备可自动领取已由本人授权的任务。'):
      action==='cancel'?t('取消后，其他符合条件的设备可以自动领取这项任务。'):
      action==='send'?t('指定后仅这台设备可以领取任务。'):''
    if(confirm){
      try{await ElMessageBox.confirm(confirm,labels.value[action]+' · '+(row.name||titles.value.get(row.task_id)||row.task_id),
        {type:'warning',confirmButtonText:labels.value[action],cancelButtonText:t('取消')})}
      catch{return}
    }
    if(disposed||access.value!==owner)return
    if(action==='send'){
      if(!eligible()){failure.value=t('任务或设备状态已变化，请刷新后重试。');return}
      await api('/tasks/'+task.value!.id+'/request-run','POST',{
        device_id:row.id,expected_version:task.value!.version,request_id:requestId(row)
      })
      ids.clear()
    }else if(action==='cancel')await api('/run-requests/'+row.id+'/cancel','POST',{})
    else await api('/devices/'+row.id+'/'+action,'POST',{})
    if(disposed||access.value!==owner)return
    ElMessage.success(action==='send'?t('请求已提交，等待设备预检与领取。'):t('已更新'))
    emit('changed')
    if(action==='send'){emit('close');return}
    await refresh()
  }catch(e){
    failure.value=(e as Error).message
  }finally{busy.value=false}
}
</script>
<template>
<component :is="embedded?'div':'el-dialog'" v-bind="embedded?{}:{
  modelValue:true, appendToBody:true, width:'min(740px,95vw)', closeOnClickModal:false,
  closeOnPressEscape:!busy, showClose:!busy, title:target?t('指定执行设备'):t('我的设备'), onClose:()=>emit('close')
}">
  <p v-if="!access">{{locale==='en-US'?'This account cannot manage devices.':'当前账号无法管理设备。'}}</p>
  <section v-else class="devices" :class="{embedded}">
    <header>
      <h2 v-if="embedded">{{t('我的设备')}}</h2>
      <b v-if="target">{{target.number}} · {{target.title}}</b>
      <button type="button" :disabled="busy||loading||taskLoading" @click="reload">{{t('刷新')}}</button>
    </header>
    <p v-if="target">{{t('在线状态取自最近心跳。设备预检通过后才会领取。')}}</p>
    <p v-if="error||failure||taskError" role="alert">{{error||failure||taskError}}</p>
    <p v-else-if="stale" role="alert">{{t('任务或设备状态已变化，请刷新后重试。')}}</p>
    <article v-for="request in active" :key="request.id">
      <b>{{titles.get(request.task_id)||request.task_id}} · {{names.get(request.device_id)||t('设备已断开')}}</b>
      <p>{{status[request.status]}} · {{fmtDate(request.expires_at)}} {{t('到期')}}</p>
      <p v-if="request.reason" role="alert">{{t(request.reason)}} <span v-if="request.status==='pending'">{{t('到期前由原设备自动重试。')}}</span></p>
      <button type="button" :disabled="busy" @click="operate(request,'cancel')">{{labels.cancel}}</button>
    </article>
    <p v-if="!target&&data&&!devices.length">{{t('暂无设备。请先安装插件或启用本机执行订阅。')}}</p>
    <p v-if="target&&data&&!devices.some(available)">{{t('没有可领取任务的在线执行设备。请检查订阅、设备状态和执行权限。')}}</p>
    <article v-for="device in devices" :key="device.id" class="device">
      <div>
        <b>{{device.name}} · {{device.online?t('在线'):t('离线')}}</b>
        <span> · {{connectionStatus(device)}}</span>
        <p>{{device.client}} · {{connectionKind(device)==='worker'?t('订阅执行器'):connectionKind(device)==='plugin'?t('对话插件'):t('最近上报版本')}} {{device.version||'—'}} · {{t('最近心跳')}} {{fmtDate(device.last_seen_at)}}</p>
      </div>
      <div>
        <template v-if="device.can_work">
          <button v-if="!target" type="button" :disabled="busy" @click="operate(device,device.paused?'resume':'pause')">{{device.paused?t('恢复对话处理'):t('暂停对话处理')}}</button>
        </template>
        <template v-else-if="backgroundDevice(device)">
          <button v-if="target" type="button" :disabled="busy||!available(device)||!canSend" @click="operate(device,'send')">{{labels.send}}</button>
          <template v-else>
            <button type="button" :disabled="busy" @click="operate(device,device.paused?'resume':'pause')">{{device.paused?labels.resume:labels.pause}}</button>
            <button type="button" :disabled="busy" @click="operate(device,device.mode==='directed'?'automatic':'directed')">{{device.mode==='directed'?labels.automatic:labels.directed}}</button>
          </template>
        </template>
        <button v-if="!target" type="button" class="disconnect" :disabled="busy" @click="operate(device,'disconnect')">{{labels.disconnect}}</button>
      </div>
    </article>
  </section>
</component>
</template>
<style scoped>
.devices{line-height:1.6;overflow-wrap:anywhere;max-height:65vh;overflow:auto}
.embedded{max-height:none;overflow:visible}
header,.device{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:4px 12px}
header h2{font-size:16px;font-weight:600;margin:0}
.device div{min-width:0}
p{font-size:13px;margin:4px 0;color:var(--muted,#52685f)}
article{margin:12px 0;padding-top:10px;border-top:1px solid #dce6e1}
button{padding:5px 9px;border:1px solid #ceded5;color:#176955;background:#fff;border-radius:3px;cursor:pointer;margin:3px 6px 3px 0}
button:disabled{opacity:.5;cursor:default}
.device .disconnect,[role=alert]{color:#994826}
</style>
