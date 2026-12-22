<script setup lang="ts">
import { t as tr,locale } from '../i18n'

import {sortedTableRows,type SortChange,type TableOrder} from '../composables/tableSort'
import {changeTaskRecycle} from '../composables/taskRecycle'
import {riskOrder} from '../workbench'
import {today,businessDate,completionDate,weekStartDate} from '../domain'
import {calendarDay} from '../workCalendar'
import {shiftDay} from '../personal'
import {Filter} from '@element-plus/icons-vue'
const expandActions=ref(false),allColumns=ref(false),showFilters=ref(false)

import {computed,nextTick,onMounted,ref,watch} from 'vue';import {useRoute,useRouter} from 'vue-router';import {ElMessage,ElMessageBox} from 'element-plus';import {Search,Download,Plus,Refresh} from '@element-plus/icons-vue';import {api,query,download} from '../api/client';import {useWorkspace} from '../stores/workspace';import {editableTaskPatch,sortTasks,type Row,types,statuses,statusLabel,nameOf,isOverdue,canCreateTasks,fmtDate} from '../domain';import StatusBadge from './StatusBadge.vue';import TaskForm from './TaskForm.vue';import TaskDetail from './TaskDetail.vue'
import TestTicketButton from './TestTicketButton.vue'
import TaskSecondaryActions from './TaskSecondaryActions.vue'
import PriorityBadge from './PriorityBadge.vue'
import {uploadDraftAttachments,exceedsAttachmentLimit,type PendingAttachment} from '../composables/useDraftAttachments'
import {useKeywordPagination} from '../composables/useKeywordFilter'
import {clampPage} from '../domain'
const props=defineProps<{mine?:boolean;createKey:number}>(),store=useWorkspace(),route=useRoute(),router=useRouter(),rows=ref<Row[]>([]),loading=ref(true),saving=ref(false),dialog=ref(false),selection=ref<Row[]>([]),selected=ref(''),selectedEdit=ref(false),selectedAction=ref(''),filters=ref({status:'',type:'',q:'',team_id:'',assignee_id:''}),page=ref(1),pageSize=ref(20),unassigned=ref(false)
const emit=defineEmits<{createHandled:[]}>()
const recycleOpen=ref(false),recycled=ref<Row[]>([]),recycleLoading=ref(false),recycleSelection=ref<Row[]>([]),batchBusy=ref(false)
const {keyword:recycleKeyword,filteredRows:filteredRecycled,page:recyclePage,pageSize:recycleSize,pagedRows:recycleRows,tableSort:recycleSort,onSortChange:sortRecycled}=useKeywordPagination(recycled,row=>[row.number,row.title,nameOf(store.projects,row.project_id),nameOf(store.users,row.assignee_id)])
const viewer=computed(()=>store.user?.role==='viewer')
const canManageRecycle=computed(()=>viewer.value||store.user?.role==='admin'||store.projects.some(project=>project.manager_ids?.includes(store.user?.id)||project.members?.some((member:Row)=>member.user_id===store.user?.id&&member.role==='manager')))
function canRecycle(row:Row,action:string){return row.status===(action==='discard'?'draft':'cancelled')&&row.allowed_actions?.includes(action==='discard'?'discard_draft':'restore_draft')&&Number.isInteger(row.version)}
const canDiscard=computed(()=>selection.value.length>0&&selection.value.length<=100&&selection.value.every(row=>canRecycle(row,'discard')))
const canRestore=computed(()=>recycleSelection.value.length>0&&recycleSelection.value.length<=100&&recycleSelection.value.every(row=>canRecycle(row,'restore')))
function canPublish(row:Row){return !row.staged&&row.status==='draft'&&row.allowed_actions?.includes('publish')&&typeof row.id==='string'&&!!row.id.trim()&&Number.isInteger(row.version)&&row.version>0}
const canPublishSelection=computed(()=>selection.value.length>0&&selection.value.length<=100&&selection.value.every(canPublish)&&new Set(selection.value.map(row=>row.id)).size===selection.value.length)
async function publishSelection(){
 if(batchBusy.value||!canPublishSelection.value)return
 const captured=selection.value.map(row=>({id:row.id,expected_version:row.version}));batchBusy.value=true
 try{
  try{await ElMessageBox.confirm(tr('确认发布所选 {v0} 条草稿？发布后将进入待开始并通知相关成员。', {v0: captured.length}),tr('批量发布任务'),{confirmButtonText:tr('确认发布'),cancelButtonText:tr('取消'),type:'warning'})}catch{return}
  await api('/tasks/batch-publish','POST',{tasks:captured});selection.value=[];ElMessage.success(tr('已发布 {v0} 条任务', {v0: captured.length}));await load(false)
 }catch(error){const status=(error as {status?:number}).status;const rejected=typeof status==='number'&&[400,401,403,404,409,422].includes(status);ElMessage.error((rejected?tr('本次批量发布已取消，修改已回滚。请刷新后重试：'):tr('发布结果尚未确认，请先刷新任务列表核对状态，再进行操作：'))+(error as Error).message)}finally{batchBusy.value=false}
}
let recycleRequest=0
async function loadRecycled(){const request=++recycleRequest;recycleLoading.value=true;recycled.value=[];recycleSelection.value=[];try{const result=await api('/tasks/recycled-drafts'+query({include_published:true,project_id:store.projectId,customer_id:store.customerId}));if(request===recycleRequest)recycled.value=result}catch(error){if(request===recycleRequest)ElMessage.error((error as Error).message)}finally{if(request===recycleRequest)recycleLoading.value=false}}
async function openRecycled(){recycleOpen.value=true;await loadRecycled()}
watch(()=>[store.projectId,store.customerId],()=>{if(recycleOpen.value)loadRecycled()})
watch(filteredRecycled,current=>{const ids=new Set(current.map(row=>row.id));recycleSelection.value=recycleSelection.value.filter(row=>ids.has(row.id))},{flush:'sync'})
async function batchDrafts(action:'discard'|'restore',items:Row[]){
 if(batchBusy.value||!items.length||items.length>100||!items.every(row=>canRecycle(row,action)))return
 const captured=items.map(row=>({id:row.id,expected_version:row.version}));batchBusy.value=true
 if(action==='discard'){try{await ElMessageBox.confirm(tr('将所选 {v0} 份未发布草稿移入任务回收站？附件保留，之后可以恢复。', {v0: captured.length}),tr('删除所选草稿'),{confirmButtonText:tr('移入回收站'),cancelButtonText:tr('取消'),type:'warning'})}catch{batchBusy.value=false;return}}
 try{await api('/tasks/batch-drafts','POST',{action,tasks:captured});if(action==='discard')store.forgetTasks(captured.map(item=>item.id));selection.value=[];recycleSelection.value=[];ElMessage.success(action==='discard'?tr('草稿已移入回收站，可恢复'):tr('草稿已恢复到任务列表'));await Promise.all([load(false),...(recycleOpen.value?[loadRecycled()]:[])])}catch(error){selection.value=[];recycleSelection.value=[];ElMessage.error((error as Error).message);await Promise.all([load(false),...(recycleOpen.value?[loadRecycled()]:[])])}finally{batchBusy.value=false}
}
const sortField=ref('risk'),sortDirection=ref('desc'),quickFilter=ref('all'),taskScope=ref('all'),mineView=ref('pending')
const dateFields=computed(()=>({
 due_date:tr('截止日期'),created_at:tr('创建时间'),updated_at:tr('最近更新'),
 latest_delivery_at:tr('最近送验时间'),completed_at:tr('实际完成时间')
}))
const dateField=ref<keyof typeof dateFields.value>('due_date')
const dateStart=ref(''),dateEnd=ref('')
const dateSummary=computed(()=>{
 const from=dateStart.value,to=dateEnd.value
 if(!from&&!to)return ''
 const range=from===to?from:(from||'…')+' – '+(to||'…')
 return dateFields.value[dateField.value]+' '+range
})
function taskDay(row:Row){
 const field=dateField.value
 return field==='completed_at'?completionDate(row):businessDate(row[field])
}
function inDateRange(row:Row){
 if(!dateSummary.value)return true
 const day=taskDay(row)
 return !!day&&(!dateStart.value||day>=dateStart.value)&&(!dateEnd.value||day<=dateEnd.value)
}
const afterEnd=(date:Date)=>!!dateEnd.value&&calendarDay(date)>dateEnd.value
const beforeStart=(date:Date)=>!!dateStart.value&&calendarDay(date)<dateStart.value
function clearDates(){dateStart.value=dateEnd.value=''}
function applyDates(period:'today'|'week'|'month',day=today()){
 if(period==='month'){
  const end=new Date(day+'T12:00:00Z')
  end.setUTCMonth(end.getUTCMonth()+1,0)
  dateStart.value=day.slice(0,7)+'-01'
  dateEnd.value=end.toISOString().slice(0,10)
 }else{
  dateStart.value=period==='week'?weekStartDate(day):day
  dateEnd.value=period==='week'?shiftDay(dateStart.value,6):day
 }
}
watch([dateStart,dateEnd,dateField],()=>{page.value=1})
function isExecuting(row:Row){return row.assignee_id===store.user?.id||row.collaborator_ids?.includes(store.user?.id)}
function isCollaborating(row:Row){return row.assignee_id!==store.user?.id&&!!row.collaborator_ids?.includes(store.user?.id)}
function isReviewTask(row:Row){return row.status==='pending_review'&&(row.acceptor_id===store.user?.id||row.owner_ids?.includes(store.user?.id))}
function relationLabel(row:Row){if(isReviewTask(row))return tr('待我验收');if(isCollaborating(row))return tr('共同执行');if(row.assignee_id===store.user?.id)return tr('我执行');if(row.owner_ids?.includes(store.user?.id))return tr('我负责');if(row.acceptor_id===store.user?.id)return tr('我验收');if(row.created_by===store.user?.id)return tr('我提出');return props.mine&&mineView.value!=='pending'?tr('历史参与'):''}
function setTaskScope(value:string){if(!['all','related'].includes(value))return;taskScope.value=value;page.value=1;quickFilter.value='all'}
function setMineView(value:string){
 if(!['pending','all','completed'].includes(value))return
 mineView.value=value
 if(value==='completed'){
  if(!dateSummary.value)dateField.value='completed_at'
  filters.value.status='accepted'
 }else{
  if(value==='pending'&&dateField.value==='completed_at')dateField.value='due_date'
  if(filters.value.status==='accepted'||(value==='pending'&&['paused','cancelled','draft'].includes(filters.value.status)))filters.value.status=''
 }
 page.value=1
 quickFilter.value='all'
}
function matchesQuick(row:Row,key:string){
 if(key==='execution')return isExecuting(row)
 if(key==='review')return isReviewTask(row)
 if(key==='overdue'||key==='blocked')return ['todo','in_progress','pending_review'].includes(row.status)&&
  (key==='overdue'?isOverdue(row):!!row.blocked_reason)
 if(key==='ai_unconfirmed')return !row.ai_execution_confirmed&&canConfirmAi(row)
 return key==='all'||row.status===key
}
const filterBaseRows=computed(()=>rows.value.filter(row=>{
 const f=filters.value,needle=f.q.trim().toLocaleLowerCase()
 return inDateRange(row)&&(!unassigned.value||(row.status==='todo'&&!row.assignee_id))&&(!store.projectId||row.project_id===store.projectId)&&(!store.customerId||row.customer_id===store.customerId)&&(!f.status||row.status===f.status)&&(!f.type||row.type===f.type)&&(!f.team_id||row.owner_team_id===f.team_id)&&(!f.assignee_id||row.assignee_id===f.assignee_id||row.collaborator_ids?.includes(f.assignee_id))&&(!needle||[row.title,row.number].some(value=>String(value||'').toLocaleLowerCase().includes(needle)))
}))
const quickOptions=computed(()=>{
 const groups=[
  {key:'all',label:tr('全部')},{key:'execution',label:tr('我执行')},{key:'review',label:tr('待我验收')},
  {key:'todo',label:tr('待开始')},{key:'in_progress',label:tr('进行中')},
  {key:'overdue',label:tr('逾期未完成')},{key:'blocked',label:tr('受阻')},
  {key:'ai_unconfirmed',label:tr('AI未确认')}
 ]
 const base=filterBaseRows.value
 return groups.flatMap(({key,label})=>{
  const selected=quickFilter.value===key
  if(key==='ai_unconfirmed'&&!showFilters.value&&!selected)return []
  const count=key==='all'?base.length:base.filter(row=>matchesQuick(row,key)).length
  if(!selected&&key!=='all'&&(!count||(['execution','ai_unconfirmed'].includes(key)&&count===base.length)))return []
  return [{key,label,count}]
 })
})
const activeCriteria=computed(()=>{
 const {status,type,team_id,assignee_id}=filters.value
 return [status&&!(props.mine&&mineView.value==='completed')&&statusLabel(status),
  type&&types[type],team_id&&nameOf(store.teams,team_id),assignee_id&&nameOf(store.users,assignee_id),
  unassigned.value&&tr('待认领'),dateSummary.value].filter(Boolean)
})
const hasFilters=computed(()=>!!(activeCriteria.value.length||filters.value.q.trim()||quickFilter.value!=='all'||
 sortField.value!=='risk'||(!props.mine&&taskScope.value==='related')))
