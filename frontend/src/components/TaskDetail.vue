<script setup lang="ts">
import { t as tr,locale } from '../i18n'
import GitHubReferencePicker from './GitHubReferencePicker.vue'
import { addPullEvidence,githubIssueField,normalizeGitHubReference,type GitHubReference } from '../githubReference'
import {useRoute} from 'vue-router'
import {inject,nextTick} from 'vue'
import type {ComputedRef} from 'vue'

import {computed,onMounted,onUnmounted,reactive,ref,watch} from 'vue';import {ElMessage,ElMessageBox} from 'element-plus';import {Upload,Download,Edit,Plus,Refresh} from '@element-plus/icons-vue';import {api,download,query} from '../api/client';import {useWorkspace} from '../stores/workspace';import {type Row,types,taskGuides,taskFieldDefinitions,allowedActions,statusLabel,taskNextStep,publicationRecipients,nameOf,fmtDate,hours,today,systemTaskFieldKeys,editableTaskPatch,effortRule,effortSourceLabel,effortIssueLabel,effortBreakdown,businessDate,worklogPayload,effortEntryDescription} from '../domain';import StatusBadge from './StatusBadge.vue';import TaskForm from './TaskForm.vue'
import {changeTaskRecycle} from '../composables/taskRecycle'
import PriorityBadge from './PriorityBadge.vue'
import {usePagination} from '../composables/usePagination'
import TaskDispatch from './TaskDispatch.vue'
import DeliveryEvidence from './DeliveryEvidence.vue'
import RelatedTaskDialog from './RelatedTaskDialog.vue'
import FilePreview from './FilePreview.vue'
import TaskContentForm from './TaskContentForm.vue'
const reviewerDemo=inject<ComputedRef<boolean>>('devflow.reviewerDemo')
const demoText=(zh:string,en:string)=>locale.value==='en-US'?en:zh
const onlinePreview=ref<Row|null>(null)
const aiDialog=ref(false),aiInstructions=ref(''),detailReady=ref(false),deliveryLoadError=ref(false)
let initialEditHandled=false,initialActionHandled=false,detailRequest=0,disposed=false
function currentTask(id:string){return !disposed&&props.id===id&&task.value?.id===id}
const props=defineProps<{id:string;initialEdit?:boolean;initialAction?:string;inline?:boolean}>(),emit=defineEmits(['close','changed','related','settings']),store=useWorkspace(),task=ref<Row|null>(null),loading=ref(false),saving=ref(false),tab=ref('overview'),files=ref<Row[]>([]),events=ref<Row[]>([]),deliveries=ref<Row[]>([]),logs=ref<Row[]>([]),edit=ref(false),actionName=ref(''),actionData=reactive<Row>({}),uploadKind=ref('output'),fileInput=ref<HTMLInputElement>(),shared=ref(false),sensitive=ref(false),preview=ref<Row|null>(null),workDialog=ref(false),workMode=ref('interval'),work=reactive({work_date:today(),minutes:60,note:'',started_at:'',ended_at:''})
const {page:logPage,pageSize:logSize,pagedRows:logRows,tableSort,onSortChange}=usePagination(logs)
const relatedOpen=ref(false),loadFailures=ref<string[]>([])
const visibleFields=computed(()=>taskFieldDefinitions(task.value?.type,task.value?.fields||{})
 .filter(field=>!systemTaskFieldKeys.includes(field.key)&&field.key!=='_discarded_task'&&task.value?.fields?.[field.key]))
