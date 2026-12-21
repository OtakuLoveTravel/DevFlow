<script setup lang="ts">
import {computed,ref,onScopeDispose} from 'vue'
import {ElMessageBox,ElMessage} from 'element-plus'
import {api} from '../api/client'
import {useWorkspace} from '../stores/workspace'
import {locale,t} from '../i18n'
import {fmtDate,type Row} from '../domain'
import {backgroundMode} from './subscriptionState'
import {useAutomationData} from '../automation'

const props=defineProps<{target?:Row;tasks:Row[]}>()
const emit=defineEmits<{close:[];changed:[]}>()
const store=useWorkspace()
const access=computed(()=>store.user?.role==='viewer'?undefined:store.user?.id)
const {value:data,error,loading,refresh}=useAutomationData<{devices:Row[];requests:Row[]}>(()=>'/devices',()=>access.value)
const {value:task,error:taskError}=useAutomationData<Row>(()=>props.target?'/tasks/'+props.target.id:'',()=>access.value)
const active=computed(()=>data.value?.requests?.filter(r=>['pending','expired','failed'].includes(r.status)&&(!props.target||r.task_id===props.target.id))||[])
const busy=ref(false)
const failure=ref('')
const labels=computed<Record<string,string>>(()=>({
  pause:t('暂停领取'),resume:t('恢复领取'),automatic:t('切换为自动领取'),directed:t('仅接收指定任务'),
  disconnect:t('断开设备'),cancel:t('取消指定'),send:t('指定此设备')
}))
const status=computed<Record<string,string>>(()=>({
  pending:t('等待设备预检与领取'),failed:t('预检失败'),expired:t('请求超时')
}))
const names=computed(()=>new Map((data.value?.devices||[]).map(device=>[device.id,device.name])))
const titles=computed(()=>new Map(props.tasks.map(row=>[row.id,row.title])))
const canSend=computed(()=>!!access.value&&task.value&&task.value.id===props.target?.id&&Number.isInteger(task.value.version)&&
  task.value.ai_execution_confirmed&&!task.value.blocked_reason&&['todo','in_progress'].includes(task.value.status)&&
  !active.value.some(r=>r.status==='pending'))