const showAiColumn=computed(()=>allColumns.value||pagedRows.value.some(row=>row.ai_execution_confirmed))
const taskTable=ref<{sort:(field:string,order:TableOrder['order'])=>void;clearSort:()=>void}>()
const taskOrder=computed<TableOrder|undefined>(()=>sortField.value==='risk'?undefined:{
 prop:sortField.value,order:sortDirection.value==='asc'?'ascending':'descending'
})
function sortTaskColumn({prop,order}:SortChange){
 sortField.value=prop&&order?prop:'risk'
 sortDirection.value=order==='ascending'?'asc':'desc'
 page.value=1
}
watch(taskOrder,order=>{
 // 表头和搜索栏共用排序，清空后回到风险优先。
 if(order)taskTable.value?.sort(order.prop,order.order)
 else taskTable.value?.clearSort()
},{flush:'post'})
const filteredRows=computed(()=>{
 const rows=filterBaseRows.value.filter(row=>matchesQuick(row,quickFilter.value))
 if(sortField.value==='risk'){
   const day=today()
   return riskOrder(sortTasks(rows,'due_date','desc'),day)
 }
 return sortedTableRows(rows,taskOrder.value,{completed_at:row=>row.accepted_at||row.completed_at})
})
watch(()=>filters.value.q,()=>{
 page.value=1
 // 服务端可能只返回上次关键词的结果。只恢复一次完整候选集，后续输入在本地匹配。
 if(lastSearch&&lastSearch!==filters.value.q.trim())void load(true,'')
})
function mobileSelect(row:Row,checked:boolean){
 selection.value=selection.value.filter(item=>item.id!==row.id)
 if(checked)selection.value.push(row)
}