const sourceRecord=computed(()=>task.value?.fields?.source||{}),sourceValues=computed(()=>sourceRecord.value.raw?.values||{}),sourceLinks=computed(()=>sourceRecord.value.raw?.hyperlinks||[])
function safeLink(value:unknown){return typeof value==='string'&&/^https?:\/\//i.test(value)}
const labels:Record<string,string>={get correct_effort_dates(){return tr('校正投入日期')},get set_execution_mode(){return tr('设置执行方式')},get set_owners(){return tr('设置任务负责人')},get claim(){return tr('认领任务')},get pause(){return tr('暂停任务')},get resume(){return tr('继续任务')},get publish(){return tr('确认发布')},get start(){return tr('开始执行')},get progress(){return tr('更新进展')},get submit(){return tr('提交验收')},get accept(){return tr('验收通过')},get return_accepted(){return tr('验收后退回')},get reject(){return tr('退回修改')},get reassign(){return tr('改派执行人')},get reschedule(){return tr('调整计划')},get cancel(){return tr('终止任务')},get release(){return tr('登记上线')},get record_test(){return tr('登记测试')}}
const actions=computed(()=>task.value?allowedActions(task.value,store.user!):[]),manager=computed(()=>actions.value.includes('set_owners')),canWork=computed(()=>store.user?.role!=='viewer'&&task.value&&(task.value.assignee_id===store.user?.id||manager.value||task.value.collaborator_ids?.includes(store.user?.id)))
const canAddInputs=computed(()=>manager.value||(store.user?.role==='viewer'&&task.value?.status==='draft'&&actions.value.includes('edit')))
const discardAction=computed(()=>actions.value.find((a):a is 'discard_task'|'discard_draft'=>a==='discard_task'||a==='discard_draft'))
watch(canAddInputs,canAdd=>{if(canAdd&&!manager.value)uploadKind.value='source'})
async function discardCurrent(){
 const row=task.value,action=discardAction.value
 if(!row||!action||saving.value||!currentTask(row.id))return
 saving.value=true
 try{
  if(!await changeTaskRecycle(row,action,()=>currentTask(row.id)))return
  store.forgetTasks([row.id])
  emit('changed')
  if(currentTask(row.id))emit('close')
 }catch(error){
  ElMessage.error((error as Error).message)
  if(currentTask(row.id))await after()
 }finally{saving.value=false}
}
const next=computed(()=>taskNextStep({...task.value,allowed_actions:actions.value},latestDelivery.value))
const frequentActions=computed(()=>actions.value.filter(a=>['progress','submit','accept','reject','return_accepted','release'].includes(a)&&a!==next.value.action))
const phaseReason=computed(()=>{
 const action=task.value?.status==='paused'?'pause':task.value?.status==='cancelled'?'cancel':''
 if(!action)return ''
 const event=[...events.value].reverse().find(row=>row.action===action)
 return typeof event?.details?.reason==='string'?event.details.reason.trim():''
})
const secondaryActions=computed(()=>actions.value.filter(a=>!!labels[a]&&!['pause','cancel'].includes(a)&&!frequentActions.value.includes(a)&&a!==next.value.action))
const stateActions=computed(()=>['pause','cancel'].filter(a=>actions.value.includes(a)&&a!==next.value.action))
const recipients=computed(()=>publicationRecipients(task.value||{}).map(id=>nameOf(store.users,id)).join('、'))
const acceptor=computed(()=>nameOf(store.users,task.value?.acceptor_id||task.value?.owner_ids?.[0]||task.value?.created_by))
const stages=['draft','todo','in_progress','pending_review','accepted']
const stageIndex=computed(()=>stages.indexOf(task.value?.status==='paused'?task.value.fields?._paused_from:task.value?.status))
const fileVersions=(id:string)=>orderedDeliveries.value.filter(d=>d.file_ids?.includes(id)).map(d=>'v'+d.version).join('、')
const deliveryInput=ref<HTMLInputElement>()
async function load(){if(disposed)return;const request=++detailRequest,id=props.id;loading.value=true;detailReady.value=false;deliveryLoadError.value=false;try{const result=await api('/tasks/'+id);if(disposed||request!==detailRequest||props.id!==id)return;task.value=result;if(!initialEditHandled){initialEditHandled=true;if(props.initialEdit&&allowedActions(result,store.user!).includes('edit'))edit.value=true}const parts=await Promise.allSettled([api('/files'+query({task_id:id})),api('/tasks/'+id+'/events'),api('/tasks/'+id+'/deliveries'),api('/tasks/'+id+'/worklogs')]);if(disposed||request!==detailRequest||props.id!==id)return;const targets=[files,events,deliveries,logs];loadFailures.value=[tr('附件'),tr('活动记录'),tr('交付记录'),tr('工时')].filter((_,i)=>parts[i]!.status==='rejected');parts.forEach((r,i)=>{targets[i]!.value=r.status==='fulfilled'?r.value:[]});deliveryLoadError.value=parts[2]!.status==='rejected';detailReady.value=true;applyInitialAction()}catch(e){if(!disposed&&request===detailRequest&&props.id===id)ElMessage.error((e as Error).message)}finally{if(!disposed&&request===detailRequest&&props.id===id)loading.value=false}}

const orderedDeliveries=computed(()=>[...deliveries.value].sort((a,b)=>b.version-a.version))
const route=useRoute()
const selectedDelivery=computed(()=>{
 return !props.inline&&route?.params.id===props.id&&typeof route.query?.delivery==='string'?route.query.delivery:''
})
const deliveryAnchor=ref<HTMLElement>()
const targetDelivery=computed(()=>orderedDeliveries.value.find(row=>row.id===selectedDelivery.value))
async function locateDelivery(){
 const id=selectedDelivery.value
 if(!id||!detailReady.value||!currentTask(props.id))return
 tab.value='deliveries'
 await nextTick()
 if(!disposed&&selectedDelivery.value===id&&tab.value==='deliveries')deliveryAnchor.value?.scrollIntoView({block:'nearest'})
}
watch([selectedDelivery,detailReady],locateDelivery,{flush:'post'})
const latestDelivery=computed(()=>orderedDeliveries.value[0]||null)
const githubSource=computed(()=>normalizeGitHubReference(task.value?.fields?.[githubIssueField],'issue'))
function attachPull(value:GitHubReference){if(actionName.value==='submit'&&!saving.value)actionData.links_text=addPullEvidence(actionData.links_text,value)}
function applyInitialAction(){if(initialActionHandled||!detailReady.value||!task.value||!currentTask(props.id))return;initialActionHandled=true;const name=props.initialAction;if(name==='deliveries'){tab.value='deliveries';return}if(props.inline&&name&&name!=='detail'&&!actions.value.includes(name)){ElMessage.info(tr('当前权限或任务状态不允许此操作'));return}if(!name||!actions.value.includes(name))return;if(name==='set_ai_execution'){openAiConfirmation();return}if(['set_execution_mode','accept','reject','return_accepted','submit','publish','progress','reassign','reschedule','set_owners','pause','cancel','resume'].includes(name))void beginAction(name)}
async function after(){await load();emit('changed')}
function validPlanDate(value:unknown):value is string{
 if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value))return false
 const ms=Date.parse(value)
 return Number.isFinite(ms)&&new Date(ms).toISOString().slice(0,10)===value
}
function resumePlan(row:Row){
 const start_date=today()
 let due_date=validPlanDate(row.due_date)&&row.due_date>start_date?row.due_date:start_date
 if(validPlanDate(row.start_date)&&validPlanDate(row.due_date)&&row.due_date>=row.start_date){
  // ISO 自然日按 UTC 计算日期差，避免本地时区和夏令时改变计划天数。
  const duration=Date.parse(row.due_date)-Date.parse(row.start_date)
  due_date=new Date(Date.parse(start_date)+duration).toISOString().slice(0,10)
 }
 return {start_date,due_date}
}
function beforeToday(day:Date){return day.toLocaleDateString('en-CA')<today()}
function beforeStart(day:Date){return beforeToday(day)||day.toLocaleDateString('en-CA')<actionData.start_date}
async function beginAction(name:string){if(['pause','resume','cancel','return_accepted'].includes(name)&&!actions.value.includes(name))return;if(name==='deliveries'){tab.value='deliveries';return}if(['accept','reject','return_accepted'].includes(name)&&(!detailReady.value||deliveryLoadError.value)){ElMessage.error(tr('交付记录尚未读取成功，请刷新后核对成果再验收'));return}if(name==='start'){await execute(name,{});return}
 actionName.value=name
 Object.keys(actionData).forEach(k=>delete actionData[k])
 if(name==='resume'&&task.value){
  Object.assign(actionData,resumePlan(task.value))
  return
 }
 Object.assign(actionData,{execution_mode:task.value?.execution_mode||'standard',completed_at:task.value?.completed_at||task.value?.accepted_at||'',summary:'',reason:'',note:'',progress:task.value?.progress||0,blocked_reason:task.value?.blocked_reason||'',blocked_until:task.value?.blocked_until||'',owner_ids:[...(task.value?.owner_ids||[])],assignee_id:task.value?.assignee_id||'',assignee_ids:[...new Set([task.value?.assignee_id,...(task.value?.collaborator_ids||[])].filter(Boolean))],start_date:name==='correct_effort_dates'?businessDate(task.value?.actual_start_at||task.value?.start_date):task.value?.start_date||'',due_date:task.value?.due_date||'',test_date:task.value?.test_date||'',review_date:task.value?.review_date||'',release_date:task.value?.release_date||'',file_ids:files.value.filter(f=>f.kind==='output'&&!fileVersions(f.id)).map(f=>f.id),test_evidence:'',links_text:'',actual_release_at:new Date().toISOString(),actual_test_at:new Date().toISOString()})}
async function execute(name:string,data:Row){const id=props.id,original=task.value;if(!original||!currentTask(id)||saving.value)return;
 if(['pause','resume','cancel','return_accepted'].includes(name)&&!actions.value.includes(name))return
 saving.value=true
 try{
  let body:Row={...data,expected_version:original.version}
  if(name==='return_accepted'||name==='reject'){
   const reason=String(data.reason||'').trim()
   if(!reason){ElMessage.warning(tr('请填写退回原因'));return}
   if(!detailReady.value||deliveryLoadError.value){ElMessage.error(tr('交付记录尚未读取成功，请刷新后核对成果再验收'));return}
   body={reason,expected_version:original.version,delivery_id:latestDelivery.value?.id??null}
  }
  if(name==='resume'){
   const {start_date,due_date}=data
   if(!validPlanDate(start_date)||!validPlanDate(due_date)){ElMessage.warning(tr('请选择新的开始日期和结束日期'));return}
   if(start_date<today()){ElMessage.warning(tr('开始日期不能早于北京时间今天'));return}
   if(due_date<start_date){ElMessage.warning(tr('结束日期不能早于开始日期'));return}
   body={start_date,due_date,expected_version:original.version}
  }
  if(name==='pause'||name==='cancel'){
   const reason=String(data.reason||'').trim()
   if(!reason){ElMessage.warning(name==='cancel'?tr('请填写终止原因'):tr('请填写暂停原因'));return}
   body={reason,expected_version:original.version}
  }
  if(name==='reassign'){const ids=[...new Set((data.assignee_ids||[data.assignee_id]).filter(Boolean))];if(!ids.length)throw new Error(tr('请选择至少一位执行人'));body={assignee_id:ids[0],collaborator_ids:ids.slice(1),reason:data.reason,expected_version:original.version}}if(name==='reschedule')body={due_date:data.due_date||null,reason:data.reason,expected_version:original.version};if(name==='submit'){body.links=String(data.links_text||'').split('\n').map(t=>t.trim()).filter(Boolean).map(url=>({kind:'reference',url}));body.worklog_ids=[...new Set(logs.value.filter(l=>l.user_id===store.user?.id&&(!l.source||l.source==='manual')).map(l=>l.original_worklog_id||l.id))];delete body.links_text}if(['accept','reject'].includes(name)&&deliveries.value.length){const latest=[...deliveries.value].sort((a,b)=>b.version-a.version)[0]!;body.delivery_id=latest.id;body.delivery_version=latest.version}await api(`/tasks/${id}/${name}`,'POST',body);if(!currentTask(id))return;actionName.value='';ElMessage.success(tr('{v0}成功', {v0: labels[name]}));await after()}catch(e){if(!currentTask(id))return;ElMessage.error((e as Error).message);if((e as any).code==='VERSION_CONFLICT'){actionName.value='';await load()}}finally{if(currentTask(id))saving.value=false}}
