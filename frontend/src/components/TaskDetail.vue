<script setup lang="ts">
import { t as tr,locale } from '../i18n'
import GitHubReferencePicker from './GitHubReferencePicker.vue'
import { addPullEvidence,githubIssueField,normalizeGitHubReference,type GitHubReference } from '../githubReference'
import {useRoute,useRouter} from 'vue-router'
import {useTaskMenu} from '../composables/useTaskMenu'
import {useNarrowScreen} from '../composables/useNarrowScreen'
import {newRequestId} from '../browserCrypto'
import {canPrepareDelivery,claimChangeNotice} from '../workbench'
import {inject,nextTick} from 'vue'
import type {ComputedRef} from 'vue'

import {computed,onMounted,onUnmounted,ref,watch} from 'vue';import {ElMessage,ElMessageBox} from 'element-plus';import {Upload,Download,Edit,Plus,Refresh} from '@element-plus/icons-vue';import {api,download,query} from '../api/client';import {useWorkspace} from '../stores/workspace';import {type Row,types,taskFieldDefinitions,allowedActions,statusLabel,taskNextStep,publicationRecipients,nameOf,fmtDate,today,systemTaskFieldKeys,editableTaskPatch} from '../domain';import StatusBadge from './StatusBadge.vue';import TaskForm from './TaskForm.vue'
import {changeTaskRecycle} from '../composables/taskRecycle'
import PriorityBadge from './PriorityBadge.vue'
import TestTicketButton from './TestTicketButton.vue'
import TaskDispatch from './TaskDispatch.vue'
import TaskExecutorSelect from './TaskExecutorSelect.vue'
import TaskPrerequisiteReplacement from './TaskPrerequisiteReplacement.vue'
import {primaryAssignmentWarning} from '../domain'
import DeliveryEvidence from './DeliveryEvidence.vue'
import RelatedTaskDialog from './RelatedTaskDialog.vue'
import FilePreview from './FilePreview.vue'
import TaskContentForm from './TaskContentForm.vue'
const reviewerDemo=inject<ComputedRef<boolean>>('devflow.reviewerDemo')
const demoText=(zh:string,en:string)=>locale.value==='en-US'?en:zh
const onlinePreview=ref<Row|null>(null)
const aiDialog=ref(false),aiInstructions=ref(''),detailReady=ref(false),deliveryLoadError=ref(false)
const retryingHistory=ref(false)
const uploadedHere=ref(new Set<string>())
const historyReady=computed(()=>detailReady.value&&!deliveryLoadError.value)
let initialEditHandled=false,initialActionHandled=false,detailRequest=0,disposed=false
function currentTask(id:string){return !disposed&&props.id===id&&task.value?.id===id}
const props=defineProps<{id:string;initialEdit?:boolean;initialAction?:string;inline?:boolean;nextReady?:Row}>(),emit=defineEmits(['close','changed','related','settings']),store=useWorkspace(),task=ref<Row|null>(null),loading=ref(false),saving=ref(false),tab=ref('overview'),files=ref<Row[]>([]),events=ref<Row[]>([]),deliveries=ref<Row[]>([]),edit=ref(false),actionName=ref(''),actionData=ref<Row>({}),uploadKind=ref('output'),fileInput=ref<HTMLInputElement>(),shared=ref(false),sensitive=ref(false),preview=ref<Row|null>(null)
const receipt=ref('')
const relatedOpen=ref(false),loadFailures=ref<string[]>([])
const visibleFields=computed(()=>taskFieldDefinitions(task.value?.type,task.value?.fields||{})
 .filter(field=>!systemTaskFieldKeys.includes(field.key)&&field.key!=='_discarded_task'&&task.value?.fields?.[field.key])
 .filter(field=>field.key!=='expected_reply'||task.value?.fields.expected_reply!==task.value?.deliverable))
const sourceRecord=computed(()=>task.value?.fields?.source||{})
const sourceValues=computed(()=>Object.fromEntries(Object.entries(sourceRecord.value.raw?.values||{})
 .filter(([key])=>!['研发人力预估','研发工作量预估（人/天）'].includes(key))))