function setQuickFilter(value:string){quickFilter.value=value;page.value=1}
async function resetTaskFilters(){
 const request=loadRequest,restoreSearch=!!lastSearch
 sortField.value='risk'
 clearDates()
 dateField.value=mineView.value==='completed'?'completed_at':'due_date'
 quickFilter.value='all'
 taskScope.value='all'
 unassigned.value=false
 lastSearch=''
 Object.assign(filters.value,{status:mineView.value==='completed'?'accepted':'',type:'',q:'',team_id:'',assignee_id:''})
 page.value=1
 // 状态、团队等变化由统一查询处理。仅在服务端已按关键词缩小结果时才需要补查。
 await nextTick()
 if(restoreSearch&&request===loadRequest)await load()
}
const progressTask=ref<Row|null>(null),progressForm=ref({progress:0,note:'',blocked_reason:''}),progressBusy=ref(false),rowBusy=ref('')
let progressRequest=0
function openProgress(row:Row){if(!row.allowed_actions?.includes('progress'))return;progressRequest++;progressBusy.value=false;progressTask.value={...row};progressForm.value={progress:row.progress||0,note:'',blocked_reason:row.blocked_reason||''}}
function closeProgress(){progressRequest++;progressTask.value=null;progressBusy.value=false}
async function saveProgress(){const task=progressTask.value;if(!task||progressBusy.value||!task.allowed_actions?.includes('progress'))return;const value=Number(progressForm.value.progress);if(!Number.isFinite(value)||value<0||value>100){ElMessage.warning(tr('进度须为0到100'));return}const request=++progressRequest,scope=[store.projectId,store.customerId,props.mine];progressBusy.value=true;try{await api('/tasks/'+task.id+'/progress','POST',{expected_version:task.version,progress:value,note:progressForm.value.note,blocked_reason:progressForm.value.blocked_reason});if(request!==progressRequest||progressTask.value?.id!==task.id)return;closeProgress();ElMessage.success(tr('任务进度已更新'));if(scope[0]===store.projectId&&scope[1]===store.customerId&&scope[2]===props.mine)await load(false)}catch(error){if(request===progressRequest)ElMessage.error((error as Error).message)}finally{if(request===progressRequest)progressBusy.value=false}}
async function performRowAction(row:Row,name:string){if(rowBusy.value||!['claim','start'].includes(name)||!row.allowed_actions?.includes(name))return;rowBusy.value=row.id;const scope=[store.projectId,store.customerId,props.mine];try{await api('/tasks/'+row.id+'/'+name,'POST',{expected_version:row.version});if(scope[0]===store.projectId&&scope[1]===store.customerId&&scope[2]===props.mine){ElMessage.success(name==='claim'?tr('已认领任务'):tr('已开始执行'));await load(false)}}catch(error){ElMessage.error((error as Error).message)}finally{rowBusy.value=''}}
function primaryRowAction(row:Row){
 if(row.status==='pending_review'&&!row.allowed_actions?.some((name:string)=>['accept','reject'].includes(name)))return 'deliveries'
 if(row.blocked_reason&&row.status==='in_progress')return ''
 return ['resume','accept','claim','start','submit'].find(name=>row.allowed_actions?.includes(name))||''}
const rowActionLabels:Record<string,string>={get deliveries(){return tr('查看交付')},get discard_draft(){return tr('删除草稿')},get discard_task(){return tr('删除任务')},get resume(){return tr('继续任务')},get pause(){return tr('暂停任务')},get cancel(){return tr('终止任务')},get accept(){return tr('验收')},get return_accepted(){return tr('验收后退回')},get reject(){return tr('退回')},get claim(){return tr('认领')},get start(){return tr('开始')},get submit(){return tr('送验')},get publish(){return tr('发布')},get set_ai_execution(){return tr('AI 确认')},get reschedule(){return tr('调整截止')},get reassign(){return tr('改派')},get set_owners(){return tr('负责人')}}
function testingAction(row:Row){return !!(row.test_dispatched||row.allowed_actions?.includes('dispatch_test'))}
function directActionCount(row:Row){
 return Number(testingAction(row))+Number(!!primaryRowAction(row))+Number(!!row.allowed_actions?.includes('edit'))+Number(!!row.allowed_actions?.includes('progress'))
}
function moreRowActions(row:Row){
 return [...(row.blocked_reason?['submit']:[]),'reject','return_accepted','publish','set_ai_execution','reschedule','reassign','set_owners','pause','cancel','discard_draft','discard_task']
  .filter(name=>name==='set_ai_execution'?canConfirmAi(row):row.allowed_actions?.includes(name))
}
function actionLabel(row:Row,name:string){
 return name==='set_ai_execution'&&row.ai_execution_confirmed?tr('修改 AI'):rowActionLabels[name]
}
function actionType(name:string){
 if(['cancel','discard_draft','discard_task'].includes(name))return 'danger'
 if(name==='pause'||name==='reject'||name==='return_accepted')return 'warning'
 return 'primary'
}
function canConfirmAi(row:Row){
 return !!row.allowed_actions?.includes('set_ai_execution') && row.execution_mode!=='remote'
  && row.project_status!=='paused' && !['remote_requires_human','execution_disabled','project_paused'].includes(row.agent_execution_reason)
}
function openTaskAction(row:Row,name:string){
 if(name==='set_ai_execution'&&!canConfirmAi(row))return
 if(!row.allowed_actions?.includes(name))return;selectedEdit.value=false;selectedAction.value=name;selected.value=row.id;if(!props.mine)router.push('/tasks/'+row.id)}