async function saveEdit(data:Row){const id=props.id,original=task.value;if(!original||!currentTask(id)||saving.value)return;saving.value=true;try{const payload=editableTaskPatch(original,data);if(original.fields?.agent_execution_allowed===false&&data.allowAgent===true&&actions.value.includes('set_ai_execution'))payload.fields={...original.fields,agent_execution_allowed:true};let version=original.version;if(Object.hasOwn(payload,'execution_mode')){const updated=await api('/tasks/'+id+'/set_execution_mode','POST',{execution_mode:payload.execution_mode,expected_version:version});if(!currentTask(id))return;version=updated.version;task.value!.version=version;task.value!.execution_mode=payload.execution_mode;delete payload.execution_mode}if(Object.keys(payload).length)await api('/tasks/'+id,'PATCH',{...payload,expected_version:version});if(!currentTask(id))return
 const choice=store.recentTaskChoices.find(item=>item.id===id)
 if(choice&&Object.hasOwn(payload,'project_id'))choice.project_id=payload.project_id
 if(choice&&Object.hasOwn(payload,'customer_id'))choice.customer_id=payload.customer_id||null
 edit.value=false;ElMessage.success(tr('任务已保存'));await after()}catch(e){if(currentTask(id))ElMessage.error((e as Error).message)}finally{if(currentTask(id))saving.value=false}}

function openAiConfirmation(){if(!task.value||!currentTask(props.id)||!actions.value.includes('set_ai_execution'))return;if(task.value.execution_mode==='remote'){ElMessage.warning(tr('远程人工任务不能确认AI自主执行'));return}aiInstructions.value=task.value.ai_instructions||'';aiDialog.value=true}
async function saveAiExecution(confirmed:boolean){const id=props.id,original=task.value;if(!original||!currentTask(id)||saving.value||!actions.value.includes('set_ai_execution'))return;const version=original.version,instructions=confirmed?aiInstructions.value.trim():String(original.ai_instructions||'');if(confirmed&&original.execution_mode==='remote'){ElMessage.warning(tr('远程人工任务不能确认AI自主执行'));return}if(confirmed&&!instructions){ElMessage.warning(tr('请补充给第三方Agent的详细说明，包括目标、处理范围和完成要求'));return}saving.value=true;try{await api('/tasks/'+id+'/set_ai_execution','POST',{expected_version:version,ai_execution_confirmed:confirmed,ai_instructions:instructions});if(!currentTask(id))return;aiDialog.value=false;ElMessage.success(confirmed?tr('本人已确认 AI 自主执行'):tr('已撤销AI自主执行'));await after()}catch(error){if(currentTask(id))ElMessage.error((error as Error).message)}finally{if(currentTask(id))saving.value=false}}