const sourceLinks=computed(()=>sourceRecord.value.raw?.hyperlinks||[])
function safeLink(value:unknown){return typeof value==='string'&&/^https?:\/\//i.test(value)}
const labels:Record<string,string>={get retain_delivery(){return tr('保留本版原归属')},get set_execution_mode(){return tr('设置执行方式')},get set_owners(){return tr('设置任务负责人')},get claim_start(){return tr('我来做')},get submit_own(){return tr('我已做完')},get claim(){return tr('认领任务')},get pause(){return tr('暂停任务')},get resume(){return tr('继续任务')},get publish(){return tr('确认发布')},get start(){return tr('开始执行')},get progress(){return tr('更新进展')},get submit(){return tr('提交验收')},get accept(){return tr('验收通过')},get return_accepted(){return tr('验收后退回')},get reject(){return tr('退回修改')},get reassign(){return task.value?.acceptor_blocked?tr('更换验收人'):tr('改派执行人')},get reschedule(){return tr('调整计划')},get cancel(){return tr('终止任务')},get release(){return tr('登记上线')},get record_test(){return tr('登记测试')}}
const submitting=(name:string)=>name==='submit'||name==='submit_own'
const editorId=store.user?.id
const canContinueProgress=computed(()=>actionName.value==='progress'&&canPrepareDelivery(task.value,actionData.value))
const hasDeliveryText=computed(()=>submitting(actionName.value)&&
  (!!actionData.value.record_for||['summary','test_evidence','links_text'].some(key=>actionData.value[key]?.trim())))
function setRecording(enabled:unknown){
 if(!enabled){delete actionData.value.record_for;return}
 const row=task.value
 actionData.value.record_for={worker_id:row?.record_candidates?.includes(row.assignee_id)?row.assignee_id:'',
  reason:'',source:'',participated:false}
}
const evidenceOpen=ref(false),resumed=ref(false)
function saveTypedText(detached=false){
 if(!task.value||editorId!==store.user?.id||!submitting(actionName.value))return
 store.rememberDelivery(task.value,actionData.value,detached)
}
function closeAction(){
 if(saving.value)return
 saveTypedText()
 actionName.value=''
}
function discardText(){
 if(saving.value||!task.value)return
 store.deliveryEdits.delete(task.value.id)
 actionName.value=''
}
const actions=computed(()=>{
 const row=task.value
 if(!row)return []
 const busy=row.execution_reserved||row.dependency_blocked||row.stage_stale||row.project_status==='paused'
 return allowedActions(row,store.user!).filter(a=>!busy||!['submit','submit_own','start','claim','claim_start'].includes(a))
}),manager=computed(()=>actions.value.includes('set_owners')),canWork=computed(()=>store.user?.role!=='viewer'&&task.value&&(task.value.assignee_id===store.user?.id||manager.value||task.value.collaborator_ids?.includes(store.user?.id)))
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
const prerequisites=computed<Row[]>(()=>[...(task.value?.dependency_tasks||[])]
 .sort((a,b)=>Number(a.status==='accepted')-Number(b.status==='accepted')))
const next=computed(()=>taskNextStep({...task.value,allowed_actions:actions.value},latestDelivery.value))
const compactActions=computed(()=>!!task.value&&!reviewerDemo?.value&&(
 ['accepted','pending_review'].includes(task.value.status)||task.value.blocked_reason||task.value.execution_reserved||
 task.value.stage_stale||task.value.dependency_blocked||task.value.project_status==='paused'))
const narrow=useNarrowScreen()
const {menu:toolMenu,visibility:toggleTools}=useTaskMenu()
const foldTools=computed(()=>narrow.value||compactActions.value||(!reviewerDemo?.value&&task.value?.status!=='draft'))
const frequentActions=computed(()=>actions.value.filter(a=>{
 if(compactActions.value)return ['accept','reject'].includes(a)&&a!==next.value.action
 if(a==='progress'&&task.value?.status==='todo')return false
 return (['progress','submit','accept','reject','return_accepted','release'].includes(a)||
   (a==='submit_own'&&task.value?.status==='todo'))&&a!==next.value.action
}))
const phaseReason=computed(()=>{
 const action=task.value?.status==='paused'?'pause':task.value?.status==='cancelled'?'cancel':''
 if(!action)return ''
 const event=[...events.value].reverse().find(row=>row.action===action)
 return typeof event?.details?.reason==='string'?event.details.reason.trim():''
})
const secondaryActions=computed(()=>actions.value.filter(a=>!!labels[a]&&!['pause','cancel','submit_own'].includes(a)&&!frequentActions.value.includes(a)&&a!==next.value.action))
const stateActions=computed(()=>['pause','cancel'].filter(a=>actions.value.includes(a)&&a!==next.value.action))
const recipients=computed(()=>publicationRecipients(task.value||{}).map(id=>nameOf(store.users,id)).join('、'))
const acceptor=computed(()=>nameOf(store.users,task.value?.acceptor_id||task.value?.owner_ids?.[0]||task.value?.created_by))
const selfReview=computed(()=>!!store.user?.id&&task.value?.acceptor_id===store.user.id)
const reviewerName=computed(()=>store.users.find(u=>u.id===task.value?.acceptor_id)?.name?.trim()||'')
const submitLabel=computed(()=>{
 const name=reviewerName.value
 return !selfReview.value&&name&&name.length<=10?tr('提交给{v0}验收',{v0:name}):tr('提交验收')
})
function submissionReceipt(){
 if(selfReview.value)return tr('已提交，请核对结果后点「验收通过」')
 return reviewerName.value?tr('已送验，等待{v0}验收',{v0:reviewerName.value}):tr('已送验，等待人工验收。')
}
const stages=['draft','todo','in_progress','pending_review','accepted']
const compactStages:Record<string,string>={draft:'Draft',todo:'To do',in_progress:'Active',pending_review:'Review',accepted:'Done'}
const stageIndex=computed(()=>stages.indexOf(task.value?.status==='paused'?task.value.fields?._paused_from:task.value?.status))
const fileVersions=(id:string)=>orderedDeliveries.value.filter(d=>d.file_ids?.includes(id)).map(d=>'v'+d.version).join('、')
function fileVersionLabel(id:string){
 if(uploadedHere.value.has(id))return tr('本次上传')
 return historyReady.value?(fileVersions(id)||tr('尚未送验')):tr('交付版本未核实')
}
const deliveryInput=ref<HTMLInputElement>()
const eventsLoading=ref(false)
let eventsLoaded=false
watch([tab,detailReady],async()=>{
 if(tab.value!=='events'||!detailReady.value||eventsLoaded||eventsLoading.value)return
 const request=detailRequest
 eventsLoading.value=true
 try{
  const result=await api('/tasks/'+props.id+'/events')
  if(request!==detailRequest)return
  events.value=result
  eventsLoaded=true
  loadFailures.value=loadFailures.value.filter(key=>key!=='活动记录')
 }catch{
  if(request===detailRequest&&!loadFailures.value.includes('活动记录'))loadFailures.value.push('活动记录')
 }finally{if(request===detailRequest)eventsLoading.value=false}
})
async function load(){
 if(disposed)return
 receipt.value=''
 const request=++detailRequest,id=props.id
 loading.value=true
 detailReady.value=false
 deliveryLoadError.value=false
 retryingHistory.value=false
 uploadedHere.value.clear()
 eventsLoading.value=false
 try{
  const result=await api('/tasks/'+id)
  if(disposed||request!==detailRequest||props.id!==id)return
  task.value=result
  if(!initialEditHandled){
   initialEditHandled=true
   if(props.initialEdit&&allowedActions(result,store.user!).includes('edit'))edit.value=true
  }
  const needsReason=['paused','cancelled'].includes(result.status)
  const parts=await Promise.allSettled([
   api('/files'+query({task_id:id})),
   api('/tasks/'+id+'/deliveries'),
   needsReason?api('/tasks/'+id+'/events'):[]
  ])
  if(disposed||request!==detailRequest||props.id!==id)return
  const targets=[files,deliveries,events]
  loadFailures.value=['附件','交付记录','活动记录'].filter((_,i)=>parts[i]!.status==='rejected')
  parts.forEach((r,i)=>{targets[i]!.value=r.status==='fulfilled'?r.value:[]})
  deliveryLoadError.value=parts[1].status==='rejected'
  eventsLoaded=needsReason&&parts[2].status==='fulfilled'
  detailReady.value=true
  applyInitialAction()
 }catch(e){
  if(!disposed&&request===detailRequest&&props.id===id)ElMessage.error((e as Error).message)
 }finally{if(!disposed&&request===detailRequest&&props.id===id)loading.value=false}
}

async function retryDeliveryHistory(){
 if(!deliveryLoadError.value||retryingHistory.value||saving.value)return
 const request=detailRequest,id=props.id
 retryingHistory.value=true
 try{
  const history=await api('/tasks/'+id+'/deliveries')
  if(request!==detailRequest||!currentTask(id))return
  // 只恢复历史，保留本次说明、已上传文件、手动选择与原任务版本。
  deliveries.value=history
  deliveryLoadError.value=false
  loadFailures.value=loadFailures.value.filter(key=>key!=='交付记录')
 }catch(error){
  if(request===detailRequest&&currentTask(id))ElMessage.error((error as Error).message)
 }finally{
  if(request===detailRequest)retryingHistory.value=false
 }
}

const orderedDeliveries=computed(()=>[...deliveries.value].sort((a,b)=>b.version-a.version))
const route=useRoute(),router=useRouter()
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
const reviewing=computed(()=>!reviewerDemo?.value&&task.value?.status==='pending_review'&&
  next.value.action==='deliveries'&&actions.value.includes('accept')&&!!latestDelivery.value&&
  detailReady.value&&!deliveryLoadError.value)
const offerNext=computed(()=>{
 const row=task.value
 return row&&props.nextReady&&props.nextReady.id!==row.id&&!saving.value&&!loading.value&&detailReady.value&&
  (row.blocked_reason||row.dependency_blocked||row.execution_reserved||row.stage_stale||row.project_status==='paused'||
  ['accepted','paused','cancelled'].includes(row.status)||(row.status==='pending_review'&&!actions.value.includes('accept')))
})
function menuAction(name:string){
 if(name==='office'&&task.value?.id){
  emit('close',true)
  return router.push({path:'/office',query:{task:task.value.id}})
 }
 if(name==='edit'){edit.value=true;return}
 if(name==='related'){relatedOpen.value=true;return}
 if(name==='docx'||name==='xlsx')return exportTask(name)
 return beginAction(name)
}
const githubSource=computed(()=>normalizeGitHubReference(task.value?.fields?.[githubIssueField],'issue'))
function attachPull(value:GitHubReference){if(submitting(actionName.value)&&!saving.value)actionData.value.links_text=addPullEvidence(actionData.value.links_text,value)}
function applyInitialAction(){if(initialActionHandled||!detailReady.value||!task.value||!currentTask(props.id))return;initialActionHandled=true;const name=props.initialAction;if(name==='deliveries'){tab.value='deliveries';return}if(props.inline&&name&&name!=='detail'&&!actions.value.includes(name)){ElMessage.info(tr('当前权限或任务状态不允许此操作'));return}if(!name||!actions.value.includes(name))return;if(name==='set_ai_execution'){openAiConfirmation();return}if(['set_execution_mode','accept','reject','return_accepted','submit','submit_own','publish','progress','reassign','reschedule','set_owners','pause','cancel','resume'].includes(name))void beginAction(name)}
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
function beforeStart(day:Date){return beforeToday(day)||day.toLocaleDateString('en-CA')<actionData.value.start_date}
const outputFiles=computed(()=>files.value.filter(f=>f.kind==='output'))
const assignmentUsers=computed(()=>{
 const members=store.projects.find(p=>p.id===task.value?.project_id)?.members
 return store.users.filter(u=>u.role==='admin'||!members||members.some((m:Row)=>m.user_id===u.id))
})
const reviewers=computed(()=>assignmentUsers.value.filter(u=>u.role!=='viewer'&&u.id!==task.value?.acceptor_id))
function updateAssignees(ids:string[]){
 actionData.value.assignee_ids=ids
 actionData.value.needsPrimary=false
}
function actionFields(name:string,row:Row):Row{
 switch(name){
  case 'progress':return {progress:row.progress||0,note:'',blocked_reason:row.blocked_reason||'',blocked_until:row.blocked_until||''}
  case 'submit_own':case 'submit':return {
   summary:'',test_evidence:'',links_text:'',
   file_ids:historyReady.value?outputFiles.value.filter(f=>!fileVersions(f.id)).map(f=>f.id):[]
  }
  case 'resume':return resumePlan(row)
  case 'set_execution_mode':return {execution_mode:row.execution_mode||'standard'}
  case 'set_owners':return {owner_ids:[...(row.owner_ids||[])]}
  case 'reassign':return {assignee_ids:[...new Set([row.assignee_id,...(row.collaborator_ids||[])].filter(Boolean))],
   needsPrimary:!row.assignee_id&&!!row.collaborator_ids?.length,keepAssignment:!!row.acceptor_blocked,reason:''}
  case 'reschedule':return {due_date:row.due_date||'',reason:''}
  case 'record_test':return {actual_test_at:new Date().toISOString(),note:''}
  case 'release':return {actual_release_at:new Date().toISOString()}
  case 'pause':case 'cancel':case 'accept':case 'reject':case 'return_accepted':return {reason:''}
  default:return {}
 }
}
async function beginAction(name:string){
 if(name==='deliveries'){tab.value='deliveries';return}
 if(!task.value||!actions.value.includes(name))return
 if(['accept','reject','return_accepted','retain_delivery'].includes(name)&&(!detailReady.value||deliveryLoadError.value)){
  ElMessage.error(tr('交付记录尚未读取成功，请刷新后核对成果再验收'))
  return
 }
 if(name==='start'||name==='claim_start'){await execute(name,{});return}
 actionData.value=actionFields(name,task.value)
 if(submitting(name)){
  const draft=store.deliveryText(task.value)
  resumed.value=!!draft
  if(draft)Object.assign(actionData.value,draft)
  evidenceOpen.value=!!(draft?.test_evidence||draft?.links_text)
 }
 actionName.value=name
}
let personalRequest={key:'',id:''}
function personalRequestId(body:Row){
 const key=JSON.stringify([store.user?.id,props.id,body])
 if(key!==personalRequest.key)personalRequest={key,id:newRequestId()}
 return personalRequest.id
}
async function execute(name:string,data:Row,prepare=false){const id=props.id,original=task.value;if(!original||!currentTask(id)||saving.value||store.user?.id!==editorId)return;
 const continueAfter=prepare&&name==='progress'&&canContinueProgress.value
 if(['pause','resume','cancel','return_accepted'].includes(name)&&!actions.value.includes(name))return
 saving.value=true
 try{
  let body:Row={...data,expected_version:original.version}
  if(name==='retain_delivery'){
   const reason=String(data.reason||'').trim()
   if(!reason||!original.handover_checkpoint_id||!latestDelivery.value||
      original.handover_delivery_id!==latestDelivery.value.id){
    ElMessage.warning(tr('请核对降权前的交付并填写保留原因'))
    return
   }
   body={reason,delivery_id:latestDelivery.value.id,checkpoint_id:original.handover_checkpoint_id,expected_version:original.version}
  }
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
  if(name==='reassign'){
   body={reason:data.reason,expected_version:original.version}
   if(original.acceptor_blocked){
    if(!reviewers.value.some(u=>u.id===data.acceptor_id)){ElMessage.warning(tr('请选择新验收人'));return}
    body.acceptor_id=data.acceptor_id
   }
   if(!original.acceptor_blocked||!data.keepAssignment){
    const ids=[...new Set((data.assignee_ids||[data.assignee_id]).filter(Boolean))]
    if(!ids.length)throw new Error(tr('请选择至少一位执行人'))
    if(data.needsPrimary){ElMessage.warning(tr('请选择主执行人'));return}
    const warning=primaryAssignmentWarning(store.users,ids[0],ids)
    if(warning){ElMessage.warning(warning);return}
    body.assignee_id=ids[0]
    body.collaborator_ids=ids.slice(1)
   }
  }
  if(name==='reschedule')body={due_date:data.due_date||null,reason:data.reason,expected_version:original.version}
  if(submitting(name)){
   const record=data.record_for
   if(record&&(!original.record_candidates?.includes(record.worker_id)||!record.source?.trim()||!record.reason?.trim())){
    ElMessage.warning(tr('请核对实际完成人、材料出处和代录原因。'));return
   }
   if(!String(data.summary||'').trim()){ElMessage.warning(tr('请填写交付说明'));return}
   if(original.require_file&&!data.file_ids?.length){ElMessage.warning(tr('送验必须上传产出文件'));return}
   const urls=String(data.links_text||'').split('\n').map(t=>t.trim()).filter(Boolean)
   if(!urls.every(safeLink)){evidenceOpen.value=true;ElMessage.warning(tr('请填写以 http:// 或 https:// 开头的链接，每行一个。'));return}
   body.links=urls.map(url=>({kind:'reference',url}))
   delete body.links_text
  }
  if(name==='accept'&&(original.requires_attribution_review||latestDelivery.value?.attribution?.mode==='proxy')&&
     (latestDelivery.value?.attribution?.mode!=='proxy'||data.attribution_confirmed!==true)){
   ElMessage.warning(tr('请核对本版代录信息。'));return
  }
  if(name==='accept'&&original.has_strict_dependencies){
   if(!historyReady.value||!actions.value.includes('accept')||data.round_evidence_confirmed!==true){
    ElMessage.warning(tr('请逐项核对本轮材料，缺件或版本不一致时请退回补齐。'))
    return
   }
  }
  if(['accept','reject'].includes(name)&&latestDelivery.value){
   body.delivery_id=latestDelivery.value.id
   body.delivery_version=latestDelivery.value.version
  }
  const personalSubmit=submitting(name)&&actions.value.includes('submit_own')
  const routeName=personalSubmit?'submit-own':name==='claim_start'?'claim-start':name
  if(personalSubmit||name==='claim_start'){
   if(!actions.value.includes(personalSubmit?'submit_own':'claim_start'))return
   body.request_id=personalRequestId(body)
  }
  const saved=await api(`/tasks/${id}/${routeName}`,'POST',body)
  if(!currentTask(id)||store.user?.id!==editorId)return
  if(submitting(name))store.deliveryEdits.delete(id)
  actionName.value=''
  const notice=submitting(name)?submissionReceipt():name==='claim_start'?tr('已开始执行'):tr('{v0}成功', {v0: labels[name]})
  await after()
  if(!continueAfter&&currentTask(id)&&editorId===store.user?.id&&(!saved?.version||task.value?.version===saved.version)){
    receipt.value=notice
  }
  if(continueAfter&&currentTask(id)&&editorId===store.user?.id){
   if(detailReady.value&&saved?.id===id&&saved.version===task.value?.version&&canPrepareDelivery(task.value,task.value!)){
    store.prepareDelivery(saved,data.note||'')
    await beginAction('submit_own')
   }else ElMessage.info(tr('进度已保存，请核对最新状态后再提交'))
  }
 }catch(e){
  if(!currentTask(id))return
  const notice=!original.assignee_id&&['claim','claim_start','submit_own'].includes(name)?claimChangeNotice(e):''
  if(notice||(submitting(name)&&[403,404].includes((e as Row).status))){
   saveTypedText(true)
   actionName.value=''
   ElMessage.warning(notice||tr('任务状态或查看权限已变化，请从最新列表选择下一项'))
   emit('changed')
   emit('close')
   return
  }
  ElMessage.error((e as Error).message)
  if((e as any).code==='VERSION_CONFLICT'){saveTypedText(true);actionName.value='';await load()}
 }finally{if(currentTask(id))saving.value=false}
}
async function saveEdit(data:Row){const id=props.id,original=task.value;if(!original||!currentTask(id)||saving.value)return;saving.value=true;try{const payload=editableTaskPatch(original,data);let version=original.version;if(Object.hasOwn(payload,'execution_mode')){const updated=await api('/tasks/'+id+'/set_execution_mode','POST',{execution_mode:payload.execution_mode,expected_version:version});if(!currentTask(id))return;version=updated.version;task.value!.version=version;task.value!.execution_mode=payload.execution_mode;delete payload.execution_mode}if(Object.keys(payload).length)await api('/tasks/'+id,'PATCH',{...payload,expected_version:version});if(!currentTask(id))return
 const choice=store.recentTaskChoices.find(item=>item.id===id)
 if(choice&&Object.hasOwn(payload,'project_id'))choice.project_id=payload.project_id
 if(choice&&Object.hasOwn(payload,'customer_id'))choice.customer_id=payload.customer_id||null
 edit.value=false;ElMessage.success(tr('任务已保存'));await after()}catch(e){if(currentTask(id))ElMessage.error((e as Error).message)}finally{if(currentTask(id))saving.value=false}}

const defaultAiInstructions=()=>tr('按本任务的描述和验收标准完成交付，验证后提交验收。')
const aiRestricted=computed(()=>task.value?.fields?.agent_execution_allowed===false)
function openAiConfirmation(){if(!task.value||!currentTask(props.id)||!actions.value.includes('set_ai_execution'))return;if(aiRestricted.value){ElMessage.warning(tr('此任务的原有设置禁止智能体执行。编辑任务内容不会解除限制。'));return}if(task.value.execution_mode==='remote'){ElMessage.warning(tr('远程任务需人工处理'));return}aiInstructions.value=task.value.ai_instructions?.trim()||defaultAiInstructions();aiDialog.value=true}
async function saveAiExecution(confirmed:boolean){const id=props.id,original=task.value;if(!original||!currentTask(id)||saving.value||!actions.value.includes('set_ai_execution'))return;const version=original.version,instructions=confirmed?(aiInstructions.value.trim()||defaultAiInstructions()):String(original.ai_instructions||'');if(confirmed&&aiRestricted.value){ElMessage.warning(tr('此任务的原有设置禁止智能体执行。编辑任务内容不会解除限制。'));return}if(confirmed&&original.execution_mode==='remote'){ElMessage.warning(tr('远程任务需人工处理'));return}saving.value=true;try{await api('/tasks/'+id+'/set_ai_execution','POST',{expected_version:version,ai_execution_confirmed:confirmed,ai_instructions:instructions});if(!currentTask(id))return;aiDialog.value=false;ElMessage.success(confirmed?tr('已允许智能体执行'):tr('已撤销执行授权'));await after()}catch(error){if(currentTask(id))ElMessage.error((error as Error).message)}finally{if(currentTask(id))saving.value=false}}

async function saveAiConfirmation(){await saveAiExecution(true)}
async function revokeAiConfirmation(){await saveAiExecution(false)}
async function upload(event:Event,forDelivery=false){
 const input=event.target as HTMLInputElement,file=input.files?.[0],id=props.id
 if(!file||saving.value||!currentTask(id))return
 const body=new FormData()
 body.append('file',file)
 if(!forDelivery||actionName.value!=='submit_own'||task.value?.assignee_id)body.append('task_id',id)
 body.append('kind',forDelivery?'output':uploadKind.value)
 body.append('shared',String(!forDelivery&&shared.value))
 body.append('sensitive',String(!forDelivery&&sensitive.value))
 saving.value=true
 try{
  const uploaded=await api('/files','POST',body)
  if(!currentTask(id))return
  if(forDelivery){
   uploadedHere.value.add(uploaded.id)
   files.value=[...files.value,uploaded]
   if(submitting(actionName.value))actionData.value.file_ids=[...new Set([...actionData.value.file_ids,uploaded.id])]
  }else await after()
  ElMessage.success(tr('文件已上传'))
 }catch(e){if(currentTask(id))ElMessage.error((e as Error).message)}
 finally{if(currentTask(id))saving.value=false;input.value=''}
}
async function fileText(file:Row){try{const data=await api('/files/'+file.id+'/text');preview.value={...file,...data,text:typeof data==='string'?data:data.text}}catch(e){ElMessage.error((e as Error).message)}}
async function toggleShare(file:Row){try{await api('/files/'+file.id,'PATCH',{shared:!file.shared,task_id:props.id});await load()}catch(e){ElMessage.error((e as Error).message)}}
async function fileDownload(file:Row){try{await download('/files/'+file.id+'/download',file.filename)}catch(e){ElMessage.error((e as Error).message)}}
async function exportTask(format:string){try{await download('/exports'+query({format,task_id:props.id}),`${task.value?.number}.${format}`)}catch(e){ElMessage.error((e as Error).message)}}
watch(()=>props.id,()=>{detailRequest++;relatedOpen.value=false;tab.value='overview';loadFailures.value=[];shared.value=false;sensitive.value=false;uploadKind.value='output';initialEditHandled=false;initialActionHandled=false;detailReady.value=false;deliveryLoadError.value=false;task.value=null;files.value=[];events.value=[];deliveries.value=[];edit.value=false;aiDialog.value=false;aiInstructions.value='';actionName.value='';onlinePreview.value=null;preview.value=null;saving.value=false;load()});watch(()=>props.initialAction,()=>{initialActionHandled=false;applyInitialAction()});onMounted(load);onUnmounted(()=>{disposed=true;detailRequest++})
</script>
<template>
<el-drawer :model-value="true" :size="narrow?'100vw':'min(960px, 96vw)'" @close="emit('close')" class="task-drawer" @opened="locateDelivery" :with-header="false" destroy-on-close>
 <div v-loading="loading" class="detail-wrap">
  <div class="detail-top">
   <div class="task-number">{{task?.number||tr('任务详情')}}</div>
   <div><router-link v-if="!narrow&&task&&task.status!=='draft'" :to="{path:'/office',query:{task:task.id}}">{{tr('虚拟办公室')}}</router-link><el-button text :icon="Refresh" :disabled="saving||loading" @click="load">{{ tr('刷新') }}</el-button><el-button text @click="emit('close')">{{ tr('关闭 ✕') }}</el-button></div>
  </div>
  <template v-if="task">
   <div class="detail-title">
    <StatusBadge :status="task.status"/>
    <b>{{types[task.type]}}</b>
    <PriorityBadge :priority="task.priority"/>
    <span>{{task.project_name}}</span>
    <el-tag v-if="task.execution_mode==='remote'" type="warning" effect="plain">{{ tr('需远程人工处理') }}</el-tag>
    <el-tag v-else-if="task.ai_execution_confirmed" type="success" effect="plain">{{ tr('已允许智能体执行') }}</el-tag>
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
   <ol v-if="stageIndex>=0&&!task.recorded_by_self" class="stage-track" :aria-label="tr('任务阶段')">
    <li v-for="(stage,index) in stages" :key="stage" :class="{past:index<stageIndex,current:index===stageIndex}" :aria-current="index===stageIndex?'step':undefined" :aria-label="statusLabel(stage)">{{narrow&&locale==='en-US'?compactStages[stage]:statusLabel(stage)}}</li>
   </ol>
   <div class="next-panel">
    <div role="status"><b v-if="receipt&&task.status==='pending_review'&&reviewing">{{receipt}}</b>
     <template v-else><b>{{next.label}}</b><span v-if="next.responsible"> · {{nameOf(store.users,next.responsible)}}</span>
      <span v-if="receipt&&!['pending_review','accepted'].includes(task.status)" class="task-receipt">{{receipt}}</span>
     </template>
    </div>
    <span v-if="task.status==='paused'">{{ tr('继续后回到「{status}」',{status:statusLabel(task.fields?._paused_from||'todo')}) }}</span>
    <span v-if="task.recorded_by_self">{{tr('实际完成时间')}} {{fmtDate(task.completed_at)}}</span>
    <span v-else-if="task.due_date">{{task.status==='paused'?tr('原截止'):tr('截止')}} {{task.due_date}}</span>
    <p v-if="phaseReason"><b>{{task.status==='paused'?tr('暂停原因'):tr('终止原因')}}</b>　{{phaseReason}}</p>
    <p v-if="task.status==='paused'&&task.project_status==='paused'">{{tr('请先恢复项目，再核对任务排期')}}</p>
    <p v-if="next.reason"><b>{{task.blocked_reason?tr('受阻'):tr('退回原因')}}</b>　{{next.reason}} <span v-if="task.blocked_reason&&task.blocked_until">{{ tr('预计解除') }} {{task.blocked_until}}</span></p>
   </div>
   <section v-if="prerequisites.length||task.has_hidden_dependencies" class="prerequisites" :aria-label="tr('前置任务')">
    <h3>{{tr('前置任务')}}</h3>
    <p v-if="task.dependency_round_blocked">{{tr('前置轮次已失效，请从最新一轮交接')}}</p>
    <p v-else-if="task.dependency_round_changed">{{tr('上游轮次有变，请复核交付范围')}}</p>
    <p v-if="task.status==='draft'&&task.has_strict_dependencies">{{tr('跟随本轮验收的草稿由项目主管或管理员确认发布。')}}</p>
    <button v-for="row in prerequisites" :key="row.id" type="button" :disabled="saving||loading" @click="emit('related',row.id)">
     <span>{{row.title}} · {{row.number}} <b v-if="task.strict_dependency_ids?.includes(row.id)">· {{tr('跟随本轮验收')}}</b></span><span>{{statusLabel(row.status)}} →</span>
    </button>
    <p v-if="task.has_hidden_dependencies">{{tr('部分前置任务不可见，请联系项目负责人核对。')}}</p>
   </section>
   <TaskPrerequisiteReplacement v-if="task.dependency_tasks?.length||task.dependency_replacements?.length"
    :key="task.id+'@'+task.version" :task="task" :disabled="loading||saving||!detailReady" @changed="after"/>
   <div v-if="offerNext&&nextReady" class="other-work">
    <span>{{tr('现在还能做')}} · <strong>{{nextReady.title}}</strong></span>
    <button type="button" @click="emit('related',nextReady.id)">{{tr('查看下一项')}} →</button>
   </div>
   <div class="detail-actions">
    <TestTicketButton v-if="task.status==='accepted'" :key="task.id" :task="task" :disabled="saving||loading" @open="id=>emit('related',id)" @changed="after"/>
    <el-button v-if="next.action&&!reviewing&&!(compactActions&&task.status==='accepted')" type="primary" :loading="saving" @click="beginAction(next.action)">{{next.action==='deliveries'?tr('查看交付'):next.action==='progress'&&task.blocked_reason?tr('处理阻塞'):labels[next.action]}}</el-button>
    <el-button v-for="action in frequentActions" :key="action" :type="reviewing&&action==='accept'?'primary':'default'" :disabled="saving" @click="beginAction(action)">{{labels[action]}}</el-button>
    <el-button v-if="actions.includes('edit')&&!foldTools" :icon="Edit" @click="edit=true">{{ tr('编辑') }}</el-button>
    <el-button v-if="discardAction" type="danger" plain :disabled="saving" @click="discardCurrent">{{discardAction==='discard_draft'?tr('删除草稿'):tr('删除任务')}}</el-button>
    <el-button v-if="!foldTools&&!task.fields?._discarded_draft&&!task.fields?._discarded_task" :icon="Plus" @click="relatedOpen=true">{{ tr('关联新任务') }}</el-button>
    <el-dropdown v-if="foldTools||secondaryActions.length||stateActions.length" ref="toolMenu" trigger="click" @visible-change="toggleTools" @command="menuAction">
     <el-button :disabled="saving">{{ tr('更多操作') }}</el-button>
     <template #dropdown><el-dropdown-menu>
      <template v-if="foldTools">
       <el-dropdown-item v-if="reviewing||(task.status==='accepted'&&next.action==='deliveries')" command="deliveries">{{tr('查看交付')}}</el-dropdown-item>
       <el-dropdown-item v-if="actions.includes('edit')" command="edit">{{tr('编辑')}}</el-dropdown-item>
       <el-dropdown-item v-if="narrow&&task.status!=='draft'" command="office">{{tr('虚拟办公室')}}</el-dropdown-item>
       <el-dropdown-item v-if="!task.fields?._discarded_draft&&!task.fields?._discarded_task" command="related">{{tr('关联新任务')}}</el-dropdown-item>
       <el-dropdown-item command="docx">{{tr('Word 明细')}}</el-dropdown-item>
       <el-dropdown-item command="xlsx">{{tr('Excel 明细')}}</el-dropdown-item>
      </template>
      <el-dropdown-item v-for="action in secondaryActions" :key="action" :command="action">{{labels[action]}}</el-dropdown-item>
      <el-dropdown-item v-for="(action,index) in stateActions" :key="action" :command="action" :divided="index===0&&!!secondaryActions.length" :class="{'danger-action':action==='cancel'}">{{labels[action]}}</el-dropdown-item>
     </el-dropdown-menu></template>
    </el-dropdown>
    <el-dropdown v-if="!foldTools" @command="exportTask"><el-button :icon="Download">{{ tr('导出') }}</el-button><template #dropdown><el-dropdown-menu><el-dropdown-item command="docx">{{ tr('Word 明细') }}</el-dropdown-item><el-dropdown-item command="xlsx">{{ tr('Excel 明细') }}</el-dropdown-item></el-dropdown-menu></template></el-dropdown>
   </div>
   <el-alert v-if="task.assignment_blocked&&task.status!=='draft'" :title="tr('待交接，请核实已有执行安排并改派主执行人')" type="warning" :closable="false">
    <el-button v-if="actions.includes('retain_delivery')" link type="primary" @click="beginAction('retain_delivery')">{{tr('保留本版原归属')}}</el-button>
   </el-alert>
   <p v-if="task.needs_coordination&&task.dependency_blocked" role="status">{{tr('待协调，来源需复核，请联系任务负责人')}}</p>
   <p v-if="task.handover_confirmed">{{tr('本版已确认原归属，仍需独立验收')}}</p>
   <el-alert v-if="task.acceptor_blocked" :title="task.assignee_id&&!task.review_recipient_missing?tr('原验收人已转为只读，任务负责人仍可接收交付'):tr('原验收人已转为只读，请联系项目主管更换验收人')" type="warning" :closable="false">
    <el-button v-if="actions.includes('reassign')" type="primary" link @click="beginAction('reassign')">{{tr('更换验收人')}}</el-button>
   </el-alert>
   <el-alert v-if="loadFailures.length" :title="loadFailures.map(key=>tr(key)).join('、')+tr('加载失败，请刷新重试')" type="warning" :closable="false"/>
   <section v-if="task.description||task.deliverable||task.acceptance_criteria||task.require_file" class="brief">
    <div v-if="task.description"><h3>{{ task.recorded_by_self?tr('成果说明'):tr('工作说明') }}</h3><p>{{task.description||tr('暂无说明')}}</p></div>
    <div v-if="!task.recorded_by_self&&(task.deliverable||task.acceptance_criteria||task.require_file)"><h3>{{ tr('完成要求') }}</h3>
     <p v-if="task.deliverable||task.acceptance_criteria">{{task.deliverable||task.acceptance_criteria}}</p>
     <p v-if="task.acceptance_criteria&&task.deliverable&&task.deliverable!==task.acceptance_criteria">{{ tr('验收标准') }}　{{task.acceptance_criteria}}</p>
     <el-tag v-if="task.require_file" type="warning">{{ tr('送验必须上传产出文件') }}</el-tag>
    </div>
   </section>
   <DeliveryEvidence v-if="latestDelivery&&tab!=='deliveries'" :delivery="latestDelivery" :previous="orderedDeliveries[1]" :files="files" @preview="onlinePreview=$event" @download="fileDownload"/>
   <section v-if="task.related_tasks?.length" class="related-list">
    <h3>{{ tr('关联任务') }}</h3>
    <template v-if="inline"><el-button v-for="row in task.related_tasks" :key="row.id" text @click="emit('related', row.id)">{{types[row.type]}} · {{row.number}}　{{row.title}}　{{statusLabel(row.status)}}</el-button></template>
    <RouterLink v-else v-for="row in task.related_tasks" :key="row.id" :to="'/tasks/'+row.id">{{types[row.type]}} · {{row.number}}　{{row.title}}　{{statusLabel(row.status)}}</RouterLink>
   </section>
   <TaskDispatch v-if="!task.recorded_by_self" :task="task" :inline="inline" @settings="emit('settings',$event)" @navigate="emit('close',true)"/>
   <el-tabs v-model="tab">
    <el-tab-pane :label="narrow?tr('内容'):tr('任务内容')" name="overview">
     <div v-if="visibleFields.length" class="brief">
      <div v-for="field in visibleFields" :key="field.key"><h3>{{field.label}}</h3><p>{{task.fields[field.key]}}</p></div>
     </div>
     <div v-if="githubSource" class="detail-section"><a :href="githubSource" target="_blank" rel="noopener noreferrer">{{ tr('查看 GitHub Issue 来源') }}</a></div>
     <div v-if="files.some(f=>f.kind!=='output')" class="input-row">
      <b>{{ tr('输入材料') }}</b>
      <el-button v-for="f in files.filter(f=>f.kind!=='output')" :key="f.id" text type="primary" @click="onlinePreview=f">{{f.filename}}</el-button>
      <el-button text type="primary" @click="tab='files'">{{ tr('查看附件') }}</el-button>
     </div>
     <div class="detail-meta"><div><span>{{ tr('所属项目') }}</span><b>{{nameOf(store.projects,task.project_id)}}</b></div><div><span>{{ tr('所属客户') }}</span><b>{{task.customer_name||task.execution_context?.customer_name||tr('无客户 / 项目默认')}}</b></div><div><span>{{ tr('主责团队') }}</span><b>{{nameOf(store.teams,task.owner_team_id)}}</b></div><div><span>{{ tr('任务负责人') }}</span><b>{{(task.owner_names||task.owner_ids?.map((id:string)=>nameOf(store.users,id))||[]).join("、")||tr('未设置')}}</b></div><div><span>{{ tr('执行人') }}</span><b>{{[...new Set([task.assignee_id,...(task.collaborator_ids||[])].filter(Boolean))].map(id=>nameOf(store.users,id)).join('、')||tr('未分配')}}</b></div><div v-if="task.recorded_by_self"><span>{{ tr('登记时间') }}</span><b>{{fmtDate(task.created_at)}}</b></div>
<template v-else><div><span>{{ tr('验收人') }}</span><b>{{acceptor}}</b></div><div><span>{{ task.start_date?tr('计划开始'):tr('创建时间') }}</span><b>{{fmtDate(task.start_date||task.created_at)}}</b></div><div v-if="task.due_date"><span>{{ tr('截止时间') }}</span><b>{{task.due_date}}</b></div><div><span>{{ tr('执行进度') }}</span><el-progress :percentage="task.progress||0" :stroke-width="6" color="#26735f"/></div></template></div>
     <div v-if="!task.recorded_by_self&&(task.actual_start_at||task.actual_test_at||task.completed_at||task.accepted_at||task.actual_release_at)" class="detail-meta secondary">
      <div v-if="task.actual_start_at"><span>{{ tr('实际开始') }}</span><b>{{fmtDate(task.actual_start_at)}}</b></div><div v-if="task.actual_test_at"><span>{{ tr('实际测试') }}</span><b>{{fmtDate(task.actual_test_at)}}</b></div><div v-if="task.completed_at||task.accepted_at"><span>{{ tr('完成时间（含历史完成）') }}</span><b>{{fmtDate(task.completed_at||task.accepted_at)}}</b></div><div v-if="task.accepted_at"><span>{{ tr('实际验收') }}</span><b>{{fmtDate(task.accepted_at)}}</b></div><div v-if="task.actual_release_at"><span>{{ tr('实际上线') }}</span><b>{{fmtDate(task.actual_release_at)}}</b></div>
     </div>
     <section v-if="task.plan_versions?.length>1" class="detail-section"><h3>{{ tr('计划变更记录') }}</h3><div v-for="p in task.plan_versions||[]" :key="p.id" class="history-item"><b>{{ tr('计划 v') }}{{p.version}}</b><span>{{p.start_date||'—'}} → {{p.due_date||'—'}} · {{p.reason||tr('初始计划')}}</span></div></section>
     <section v-if="task.source_batch_id||sourceRecord.batch_id" class="detail-section"><h3>{{ tr('原台账来源（只读）') }}</h3><p>{{ tr('原状态：') }}<b>{{task.source_status||'—'}}</b> · {{sourceRecord.sheet_name||tr('原表')}} {{ tr('第') }} {{task.source_row||sourceRecord.row_number}} {{ tr('行') }}</p><p class="muted small">{{ tr('导入批次') }} {{task.source_batch_id||sourceRecord.batch_id}}{{ tr('；原始状态独立保存，不代表新流程验收结论。') }}</p><el-descriptions :column="1" border><el-descriptions-item v-for="(value,key) in sourceValues" :key="key" :label="String(key)"><span class="preserve-text">{{value===null||value===''?'—':value}}</span></el-descriptions-item></el-descriptions><div v-if="sourceLinks.length"><h4>{{ tr('原文档链接') }}</h4><div v-for="(link,index) in sourceLinks" :key="index"><span>{{link.column||link.cell}}：</span><a v-if="safeLink(link.target)" :href="link.target" target="_blank" rel="noopener noreferrer" class="text-link">{{link.display||link.target}}</a><span v-else class="preserve-text">{{link.target||link.location||tr('无链接目标')}}</span></div></div><el-alert v-for="(warning,index) in sourceRecord.warnings||[]" :key="index" :title="String(warning)" type="warning" :closable="false"/><p v-if="sourceRecord.images?.length" class="muted">{{ tr('原表截图') }} {{sourceRecord.images.length}} {{ tr('处，已归档至文件附件，按当前任务文件权限查看。') }}</p></section>
     <details v-if="!task.recorded_by_self" class="environment">
      <summary>{{ tr('AI 执行设置（可选）') }}</summary>
      <div class="detail-meta"><div><span>{{ tr('Git 仓库') }}</span><b class="preserve-text">{{task.execution_context?.git_url||tr('待配置')}}</b></div><div><span>{{ tr('客户 Git 分支') }}</span><b>{{task.execution_context?.git_branch||tr('待配置')}}</b></div><div><span>{{ tr('本人本地目录') }}</span><b class="preserve-text">{{task.execution_context?.local_directory||tr('请在系统设置 → 个人工作区配置')}}</b></div></div>
      <section v-if="task.ai_instructions||task.ai_confirmed_at" class="detail-section">
       <h3>{{ tr('执行说明') }}</h3>
       <p v-if="task.ai_instructions" class="preserve-text">{{task.ai_instructions}}</p>
       <p v-if="task.ai_confirmed_at" class="muted small">{{nameOf(store.users,task.ai_confirmed_by)}} {{ tr('于') }} {{fmtDate(task.ai_confirmed_at)}} {{ tr('确认') }}</p>
      </section>
      <p v-if="aiRestricted" class="muted small">{{ tr('此任务的原有设置禁止智能体执行。编辑任务内容不会解除限制。') }}</p>
      <div class="detail-actions"><el-button v-if="actions.includes('set_ai_execution')&&!task.stage_stale&&!task.dependency_round_blocked" :disabled="aiRestricted||task.execution_mode==='remote'" @click="openAiConfirmation">{{task.ai_execution_confirmed?tr('修改执行说明'):tr('允许智能体执行')}}</el-button><el-button v-if="actions.includes('set_ai_execution')&&task.ai_execution_confirmed" :disabled="saving" type="warning" plain @click="revokeAiConfirmation">{{ tr('撤销执行授权') }}</el-button></div>
     </details>
    </el-tab-pane><el-tab-pane v-if="!task.recorded_by_self" :label="narrow?tr('附件 {v0}', {v0: files.length}):tr('文件附件 {v0}', {v0: files.length})" name="files"><div class="upload-toolbar" v-if="canWork||canAddInputs"><div class="inline-controls"><el-select filterable v-model="uploadKind" style="width:140px"><el-option v-if="canWork" :label="tr('交付产出')" value="output"/><el-option v-if="canAddInputs&&task.status==='draft'" :label="tr('交付模板')" value="template"/><el-option v-if="canAddInputs" :label="tr('来源材料')" value="source"/></el-select><el-checkbox v-if="canAddInputs&&uploadKind==='source'" v-model="shared">{{ tr('向成员分享') }}</el-checkbox><el-checkbox v-if="canAddInputs" v-model="sensitive">{{ tr('敏感文件') }}</el-checkbox></div><el-button :icon="Upload" type="primary" plain :loading="saving" @click="fileInput?.click()">{{ tr('上传文件') }}</el-button><input ref="fileInput" type="file" accept=".txt,.md,.csv,.json,.docx,.xlsx,.pptx,.pdf,.png,.jpg,.jpeg" hidden @change="upload"/></div><p class="muted small">{{ tr('输入材料按本任务的分享设置展示。模板和产出按任务权限可见，历史版本保留。') }}</p><div v-for="f in files" :key="f.id" class="file-card"><div class="file-kind">{{{source:tr('源'),template:tr('模'),output:tr('果')}[f.kind as string]||tr('文')}}</div><el-image v-if="/\.(png|jpe?g|gif|webp)$/i.test(f.filename||'')" style="width:72px;height:58px;flex-shrink:0" fit="contain" :src="'/api/v1/files/'+f.id+'/download'" :preview-src-list="['/api/v1/files/'+f.id+'/download']" preview-teleported/><div class="file-info"><b>{{f.filename}}</b><span>{{(f.size/1024).toFixed(1)}} KB · {{fmtDate(f.created_at)}}<template v-if="f.kind==='output'"> · {{fileVersionLabel(f.id)}}</template><template v-if="f.sensitive"> {{ tr('· 敏感') }}</template><template v-if="f.kind==='source'"> · {{f.shared?tr('向参与成员分享'):tr('仅任务管理者可读')}}</template></span></div><el-button text type="primary" @click="onlinePreview=f">{{ tr('在线预览') }}</el-button><el-button text @click="fileText(f)">{{ tr('提取文本') }}</el-button><el-button text type="primary" @click="fileDownload(f)">{{ tr('下载') }}</el-button><el-button v-if="manager&&f.kind==='source'" text @click="toggleShare(f)">{{f.shared?tr('收回分享'):tr('分享给成员')}}</el-button></div><el-empty v-if="!files.length" :description="tr('暂无可见附件')" :image-size="65"/></el-tab-pane><el-tab-pane v-if="!task.recorded_by_self" :label="narrow?tr('交付 {v0}', {v0: deliveries.length}):tr('交付历史 {v0}', {v0: deliveries.length})" name="deliveries">
 <p v-if="selectedDelivery&&detailReady&&!targetDelivery" role="alert">{{locale==='en-US'?'Requested delivery unavailable. Check the available versions below.':'指定交付不可用，请核对当前可见版本。'}}</p>
 <div v-for="(delivery,i) in orderedDeliveries" :key="delivery.id" :class="{'selected-delivery':delivery.id===selectedDelivery}">
  <strong v-if="delivery.id===selectedDelivery" :ref="el=>deliveryAnchor=el as HTMLElement"><template v-if="latestDelivery&&delivery.id!==latestDelivery.id">{{locale==='en-US'?'Earlier delivery. Review applies only to the latest version':'正在查看历史交付，验收仅针对最新版本'}} v{{latestDelivery.version}}</template><template v-else>{{locale==='en-US'?'Selected delivery':'当前查看的交付'}}</template></strong>
  <DeliveryEvidence :delivery="delivery" :previous="orderedDeliveries[i+1]" :files="files" @preview="onlinePreview=$event" @download="fileDownload"/>
 </div>
 <el-empty v-if="!deliveries.length&&!deliveryLoadError" :description="tr('尚未送验，交付版本会保留在这里')" :image-size="65"/>
</el-tab-pane><el-tab-pane :label="narrow?tr('活动'):tr('活动记录')" name="events"><el-timeline v-loading="eventsLoading" style="min-height:48px"><el-timeline-item v-for="e in [...events].reverse()" :key="e.id" :timestamp="fmtDate(e.created_at)"><b>{{nameOf(store.users,e.actor_id)}} · {{labels[e.action]||{record_completed:tr('本人补录'),dispatch_development:tr('转开发'),dispatch_operations:tr('转运维'),dispatch_test:tr('派发测试工单'),created:tr('创建任务'),updated:tr('编辑任务'),change_acceptor:tr('更换验收人'),discard_draft:tr('删除草稿'),restore_draft:tr('恢复草稿'),discard_task:tr('删除任务'),restore_task:tr('恢复任务'),uploaded:tr('上传文件'),set_ai_execution:tr('设置AI自主执行')}[e.action as string]||e.action}}</b><p v-if="typeof e.details==='string'||e.details?.reason" class="muted preserve-text">{{typeof e.details==='string'?e.details:e.details.reason}}</p>
        <details v-if="e.details&&typeof e.details==='object'&&Object.keys(e.details).some(k=>k!=='reason')"><summary>{{tr('记录详情')}}</summary><p class="muted preserve-text">{{JSON.stringify(e.details,null,2)}}</p></details></el-timeline-item></el-timeline></el-tab-pane></el-tabs></template><el-empty v-else-if="!loading" :description="tr('任务不存在或无权访问')"/></div></el-drawer>
<RelatedTaskDialog v-if="relatedOpen&&task" :key="task.id" :task="task" @close="relatedOpen=false" @changed="after"/>
<el-dialog v-model="edit" :title="task?.status==='draft'?tr('编辑任务草稿'):tr('编辑任务')" width="min(1000px,96vw)" class="compact-editor-dialog" align-center :close-on-click-modal="false" destroy-on-close><TaskForm v-if="task?.status==='draft'" :initial="task" :busy="saving" @save="saveEdit" @cancel="edit=false"/><TaskContentForm v-else-if="task" :initial="task" :busy="saving" @save="saveEdit" @cancel="edit=false"/></el-dialog>
<el-dialog v-model="aiDialog" :title="task?.ai_execution_confirmed?tr('修改执行说明'):tr('允许智能体执行')" width="min(760px,96vw)" class="compact-editor-dialog" align-center :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" destroy-on-close><el-form label-position="top" :disabled="saving" @submit.prevent="saveAiConfirmation"><strong class="preserve-text">{{task?.number}} {{task?.title}}</strong><p class="muted small">{{ tr('仅授权你的智能体处理这项任务。') }}</p><el-form-item :label="tr('执行说明')"><el-input v-model="aiInstructions" type="textarea" :rows="4" maxlength="20000" show-word-limit :placeholder="tr('写明任务目标、可修改的范围和验证方法')"/></el-form-item><div class="dialog-actions"><el-button v-if="task?.ai_execution_confirmed" :disabled="saving" type="warning" plain @click="revokeAiConfirmation">{{ tr('撤销执行授权') }}</el-button><el-button :disabled="saving" @click="aiDialog=false">{{ tr('取消') }}</el-button><el-button native-type="submit" type="primary" :loading="saving">{{ tr('确认授权') }}</el-button></div></el-form></el-dialog>
<el-dialog v-if="actionName" :key="actionName" :model-value="true" :title="submitting(actionName)?tr('提交成果'):labels[actionName]" :width="submitting(actionName)||actionName==='progress'?'min(560px,94vw)':'min(780px,96vw)'" class="compact-editor-dialog task-action-editor" align-center :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @close="closeAction" destroy-on-close><el-form label-position="top" :disabled="saving" @submit.prevent="execute(actionName,actionData)"><section v-if="['accept','reject','return_accepted','retain_delivery'].includes(actionName)" class="acceptance-evidence"><b>{{ tr('请先核对本次交付') }}</b><p v-if="actionName==='return_accepted'" class="muted small">{{ tr('退回后保留验收历史。任务将恢复执行，未分配的任务回到待开始。请说明修改要求。') }}</p><p v-if="task?.deliverable||task?.acceptance_criteria">{{ tr('完成要求') }}　{{task?.deliverable||task?.acceptance_criteria}}</p>
 <p v-if="task?.acceptance_criteria&&task?.deliverable&&task.acceptance_criteria!==task.deliverable">{{ tr('验收标准') }}　{{task.acceptance_criteria}}</p>
 <DeliveryEvidence v-if="latestDelivery" :delivery="latestDelivery" :previous="orderedDeliveries[1]" :files="files" @preview="onlinePreview=$event" @download="fileDownload"/>
 <el-alert v-else :title="tr('暂无交付版本。若为历史任务，请先核实实际完成内容，再提交验收意见。')" type="warning" :closable="false"/>
 <el-checkbox v-if="actionName==='accept'&&latestDelivery?.attribution?.mode==='proxy'" v-model="actionData.attribution_confirmed">{{tr('已核对本版完成人、参与情况和出处')}}</el-checkbox>
 <template v-if="actionName==='accept'&&task?.has_strict_dependencies">
  <p>{{tr('请逐项核对本轮材料，缺件或版本不一致时请退回补齐。')}}</p>
  <el-checkbox v-model="actionData.round_evidence_confirmed">{{tr('已确认材料齐全且对应本轮成果')}}</el-checkbox>
 </template>
</section>
<p v-if="actionName==='publish'&&task?.has_strict_dependencies">{{tr('发布后按所选前置的验收轮次核验交付。')}}</p>
<p v-if="actionName==='retain_delivery'">{{tr('请核对降权前的交付并填写保留原因')}}</p>
<template v-if="task&&actionName==='resume'">
 <section class="acceptance-evidence">
  <b>{{task.number}} · {{task.title}}</b>
  <p>{{ tr('原计划') }}　{{task.start_date||tr('未设置')}} {{ tr('至') }} {{task.due_date||tr('未设置')}}</p>
  <p v-if="!['todo','in_progress','pending_review'].includes(task.fields?._paused_from)">{{tr('原状态缺失，请确认恢复为待开始并填写新排期')}}</p>
  <p v-else>{{ tr('确认新排期后回到「') }}{{statusLabel(task.fields._paused_from)}}{{ tr('」。暂停期间不计逾期。') }}</p>
 </section>
 <div class="form-grid">
  <el-form-item :label="tr('新的开始日期 *')"><el-date-picker :calendar-project="task?.project_id" v-model="actionData.start_date" type="date" value-format="YYYY-MM-DD" :disabled-date="beforeToday" :clearable="false"/></el-form-item>
  <el-form-item :label="tr('新的结束日期 *')"><el-date-picker :calendar-project="task?.project_id" v-model="actionData.due_date" type="date" value-format="YYYY-MM-DD" :disabled-date="beforeStart" :clearable="false"/></el-form-item>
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
<el-form-item v-if="actionName==='set_execution_mode'" :label="tr('执行方式')"><el-select filterable v-model="actionData.execution_mode"><el-option :label="tr('常规任务')" value="standard"/><el-option :label="tr('需远程人工处理')" value="remote"/></el-select><p class="muted small">{{ tr('远程任务由人通过网页认领和处理，不下发给第三方Agent自主执行。') }}</p></el-form-item><el-form-item v-if="actionName==='set_owners'" :label="tr('任务负责人（可多选）')"><el-select v-model="actionData.owner_ids" multiple filterable><el-option v-for="u in store.users" :key="u.id" :value="u.id" :label="u.name"/></el-select></el-form-item><template v-if="actionName==='progress'"><el-form-item :label="tr('执行进度')"><el-slider v-model="actionData.progress" show-input :min="0" :max="100"/></el-form-item><el-form-item :label="tr('进度说明')"><el-input v-model="actionData.note" type="textarea" :rows="3"/></el-form-item><p v-if="actionData.progress===100&&!actionData.blocked_reason" class="muted small">{{tr('进度已到 100%，提交成果后才能进入验收。')}}</p>
<el-form-item :label="tr('阻塞原因（清空表示解除）')"><el-input v-model="actionData.blocked_reason" type="textarea" :rows="2"/>
<el-button v-if="task?.blocked_reason&&!task.execution_reserved&&!task.dependency_blocked&&task.project_status!=='paused'" type="primary" link :disabled="saving" @click="execute('progress',{...actionData,blocked_reason:'',blocked_until:null})">{{tr('解除阻塞')}}</el-button>
</el-form-item><el-form-item :label="tr('预计解除日期')"><el-date-picker :calendar-project="task?.project_id" v-model="actionData.blocked_until" value-format="YYYY-MM-DD" clearable/></el-form-item></template><template v-if="submitting(actionName)">
 <section v-if="task" class="submit-context">
  <strong>{{task.title}}</strong>
  <p>{{selfReview?tr('提交后，由你核对结果并验收。'):tr('提交后，由{v0}验收。',{v0:reviewerName||acceptor})}}</p>
  <p v-if="!task.assignee_id">{{tr('提交时会同时认领并开始这张任务。')}}</p>
  <p v-if="task.acceptance_criteria||task.deliverable">{{tr('完成要求')}}　{{task.acceptance_criteria||task.deliverable}}</p>
 </section>
 <el-checkbox v-if="task?.record_candidates?.length" :model-value="!!actionData.record_for" @change="setRecording">{{tr('代录他人成果')}}</el-checkbox>
 <template v-if="actionData.record_for">
  <el-form-item :label="tr('实际完成人')"><el-select v-model="actionData.record_for.worker_id" filterable>
   <el-option v-for="id in task?.record_candidates" :key="id" :value="id" :label="nameOf(store.users,id)"/>
  </el-select></el-form-item>
  <el-form-item :label="tr('材料出处')"><el-input v-model="actionData.record_for.source" maxlength="500"/></el-form-item>
  <el-form-item :label="tr('代录原因')"><el-input v-model="actionData.record_for.reason" maxlength="500"/></el-form-item>
  <el-checkbox v-model="actionData.record_for.participated">{{tr('我也参与了实际工作')}}</el-checkbox>
 </template>
 <p v-if="resumed" class="delivery-draft-hint" role="status">{{tr('已带入之前填写的文字，请核对内容和附件。')}}</p>
 <p v-if="next.reason" class="acceptance-copy">{{task?.blocked_reason?tr('受阻'):tr('上版退回')}}　{{next.reason}}</p>
 <el-form-item :label="tr('交付说明 *')">
  <el-input v-model="actionData.summary" type="textarea" :rows="3" maxlength="10000"
   :placeholder="task?.type==='ticket'?tr('请写明处理结论、实际回复和反馈记录'):tr('做完了什么？例如，已核对全部账单，金额与明细一致。')"/>
 </el-form-item>
 <div v-if="deliveryLoadError" role="alert" class="delivery-draft-hint">
  {{tr('交付记录读取失败，未自动选择已有文件。请重试、手动核对文件或上传本版产出。')}}
  <el-button link type="primary" :loading="retryingHistory" @click="retryDeliveryHistory">{{tr('重试读取交付记录')}}</el-button>
 </div>
 <el-form-item v-if="outputFiles.length" :label="task?.require_file?tr('选择本次产出文件 *'):tr('选择本次产出文件')">
  <el-select filterable v-model="actionData.file_ids" multiple :placeholder="tr('选择本次产出文件')">
   <el-option v-for="f in outputFiles" :key="f.id" :label="f.filename+' · '+fileVersionLabel(f.id)" :value="f.id"/>
  </el-select>
 </el-form-item>
 <div class="delivery-upload">
  <el-button :icon="Upload" type="primary" plain :loading="saving" @click="deliveryInput?.click()">{{ tr('上传本版产出') }}</el-button>
  <input ref="deliveryInput" type="file" hidden accept=".txt,.md,.csv,.json,.docx,.xlsx,.pptx,.pdf,.png,.jpg,.jpeg" @change="upload($event,true)"/>
  <span v-if="actionName==='submit_own'&&!task?.assignee_id" class="muted small">{{tr('上传后先存入本人文件区，送验成功才关联这张任务。')}}</span>
  <span v-if="task?.require_file&&!actionData.file_ids?.length" class="muted small">{{tr('送验必须上传产出文件')}}</span>
 </div>
 <details class="optional-evidence" :open="evidenceOpen" @toggle="evidenceOpen=($event.target as HTMLDetailsElement).open">
  <summary>{{tr('补充验证结果、链接或代码（可选）')}}</summary>
  <el-form-item :label="tr('测试与验证证据')"><el-input v-model="actionData.test_evidence" type="textarea" :rows="2" :placeholder="tr('说明测试范围、结果和可复核证据')"/></el-form-item>
 <el-form-item :label="tr('提交或参考链接（每行一个）')"><el-input v-model="actionData.links_text" type="textarea" :rows="2" placeholder="https://…"/></el-form-item>
 <GitHubReferencePicker v-if="task" kind="pull" :project="task.project_id" :task="task.id" :disabled="saving" @apply="attachPull"/>
 </details>
</template>
<template v-if="actionName==='reassign'&&task?.acceptor_blocked">
 <el-form-item :label="tr('新验收人 *')">
  <el-select v-model="actionData.acceptor_id" filterable :placeholder="tr('请选择新验收人')">
   <el-option v-for="u in reviewers" :key="u.id" :value="u.id" :label="u.name"/>
  </el-select>
  <p v-if="!reviewers.length">{{tr('暂无可选验收人，请先核对项目成员和角色')}}</p>
 </el-form-item>
 <el-checkbox v-model="actionData.keepAssignment">{{tr('保留原分工，未分配的任务继续等待认领')}}</el-checkbox>
</template>
<el-form-item v-if="actionName==='reassign'&&(!task?.acceptor_blocked||!actionData.keepAssignment)" :label="tr('新执行人（可多选）*')">
 <TaskExecutorSelect :model-value="actionData.assignee_ids" :primary-id="actionData.needsPrimary?'':actionData.assignee_ids?.[0]"
  :users="assignmentUsers" :task="task||{}" @update:model-value="updateAssignees"/>
</el-form-item><template v-if="actionName==='reschedule'"><el-form-item :label="tr('新的截止时间')"><el-date-picker :calendar-project="task?.project_id" v-model="actionData.due_date" value-format="YYYY-MM-DD"/></el-form-item></template><el-form-item v-if="['retain_delivery','return_accepted','reject','reassign','reschedule','cancel','accept','pause'].includes(actionName)" :label="actionName==='accept'?tr('验收意见'):actionName==='cancel'?tr('终止原因 *'):actionName==='pause'?tr('暂停原因 *'):['reject','return_accepted'].includes(actionName)?tr('退回原因 *'):tr('操作原因 *')"><el-input v-model="actionData.reason" type="textarea" :rows="3" :placeholder="['reject','return_accepted'].includes(actionName)?tr('请说明未满足的标准及需要修改的内容'):tr('记录本次操作的原因与依据')"/></el-form-item><template v-if="actionName==='record_test'"><el-form-item :label="tr('实际测试时间')"><el-date-picker :calendar-project="task?.project_id" v-model="actionData.actual_test_at" type="datetime" value-format="YYYY-MM-DDTHH:mm:ssZ"/></el-form-item><el-form-item :label="tr('测试结果 / 说明 *')"><el-input v-model="actionData.note" type="textarea" :rows="3" :placeholder="tr('说明测试范围、结果和可复核证据')"/></el-form-item></template><el-form-item v-if="actionName==='release'" :label="tr('实际上线时间')"><el-date-picker :calendar-project="task?.project_id" v-model="actionData.actual_release_at" type="datetime" value-format="YYYY-MM-DDTHH:mm:ssZ"/></el-form-item>
<p v-if="hasDeliveryText&&!resumed" class="delivery-draft-hint">{{tr('关闭后只在当前页面保留文字，刷新或退出后清除。')}}</p>
<div class="dialog-actions detail-form-actions">
 <el-button v-if="hasDeliveryText" link :disabled="saving" @click="discardText">{{tr('放弃填写')}}</el-button>
 <el-button :disabled="saving" @click="closeAction">{{hasDeliveryText?tr('稍后继续'):tr('取消')}}</el-button>
 <el-button v-if="canContinueProgress" :loading="saving" @click="execute('progress',actionData)">{{tr('仅保存进度')}}</el-button>
 <el-button v-if="canContinueProgress" type="primary" native-type="button" :loading="saving" @click="execute('progress',actionData,true)">{{tr('保存并填写交付')}}</el-button>
 <el-button v-else native-type="submit" :disabled="(submitting(actionName)&&task?.require_file&&!actionData.file_ids?.length)||(actionName==='accept'&&latestDelivery?.attribution?.mode==='proxy'&&!actionData.attribution_confirmed)||(actionName==='accept'&&task?.has_strict_dependencies&&!actionData.round_evidence_confirmed)" :type="['cancel','return_accepted'].includes(actionName)?'danger':'primary'" :loading="saving">{{submitting(actionName)?submitLabel:labels[actionName]}}</el-button></div></el-form></el-dialog>
<FilePreview :file="onlinePreview" @close="onlinePreview=null"/><el-dialog :model-value="!!preview" :title="preview?.filename" width="760px" @close="preview=null"><el-tag>{{preview?.parse_status||tr('解析结果')}}</el-tag><pre class="file-preview">{{preview?.text||tr('文件没有可提取文本，请下载原件或人工补充。')}}</pre><div v-for="(e,i) in preview?.evidence||[]" :key="i" class="evidence">{{typeof e==='string'?e:JSON.stringify(e)}}</div></el-dialog>
</template>

<style scoped>
.submit-context{line-height:1.55;margin:0 0 15px;overflow-wrap:anywhere}
.submit-context strong{font-weight:600;font-size:15px}
.submit-context p,.delivery-draft-hint{font-size:13px;color:#536a64;margin:5px 0;line-height:1.55}
.optional-evidence{border-top:1px solid var(--line);padding:10px 0;min-width:0}
.optional-evidence summary{cursor:pointer;color:var(--accent);font-size:14px;line-height:1.5}
.optional-evidence[open] summary{margin-bottom:12px}
.detail-form-actions{gap:8px;flex-wrap:wrap}
.detail-form-actions .el-button+.el-button{margin-left:0}
.detail-form-actions .el-button.is-link{margin-right:auto}
.brief>div:only-child{grid-column:1/-1}
.delivery-upload{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:0 0 12px}
.demo-task-nav{display:flex;align-items:center;gap:12px;flex-wrap:wrap;background:#edf8f4;border:1px solid #9ac9ba;border-radius:10px;padding:10px 14px;margin:0 0 14px}.demo-task-nav a{text-decoration:underline;color:#075c47}
.selected-delivery{border-left:3px solid var(--accent);padding-left:12px}.selected-delivery strong{scroll-margin-top:80px;color:var(--accent)}
.detail-wrap{overflow-wrap:anywhere}
.detail-top{margin-bottom:8px}
.detail-top .task-number{font-size:13px;letter-spacing:0;color:#53665e;font-family:inherit;font-variant-numeric:tabular-nums}
.el-dropdown-menu__item.danger-action{color:#ad382c}
.detail-title,.detail-actions,.input-row{flex-wrap:wrap;gap:8px;color:#50675f;font-size:12px}
.detail-heading{margin:7px 0 12px;font-size:21px}
.task-receipt{margin-inline-start:12px;color:#4a725f;font-size:12px}
.prerequisites{font-size:13px;max-height:186px;overflow:auto;margin:8px 0 12px}
.prerequisites h3{font-size:13px;color:#50675f;margin:0 0 2px}
.prerequisites button{font:inherit;background:none;display:flex;justify-content:space-between;align-items:baseline;gap:12px;color:#12634d;cursor:pointer;width:100%;text-align:start;padding:7px 0;border:0}
.prerequisites button span:first-child{overflow-wrap:anywhere}
.prerequisites button span:last-child{white-space:nowrap}
.prerequisites button:hover span:first-child{text-decoration:underline}
.prerequisites p{color:#785014;line-height:1.6;margin:4px 0 0}
.other-work{display:flex;align-items:baseline;justify-content:space-between;gap:10px;padding:10px 0;border-block:1px solid var(--line-color);color:#486259;font-size:13px}
.other-work span{overflow-wrap:anywhere}
.other-work button{border:0;background:none;white-space:nowrap;font:inherit;padding:4px;color:#12634d;cursor:pointer}
.other-work button:hover{text-decoration:underline}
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
 .detail-top{position:sticky;top:0;z-index:4;min-height:42px;background:#fff;margin-bottom:8px;border-bottom:1px solid #e1e9e5}
 .detail-top .task-number{white-space:nowrap;overflow-x:auto;font-size:12px}
 .detail-top>div:last-child{display:flex;flex:none;gap:2px}
 .detail-top .el-button{margin:0;padding:7px 6px;min-height:38px;font-size:13px}
 .detail-actions{gap:6px}
 .detail-actions .el-button{padding:7px 9px;min-height:38px;font-size:13px}
 .detail-wrap :deep(.el-tabs__item){padding-inline:9px;font-size:13px}
 :lang(en) .detail-wrap :deep(.el-tabs__item){padding-inline:5px;font-size:12px}
 :lang(en) .detail-actions .el-button{height:auto;white-space:normal;line-height:1.4}
 .file-card .file-info{flex:1 1 160px;min-width:0}
 .detail-heading{font-size:18px}
 .detail-wrap{padding:12px}
}

.acceptance-evidence{padding:10px;border:1px solid var(--el-border-color);border-radius:6px;margin-bottom:10px;background:var(--el-fill-color-light)}.acceptance-evidence p{margin:7px 0;line-height:1.65}.acceptance-copy{white-space:pre-wrap;overflow-wrap:anywhere}.acceptance-files{display:flex;gap:6px;flex-wrap:wrap}
</style>