async function changeRecycledTask(row:Row,action:'discard_task'|'restore_task'){
 if(batchBusy.value||!row.allowed_actions?.includes(action)||!Number.isInteger(row.version))return
 batchBusy.value=true
 try{
  if(!await changeTaskRecycle(row,action))return
  if(action==='discard_task')store.forgetTasks([row.id])
  await Promise.all([load(false),...(recycleOpen.value?[loadRecycled()]:[])])
 }catch(error){
  ElMessage.error((error as Error).message)
  await Promise.all([load(false),...(recycleOpen.value?[loadRecycled()]:[])])
 }finally{batchBusy.value=false}
}
function rowAction(row:Row,name:string){
 if(name==='deliveries'){open(row);selectedAction.value='deliveries';return}
 if(name==='discard_draft')return batchDrafts('discard',[row])
 if(name==='discard_task'||name==='restore_task')return changeRecycledTask(row,name)
 if(['claim','start'].includes(name))return performRowAction(row,name)
 openTaskAction(row,name)
}
watch(sortField,()=>{sortDirection.value='desc';page.value=1},{flush:'sync'});watch(sortDirection,()=>page.value=1)
watch(filteredRows,current=>{const ids=new Set(current.map(row=>row.id));selection.value=selection.value.filter(row=>ids.has(row.id))},{flush:'sync'})
const pagedRows=computed(()=>filteredRows.value.slice((page.value-1)*pageSize.value,page.value*pageSize.value))
let loadRequest=0,lastSearch=''
const loadFailed=ref(false)
async function load(reset=true,search=filters.value.q.trim()){
 const request=++loadRequest
 loading.value=true
 loadFailed.value=false
 lastSearch=search
 try{
  if(reset)page.value=1
  const result=await api('/tasks'+query({...filters.value,q:search,customer_id:store.customerId,project_id:store.projectId,
   mine:props.mine?true:undefined,mine_history:props.mine&&mineView.value!=='pending'?true:undefined,
   task_scope:!props.mine&&taskScope.value==='related'?'related':undefined}))
  if(request===loadRequest){
   rows.value=result
   page.value=clampPage(page.value,filteredRows.value.length,pageSize.value)
  }
 }catch(e){
  if(request===loadRequest){
   loadFailed.value=true
   ElMessage.error((e as Error).message)
  }
 }finally{if(request===loadRequest)loading.value=false}
}
const emptyState=computed(()=>{
 if(loadFailed.value)return {description:tr('任务加载失败'),action:{label:tr('重新加载'),icon:Refresh,run:()=>load()}}
 if(activeCriteria.value.length||filters.value.q.trim()||quickFilter.value!=='all'||(!props.mine&&taskScope.value==='related')){
  return {description:tr('没有符合筛选条件的任务'),action:{label:tr('清空筛选'),icon:Filter,run:resetTaskFilters}}
 }
 if(store.projectId||store.customerId){
  const scope=store.projectId&&store.customerId?tr('项目和客户'):store.projectId?tr('项目'):tr('客户')
  return {description:tr('当前{scope}范围内没有任务',{scope}),action:{
   label:tr('清空{scope}筛选',{scope}),icon:Filter,run:()=>{store.projectId='';store.customerId=''}
  }}
 }
 if(!store.projects.length&&!rows.value.length)return {description:tr('请联系项目负责人加入项目，加入后刷新页面。'),action:null}
 if(props.mine&&mineView.value==='completed')return {description:tr('暂无已完成任务'),action:null}
 if(props.mine)return mineView.value==='pending'
  ?{description:tr('暂无待处理任务'),action:{label:tr('查看全部记录'),icon:Search,run:()=>setMineView('all')}}
  :{description:tr('暂无参与记录'),action:null}
 return {description:tr('暂无任务'),action:canCreateTasks(store.user,store.projects)
  ?{label:tr('创建第一项任务'),icon:Plus,run:openNewDraft}:null}
})
const savedDraft=ref<Row|null>(null),lastDraftPayload=ref<Row>({})
function resetDraft(){savedDraft.value=null;lastDraftPayload.value={}}
function openNewDraft(){if(saving.value)return;resetDraft();dialog.value=true}
async function cancelDraft(){if(saving.value)return;const kept=savedDraft.value;dialog.value=false;resetDraft();if(kept){ElMessage.info(tr('草稿和已上传附件已保留，可在任务列表或详情继续维护'));await load(false)}}
function beforeCloseDraft(done:()=>void){if(saving.value)return;void cancelDraft();done()}
async function save(data:Row,attachments:PendingAttachment[]=[]){
 if(saving.value)return
 if(attachments.length>20||attachments.some(item=>exceedsAttachmentLimit(item.file)||!item.file.size)){ElMessage.warning(tr('每个任务最多20个非空附件，除 DOCX、XLSX、PPTX 和 PDF 外单文件不能超过20 MiB'));return}
 saving.value=true
 try{
  if(!savedDraft.value){savedDraft.value=await api('/tasks','POST',data);lastDraftPayload.value=JSON.parse(JSON.stringify(data))}
  else{
   let current=await api('/tasks/'+savedDraft.value.id)
   if(current.status!=='draft')throw new Error(tr('该草稿已进入其他状态，请在任务详情继续维护'))
   const changes=editableTaskPatch(lastDraftPayload.value,data)
   if(Object.hasOwn(changes,'execution_mode')){current=await api('/tasks/'+current.id+'/set_execution_mode','POST',{execution_mode:changes.execution_mode,expected_version:current.version});delete changes.execution_mode}
   if(Object.keys(changes).length)current=await api('/tasks/'+current.id,'PATCH',{...changes,expected_version:current.version})
   savedDraft.value=current;lastDraftPayload.value=JSON.parse(JSON.stringify(data))
  }
  store.rememberTask(savedDraft.value!)
  const result=await uploadDraftAttachments(savedDraft.value!.id,attachments)
  if(result.failed){ElMessage.warning(tr('草稿已保存，{v0}个附件尚未上传成功；可重试失败项，成功附件不会重复上传', {v0: result.failed}));await load(false);return}
  const ident=savedDraft.value!.id;dialog.value=false;resetDraft();ElMessage.success(tr('草稿已保存，发布后通知执行人'));await load(!props.mine);selected.value=ident
  if(!props.mine)await router.push('/tasks/'+ident)
 }catch(error){ElMessage.error((error as Error).message);if(savedDraft.value)await load(false)}finally{saving.value=false}
}
async function exportRows(format:string){if(!filteredRows.value.length){ElMessage.info(tr('当前列表没有可导出的任务'));return}try{await download('/exports'+query({format,customer_id:store.customerId,project_id:store.projectId,team_id:filters.value.team_id,status:filters.value.status,type:filters.value.type,mine:props.mine||undefined,mine_history:props.mine&&mineView.value!=='pending'?true:undefined,task_scope:!props.mine&&taskScope.value==='related'?'related':undefined,q:filters.value.q,task_ids:(selection.value.length?selection.value:filteredRows.value).map(x=>x.id).join(',')}),tr('任务列表.{v0}', {v0: format}))}catch(e){ElMessage.error((e as Error).message)}}
watch(()=>props.createKey,key=>{if(key){openNewDraft();emit('createHandled')}},{immediate:true});watch(()=>[props.mine,store.projectId,store.customerId,filters.value.status,filters.value.type,filters.value.team_id,filters.value.assignee_id,taskScope.value,mineView.value],()=>load());watch(()=>route.params.id,id=>{
 const next=String(id||'')
 if(next!==selected.value){selectedAction.value='';selectedEdit.value=false}
 selected.value=next
},{immediate:true});onMounted(()=>load())
watch(()=>[store.projectId,store.customerId,props.mine],()=>{rows.value=[];selection.value=[];closeProgress();quickFilter.value='all'});watch(()=>filters.value.status,value=>{
 quickFilter.value='all'
 if(value!=='todo')unassigned.value=false
 if(props.mine&&((mineView.value==='completed'&&value!=='accepted')||
    (mineView.value==='pending'&&['paused','cancelled','draft','accepted'].includes(value))))mineView.value='all'
},{flush:'sync'});watch(unassigned,()=>page.value=1);watch(pageSize,()=>page.value=1)
function open(row:Row){selectedEdit.value=false;selectedAction.value='';selected.value=row.id;if(!props.mine)router.push('/tasks/'+row.id)}
function openEdit(row:Row){if(!row.allowed_actions?.includes('edit'))return;selectedAction.value='';selectedEdit.value=true;selected.value=row.id;if(!props.mine)router.push('/tasks/'+row.id)}
function close(navigating=false){selectedEdit.value=false;selectedAction.value='';selected.value='';if(route.params.id&&!navigating)router.push('/tasks')}
</script>
<template>
<div class="panel tasks-panel">
  <div v-if="store.projects.length||rows.length||hasFilters" class="task-tools">
   <div class="search-line" role="search">
    <div class="task-scope-controls">
     <el-radio-group v-if="!mine" :model-value="taskScope" size="small" :aria-label="tr('任务归属范围')" @change="(value:any)=>setTaskScope(String(value))"><el-radio-button value="all">{{ tr('全部任务') }}</el-radio-button><el-radio-button value="related">{{ tr('我的相关任务') }}</el-radio-button></el-radio-group>
    <el-radio-group v-else :model-value="mineView" size="small" :aria-label="tr('我的任务记录范围')" @change="(value:any)=>setMineView(String(value))"><el-radio-button value="pending">{{ tr('待处理') }}</el-radio-button><el-radio-button value="all">{{ tr('全部记录') }}</el-radio-button><el-radio-button value="completed">{{ tr('已完成') }}</el-radio-button></el-radio-group>
    </div>
    <el-input v-model="filters.q" :prefix-icon="Search" :placeholder="tr('搜索标题或编号')" clearable :aria-label="tr('搜索标题或编号')" @keyup.enter="load()"/>
    <div class="search-actions">
     <el-button :icon="Filter" aria-controls="task-filters" :aria-expanded="showFilters" @click="showFilters=!showFilters">
       {{tr('筛选与排序')}}
     </el-button>
     <el-button :icon="Refresh" circle :title="tr('刷新任务')" :aria-label="tr('刷新任务')" @click="load()"/><el-dropdown v-if="filteredRows.length" @command="exportRows"><el-button :icon="Download">{{selection.length?tr('导出 {v0} 项', {v0: selection.length}):tr('导出')}}</el-button><template #dropdown><el-dropdown-menu><el-dropdown-item command="xlsx">{{ tr('Excel 明细') }}</el-dropdown-item><el-dropdown-item command="docx">{{ tr('Word 汇报') }}</el-dropdown-item></el-dropdown-menu></template></el-dropdown>
    </div>
   </div>
   <div v-if="showFilters" id="task-filters" class="search-line criteria">
    <div class="date-criteria" role="group" :aria-label="tr('日期范围')">
     <el-select v-model="dateField" :aria-label="tr('时间字段')" @change="dateField==='completed_at'&&mine&&mineView==='pending'&&setMineView('completed')">
      <el-option v-for="(label,key) in dateFields" :key="key" :value="key" :label="label"/>
     </el-select>
     <div class="date-range">
      <el-date-picker v-model="dateStart" value-format="YYYY-MM-DD" :disabled-date="afterEnd"
        :placeholder="tr('开始日期')" :aria-label="tr('开始日期')"/>
      <span>–</span>
      <el-date-picker v-model="dateEnd" value-format="YYYY-MM-DD" :disabled-date="beforeStart"
        :placeholder="tr('结束日期')" :aria-label="tr('结束日期')"/>
     </div>
     <div class="date-shortcuts">
      <el-button text @click="applyDates('today')">{{tr('今天')}}</el-button>
      <el-button text @click="applyDates('week')">{{tr('本周')}}</el-button>
      <el-button text @click="applyDates('month')">{{tr('本月')}}</el-button>
      <el-button v-if="dateSummary" text type="primary" @click="clearDates">{{tr('清空日期')}}</el-button>
     </div>
    </div>
    <el-select v-if="!mine||mineView!=='completed'" filterable :aria-label="tr('任务状态')" v-model="filters.status" :placeholder="mine&&mineView==='pending'?tr('待处理任务'):tr('全部状态')" clearable><el-option v-for="(label,value) in statuses" :key="value" :label="label" :value="value"/></el-select>
    <el-select filterable :aria-label="tr('全部类型')" v-model="filters.type" :placeholder="tr('全部类型')" clearable><el-option v-for="(label,value) in types" :key="value" :label="label" :value="value"/></el-select>
    <el-select filterable :aria-label="tr('全部团队')" v-model="filters.team_id" :placeholder="tr('全部团队')" clearable><el-option v-for="t in store.teams" :key="t.id" :label="t.name" :value="t.id"/></el-select>
    <el-select v-model="filters.assignee_id" filterable clearable :placeholder="tr('全部执行人')" :aria-label="tr('执行人筛选')"><el-option v-for="user in store.users" :key="user.id" :label="user.name" :value="user.id"/></el-select>
    <el-select filterable v-model="sortField" :aria-label="tr('任务排序字段')"><el-option :label="tr('风险优先')" value="risk"/><el-option :label="tr('按截止时间')" value="due_date"/><el-option :label="tr('按创建时间')" value="created_at"/><el-option :label="tr('按实际完成时间')" value="completed_at"/></el-select>
    <el-select v-if="sortField!=='risk'" filterable v-model="sortDirection" :aria-label="tr('任务排序方向')"><el-option :label="sortField==='created_at'?tr('旧任务在前'):tr('较早在前')" value="asc"/><el-option :label="sortField==='created_at'?tr('新任务在前'):tr('较晚在前')" value="desc"/></el-select>
    <el-checkbox v-if="!mine" v-model="unassigned">{{ tr('待认领') }}</el-checkbox>
    <el-checkbox v-model="expandActions" class="display-columns">{{tr('显示全部操作')}}</el-checkbox>
    <el-checkbox v-model="allColumns" class="display-columns">{{tr('显示全部列')}}</el-checkbox>
    <el-button v-if="canManageRecycle" size="small" @click="openRecycled">{{tr('任务回收站')}}</el-button>
   </div>
   <div v-else-if="activeCriteria.length" class="criteria-summary">{{activeCriteria.join(' · ')}}</div>
   <div v-if="selection.length" class="task-batch">
    <span>{{ tr('已选') }} {{selection.length}} {{ tr('项') }}</span>
    <el-button v-if="canPublishSelection" type="primary" :disabled="batchBusy" :loading="batchBusy" :title="tr('仅可发布已选中且本人有发布权限的任务草稿，一次最多100条')" @click="publishSelection">{{ tr('发布所选草稿') }}</el-button><el-button v-if="canDiscard" :title="tr('只支持本人有管理权限的未发布草稿，正式任务请使用终止操作')" type="danger" plain :disabled="batchBusy" :loading="batchBusy" @click="batchDrafts('discard',selection)">{{ tr('删除所选草稿') }}</el-button>
   </div>
  </div>
  <div v-if="rows.length" class="task-quick-filters chips" role="group" :aria-label="tr('任务快捷筛选')">
   <el-button v-for="item in quickOptions" :key="item.key" size="small" :type="quickFilter===item.key?'primary':'default'"
    :aria-pressed="quickFilter===item.key" @click="setQuickFilter(item.key)">{{item.label}} {{item.count}}</el-button>
   <el-button v-if="filteredRows.length&&hasFilters" size="small" text @click="resetTaskFilters">{{tr('清除筛选')}}</el-button>
  </div>