async function saveAiConfirmation(){await saveAiExecution(true)}
async function revokeAiConfirmation(){await saveAiExecution(false)}
async function saveWork(){saving.value=true;try{await api('/tasks/'+props.id+'/worklogs','POST',worklogPayload(work,workMode.value));workDialog.value=false;ElMessage.success(tr('工时已登记'));await after()}catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}}
async function upload(event:Event,forDelivery=false){
 const input=event.target as HTMLInputElement,file=input.files?.[0],id=props.id
 if(!file||saving.value||!currentTask(id))return
 const body=new FormData()
 body.append('file',file)
 body.append('task_id',id)
 body.append('kind',forDelivery?'output':uploadKind.value)
 body.append('shared',String(!forDelivery&&shared.value))
 body.append('sensitive',String(!forDelivery&&sensitive.value))
 saving.value=true
 try{
  const uploaded=await api('/files','POST',body)
  if(!currentTask(id))return
  if(forDelivery){
   files.value=[...files.value,uploaded]
   if(actionName.value==='submit')actionData.file_ids=[...new Set([...actionData.file_ids,uploaded.id])]
  }else await after()
  ElMessage.success(tr('文件已上传'))
 }catch(e){if(currentTask(id))ElMessage.error((e as Error).message)}
 finally{if(currentTask(id))saving.value=false;input.value=''}
}
async function fileText(file:Row){try{const data=await api('/files/'+file.id+'/text');preview.value={...file,...data,text:typeof data==='string'?data:data.text}}catch(e){ElMessage.error((e as Error).message)}}
async function toggleShare(file:Row){try{await api('/files/'+file.id,'PATCH',{shared:!file.shared,task_id:props.id});await load()}catch(e){ElMessage.error((e as Error).message)}}
async function fileDownload(file:Row){try{await download('/files/'+file.id+'/download',file.filename)}catch(e){ElMessage.error((e as Error).message)}}
async function exportTask(format:string){try{await download('/exports'+query({format,task_id:props.id}),`${task.value?.number}.${format}`)}catch(e){ElMessage.error((e as Error).message)}}
watch(()=>props.id,()=>{detailRequest++;relatedOpen.value=false;tab.value='overview';loadFailures.value=[];shared.value=false;sensitive.value=false;uploadKind.value='output';initialEditHandled=false;initialActionHandled=false;detailReady.value=false;deliveryLoadError.value=false;task.value=null;files.value=[];events.value=[];deliveries.value=[];logs.value=[];edit.value=false;aiDialog.value=false;aiInstructions.value='';actionName.value='';workDialog.value=false;onlinePreview.value=null;preview.value=null;saving.value=false;load()});watch(()=>props.initialAction,()=>{initialActionHandled=false;applyInitialAction()});onMounted(load);onUnmounted(()=>{disposed=true;detailRequest++})
</script>
<template>
<el-drawer :model-value="true" size="min(960px, 96vw)" @close="emit('close')" class="task-drawer" @opened="locateDelivery" :with-header="false" destroy-on-close>
 <div v-loading="loading" class="detail-wrap">
  <div class="detail-top">
   <div class="task-number">{{task?.number||tr('任务详情')}}</div>
   <div><router-link v-if="task&&task.status!=='draft'" :to="{path:'/office',query:{task:task.id}}">{{tr('虚拟办公室')}}</router-link><el-button text :icon="Refresh" :disabled="saving||loading" @click="load">{{ tr('刷新') }}</el-button><el-button text @click="emit('close')">{{ tr('关闭 ✕') }}</el-button></div>
  </div>
  <template v-if="task">
   <div class="detail-title">
    <StatusBadge :status="task.status"/>
    <b>{{types[task.type]}}</b>
    <PriorityBadge :priority="task.priority"/>
    <span>{{task.project_name}}</span>
    <el-tag v-if="task.execution_mode==='remote'" type="warning" effect="plain">{{ tr('需远程人工处理') }}</el-tag>
    <el-tag v-else-if="task.ai_execution_confirmed" type="success" effect="plain">{{ tr('已确认AI自主执行') }}</el-tag>
   </div>
   <h2 class="detail-heading">{{task.title}}</h2>
   <nav v-if="reviewerDemo && task.id==='demo-task-2' && !inline" class="demo-task-nav" :aria-label="demoText('示例验收步骤','Demo review steps')">
    <RouterLink :to="{path:'/tasks/demo-task-2',query:{delivery:'demo-delivery-filter-v1'}}">{{demoText('1. 查看 v1 退回','1. Read the v1 return')}}</RouterLink>
    <RouterLink :to="{path:'/tasks/demo-task-2',query:{delivery:'demo-delivery-filter-v2'}}">{{demoText('2. 核对 v2 证据','2. Check the v2 evidence')}}</RouterLink>
    <el-button v-if="actions.includes('accept') && $route.query.delivery==='demo-delivery-filter-v2'" type="primary" :disabled="!detailReady||deliveryLoadError" @click="beginAction('accept')">{{demoText('验收 v2','Review v2')}}</el-button>
    <RouterLink v-if="task.status==='accepted'" to="/reports?tab=team">{{demoText('3. 查看团队周报','3. Open team weekly report')}}</RouterLink>
    <RouterLink v-if="task.status==='accepted'" to="/feature-01">{{demoText('可选：了解 Codex 只读连接','Optional: explore read-only Codex setup')}}</RouterLink>
   </nav>
   <p v-if="reviewerDemo && task.id==='demo-task-2' && !inline && orderedDeliveries[1]?.reviews?.[0]?.reason"
      class="muted small">{{demoText('v1 退回理由：','Why v1 was returned: ')}}{{orderedDeliveries[1].reviews[0].reason}}</p>
   <ol v-if="stageIndex>=0" class="stage-track" :aria-label="tr('任务阶段')">
    <li v-for="(stage,index) in stages" :key="stage" :class="{past:index<stageIndex,current:index===stageIndex}" :aria-current="index===stageIndex?'step':undefined">{{statusLabel(stage)}}</li>
   </ol>
   <div class="next-panel">
    <div><b>{{next.label}}</b><span v-if="next.responsible"> · {{nameOf(store.users,next.responsible)}}</span></div>
    <span v-if="task.status==='paused'">{{ tr('继续后回到「{status}」',{status:statusLabel(task.fields?._paused_from||'todo')}) }}</span>
    <span>{{task.status==='paused'?tr('原截止'):tr('截止')}} {{task.due_date||tr('未设置')}}</span>
    <p v-if="phaseReason"><b>{{task.status==='paused'?tr('暂停原因'):tr('终止原因')}}</b>　{{phaseReason}}</p>
    <p v-if="next.reason"><b>{{task.blocked_reason?tr('受阻'):tr('退回原因')}}</b>　{{next.reason}} <span v-if="task.blocked_reason&&task.blocked_until">{{ tr('预计解除') }} {{task.blocked_until}}</span></p>
   </div>
   <div class="detail-actions">
    <el-button v-if="next.action" type="primary" :loading="saving" @click="beginAction(next.action)">{{next.action==='deliveries'?tr('查看交付'):labels[next.action]}}</el-button>
    <el-button v-for="action in frequentActions" :key="action" :disabled="saving" @click="beginAction(action)">{{labels[action]}}</el-button>
    <el-button v-if="actions.includes('edit')" :icon="Edit" @click="edit=true">{{ tr('编辑') }}</el-button>
    <el-button v-if="discardAction" type="danger" plain :disabled="saving" @click="discardCurrent">{{discardAction==='discard_draft'?tr('删除草稿'):tr('删除任务')}}</el-button>
    <el-button v-if="!task.fields?._discarded_draft&&!task.fields?._discarded_task" :icon="Plus" @click="relatedOpen=true">{{ tr('关联新任务') }}</el-button>
    <el-dropdown v-if="secondaryActions.length||stateActions.length" trigger="click" @command="beginAction">
     <el-button :disabled="saving">{{ tr('更多操作') }}</el-button>
     <template #dropdown><el-dropdown-menu>
      <el-dropdown-item v-for="action in secondaryActions" :key="action" :command="action">{{labels[action]}}</el-dropdown-item>
      <el-dropdown-item v-for="(action,index) in stateActions" :key="action" :command="action" :divided="index===0&&!!secondaryActions.length" :class="{'danger-action':action==='cancel'}">{{labels[action]}}</el-dropdown-item>
     </el-dropdown-menu></template>
    </el-dropdown>
    <el-dropdown @command="exportTask"><el-button :icon="Download">{{ tr('导出') }}</el-button><template #dropdown><el-dropdown-menu><el-dropdown-item command="docx">{{ tr('Word 明细') }}</el-dropdown-item><el-dropdown-item command="xlsx">{{ tr('Excel 明细') }}</el-dropdown-item></el-dropdown-menu></template></el-dropdown>
   </div>
   <el-alert v-if="loadFailures.length" :title="loadFailures.join('、')+tr('加载失败，请刷新重试')" type="warning" :closable="false"/>
   <section class="brief">
    <div><h3>{{ tr('工作说明') }}</h3><p>{{task.description||tr('暂无说明')}}</p></div>
    <div><h3>{{ tr('完成要求') }}</h3>
     <p>{{task.deliverable||task.acceptance_criteria||tr('未填写')}}</p>
     <p v-if="task.acceptance_criteria&&task.deliverable&&task.deliverable!==task.acceptance_criteria">{{ tr('验收标准') }}　{{task.acceptance_criteria}}</p>
     <el-tag v-if="task.require_file" type="warning">{{ tr('送验必须上传产出文件') }}</el-tag>
    </div>
   </section>
   <DeliveryEvidence v-if="latestDelivery" :delivery="latestDelivery" :previous="orderedDeliveries[1]" :files="files" @preview="onlinePreview=$event" @download="fileDownload"/>
   <section v-if="task.related_tasks?.length" class="related-list">
    <h3>{{ tr('关联任务') }}</h3>
    <template v-if="inline"><el-button v-for="row in task.related_tasks" :key="row.id" text @click="emit('related', row.id)">{{types[row.type]}} · {{row.number}}　{{row.title}}　{{statusLabel(row.status)}}</el-button></template>
    <RouterLink v-else v-for="row in task.related_tasks" :key="row.id" :to="'/tasks/'+row.id">{{types[row.type]}} · {{row.number}}　{{row.title}}　{{statusLabel(row.status)}}</RouterLink>
    <small>{{ tr('仅列出当前有权查看的任务。每张单独立验收，材料请在原单中查看。') }}</small>
   </section>
   <TaskDispatch :task="task" :inline="inline" @settings="emit('settings',$event)" @navigate="emit('close',true)"/>
   <el-tabs v-model="tab">
    <el-tab-pane :label="tr('任务内容')" name="overview">
     <div v-if="visibleFields.length" class="brief">
      <div v-for="field in visibleFields" :key="field.key"><h3>{{field.label}}</h3><p>{{task.fields[field.key]}}</p></div>
     </div>
     <div v-if="githubSource" class="detail-section"><a :href="githubSource" target="_blank" rel="noopener noreferrer">{{ tr('查看 GitHub Issue 来源') }}</a></div>
     <div class="input-row">
      <b>{{ tr('输入材料') }}</b>
      <el-button v-for="f in files.filter(f=>f.kind!=='output')" :key="f.id" text type="primary" @click="onlinePreview=f">{{f.filename}}</el-button>
      <span v-if="!files.some(f=>f.kind!=='output')">{{ tr('暂无可见材料') }}</span>
      <el-button text type="primary" @click="tab='files'">{{ tr('查看附件') }}</el-button>
     </div>
     <div class="detail-meta"><div><span>{{ tr('所属项目') }}</span><b>{{nameOf(store.projects,task.project_id)}}</b></div><div><span>{{ tr('所属客户') }}</span><b>{{task.customer_name||task.execution_context?.customer_name||tr('无客户 / 项目默认')}}</b></div><div><span>{{ tr('主责团队') }}</span><b>{{nameOf(store.teams,task.owner_team_id)}}</b></div><div><span>{{ tr('任务负责人') }}</span><b>{{(task.owner_names||task.owner_ids?.map((id:string)=>nameOf(store.users,id))||[]).join("、")||tr('未设置')}}</b></div><div><span>{{ tr('执行人') }}</span><b>{{[...new Set([task.assignee_id,...(task.collaborator_ids||[])].filter(Boolean))].map(id=>nameOf(store.users,id)).join('、')||tr('未分配')}}</b></div><div><span>{{ tr('验收人') }}</span><b>{{acceptor}}</b></div><div><span>{{ tr('开始时间') }}</span><b>{{fmtDate(task.start_date||task.created_at)}}</b></div><div><span>{{ tr('截止时间') }}</span><b>{{task.due_date||'—'}}</b></div><div><span>{{ tr('实际工时') }}</span><b><button class="metric-link" @click="tab='work'">{{hours(task.actual_minutes??logs.reduce((s,l)=>s+l.minutes,0))}}</button></b></div><div><span>{{ tr('执行进度') }}</span><el-progress :percentage="task.progress||0" :stroke-width="6" color="#26735f"/></div></div>
     <details class="environment">
      <summary>{{ tr('执行环境与 AI 授权 ·') }} {{task.execution_mode==='remote'?tr('远程人工处理'):task.ai_execution_confirmed?tr('已授权'):tr('未授权')}}</summary>
      <div class="detail-meta"><div><span>{{ tr('Git 仓库') }}</span><b class="preserve-text">{{task.execution_context?.git_url||tr('待配置')}}</b></div><div><span>{{ tr('客户 Git 分支') }}</span><b>{{task.execution_context?.git_branch||tr('待配置')}}</b></div><div><span>{{ tr('本人本地目录') }}</span><b class="preserve-text">{{task.execution_context?.local_directory||tr('请在系统设置 → 个人工作区配置')}}</b></div></div>
      <section class="detail-section"><h3>{{ tr('第三方Agent执行说明') }}</h3><p class="preserve-text">{{task.ai_instructions||tr('尚未填写。确认AI自主完成时，需说明目标、处理范围和完成要求。')}}</p><p class="muted small">{{task.ai_execution_confirmed?tr('本人已授权自主执行，实际接手情况请查看智能订阅。'):tr('本人尚未确认，任务不会下发给本人的 Agent。')}}<template v-if="task.ai_confirmed_at"> · {{nameOf(store.users,task.ai_confirmed_by)}} {{ tr('于') }} {{fmtDate(task.ai_confirmed_at)}} {{ tr('确认') }}</template></p></section>
      <div class="detail-actions"><el-button v-if="actions.includes('set_ai_execution')" :disabled="task.execution_mode==='remote'" @click="openAiConfirmation">{{task.ai_execution_confirmed?tr('修改AI执行说明'):tr('确认AI自主完成')}}</el-button><el-button v-if="actions.includes('set_ai_execution')&&task.ai_execution_confirmed" :disabled="saving" type="warning" plain @click="revokeAiConfirmation">{{ tr('撤销AI自主执行') }}</el-button></div>
     </details>
     <section v-if="task.source_batch_id||sourceRecord.batch_id" class="detail-section"><h3>{{ tr('原台账来源（只读）') }}</h3><p>{{ tr('原状态：') }}<b>{{task.source_status||'—'}}</b> · {{sourceRecord.sheet_name||tr('原表')}} {{ tr('第') }} {{task.source_row||sourceRecord.row_number}} {{ tr('行') }}</p><p class="muted small">{{ tr('导入批次') }} {{task.source_batch_id||sourceRecord.batch_id}}{{ tr('；原始状态独立保存，不代表新流程验收结论。') }}</p><el-descriptions :column="1" border><el-descriptions-item v-for="(value,key) in sourceValues" :key="key" :label="String(key)"><span class="preserve-text">{{value===null||value===''?'—':value}}</span></el-descriptions-item></el-descriptions><div v-if="sourceLinks.length"><h4>{{ tr('原文档链接') }}</h4><div v-for="(link,index) in sourceLinks" :key="index"><span>{{link.column||link.cell}}：</span><a v-if="safeLink(link.target)" :href="link.target" target="_blank" rel="noopener noreferrer" class="text-link">{{link.display||link.target}}</a><span v-else class="preserve-text">{{link.target||link.location||tr('无链接目标')}}</span></div></div><el-alert v-for="(warning,index) in sourceRecord.warnings||[]" :key="index" :title="String(warning)" type="warning" :closable="false"/><p v-if="sourceRecord.images?.length" class="muted">{{ tr('原表截图') }} {{sourceRecord.images.length}} {{ tr('处，已归档至文件附件，按当前任务文件权限查看。') }}</p></section>
     <section v-if="task.dependency_ids?.length" class="detail-section"><h3>{{ tr('依赖任务') }}</h3><template v-if="inline"><el-button v-for="id in task.dependency_ids" :key="id" text @click="emit('related',id)">{{id}}</el-button></template><el-tag v-else v-for="id in task.dependency_ids"  :key="id" class="tag-gap" size="small" effect="plain">{{id}}</el-tag></section><div class="detail-meta secondary"><div><span>{{ tr('实际开始') }}</span><b>{{fmtDate(task.actual_start_at)}}</b></div><div><span>{{ tr('实际测试') }}</span><b>{{fmtDate(task.actual_test_at)}}</b></div><div><span>{{ tr('完成时间（含历史完成）') }}</span><b>{{fmtDate(task.completed_at||task.accepted_at)}}</b></div><div><span>{{ tr('实际验收') }}</span><b>{{fmtDate(task.accepted_at)}}</b></div><div><span>{{ tr('实际上线') }}</span><b>{{fmtDate(task.actual_release_at)}}</b></div></div><section class="detail-section"><h3>{{ tr('计划变更记录') }}</h3><div v-for="p in task.plan_versions||[]" :key="p.id" class="history-item"><b>{{ tr('计划 v') }}{{p.version}}</b><span>{{p.start_date||'—'}} → {{p.due_date||'—'}} · {{p.reason||tr('初始计划')}}</span></div><p v-if="!task.plan_versions?.length" class="muted">{{ tr('完整变更与改派记录见「活动记录」。') }}</p></section></el-tab-pane><el-tab-pane :label="tr('文件附件 {v0}', {v0: files.length})" name="files"><div class="upload-toolbar" v-if="canWork||canAddInputs"><div class="inline-controls"><el-select filterable v-model="uploadKind" style="width:140px"><el-option v-if="canWork" :label="tr('交付产出')" value="output"/><el-option v-if="canAddInputs&&task.status==='draft'" :label="tr('交付模板')" value="template"/><el-option v-if="canAddInputs" :label="tr('来源材料')" value="source"/></el-select><el-checkbox v-if="canAddInputs&&uploadKind==='source'" v-model="shared">{{ tr('向成员分享') }}</el-checkbox><el-checkbox v-if="canAddInputs" v-model="sensitive">{{ tr('敏感文件') }}</el-checkbox></div><el-button :icon="Upload" type="primary" plain :loading="saving" @click="fileInput?.click()">{{ tr('上传文件') }}</el-button><input ref="fileInput" type="file" accept=".txt,.md,.csv,.json,.docx,.xlsx,.pptx,.pdf,.png,.jpg,.jpeg" hidden @change="upload"/></div><p class="muted small">{{ tr('输入材料按本任务的分享设置展示。模板和产出按任务权限可见，历史版本保留。') }}</p><div v-for="f in files" :key="f.id" class="file-card"><div class="file-kind">{{{source:tr('源'),template:tr('模'),output:tr('果')}[f.kind as string]||tr('文')}}</div><el-image v-if="/\.(png|jpe?g|gif|webp)$/i.test(f.filename||'')" style="width:72px;height:58px;flex-shrink:0" fit="contain" :src="'/api/v1/files/'+f.id+'/download'" :preview-src-list="['/api/v1/files/'+f.id+'/download']" preview-teleported/><div class="file-info"><b>{{f.filename}}</b><span>{{(f.size/1024).toFixed(1)}} KB · {{fmtDate(f.created_at)}}<template v-if="f.kind==='output'"> · {{fileVersions(f.id)||tr('尚未送验')}}</template><template v-if="f.sensitive"> {{ tr('· 敏感') }}</template><template v-if="f.kind==='source'"> · {{f.shared?tr('向参与成员分享'):tr('仅任务管理者可读')}}</template></span></div><el-button text type="primary" @click="onlinePreview=f">{{ tr('在线预览') }}</el-button><el-button text @click="fileText(f)">{{ tr('提取文本') }}</el-button><el-button text type="primary" @click="fileDownload(f)">{{ tr('下载') }}</el-button><el-button v-if="manager&&f.kind==='source'" text @click="toggleShare(f)">{{f.shared?tr('收回分享'):tr('分享给成员')}}</el-button></div><el-empty v-if="!files.length" :description="tr('暂无可见附件')" :image-size="65"/></el-tab-pane><el-tab-pane :label="tr('工时 {v0}', {v0: logs.length})" name="work"><div class="section-toolbar"><span>{{ tr('投入按发生日期和归属成员统计，来源分别保留') }}</span><el-button v-if="canWork" type="primary" :icon="Plus" @click="workDialog=true">{{ tr('登记工时') }}</el-button></div><p class="muted small">{{effortRule}}</p><p>{{ tr('手工登记') }} {{hours(effortBreakdown({...task,worklogs:logs}).manual)}} {{ tr('· 日期推算') }} {{hours(effortBreakdown({...task,worklogs:logs}).derived)}}</p><el-alert v-if="task.effort_reason" :title="effortIssueLabel(task.effort_reason)" type="warning" :closable="false"/><el-table :data="logRows" :default-sort="tableSort" @sort-change="onSortChange"><el-table-column :label="tr('投入归属人')"><template #default="{row}">{{nameOf(store.users,row.user_id)}}</template></el-table-column><el-table-column prop="work_date" :label="tr('发生日期')" sortable="custom" min-width="130"/><el-table-column prop="minutes" :label="tr('工时')" sortable="custom" min-width="94"><template #default="{row}">{{hours(row.minutes)}}</template></el-table-column><el-table-column :label="tr('来源')" width="110"><template #default="{row}">{{effortSourceLabel(row.source||'manual')}}</template></el-table-column><el-table-column :label="tr('依据 / 说明')" min-width="220"><template #default="{row}">{{effortEntryDescription(row)}}</template></el-table-column></el-table><el-pagination v-model:current-page="logPage" v-model:page-size="logSize" :total="logs.length" :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next"/></el-tab-pane><el-tab-pane :label="tr('交付历史 {v0}', {v0: deliveries.length})" name="deliveries">
 <p v-if="selectedDelivery&&detailReady&&!targetDelivery" role="alert">{{locale==='en-US'?'Requested delivery unavailable. Check the available versions below.':'指定交付不可用，请核对当前可见版本。'}}</p>
 <div v-for="(delivery,i) in orderedDeliveries" :key="delivery.id" :class="{'selected-delivery':delivery.id===selectedDelivery}">
  <strong v-if="delivery.id===selectedDelivery" :ref="el=>deliveryAnchor=el as HTMLElement"><template v-if="latestDelivery&&delivery.id!==latestDelivery.id">{{locale==='en-US'?'Earlier delivery. Review applies only to the latest version':'正在查看历史交付，验收仅针对最新版本'}} v{{latestDelivery.version}}</template><template v-else>{{locale==='en-US'?'Selected delivery':'当前查看的交付'}}</template></strong>
  <DeliveryEvidence :delivery="delivery" :previous="orderedDeliveries[i+1]" :files="files" @preview="onlinePreview=$event" @download="fileDownload"/>
 </div>
 <el-empty v-if="!deliveries.length&&!deliveryLoadError" :description="tr('尚未送验，交付版本会保留在这里')" :image-size="65"/>