function available(device:Row){
  return !device.can_work && device.enabled && device.online && !device.paused && !device.revoked && device.capabilities.includes('execute')
}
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
  if(action==='send'&&(!canSend.value||!available(row)))return
  busy.value=true
  failure.value=''
  try{
    const confirm=action==='disconnect'?t('会吊销此设备凭证并终止相关租约。请确认没有正在执行的工作。'):
      action==='pause'&&row.can_claim?t('暂停将终止此插件的所有对话执行租约，恢复后可按委托重新领取。'):
      action==='pause'&&row.can_work?t('暂停将终止此插件的所有对话执行租约，恢复后须重新确认任务。'):
      action==='automatic'?t('设备可自动领取已由本人授权的任务。'):
      action==='cancel'?t('取消后，其他符合条件的设备可以自动领取这项任务。'):
      action==='send'?t('设备会先核对仓库、分支和本机条件。请求成功并不表示已经领取。'):''
    if(confirm){
      try{await ElMessageBox.confirm(confirm,labels.value[action]+' · '+(row.name||titles.value.get(row.task_id)||row.task_id),
        {type:'warning',confirmButtonText:labels.value[action],cancelButtonText:t('取消')})}
      catch{return}
    }
    if(disposed||access.value!==owner)return
    if(action==='send'){
      await api('/tasks/'+task.value!.id+'/request-run','POST',{
        device_id:row.id,expected_version:task.value!.version,request_id:requestId(row)
      })
      ids.clear()
    }else if(action==='cancel')await api('/run-requests/'+row.id+'/cancel','POST',{})
    else await api('/devices/'+row.id+'/'+action,'POST',{})
    if(disposed||access.value!==owner)return
    ElMessage.success(action==='send'?t('请求已提交，等待设备预检与领取。'):t('已更新'))
    emit('changed')
    await refresh()
  }catch(e){
    failure.value=(e as Error).message
  }finally{busy.value=false}
}
</script>
<template>
<el-dialog :model-value="true" append-to-body width="min(740px,95vw)" :close-on-click-modal="false"
  :close-on-press-escape="!busy" :show-close="!busy" :title="target?t('指定执行设备'):t('我的设备')" @close="emit('close')">
  <p v-if="!access">{{locale==='en-US'?'This account cannot manage devices.':'当前账号无法管理设备。'}}</p>
  <section v-else class="devices">
    <b v-if="target">{{target.number}} · {{target.title}}</b>
    <p>{{t('在线状态取自最近心跳。设备预检通过后才会领取。')}}</p>
    <button type="button" :disabled="busy||loading" @click="refresh">{{t('刷新')}}</button>
    <p v-if="error||failure||taskError" role="alert">{{error||failure||taskError}}</p>
    <article v-for="request in active" :key="request.id">
      <b>{{titles.get(request.task_id)||request.task_id}} · {{names.get(request.device_id)}}</b>
      <p>{{status[request.status]}} · {{fmtDate(request.expires_at)}} {{t('到期')}}</p>
      <p v-if="request.reason" role="alert">{{t(request.reason)}}</p>
      <button type="button" :disabled="busy" @click="operate(request,'cancel')">{{labels.cancel}}</button>
    </article>
    <p v-if="data&&!data.devices.length">{{t('暂无设备。请先安装插件或启用本机执行订阅。')}}</p>
    <p v-if="target&&data&&!data.devices.some(available)">{{t('没有可领取任务的在线执行设备。请检查订阅、设备状态和执行权限。')}}</p>
    <article v-for="device in data?.devices" :key="device.id">
      <b>{{device.name}} · {{device.revoked?t('已断开'):device.online?t('在线'):t('离线')}}</b>
      <p>{{device.client}} · {{device.version}} · {{t('最近心跳')}} {{fmtDate(device.last_seen_at)}}</p>
      <template v-if="!device.revoked">
        <template v-if="device.can_work">
          <p>{{device.paused?t('已暂停'):device.can_claim?t('直接领取和批量送验'):device.client==='codex'?t('对话处理 · 可按任务授权自动接力'):t('对话处理 · 逐次确认')}}</p>
          <button v-if="!target" type="button" :disabled="busy" @click="operate(device,device.paused?'resume':'pause')">{{device.paused?t('恢复对话处理'):t('暂停对话处理')}}</button>
        </template>
        <template v-else-if="device.capabilities.includes('execute')">
          <p>{{backgroundMode(device)}}</p>
          <button v-if="target" type="button" :disabled="busy||!available(device)||!canSend" @click="operate(device,'send')">{{labels.send}}</button>
          <template v-else>
            <button type="button" :disabled="busy" @click="operate(device,device.paused?'resume':'pause')">{{device.paused?labels.resume:labels.pause}}</button>
            <button type="button" :disabled="busy" @click="operate(device,device.mode==='directed'?'automatic':'directed')">{{device.mode==='directed'?labels.automatic:labels.directed}}</button>
          </template>
        </template>
        <p v-else>{{t('工作台插件 · 不负责自动执行')}}</p>
        <button v-if="!target" type="button" class="disconnect" :disabled="busy" @click="operate(device,'disconnect')">{{labels.disconnect}}</button>
      </template>
    </article>
  </section>
</el-dialog>
</template>
<style scoped>
.devices{line-height:1.6;overflow-wrap:anywhere;max-height:65vh;overflow:auto}
p{font-size:13px;margin:6px 0}
article{margin:12px 0;padding-top:10px;border-top:1px solid #dce6e1}
button{padding:5px 9px;border:1px solid #cedeD5;color:#176955;background:#fff;border-radius:3px;cursor:pointer;margin:3px 6px 3px 0}
button:disabled{opacity:.5;cursor:default}
.disconnect,[role=alert]{color:#994826}
</style>