<template v-if="pagedRows.length">
<div v-loading="loading" class="mobile-tasks">
 <article v-for="row in pagedRows" :key="row.id">
  <div class="mobile-heading">
   <el-checkbox :aria-label="tr('选择')+row.title" :model-value="selection.some(item=>item.id===row.id)" @change="(value:unknown)=>mobileSelect(row,!!value)"/>
   <button @click="open(row)">{{row.title}}</button>
   <StatusBadge :status="row.status"/>
  </div>
  <p class="mobile-meta">
   <PriorityBadge :priority="row.priority"/>
   <span>{{row.project_name||nameOf(store.projects,row.project_id)}} · {{types[row.type]}} · {{nameOf(store.users,row.assignee_id)}}</span>
  </p>
  <p v-if="row.blocked_reason||row.returned_for_changes" class="overdue">{{row.returned_for_changes?tr('退回待改 '):''}}{{row.blocked_reason?tr('受阻 · ')+row.blocked_reason:''}}</p>
  <div class="mobile-actions">
   <span v-if="dateSummary&&dateField!=='due_date'">{{dateFields[dateField]}} {{taskDay(row)}}</span>
   <span v-else-if="!dateSummary&&row.status==='accepted'&&(row.accepted_at||row.completed_at)">{{tr('实际完成时间')}} {{completionDate(row)}}</span>
   <span v-else :class="{overdue:isOverdue(row)}">{{isOverdue(row)?tr('逾期 '):row.due_date?tr('截止')+' ':''}}{{row.due_date||tr('未设期限')}}</span>
   <span v-if="row.ai_execution_confirmed">{{ tr('AI 已确认') }}</span>
   <el-button text @click="open(row)">{{ tr('详情') }}</el-button>
  </div>
  <div class="task-row-actions" role="group" :aria-label="row.title+tr('的操作')" @click.stop>
   <TestTicketButton v-if="testingAction(row)" :key="'test-'+row.id" compact :task="row" :disabled="!!rowBusy||batchBusy" @changed="load(false)" @open="(id:string)=>open({id})"/>
   <el-button v-if="primaryRowAction(row)" text type="primary" :loading="rowBusy===row.id" :disabled="!!rowBusy" @click.stop="rowAction(row,primaryRowAction(row))">{{rowActionLabels[primaryRowAction(row)]}}</el-button>
   <el-button v-if="row.allowed_actions?.includes('progress')" text type="primary" @click.stop="openTaskAction(row,'progress')">{{ tr('进度') }}</el-button>
   <el-button v-if="row.allowed_actions?.includes('edit')" text type="primary" @click.stop="openEdit(row)">{{ tr('编辑') }}</el-button>
   <TaskSecondaryActions :key="row.id" :actions="moreRowActions(row)" :label="name=>actionLabel(row,name)"
    :direct-count="directActionCount(row)" :expanded="expandActions" :tone="actionType" @select="name=>rowAction(row,name)"/>
  </div>
 </article>