</el-tab-pane><el-tab-pane :label="tr('活动记录')" name="events"><el-timeline><el-timeline-item v-for="e in [...events].reverse()" :key="e.id" :timestamp="fmtDate(e.created_at)"><b>{{nameOf(store.users,e.actor_id)}} · {{labels[e.action]||{created:tr('创建任务'),updated:tr('编辑任务'),discard_draft:tr('删除草稿'),restore_draft:tr('恢复草稿'),discard_task:tr('删除任务'),restore_task:tr('恢复任务'),worklog:tr('登记工时'),uploaded:tr('上传文件'),set_ai_execution:tr('设置AI自主执行')}[e.action as string]||e.action}}</b><p class="muted preserve-text">{{typeof e.details==='string'?e.details:JSON.stringify(e.details||{},null,2)}}</p></el-timeline-item></el-timeline></el-tab-pane></el-tabs></template><el-empty v-else-if="!loading" :description="tr('任务不存在或无权访问')"/></div></el-drawer>
<RelatedTaskDialog v-if="relatedOpen&&task" :key="task.id" :task="task" @close="relatedOpen=false" @changed="after"/>
<el-dialog v-model="edit" :title="task?.status==='draft'?tr('编辑任务草稿'):tr('编辑任务')" width="min(1000px,96vw)" class="compact-editor-dialog" align-center :close-on-click-modal="false" destroy-on-close><TaskForm v-if="task?.status==='draft'" :initial="task" :busy="saving" @save="saveEdit" @cancel="edit=false"/><TaskContentForm v-else-if="task" :can-authorize="actions.includes('set_ai_execution')" :initial="task" :busy="saving" @save="saveEdit" @cancel="edit=false"/></el-dialog>
<el-dialog v-model="aiDialog" :title="tr('确认AI自主完成')" width="min(760px,96vw)" class="compact-editor-dialog" align-center :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" destroy-on-close><el-form label-position="top" :disabled="saving" @submit.prevent="saveAiConfirmation"><strong class="preserve-text">{{task?.number}} {{task?.title}}</strong><p class="muted small">{{ tr('本次授权仅对本人的 Agent 生效，不能代替其他执行人确认。请写清目标、允许修改的范围和验证方式。') }}</p><el-form-item :label="tr('给第三方Agent的详细说明 *')"><el-input v-model="aiInstructions" type="textarea" :rows="8" maxlength="20000" show-word-limit :placeholder="tr('例如：修复扫码登录后页面未更新的问题。可修改登录状态同步代码，保留原有登录流程。完成后补充回归测试，说明修改文件和测试结果。')"/></el-form-item><div class="dialog-actions"><el-button v-if="task?.ai_execution_confirmed" :disabled="saving" type="warning" plain @click="revokeAiConfirmation">{{ tr('撤销AI自主执行') }}</el-button><el-button :disabled="saving" @click="aiDialog=false">{{ tr('取消') }}</el-button><el-button native-type="submit" type="primary" :loading="saving">{{ tr('确认并提供给Agent') }}</el-button></div></el-form></el-dialog>
<el-dialog v-if="actionName" :key="actionName" :model-value="true" :title="labels[actionName]" width="min(900px,96vw)" class="compact-editor-dialog task-action-editor" align-center :close-on-click-modal="false" @close="actionName=''" destroy-on-close><el-form label-position="top" :disabled="saving" @submit.prevent="execute(actionName,actionData)"><section v-if="['accept','reject','return_accepted'].includes(actionName)" class="acceptance-evidence"><b>{{ tr('请先核对本次交付') }}</b><p class="muted small">{{ actionName==='return_accepted'?tr('退回后保留验收历史。任务将恢复执行，未分配的任务回到待开始。请说明修改要求。'):tr('验收后任务才算完成；请对照交付内容、验证结果和附件再提交意见。') }}</p><p>{{ tr('完成要求') }}　{{task?.deliverable||task?.acceptance_criteria||tr('未填写')}}</p>
 <p v-if="task?.acceptance_criteria&&task?.deliverable&&task.acceptance_criteria!==task.deliverable">{{ tr('验收标准') }}　{{task.acceptance_criteria}}</p>
 <DeliveryEvidence v-if="latestDelivery" :delivery="latestDelivery" :previous="orderedDeliveries[1]" :files="files" @preview="onlinePreview=$event" @download="fileDownload"/>
 <el-alert v-else :title="tr('暂无交付版本。若为历史任务，请先核实实际完成内容，再提交验收意见。')" type="warning" :closable="false"/>
</section>
<template v-if="task&&actionName==='resume'">
 <section class="acceptance-evidence">
  <b>{{task.number}} · {{task.title}}</b>
  <p>{{ tr('原计划') }}　{{task.start_date||tr('未设置')}} {{ tr('至') }} {{task.due_date||tr('未设置')}}</p>
  <p>{{ tr('确认新排期后回到「') }}{{statusLabel(task.fields?._paused_from||'todo')}}{{ tr('」。暂停期间不计逾期。') }}</p>
 </section>
 <div class="form-grid">
  <el-form-item :label="tr('新的开始日期 *')"><el-date-picker v-model="actionData.start_date" type="date" value-format="YYYY-MM-DD" :disabled-date="beforeToday" :clearable="false"/></el-form-item>
  <el-form-item :label="tr('新的结束日期 *')"><el-date-picker v-model="actionData.due_date" type="date" value-format="YYYY-MM-DD" :disabled-date="beforeStart" :clearable="false"/></el-form-item>
 </div>
 <p class="muted small">{{ tr('按北京时间计算。开始日期最早为今天，结束日期可与开始日期相同。') }}</p>
</template>
<section v-if="task&&(actionName==='cancel'||actionName==='pause')" class="acceptance-evidence">
 <b>{{task.number}} · {{task.title}}</b>
 <p v-if="actionName==='cancel'">{{ tr('终止后将停止处理，保留任务、附件、工作记录和历次交付。终止后无法继续任务。') }}</p>
 <p v-else>{{ tr('暂停后可继续任务，回到当前「') }}{{statusLabel(task.status)}}{{ tr('」阶段。') }}</p>