</div>
<el-table ref="taskTable" :default-sort="taskOrder" @sort-change="sortTaskColumn" :data="pagedRows" height="100%" v-loading="loading" @selection-change="(value:Row[])=>selection=value.filter(row=>filteredRows.some(current=>current.id===row.id))" @row-click="open" class="clickable-table desktop-tasks" row-key="id">
<el-table-column type="selection" width="45"/>
<el-table-column :label="tr('任务 / 项目')" min-width="268">
 <template #default="{row}">
  <div class="task-identity">
   <b :title="row.title">{{row.title}}</b>
   <small>{{row.number}} · {{row.project_name||nameOf(store.projects,row.project_id)}} · {{types[row.type]}}
    <span v-if="!allColumns&&row.customer_name"> · {{row.customer_name}}</span>
    <span v-if="(mine||taskScope==='related')&&relationLabel(row)"> · {{relationLabel(row)}}</span>
    <span v-if="dateSummary&&dateField!=='due_date'&&(!allColumns||!['created_at','completed_at'].includes(dateField))"> · {{dateFields[dateField]}} {{taskDay(row)}}</span>
    <span v-else-if="!allColumns&&!dateSummary&&mineView==='completed'&&(row.accepted_at||row.completed_at)"> · {{tr('实际完成时间')}} {{completionDate(row)}}</span>
    <strong v-if="row.returned_for_changes"> {{ tr('· 退回待改') }}</strong>
    <strong v-if="row.blocked_reason"> {{ tr('· 受阻') }}</strong>
   </small>
  </div>
 </template>
</el-table-column>
<el-table-column :label="tr('状态')" :width="locale==='en-US'?136:88">
<template #default="{row}">
<StatusBadge :status="row.status"/>
<small v-if="!allColumns&&row.status==='in_progress'" class="row-progress">{{row.progress||0}}%</small>
<el-tag v-if="row.execution_mode==='remote'" type="warning" size="small" effect="plain">{{ tr('远程人工') }}</el-tag>
</template>
</el-table-column>
<el-table-column :label="tr('截止时间')" prop="due_date" sortable="custom" width="130">
<template #default="{row}">
<span :class="{'overdue':isOverdue(row)}">{{row.due_date||tr('未设置')}}{{isOverdue(row)?tr(' · 逾期'):''}}</span>
</template>
</el-table-column>
<el-table-column :label="tr('执行人')" :width="locale==='en-US'?140:102">
<template #default="{row}">
<span class="person-cell">
<span class="person-dot">{{nameOf(store.users,row.assignee_id).slice(0,1)}}</span>{{[...new Set([row.assignee_id,...(row.collaborator_ids||[])].filter(Boolean))].map(id=>nameOf(store.users,id)).join('、')||tr('未分配')}}</span>
</template>
</el-table-column>
<el-table-column :label="tr('优先级')" :width="locale==='en-US'?108:84">
<template #default="{row}">
<PriorityBadge :priority="row.priority"/>
</template>
</el-table-column>
<el-table-column v-if="allColumns" :label="tr('客户')" min-width="84">
<template #default="{row}">{{row.customer_name||'—'}}</template>
</el-table-column>
<el-table-column v-if="allColumns" :label="tr('类型')" :width="locale==='en-US'?120:74">
<template #default="{row}">{{types[row.type]||row.type}}</template>
</el-table-column>
<el-table-column v-if="allColumns" :label="tr('任务负责人')" min-width="90">
<template #default="{row}">{{(row.owner_names||row.owner_ids?.map((id:string)=>nameOf(store.users,id))||[]).join("、")||tr('未设置')}}</template>
</el-table-column>
<el-table-column v-if="allColumns" :label="tr('创建时间')" prop="created_at" sortable="custom" width="160">
<template #default="{row}">{{fmtDate(row.created_at)}}</template>
</el-table-column>
<el-table-column v-if="allColumns" :label="tr('实际完成时间')" prop="completed_at" sortable="custom" width="155">
<template #default="{row}">{{fmtDate(row.accepted_at||row.completed_at)}}<span v-if="row.completed_at&&!row.accepted_at" class="muted small"> {{ tr('· 历史完成') }}</span>
</template>
</el-table-column>
<el-table-column v-if="allColumns" :label="tr('进度')" width="108">
<template #default="{row}">
<el-progress :percentage="row.progress||0" :stroke-width="5" color="#2f7d68"/>
</template>
</el-table-column>
<el-table-column v-if="showAiColumn" :label="tr('AI自主执行')" :width="locale==='en-US'?124:90">
<template #default="{row}">
<el-tag v-if="row.ai_execution_confirmed||allColumns" :type="row.ai_execution_confirmed?'success':'info'" size="small" effect="plain">{{row.ai_execution_confirmed?tr('已确认'):tr('未确认')}}</el-tag>
</template>
</el-table-column>
<el-table-column :label="tr('操作')" :width="locale==='en-US'?282:217" fixed="right">
<template #default="{row}">
<div class="task-row-actions" role="group" :aria-label="row.title+tr('的操作')" @click.stop>
<TestTicketButton v-if="testingAction(row)" :key="'test-'+row.id" compact :task="row" :disabled="!!rowBusy||batchBusy" @changed="load(false)" @open="(id:string)=>open({id})"/>
   <el-button v-if="primaryRowAction(row)" text type="primary" :loading="rowBusy===row.id" :disabled="!!rowBusy" @click.stop="rowAction(row,primaryRowAction(row))">{{rowActionLabels[primaryRowAction(row)]}}</el-button>