</section>
<p v-if="actionName==='claim'&&task">{{ tr('确认认领') }} {{task.number}} · {{task.title}}{{ tr('，由你负责执行。') }}</p>
<section v-if="actionName==='publish'&&task" class="acceptance-evidence">
 <b>{{task.number}} · {{task.title}}</b>
 <p>{{ tr('执行人') }}　{{recipients||tr('待项目成员认领')}}　{{ tr('验收人') }}　{{acceptor}}</p>
 <p>{{ tr('通知对象') }}　{{recipients||tr('待认领任务不群发邮件')}}</p>
 <p>{{ tr('截止') }}　{{task.due_date||tr('未设置')}}　{{task.require_file?tr('送验必须上传产出文件'):tr('不强制交文件')}}</p>
 <p class="muted small">{{ tr('确认后任务进入待开始。发信情况请在任务详情核对。') }}</p>
</section>
<template v-if="actionName==='correct_effort_dates'"><el-alert :title="tr('仅校正日期推算依据，计划与原台账记录保留。请核对真实起止日期，保存后重新计算投入。')" type="info" :closable="false"/><div class="form-grid"><el-form-item :label="tr('投入开始日期')"><el-date-picker v-model="actionData.start_date" value-format="YYYY-MM-DD"/></el-form-item><el-form-item :label="tr('实际完成日期')"><el-date-picker v-model="actionData.completed_at" value-format="YYYY-MM-DD"/></el-form-item></div><el-form-item :label="tr('校正依据 / 原因 *')"><el-input v-model="actionData.reason" type="textarea" :rows="3"/></el-form-item></template><el-form-item v-if="actionName==='set_execution_mode'" :label="tr('执行方式')"><el-select filterable v-model="actionData.execution_mode"><el-option :label="tr('常规任务')" value="standard"/><el-option :label="tr('需远程人工处理')" value="remote"/></el-select><p class="muted small">{{ tr('远程任务由人通过网页认领和处理，不下发给第三方Agent自主执行。') }}</p></el-form-item><el-form-item v-if="actionName==='set_owners'" :label="tr('任务负责人（可多选）')"><el-select v-model="actionData.owner_ids" multiple filterable><el-option v-for="u in store.users" :key="u.id" :value="u.id" :label="u.name"/></el-select></el-form-item><template v-if="actionName==='progress'"><el-form-item :label="tr('执行进度')"><el-slider v-model="actionData.progress" show-input :min="0" :max="100"/></el-form-item><el-form-item :label="tr('进度说明')"><el-input v-model="actionData.note" type="textarea" :rows="3"/></el-form-item><el-form-item :label="tr('阻塞原因（清空表示解除）')"><el-input v-model="actionData.blocked_reason" type="textarea" :rows="2"/></el-form-item><el-form-item :label="tr('预计解除日期')"><el-date-picker v-model="actionData.blocked_until" value-format="YYYY-MM-DD" clearable/></el-form-item></template><template v-if="actionName==='submit'">
 <p v-if="task" class="muted">{{taskGuides[task.type]?.output}}{{ tr('。送验后由') }} {{acceptor}} {{ tr('核对。') }}</p>
 <p v-if="next.reason" class="acceptance-copy">{{task?.blocked_reason?tr('受阻'):tr('上版退回')}}　{{next.reason}}</p>
 <el-form-item :label="tr('交付说明 *')"><el-input v-model="actionData.summary" type="textarea" :rows="4" :placeholder="task?.type==='ticket'?tr('请写明处理结论、实际回复和反馈记录'):tr('描述交付结果，以及如何满足验收标准')"/></el-form-item><el-form-item :label="task?.require_file?tr('选择本次产出文件 *'):tr('选择本次产出文件')"><el-select filterable v-model="actionData.file_ids" multiple :placeholder="tr('先在文件附件中上传产出')"><el-option v-for="f in files.filter(f=>f.kind==='output')" :key="f.id" :label="f.filename" :value="f.id"/></el-select></el-form-item><el-button :icon="Upload" type="primary" plain :loading="saving" @click="deliveryInput?.click()">{{ tr('上传本版产出') }}</el-button>
 <input ref="deliveryInput" type="file" hidden accept=".txt,.md,.csv,.json,.docx,.xlsx,.pptx,.pdf,.png,.jpg,.jpeg" @change="upload($event,true)"/>
 <span class="muted small">　{{ tr('新文件自动选中，旧版文件可手动勾选。') }}</span><GitHubReferencePicker v-if="task" kind="pull" :project="task.project_id" :task="task.id" :disabled="saving" @apply="attachPull"/><el-form-item :label="tr('提交或参考链接（每行一个）')"><el-input v-model="actionData.links_text" type="textarea" :rows="2"/></el-form-item><el-form-item :label="tr('测试与验证证据')"><el-input v-model="actionData.test_evidence" type="textarea" :rows="3"/></el-form-item><p class="muted small">{{ tr('只关联本次选中的文件。工时可选，送验会关联本人已登记的手工工时。') }}</p></template><el-form-item v-if="actionName==='reassign'" :label="tr('新执行人（可多选）*')"><el-select v-model="actionData.assignee_ids" multiple filterable><el-option v-for="u in store.users" :key="u.id" :label="u.name" :value="u.id"/></el-select></el-form-item><template v-if="actionName==='reschedule'"><el-form-item :label="tr('新的截止时间')"><el-date-picker v-model="actionData.due_date" value-format="YYYY-MM-DD"/></el-form-item></template><el-form-item v-if="['return_accepted','reject','reassign','reschedule','cancel','accept','pause'].includes(actionName)" :label="actionName==='accept'?tr('验收意见'):actionName==='cancel'?tr('终止原因 *'):actionName==='pause'?tr('暂停原因 *'):['reject','return_accepted'].includes(actionName)?tr('退回原因 *'):tr('操作原因 *')"><el-input v-model="actionData.reason" type="textarea" :rows="3" :placeholder="['reject','return_accepted'].includes(actionName)?tr('请说明未满足的标准及需要修改的内容'):tr('记录本次操作的原因与依据')"/></el-form-item><template v-if="actionName==='record_test'"><el-form-item :label="tr('实际测试时间')"><el-date-picker v-model="actionData.actual_test_at" type="datetime" value-format="YYYY-MM-DDTHH:mm:ssZ"/></el-form-item><el-form-item :label="tr('测试结果 / 说明 *')"><el-input v-model="actionData.note" type="textarea" :rows="3" :placeholder="tr('说明测试范围、结果和可复核证据')"/></el-form-item></template><el-form-item v-if="actionName==='release'" :label="tr('实际上线时间')"><el-date-picker v-model="actionData.actual_release_at" type="datetime" value-format="YYYY-MM-DDTHH:mm:ssZ"/></el-form-item><div class="dialog-actions"><el-button :disabled="saving" @click="actionName=''">{{ tr('取消') }}</el-button><el-button native-type="submit" :disabled="actionName==='submit'&&task?.require_file&&!actionData.file_ids?.length" :type="['cancel','return_accepted'].includes(actionName)?'danger':'primary'" :loading="saving">{{labels[actionName]}}</el-button></div></el-form></el-dialog>
<el-dialog v-model="workDialog" :title="tr('登记实际工时')" width="min(820px,96vw)" class="compact-editor-dialog" align-center><el-form label-position="top" :disabled="saving" @submit.prevent="saveWork"><el-radio-group v-model="workMode" class="work-mode"><el-radio-button value="interval">{{ tr('按实际时间段') }}</el-radio-button><el-radio-button value="duration">{{ tr('按分钟补录') }}</el-radio-button></el-radio-group><div v-if="workMode==='interval'" class="form-grid"><el-form-item :label="tr('开始时间（北京时间）')"><el-date-picker v-model="work.started_at" type="datetime" format="YYYY-MM-DD HH:mm:ss" value-format="YYYY-MM-DD HH:mm:ss"/></el-form-item><el-form-item :label="tr('结束时间（北京时间）')"><el-date-picker v-model="work.ended_at" type="datetime" format="YYYY-MM-DD HH:mm:ss" value-format="YYYY-MM-DD HH:mm:ss"/></el-form-item></div><div v-else class="form-grid"><el-form-item :label="tr('发生日期')"><el-date-picker v-model="work.work_date" value-format="YYYY-MM-DD"/></el-form-item><el-form-item :label="tr('实际工时（分钟）')"><el-input-number v-model="work.minutes" :min="1" :max="1440" :step="1"/></el-form-item></div><p class="muted small">{{ tr('时间段登记可自动合并同一成员的重叠投入；仅分钟补录无法判断实际重叠，请勿重复登记。') }}</p><el-form-item :label="tr('工作说明')"><el-input v-model="work.note" type="textarea" :rows="3"/></el-form-item><div class="dialog-actions"><el-button :disabled="saving" @click="workDialog=false">{{ tr('取消') }}</el-button><el-button native-type="submit" type="primary" :loading="saving">{{ tr('保存工时') }}</el-button></div></el-form></el-dialog>
<FilePreview :file="onlinePreview" @close="onlinePreview=null"/><el-dialog :model-value="!!preview" :title="preview?.filename" width="760px" @close="preview=null"><el-tag>{{preview?.parse_status||tr('解析结果')}}</el-tag><pre class="file-preview">{{preview?.text||tr('文件没有可提取文本，请下载原件或人工补充。')}}</pre><div v-for="(e,i) in preview?.evidence||[]" :key="i" class="evidence">{{typeof e==='string'?e:JSON.stringify(e)}}</div></el-dialog>
</template>

<style scoped>
.demo-task-nav{display:flex;align-items:center;gap:12px;flex-wrap:wrap;background:#edf8f4;border:1px solid #9ac9ba;border-radius:10px;padding:10px 14px;margin:0 0 14px}.demo-task-nav a{text-decoration:underline;color:#075c47}
.selected-delivery{border-left:3px solid var(--accent);padding-left:12px}.selected-delivery strong{scroll-margin-top:80px;color:var(--accent)}
.detail-wrap{overflow-wrap:anywhere}
.detail-top{margin-bottom:8px}
.detail-top .task-number{font-size:13px;letter-spacing:0;color:#53665e;font-family:inherit;font-variant-numeric:tabular-nums}
.el-dropdown-menu__item.danger-action{color:#ad382c}
.detail-title,.detail-actions,.input-row{flex-wrap:wrap;gap:8px;color:#50675f;font-size:12px}
.detail-heading{margin:7px 0 12px;font-size:21px}
.detail-actions{margin:12px 0}
.stage-track{list-style:none;display:flex;gap:4px;margin:0 0 12px;padding:0;font-size:12px}
.stage-track li{flex:1;text-align:center;border-top:2px solid #dce3df;padding-top:6px;color:#697a74}
.stage-track .past{border-color:#9fc7b9}
.stage-track .current{border-color:#176955;color:#176955;font-weight:700}
.next-panel,.brief,.environment,.related-list{background:white;border:0;border-bottom:1px solid var(--line-color);padding:12px 0;border-radius:0;margin-bottom:10px;font-size:13px;line-height:1.6}
.next-panel{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:6px;background:white;color:#31483f;border:0;padding:8px 0 0}
.next-panel p{width:100%;color:#995326;margin:0;white-space:pre-wrap}
.brief{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;background:#fff}
.brief h3,.related-list h3{font-size:13px;color:#52675f;margin:0 0 4px}
.brief p{margin:0;white-space:pre-wrap;max-height:190px;overflow:auto}
.related-list a{display:block;color:#176955;text-decoration:underline;margin-bottom:5px}
.input-row{display:flex;align-items:center;margin-bottom:8px}
.input-row .el-button{margin:0;max-width:100%;white-space:normal;height:auto}
.detail-meta{background:white;border:0;border-bottom:1px solid var(--line-color);border-radius:0;padding:12px 0 18px;gap:16px;margin-bottom:8px}
.detail-meta>div>span{font-size:12px;color:#52675f;margin-bottom:4px}
.detail-meta b,.detail-section p{font-size:14px;font-weight:400;color:var(--text-strong)}
.environment summary{cursor:pointer;color:#176955;font-weight:600}
.environment[open] summary{margin-bottom:8px}
.file-card{flex-wrap:wrap;gap:6px}
@media(max-width:600px){
 .brief{grid-template-columns:minmax(0,1fr)}
 .detail-actions .el-button{padding:7px 9px}
 .file-card .file-info{flex:1 1 160px;min-width:0}
 .detail-heading{font-size:18px}
 .detail-wrap{padding:12px}
}

.acceptance-evidence{padding:10px;border:1px solid var(--el-border-color);border-radius:6px;margin-bottom:10px;background:var(--el-fill-color-light)}.acceptance-evidence p{margin:7px 0;line-height:1.65}.acceptance-copy{white-space:pre-wrap;overflow-wrap:anywhere}.acceptance-files{display:flex;gap:6px;flex-wrap:wrap}
</style>