<el-popover v-if="row.allowed_actions?.includes('progress')" :visible="progressTask?.id===row.id" trigger="click" placement="left" :width="310">
<template #reference>
<el-button text type="primary" @click.stop="openProgress(row)">{{ tr('进度') }}</el-button>
</template>
<div class="task-inline-progress" @click.stop>
<b>{{row.number||tr('任务')}} {{ tr('· 更新进度') }}</b>
<el-input-number v-model="progressForm.progress" :disabled="progressBusy" :min="0" :max="100" :step="5" :aria-label="tr('行内任务进度')"/>
<el-input v-model="progressForm.note" :disabled="progressBusy" type="textarea" :rows="2" :placeholder="tr('补充本次做了什么、下一步安排')" :aria-label="tr('行内进度说明')"/>
<el-input v-model="progressForm.blocked_reason" :disabled="progressBusy" :placeholder="tr('阻塞原因，清空表示解除')" :aria-label="tr('行内阻塞原因')"/>
<div class="dialog-actions">
<el-button size="small" :disabled="progressBusy" @click="closeProgress">{{ tr('取消') }}</el-button>
<el-button size="small" type="primary" :loading="progressBusy" @click="saveProgress">{{ tr('保存进度') }}</el-button>
</div>
</div>
</el-popover>
<el-button v-if="row.allowed_actions?.includes('edit')" text type="primary" @click.stop="openEdit(row)">{{ tr('编辑') }}</el-button>
<TaskSecondaryActions :key="row.id" :actions="moreRowActions(row)" :label="name=>actionLabel(row,name)"
    :direct-count="directActionCount(row)" :expanded="expandActions" :tone="actionType" @select="name=>rowAction(row,name)"/>
<span v-if="!testingAction(row)&&!primaryRowAction(row)&&!row.allowed_actions?.includes('edit')&&!row.allowed_actions?.includes('progress')&&!moreRowActions(row).length" class="muted">—</span>
</div>
</template>
</el-table-column>
</el-table>
<div class="table-footer">
<el-pagination v-model:current-page="page" v-model:page-size="pageSize" :total="filteredRows.length" :page-sizes="[10,20,50,100]" :layout="filteredRows.length>10?'total, sizes, prev, pager, next, jumper':'total'" size="small"/>
</div>
</template>
<div v-else v-loading="loading" class="task-list-empty" role="status" :aria-busy="loading">
 <el-empty v-if="!loading" :description="emptyState.description" :image-size="85">
  <el-button v-if="emptyState.action" type="primary" :icon="emptyState.action.icon"
   @click="emptyState.action?.run()">{{emptyState.action.label}}</el-button>
 </el-empty>
</div>
</div>
<el-dialog v-model="dialog" :title="tr('新建任务')" :width="store.projects.length||savedDraft ? 'min(1000px,96vw)' : 'min(420px,94vw)'" class="compact-editor-dialog" align-center :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" :before-close="beforeCloseDraft" destroy-on-close>
<TaskForm :busy="saving" :saved-draft-id="savedDraft?.id" @save="save" @cancel="cancelDraft"/>
</el-dialog>
<el-dialog v-model="recycleOpen" :title="tr('任务回收站')" width="min(980px,96vw)" align-center destroy-on-close>
<el-alert :title="viewer?tr('这里只显示你创建并删除的任务。恢复后回到删除前的状态。'):tr('可以恢复所管理项目的已删除任务和草稿。已终止任务仍保留在任务列表。')" type="info" :closable="false"/>
<div class="toolbar">
<el-input v-model="recycleKeyword" clearable :placeholder="tr('搜索编号、标题、项目或执行人')" :aria-label="tr('搜索已删除任务')" style="width:300px"/>
<el-button type="primary" :disabled="!canRestore||batchBusy||recycleLoading" :loading="batchBusy" @click="batchDrafts('restore',recycleSelection)">{{ tr('恢复所选草稿') }}</el-button>
</div>
<el-table :default-sort="recycleSort" @sort-change="sortRecycled" :data="recycleRows" v-loading="recycleLoading" max-height="420" row-key="id" @selection-change="(items:Row[])=>recycleSelection=items.filter(row=>filteredRecycled.some(item=>item.id===row.id))" :empty-text="tr('没有匹配的已删除草稿')">
<el-table-column type="selection" width="45" :selectable="(row:Row)=>canRecycle(row,'restore')"/>
<el-table-column :label="tr('任务')" min-width="240">
<template #default="{row}">
<span class="task-number">{{row.number}}</span>{{row.title}}</template>
</el-table-column>
<el-table-column :label="tr('项目')" min-width="120">
<template #default="{row}">{{nameOf(store.projects,row.project_id)}}</template>
</el-table-column>
<el-table-column :label="tr('执行人')" width="110">
<template #default="{row}">{{nameOf(store.users,row.assignee_id)}}</template>
</el-table-column>
<el-table-column :label="tr('删除前状态')" width="115">
<template #default="{row}">{{statusLabel(row.fields?._discarded_task||'draft')}}</template>
</el-table-column>
<el-table-column :label="tr('删除时间')" prop="updated_at" sortable="custom" width="170">
<template #default="{row}">{{fmtDate(row.updated_at)}}</template>
</el-table-column>
<el-table-column :label="tr('操作')" width="80">
<template #default="{row}">
<el-button text :disabled="batchBusy" @click="row.allowed_actions?.includes('restore_task')?rowAction(row,'restore_task'):batchDrafts('restore',[row])">{{ tr('恢复') }}</el-button>
</template>
</el-table-column>
</el-table>
<el-pagination v-model:current-page="recyclePage" v-model:page-size="recycleSize" :total="filteredRecycled.length" :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next"/>
</el-dialog>
<TaskDetail v-if="selected" :key="selected" :id="selected" :initial-edit="selectedEdit" :initial-action="selectedAction" @close="close" @changed="load(false)" @related="(id:string)=>open({id})"/>
</template>

<style scoped>
.task-quick-filters{gap:5px;padding-top:0;flex-wrap:wrap}.task-quick-filters .el-button+.el-button{margin-left:0}.task-inline-progress{display:flex;flex-direction:column;gap:8px}.task-inline-progress .el-input-number{width:100%}.task-inline-progress .dialog-actions{padding-top:4px;margin-top:0}
</style>

<style scoped>
.task-tools{padding:9px 12px 3px;display:grid;gap:6px;flex:none}
.search-line,.task-batch,.mobile-heading,.mobile-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.search-actions{display:flex;gap:8px;margin-left:auto}
.search-line>.el-input{flex:2 1 165px;min-width:165px}
.search-line>.el-select{flex:1 1 100px;min-width:100px}
.search-line>.el-checkbox{margin:0}
.search-line :deep(.el-select__wrapper){padding:4px 8px;gap:4px}
.task-scope-controls{display:flex;align-items:center;min-width:0}
.criteria{background:#f7faf8;padding:8px 10px;border-radius:5px}
.date-criteria,.date-range,.date-shortcuts{display:flex;align-items:center;gap:6px}
.date-criteria{flex:1 0 100%;flex-wrap:wrap;min-width:0}
.date-criteria>.el-select{width:148px}
.date-range :deep(.el-date-editor.el-input){width:152px;min-width:0}
.date-range :deep(.el-input__wrapper){padding:1px 7px}
.date-range :deep(.el-input__inner){font-size:13px}
.date-shortcuts .el-button{margin:0;padding:5px 8px}
@media(max-width:690px){
 .date-criteria>.el-select{flex:1;min-width:109px}
 .date-range{order:1;flex-basis:100%}
 .date-range :deep(.el-date-editor.el-input){flex:1;width:0}
 .date-shortcuts{gap:0}
 .date-shortcuts .el-button{font-size:12px;padding:4px 5px}
}
.criteria-summary{font-size:13px;color:var(--muted);overflow-wrap:anywhere}
.task-batch{font-size:13px;color:#22634f}
.tasks-panel .el-button+.el-button{margin-left:0}
.tasks-panel .chips{display:flex;align-items:center;gap:6px;padding:5px 12px 9px;flex:none}
.tasks-panel .chips .el-button{border-radius:3px;padding:5px 9px;background:transparent;border-color:transparent;color:#47625a;height:29px;min-height:29px}
.tasks-panel .chips .el-button:hover{background:#e5f2eb}
.tasks-panel .chips .el-button--primary{background:#e7f1ec;color:#105b46;border-color:transparent;font-weight:600}
.task-identity{white-space:normal;display:grid;gap:3px;padding:4px 0}
.task-identity b{font-size:14px;font-weight:500;color:#1e302a;overflow-wrap:anywhere;line-height:1.55;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.task-identity small{font-size:12px;color:#63736d;overflow-wrap:anywhere}
.task-identity strong,.overdue{color:#af3d30;white-space:nowrap}
.row-progress{display:block;padding-left:12px;font-size:11px;color:#5a7069;font-variant-numeric:tabular-nums}
.display-columns{margin-right:7px}
.display-columns :deep(.el-checkbox__label){font-size:12px;color:var(--text-muted)}
.task-row-actions :deep(.el-button.is-text){margin-left:0}
.tasks-panel{margin-bottom:0}
.tasks-panel>.desktop-tasks{flex:1 1 0;min-width:0;min-height:0}
.task-list-empty{display:flex;flex:1 1 0;min-height:0;overflow-y:auto;overflow-x:hidden;border-top:1px solid #ebf0ed}
.task-list-empty .el-empty{margin:auto;padding:16px 8px}
.tasks-panel>.table-footer{margin-top:auto;flex:none;padding:0 12px 0 16px;border-top:1px solid #e5eee8;font-size:12px;min-height:48px}
.tasks-panel .table-footer :deep(.el-pagination){padding:6px 0;max-width:100%;flex-wrap:wrap;row-gap:4px}
.task-row-actions{display:flex;align-items:center;flex-wrap:wrap;gap:2px 9px;min-width:0;cursor:default}
.task-row-actions .el-button.is-text{margin:0;padding:2px;min-height:24px;height:24px;font-size:12px;box-shadow:none}
:lang(en) .task-row-actions .el-button.is-text{height:auto;white-space:normal;line-height:1.25;overflow-wrap:anywhere}
:lang(en) .task-row-actions .el-button.is-text :deep(span){white-space:normal}
.task-row-actions .el-button--warning{color:#905710}
.task-row-actions .el-button--danger{color:#b43731}
.mobile-tasks{display:none}
@media(max-width:850px){
 .tasks-panel .display-columns,.tasks-panel>.desktop-tasks,.tasks-panel>.table-footer>span,.tasks-panel .task-scope-controls>span{display:none}
 .task-scope-controls{order:1;flex-basis:100%}
 .tasks-panel .chips{padding:4px 10px}
 .tasks-panel .chips{flex-wrap:nowrap;max-width:100%;overflow-x:auto;scrollbar-width:thin;min-height:44px}
 .task-tools{padding:10px 10px 3px;gap:6px;max-height:44%;overflow:auto}
 .task-tools .search-line{gap:6px}
 .search-line>.el-input{order:-1;flex:1 1 112px;min-width:0}
 .search-actions>.el-button,.search-actions .el-dropdown>.el-button{padding-inline:8px}
 .search-actions{order:-1;gap:6px}
 .search-line>.el-select{flex:0 0 calc(50% - 3px);min-width:0}
 .search-line>.task-scope-controls :deep(.el-radio-group){flex-wrap:wrap}
 .search-line>.task-scope-controls :deep(.el-radio-button__inner){padding:6px 9px}
 .task-batch{font-size:11px;gap:3px}
 .task-batch .el-button{font-size:11px;padding:4px}
 .mobile-tasks{display:block;min-height:0;flex:1 1 0;overflow:auto}
 .mobile-tasks article{padding:10px 12px;border-top:1px solid #e7eee8}
 .mobile-heading{display:grid;grid-template-columns:16px 1fr auto}
 .mobile-heading button{border:0;background:none;text-align:left;padding:0;font:600 14px/1.55 inherit;font-size:14px;font-weight:600;color:#1a352e;overflow-wrap:anywhere}
 .mobile-tasks p,.mobile-actions{margin:2px 0 4px 24px;line-height:1.6;color:#5c7469;font-size:12px;overflow-wrap:anywhere}
 .mobile-tasks p.overdue{color:#ae4b36}
 .mobile-meta{display:flex;align-items:center;gap:7px}
 .mobile-actions{gap:4px}
 .mobile-actions>span:first-child{margin-right:auto}
 .mobile-actions .el-button{padding:4px 6px}
 .mobile-tasks .task-row-actions:empty{display:none}
 .mobile-tasks .task-row-actions{gap:3px 15px;margin:1px 0 0 24px}
 .mobile-tasks .task-row-actions .el-button.is-text{height:36px;font-size:13px}
 .tasks-panel>.table-footer{padding:0 7px;max-width:100%;min-height:44px}
 .table-footer :deep(.el-pagination__jump),.table-footer :deep(.el-pagination__sizes){display:none}
}
</style>
