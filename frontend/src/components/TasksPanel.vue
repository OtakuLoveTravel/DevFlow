<script setup lang="ts">
import { t as tr,locale } from '../i18n'

import {sortedTableRows,type SortChange,type TableOrder} from '../composables/tableSort'
import {changeTaskRecycle} from '../composables/taskRecycle'
import {riskOrder,blocked,reviews,personalGroup,nextPersonalItem,waitReason,claimChangeNotice,canPrepareDelivery} from '../workbench'
import {newRequestId} from '../browserCrypto'
import {today,businessDate,completionDate,weekStartDate} from '../domain'
import {calendarDay} from '../workCalendar'
import {shiftDay} from '../personal'
import {reviewTarget} from '../planList'
import {useTaskMenu} from '../composables/useTaskMenu'
import {useNarrowScreen} from '../composables/useNarrowScreen'
import ProjectScopeFields from './ProjectScopeFields.vue'
import {Filter,MoreFilled,Close,ArrowDown} from '@element-plus/icons-vue'
const expandActions=ref(false),allColumns=ref(false),showFilters=ref(false)

import {computed,nextTick,onMounted,ref,watch} from 'vue';import {useRoute,useRouter} from 'vue-router';import {ElMessage,ElMessageBox} from 'element-plus';import {Search,Download,Plus,Refresh} from '@element-plus/icons-vue';import {api,query,download} from '../api/client';import {useWorkspace} from '../stores/workspace';import {editableTaskPatch,sortTasks,type Row,types,statuses,statusLabel,nameOf,isOverdue,canCreateTasks,fmtDate} from '../domain';import StatusBadge from './StatusBadge.vue';import TaskForm from './TaskForm.vue';import TaskDetail from './TaskDetail.vue'
import TestTicketButton from './TestTicketButton.vue'
import PersonalTaskEntry from './PersonalTaskEntry.vue'
import {personalSetup} from '../personal'
import TaskSecondaryActions from './TaskSecondaryActions.vue'
import PriorityBadge from './PriorityBadge.vue'
import {uploadDraftAttachments,exceedsAttachmentLimit,type PendingAttachment} from '../composables/useDraftAttachments'
import {useKeywordPagination} from '../composables/useKeywordFilter'
import {blockedDraft,clampPage,pausedDraft} from '../domain'
const props=defineProps<{mine?:boolean;createKey:number}>(),store=useWorkspace(),route=useRoute(),router=useRouter(),rows=ref<Row[]>([]),loading=ref(true),saving=ref(false),dialog=ref(false),selection=ref<Row[]>([]),selected=ref(''),selectedEdit=ref(false),selectedAction=ref(''),filters=ref({status:'',type:'',q:'',team_id:'',assignee_id:''}),page=ref(1),pageSize=ref(20),unassigned=ref(false)
const emit=defineEmits<{createHandled:[]}>()
const recycleOpen=ref(false),recycled=ref<Row[]>([]),recycleLoading=ref(false),recycleSelection=ref<Row[]>([]),batchBusy=ref(false)
const {keyword:recycleKeyword,filteredRows:filteredRecycled,page:recyclePage,pageSize:recycleSize,pagedRows:recycleRows,tableSort:recycleSort,onSortChange:sortRecycled}=useKeywordPagination(recycled,row=>[row.number,row.title,nameOf(store.projects,row.project_id),nameOf(store.users,row.assignee_id)])
const narrow=useNarrowScreen()
const shortEnglish=computed(()=>narrow.value&&locale.value==='en-US')
const compactLabels:Record<string,string>={
 ready:'Ready',review:'Review',claimable:'Claim',execution:'Mine',in_progress:'Active',ai_unconfirmed:'Delegate'
}
const {menu:listMenu,visibility:toggleListMenu}=useTaskMenu()
const {menu:filterMenu,visibility:toggleFilterMenu}=useTaskMenu()
const scopeSummary=computed(()=>[
 store.projectId&&store.projectOptions.find(p=>p.id===store.projectId)?.name,
 store.customerId&&store.customerOptions.find(c=>c.id===store.customerId)?.name,
].filter(Boolean).join(' · '))
function clearScope(){
 store.projectId=''
 store.customerId=''
}
const viewer=computed(()=>store.user?.role==='viewer')
const canManageRecycle=computed(()=>viewer.value||store.user?.role==='admin'||store.projects.some(project=>project.manager_ids?.includes(store.user?.id)||project.members?.some((member:Row)=>member.user_id===store.user?.id&&member.role==='manager')))
function canRecycle(row:Row,action:string){return row.status===(action==='discard'?'draft':'cancelled')&&row.allowed_actions?.includes(action==='discard'?'discard_draft':'restore_draft')&&Number.isInteger(row.version)}
const canDiscard=computed(()=>listReady.value&&selection.value.length>0&&selection.value.length<=100&&selection.value.every(row=>canRecycle(row,'discard')))
const canRestore=computed(()=>recycleSelection.value.length>0&&recycleSelection.value.length<=100&&recycleSelection.value.every(row=>canRecycle(row,'restore')))
function canPublish(row:Row){return !row.staged&&row.status==='draft'&&!blockedDraft(row)&&row.allowed_actions?.includes('publish')&&typeof row.id==='string'&&!!row.id.trim()&&Number.isInteger(row.version)&&row.version>0}
const pausedSelection=computed(()=>selection.value.filter(pausedDraft))
const needsPrimarySelection=computed(()=>selection.value.filter(row=>row.status==='draft'&&row.assignment_blocked))
const publishableSelection=computed(()=>selection.value.filter(canPublish))
function selectPublishable(){
 if(batchBusy.value||!listReady.value||!selection.value.some(blockedDraft)||!publishableSelection.value.length)return
 const remaining=publishableSelection.value
 // 桌面表格自行维护勾选，移动端直接绑定 selection。
 for(const row of selection.value)if(!canPublish(row))taskTable.value?.toggleRowSelection(row,false)
 selection.value=remaining
}
const canPublishSelection=computed(()=>listReady.value&&selection.value.length>0&&selection.value.length<=100&&selection.value.every(canPublish)&&new Set(selection.value.map(row=>row.id)).size===selection.value.length)
async function publishSelection(){
 if(batchBusy.value||!canPublishSelection.value)return
 const request=loadRequest
 const captured=selection.value.map(row=>({id:row.id,expected_version:row.version}));batchBusy.value=true
 try{
  try{await ElMessageBox.confirm(tr('确认发布所选 {v0} 条草稿？发布后将进入待开始并通知相关成员。', {v0: captured.length}),tr('批量发布任务'),{confirmButtonText:tr('确认发布'),cancelButtonText:tr('取消'),type:'warning'})}catch{return}
  if(!stillInList(request,captured))return
  await api('/tasks/batch-publish','POST',{tasks:captured});selection.value=[];ElMessage.success(tr('已发布 {v0} 条任务', {v0: captured.length}));await load(false)
 }catch(error){const status=(error as {status?:number}).status;const rejected=typeof status==='number'&&[400,401,403,404,409,422].includes(status);ElMessage.error((rejected?tr('本次批量发布已取消，修改已回滚。请刷新后重试：'):tr('发布结果尚未确认，请先刷新任务列表核对状态，再进行操作：'))+(error as Error).message)}finally{batchBusy.value=false}
}
let recycleRequest=0
async function loadRecycled(){const request=++recycleRequest;recycleLoading.value=true;recycled.value=[];recycleSelection.value=[];try{const result=await api('/tasks/recycled-drafts'+query({include_published:true,project_id:store.projectId,customer_id:store.customerId}));if(request===recycleRequest)recycled.value=result}catch(error){if(request===recycleRequest)ElMessage.error((error as Error).message)}finally{if(request===recycleRequest)recycleLoading.value=false}}
async function openRecycled(){recycleOpen.value=true;await loadRecycled()}
watch(()=>[store.projectId,store.customerId],()=>{if(recycleOpen.value)loadRecycled()})
watch(filteredRecycled,current=>{const ids=new Set(current.map(row=>row.id));recycleSelection.value=recycleSelection.value.filter(row=>ids.has(row.id))},{flush:'sync'})
async function batchDrafts(action:'discard'|'restore',items:Row[]){
 if(action==='discard'&&!listReady.value)return
 if(batchBusy.value||!items.length||items.length>100||!items.every(row=>canRecycle(row,action)))return
 const request=loadRequest
 const captured=items.map(row=>({id:row.id,expected_version:row.version}));batchBusy.value=true
 if(action==='discard'){try{await ElMessageBox.confirm(tr('将所选 {v0} 份未发布草稿移入任务回收站？附件保留，之后可以恢复。', {v0: captured.length}),tr('删除所选草稿'),{confirmButtonText:tr('移入回收站'),cancelButtonText:tr('取消'),type:'warning'})}catch{batchBusy.value=false;return}}
 if(action==='discard'&&!stillInList(request,captured)){batchBusy.value=false;return}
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
function isReviewTask(row:Row){return row.status==='pending_review'&&!blocked(row)&&row.project_status!=='paused'&&reviews(row,store.user?.id)}
function reviewLabel(row:Row){
 if(row.status!=='pending_review'||row.plan_hold||blocked(row)||row.project_status==='paused')return ''
 return isReviewTask(row)?tr('待我验收'):reviewTarget(row,store.users)
}
function relationLabel(row:Row){if(reviewLabel(row))return reviewLabel(row);if(isCollaborating(row))return tr('共同执行');if(row.assignee_id===store.user?.id)return tr('我执行');if(row.owner_ids?.includes(store.user?.id))return tr('我负责');if(row.acceptor_id===store.user?.id)return tr('我验收');if(row.created_by===store.user?.id)return tr('我提出');return props.mine&&mineView.value!=='pending'?tr('历史参与'):''}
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
 if(['ready','waiting','claimable'].includes(key))return groupOf(row)===key
 if(personalView.value&&(!groupOf(row)||groupOf(row)==='claimable'))return false
 if(key==='execution')return isExecuting(row)
 if(key==='handover')return !!row.assignment_blocked&&['todo','in_progress','pending_review','paused'].includes(row.status)
 if(key==='review')return personalView.value?groupOf(row)==='review':isReviewTask(row)
 if(key==='overdue'||key==='blocked')return ['todo','in_progress','pending_review'].includes(row.status)&&
  (key==='overdue'?isOverdue(row):blocked(row))
 if(key==='ai_unconfirmed')return !row.ai_execution_confirmed&&canConfirmAi(row)
 return key==='all'||row.status===key
}
const personalView=computed(()=>props.mine&&mineView.value==='pending')
function groupOf(row:Row){return personalGroup(row,store.user?.id||'')}
const nextAvailable=computed(()=>!loading.value&&!loadFailed.value&&personalView.value?
 nextPersonalItem(riskOrder(filterBaseRows.value,today()),store.user?.id||'',selected.value):undefined)
const waitingCount=computed(()=>filterBaseRows.value.filter(r=>groupOf(r)==='waiting').length)
const filterBaseRows=computed(()=>rows.value.filter(row=>{
 const f=filters.value,needle=f.q.trim().toLocaleLowerCase()
 return inDateRange(row)&&(!unassigned.value||(row.status==='todo'&&!row.assignee_id))&&(!store.projectId||row.project_id===store.projectId)&&(!store.customerId||row.customer_id===store.customerId)&&(!f.status||row.status===f.status)&&(!f.type||row.type===f.type)&&(!f.team_id||row.owner_team_id===f.team_id)&&(!f.assignee_id||row.assignee_id===f.assignee_id||row.collaborator_ids?.includes(f.assignee_id))&&(!needle||[row.title,row.number].some(value=>String(value||'').toLocaleLowerCase().includes(needle)))
}))
const quickOptions=computed(()=>{
 if(personalView.value){
  const groups=[
   {key:'all',label:tr('未完成')},{key:'ready',label:tr('现在能做')},
   {key:'review',label:tr('待我验收')},{key:'waiting',label:tr('我在等')},{key:'claimable',label:tr('可认领')}
  ]
  return groups.map(item=>({...item,count:filterBaseRows.value.filter(row=>matchesQuick(row,item.key)).length}))
 }
 const groups=[
  {key:'all',label:tr('全部')},{key:'execution',label:tr('我执行')},{key:'review',label:tr('待我验收')},
  {key:'todo',label:tr('待开始')},{key:'in_progress',label:tr('进行中')},
  {key:'overdue',label:narrow.value?tr('逾期'):tr('逾期未完成')},{key:'blocked',label:tr('受阻')},
  {key:'handover',label:tr('待交接')},{key:'ai_unconfirmed',label:tr('可交给 AI')}
 ]
 const base=filterBaseRows.value
 return groups.flatMap(({key,label})=>{
  const selected=quickFilter.value===key
  if(key==='ai_unconfirmed'&&!showFilters.value&&!narrow.value&&!selected)return []
  const count=key==='all'?base.length:base.filter(row=>matchesQuick(row,key)).length
  if(!selected&&key!=='all'&&(!count||(['execution','ai_unconfirmed'].includes(key)&&count===base.length)))return []
  return [{key,label,count}]
 })
})
// 小屏公开列表保留最常用的三项，选中溢出项后把它留在外面，避免生效的条件藏在菜单里。
const visibleFilters=computed(()=>{
 const options=quickOptions.value
 if(!narrow.value||personalView.value)return options
 const common=options.filter(item=>item.key!=='ai_unconfirmed'||item.key===quickFilter.value)
 if(options.length<=4)return common
 const selected=common.find(item=>item.key===quickFilter.value)
 return selected&&common.indexOf(selected)>2?[...common.slice(0,2),selected]:common.slice(0,3)
})
const extraFilters=computed(()=>quickOptions.value.filter(item=>!visibleFilters.value.includes(item)))
const activeCriteria=computed(()=>{
 const {status,type,team_id,assignee_id}=filters.value
 return [status&&!(props.mine&&mineView.value==='completed')&&statusLabel(status),
  type&&types[type],team_id&&nameOf(store.teams,team_id),assignee_id&&nameOf(store.users,assignee_id),
  unassigned.value&&tr('待认领'),dateSummary.value].filter(Boolean)
})
const hasCriteria=computed(()=>!!(activeCriteria.value.length||filters.value.q.trim()||
 sortField.value!=='risk'||(!props.mine&&taskScope.value==='related')))
const hasFilters=computed(()=>hasCriteria.value||quickFilter.value!=='all')
const showAiColumn=computed(()=>allColumns.value||pagedRows.value.some(row=>row.ai_execution_confirmed))
const taskTable=ref<{sort:(field:string,order:TableOrder['order'])=>void;clearSort:()=>void;toggleRowSelection:(row:Row,checked:boolean)=>void}>()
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
   const ranked=riskOrder(sortTasks(rows,'due_date','desc'),day)
   if(personalView.value&&quickFilter.value==='all'){
    return ranked.sort((a,b)=>Number(groupOf(a)==='waiting')-Number(groupOf(b)==='waiting'))
   }
   return ranked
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
const canContinueProgress=computed(()=>canPrepareDelivery(progressTask.value,progressForm.value))
async function saveProgress(prepare=false){
 const task=progressTask.value
 if(!task||progressBusy.value||!task.allowed_actions?.includes('progress'))return
 const value=Number(progressForm.value.progress)
 if(!Number.isFinite(value)||value<0||value>100){ElMessage.warning(tr('进度须为0到100'));return}
 const request=++progressRequest,scope=[store.projectId,store.customerId,props.mine,store.user?.id]
 const current=()=>scope[0]===store.projectId&&scope[1]===store.customerId&&scope[2]===props.mine&&scope[3]===store.user?.id
 const next=prepare===true&&canContinueProgress.value
 const note=progressForm.value.note
 progressBusy.value=true
 try{
  const saved=await api('/tasks/'+task.id+'/progress','POST',{
   expected_version:task.version,progress:value,note,blocked_reason:progressForm.value.blocked_reason
  })
  if(request!==progressRequest||progressTask.value?.id!==task.id||!current())return
  closeProgress()
  const proceed=next&&saved?.id===task.id&&canPrepareDelivery(saved,saved)
  if(proceed){
   store.prepareDelivery(saved,note)
   openTaskAction(saved,'submit_own')
  }else ElMessage.success(tr('任务进度已更新'))
  await load(false)
 }catch(error){
  if(request===progressRequest&&current())ElMessage.error((error as Error).message)
 }finally{if(request===progressRequest)progressBusy.value=false}
}
async function performRowAction(row:Row,name:string){
 if(rowBusy.value||!['claim','claim_start','start'].includes(name)||!row.allowed_actions?.includes(name))return
 rowBusy.value=row.id
 const scope=[store.projectId,store.customerId,props.mine,store.user?.id]
 const current=()=>scope[0]===store.projectId&&scope[1]===store.customerId&&scope[2]===props.mine&&scope[3]===store.user?.id
 try{
  const combined=name==='claim_start'
  const saved=await api('/tasks/'+row.id+'/'+(combined?'claim-start':name),'POST',{
   expected_version:row.version,...(combined?{request_id:newRequestId()}:{})
  })
  if(!current())return
  ElMessage.success(name==='claim'?tr('已认领任务'):tr('已开始执行'))
  const fromClaimable=personalView.value&&quickFilter.value==='claimable'
  if(unassigned.value&&['claim','claim_start'].includes(name))unassigned.value=false
  // 状态监听会同步重置分组。先去掉「待开始」，再定位刚认领的任务。
  if(combined&&filters.value.status==='todo')filters.value.status=''
  if(fromClaimable)setQuickFilter('ready')
  await load(false)
  if(combined&&saved?.id===row.id&&current())open(saved)
 }catch(error){
  if(!current())return
  const notice=name==='start'?'':claimChangeNotice(error)
  if(!notice){ElMessage.error((error as Error).message);return}
  ElMessage.warning(notice)
  await load(false)
 }finally{rowBusy.value=''}
}
function personalHold(row:Row){
 return !!(row.plan_hold&&!row.stage_stale&&!row.dependency_blocked&&!row.blocked_reason&&!row.execution_reserved&&row.project_status!=='paused')
}
function primaryRowAction(row:Row){
 if(personalHold(row))return 'plan'
 if(row.stage_stale||row.dependency_blocked||row.execution_reserved||row.project_status==='paused')return ''
 if(row.status==='pending_review'&&!row.allowed_actions?.some((name:string)=>['accept','reject'].includes(name)))return 'deliveries'
 if(row.blocked_reason)return ''
 return ['resume','accept','claim_start','claim','start','submit'].find(name=>row.allowed_actions?.includes(name))||''}
const rowActionLabels:Record<string,string>={get plan(){return tr('调整计划')},get progress(){return tr('更新进展')},get edit(){return tr('编辑')},get deliveries(){return tr('查看交付')},get discard_draft(){return tr('删除草稿')},get discard_task(){return tr('删除任务')},get resume(){return tr('继续任务')},get pause(){return tr('暂停任务')},get cancel(){return tr('终止任务')},get accept(){return tr('验收')},get return_accepted(){return tr('验收后退回')},get reject(){return tr('退回')},get claim_start(){return tr('我来做')},get submit_own(){return tr('我已做完')},get claim(){return tr('认领')},get start(){return tr('开始做')},get submit(){return tr('提交验收')},get publish(){return tr('发布')},get set_ai_execution(){return tr('交给 AI')},get reschedule(){return tr('调整截止')},get reassign(){return tr('改派')},get set_owners(){return tr('负责人')}}
function testingAction(row:Row){return ['development','test','operations'].some(stage=>row[stage+'_dispatched']||row.allowed_actions?.includes('dispatch_'+stage))}
function inlineProgress(row:Row){
 return !personalHold(row)&&!!row.allowed_actions?.includes('progress')&&(row.status==='in_progress'||!!row.blocked_reason)&&!row.stage_stale&&!row.dependency_blocked&&!row.execution_reserved&&row.project_status!=='paused'
}
function inlineEdit(row:Row){
 return (row.status==='draft'||row.allowed_actions?.includes('discard_task'))&&!!row.allowed_actions?.includes('edit')
}
function moreRowActions(row:Row){
 return [...(row.status==='todo'?['submit_own']:[]),...(row.allowed_actions?.includes('claim_start')?['claim']:[]),
  'reject','return_accepted',...(!blockedDraft(row)?['publish']:[]),...(!inlineProgress(row)?['progress']:[]),...(!inlineEdit(row)?['edit']:[]),
  ...(row.blocked_reason&&!row.dependency_blocked&&!row.execution_reserved&&!row.stage_stale?['submit']:[]),'set_ai_execution','reschedule','reassign','set_owners','pause','cancel','discard_draft','discard_task']
  .filter(name=>name==='set_ai_execution'?canConfirmAi(row):row.allowed_actions?.includes(name))
}
function actionLabel(row:Row,name:string){
 if(name==='claim'&&row.allowed_actions?.includes('claim_start'))return tr('仅认领')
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
 if(name==='plan'&&personalHold(row))return router.push({path:'/feature-02',query:{locate:row.id}})
 if(name==='edit')return openEdit(row)
 if(name==='deliveries'){open(row);selectedAction.value='deliveries';return}
 if(name==='discard_draft')return batchDrafts('discard',[row])
 if(name==='discard_task'||name==='restore_task')return changeRecycledTask(row,name)
 if(['claim','claim_start','start'].includes(name))return performRowAction(row,name)
 openTaskAction(row,name)
}
watch(sortField,()=>{sortDirection.value='desc';page.value=1},{flush:'sync'});watch(sortDirection,()=>page.value=1)
function selectionChanged(){
 ElMessage.warning(tr('任务列表已变化，请核对后重新选择'))
}
watch(filteredRows,current=>{
 if(!selection.value.length)return
 const available=new Map(current.map(row=>[row.id,row]))
 let versionChanged=false
 selection.value=selection.value.flatMap(item=>{
  const row=available.get(item.id)
  if(!row)return []
  if(row.version===item.version)return [row]
  versionChanged=true
  return []
 })
 if(versionChanged&&!batchBusy.value)selectionChanged()
},{flush:'sync'})
const pagedRows=computed(()=>filteredRows.value.slice((page.value-1)*pageSize.value,page.value*pageSize.value))
let loadRequest=0,lastSearch=''
const loadFailed=ref(false),loadedQuery=ref<string>()
function taskQuery(search:string){
 return '/tasks'+query({...filters.value,q:search,customer_id:store.customerId,project_id:store.projectId,
   mine:props.mine?true:undefined,personal_plan:personalView.value||undefined,mine_history:props.mine&&mineView.value!=='pending'?true:undefined,
   include_unassigned:personalView.value&&store.user?.role!=='viewer'?true:undefined,
   task_scope:!props.mine&&taskScope.value==='related'?'related':undefined})
}
const listReady=computed(()=>!loading.value&&!loadFailed.value&&loadedQuery.value===taskQuery(lastSearch))
function stillInList(request:number,captured:{id:string,expected_version:number}[]){
 const current=request===loadRequest&&listReady.value&&captured.every(item=>
  filteredRows.value.some(row=>row.id===item.id&&row.version===item.expected_version))
 if(!current)selectionChanged()
 return current
}
function clearResults(){
 loadedQuery.value=undefined
 rows.value=[]
 selection.value=[]
 closeProgress()
}
async function load(reset=true,search=filters.value.q.trim()){
 const request=++loadRequest,url=taskQuery(search)
 loading.value=true
 loadFailed.value=false
 lastSearch=search
 if(loadedQuery.value!==url)clearResults()
 try{
  if(reset)page.value=1
  const result=await api(url)
  if(request===loadRequest){
   rows.value=result
   loadedQuery.value=url
   page.value=clampPage(page.value,filteredRows.value.length,pageSize.value)
  }
 }catch(e){
  if(request===loadRequest){
   clearResults()
   loadFailed.value=true
   ElMessage.error((e as Error).message)
  }
 }finally{if(request===loadRequest)loading.value=false}
}
const emptyState=computed(()=>{
 if(loadFailed.value)return {description:tr('任务加载失败'),action:{label:tr('重新加载'),icon:Refresh,run:()=>load(false)}}
 if(personalView.value&&quickFilter.value==='all'&&filterBaseRows.value.some(row=>groupOf(row)==='claimable')){
  return {description:tr('暂无待处理任务'),action:{label:tr('查看可认领任务'),icon:Search,run:()=>setQuickFilter('claimable')}}
 }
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
 if(personalView.value&&personalSetup(store.user,store.projects)==='ready'&&store.user?.active!==false){
  return {description:tr('暂无待处理任务'),action:{label:tr('添加待办'),icon:Plus,run:()=>openNewDraft(true)}}
 }
 if(props.mine)return mineView.value==='pending'
  ?{description:tr('暂无待处理任务'),action:{label:tr('查看全部记录'),icon:Search,run:()=>setMineView('all')}}
  :{description:tr('暂无参与记录'),action:null}
 return {description:tr('暂无任务'),action:canCreateTasks(store.user,store.projects)
  ?{label:tr('创建第一项任务'),icon:Plus,run:openNewDraft}:null}
})
const savedDraft=ref<Row|null>(null),lastDraftPayload=ref<Row>({})
// 表单的缺省值和服务端保存的值可能不同。重试时只推进本表单已确认的字段。
let confirmedDraftFields:Row={}
type EntryMode='todo'|'completed'|'team'
const entryMode=ref<EntryMode>('team'),visitedTeam=ref(false)
const personalEditor=ref<InstanceType<typeof PersonalTaskEntry>>()
const teamEditor=ref<InstanceType<typeof TaskForm>>()
const parkedTeam=ref(false)
const keepTeam=computed(()=>!creatingTeam.value&&!!teamEditor.value?.pendingTeamDetails&&!savedDraft.value)
watch(()=>store.user?.id,()=>{
 parkedTeam.value=false
 visitedTeam.value=false
 dialog.value=false
 resetDraft()
})
const canSelectEntry=computed(()=>!savedDraft.value&&personalSetup(store.user,store.projects)==='ready')
const creatingTeam=computed(()=>entryMode.value==='team'||!canSelectEntry.value)
const savingEntry=computed(()=>saving.value||!!personalEditor.value?.busy)
function resetDraft(){savedDraft.value=null;lastDraftPayload.value={};confirmedDraftFields={}}
function openNewDraft(personal=false){
 if(savingEntry.value||dialog.value)return
 resetDraft()
 entryMode.value=canSelectEntry.value&&(personal===true||!parkedTeam.value&&!store.customers.length)?'todo':'team'
 visitedTeam.value=parkedTeam.value||entryMode.value==='team'
 parkedTeam.value=false
 dialog.value=true
}
async function changeEntry(mode:EntryMode){
 if(savingEntry.value||!canSelectEntry.value||entryMode.value===mode)return
 const fromTeam=entryMode.value==='team'
 const title=fromTeam?teamEditor.value?.title:personalEditor.value?.title
 if(mode==='team')visitedTeam.value=true
 entryMode.value=mode
 await nextTick()
 if(mode==='team')teamEditor.value?.copyTitle(title||'')
 else if(fromTeam)personalEditor.value?.copyTitle(title||'')
}
function showEntry(row:Row){
 parkedTeam.value=keepTeam.value
 dialog.value=false
 resetDraft()
 open(row)
 void load(false)
}
async function cancelDraft(){if(saving.value)return;const kept=savedDraft.value;parkedTeam.value=keepTeam.value;dialog.value=false;resetDraft();if(kept){ElMessage.info(tr('草稿和已上传附件已保留，可在任务列表或详情继续维护'));await load(false)}}
function beforeCloseDraft(done:()=>void){if(savingEntry.value)return;void cancelDraft();done()}
async function save(data:Row,attachments:PendingAttachment[]=[]){
 if(saving.value)return
 if(attachments.length>20||attachments.some(item=>exceedsAttachmentLimit(item.file)||!item.file.size)){ElMessage.warning(tr('每个任务最多20个非空附件，除 DOCX、XLSX、PPTX 和 PDF 外单文件不能超过20 MiB'));return}
 saving.value=true
 try{
  if(!savedDraft.value){
   const created=await api('/tasks','POST',data)
   savedDraft.value=created
   confirmedDraftFields={...created}
   lastDraftPayload.value=JSON.parse(JSON.stringify(data))
  }
  else{
   let current=await api('/tasks/'+savedDraft.value.id)
   if(current.status!=='draft')throw new Error(tr('该草稿已进入其他状态，请在任务详情继续维护'))
   const changes=editableTaskPatch(lastDraftPayload.value,data)
   const touched=Object.keys(changes)
   for(const key of touched){
    const remote=JSON.stringify(current[key]??null)
    if(remote===JSON.stringify(changes[key]??null))delete changes[key]
    else if(remote!==JSON.stringify(confirmedDraftFields[key]??null)){
     throw new Error(tr('草稿中的同一项已被修改，未覆盖他人的内容。请保留输入并在任务详情核对。'))
    }
   }
   if(Object.hasOwn(changes,'execution_mode')){
    current=await api('/tasks/'+current.id+'/set_execution_mode','POST',{execution_mode:changes.execution_mode,expected_version:current.version})
    savedDraft.value=current
    confirmedDraftFields.execution_mode=current.execution_mode
    lastDraftPayload.value.execution_mode=data.execution_mode
    delete changes.execution_mode
   }
   if(Object.keys(changes).length)current=await api('/tasks/'+current.id,'PATCH',{...changes,expected_version:current.version})
   for(const key of touched)confirmedDraftFields[key]=current[key]
   savedDraft.value=current;lastDraftPayload.value=JSON.parse(JSON.stringify(data))
  }
  store.rememberTask(savedDraft.value!)
  const result=await uploadDraftAttachments(savedDraft.value!.id,attachments)
  if(result.failed){ElMessage.warning(tr('草稿已保存，{v0}个附件尚未上传成功；可重试失败项，成功附件不会重复上传', {v0: result.failed}));await load(false);return}
  const ident=savedDraft.value!.id,paused=pausedDraft(savedDraft.value!)
  dialog.value=false;resetDraft();ElMessage.success(paused?tr('草稿已保存，项目恢复后再核对发布'):tr('草稿已保存，发布后通知执行人'));await load(!props.mine);selected.value=ident
  if(!props.mine)await router.push('/tasks/'+ident)
 }catch(error){ElMessage.error((error as Error).message);if(savedDraft.value)await load(false)}finally{saving.value=false}
}
async function exportRows(format:string){
 if(!listReady.value)return
 if(!filteredRows.value.length){ElMessage.info(tr('当前列表没有可导出的任务'));return}
 const chosen=selection.value.length?selection.value:filteredRows.value
 const {team_id,status,type,assignee_id,q}=filters.value
 try{
  await download('/exports'+query({
   format,customer_id:store.customerId,project_id:store.projectId,team_id,status,type,assignee_id,q:q.trim(),
   mine:props.mine&&quickFilter.value!=='claimable'||undefined,
   claimable:personalView.value&&quickFilter.value==='claimable'||undefined,
   unassigned_only:!props.mine&&unassigned.value||undefined,
   mine_history:props.mine&&mineView.value!=='pending'?true:undefined,
   task_scope:!props.mine&&taskScope.value==='related'?'related':undefined,
   quick_filter:quickFilter.value,
   date_field:dateSummary.value?dateField.value:undefined,
   date_start:dateStart.value||undefined,date_end:dateEnd.value||undefined,
   task_ids:chosen.map(row=>row.id).join(',')
  }),tr('任务列表.{v0}', {v0: format}))
 }catch(e){ElMessage.error((e as Error).message)}
}
watch(()=>props.createKey,key=>{if(key){openNewDraft();emit('createHandled')}},{immediate:true});watch(()=>[props.mine,store.projectId,store.customerId,filters.value.status,filters.value.type,filters.value.team_id,filters.value.assignee_id,taskScope.value,mineView.value],()=>load());watch(()=>route.params.id,id=>{
 const next=String(id||'')
 if(next!==selected.value){selectedAction.value=next&&route.query?.action==='submit_own'?'submit_own':'';selectedEdit.value=false}
 selected.value=next
},{immediate:true});onMounted(()=>load())
watch(()=>[store.projectId,store.customerId,props.mine],()=>{quickFilter.value='all'});watch(()=>filters.value.status,value=>{
 quickFilter.value='all'
 if(value!=='todo')unassigned.value=false
 if(props.mine&&((mineView.value==='completed'&&value!=='accepted')||
    (mineView.value==='pending'&&['paused','cancelled','draft','accepted'].includes(value))))mineView.value='all'
},{flush:'sync'});watch(unassigned,()=>page.value=1);watch(pageSize,()=>page.value=1)
let titleTrigger:HTMLElement|undefined
function openTitle(row:Row,event:Event){
 titleTrigger=event.currentTarget as HTMLElement
 open(row)
}
function open(row:Row){selectedEdit.value=false;selectedAction.value=reviewLabel(row)?'deliveries':'';selected.value=row.id;if(!props.mine)router.push('/tasks/'+row.id)}
function openEdit(row:Row){if(!row.allowed_actions?.includes('edit'))return;selectedAction.value='';selectedEdit.value=true;selected.value=row.id;if(!props.mine)router.push('/tasks/'+row.id)}
function close(navigating=false){
 selectedEdit.value=false
 selectedAction.value=''
 selected.value=''
 const trigger=titleTrigger
 titleTrigger=undefined
 if(navigating)return
 if(route.params.id)void router.push('/tasks')
 if(trigger)void nextTick(()=>{if(trigger.isConnected)trigger.focus({preventScroll:true})})
}
const queues=['ready','waiting','claimable','review']
watch(()=>route.query?.queue,(value,previous)=>{
 if(!props.mine||value===quickFilter.value)return
 if(typeof value==='string'&&queues.includes(value)){
  setMineView('pending')
  setQuickFilter(value)
 }else if(previous)setQuickFilter('all')
},{immediate:true})
// 领单后的「现在能做」和手动切换的分组应当经得起刷新、后退和复制链接。
watch(quickFilter,value=>{
 if(!props.mine||route.path!=='/mine')return
 const queue=personalView.value&&queues.includes(value)?value:undefined
 if(queue!==route.query?.queue)void router.replace({path:route.path,query:{...route.query,queue},hash:route.hash})
},{flush:'post'})
</script>
<template>
<div class="panel tasks-panel" :inert="!!selected||dialog||recycleOpen" :aria-hidden="!!selected||dialog||recycleOpen||undefined">
  <div v-if="store.projects.length||rows.length||hasFilters||scopeSummary" class="task-tools">
   <div class="search-line task-search" role="search">
    <div class="task-scope-controls">
     <el-radio-group v-if="!mine" :model-value="taskScope" size="small" :aria-label="tr('任务归属范围')" @change="(value:any)=>setTaskScope(String(value))"><el-radio-button value="all">{{ tr('全部任务') }}</el-radio-button><el-radio-button value="related">{{ tr('我的相关任务') }}</el-radio-button></el-radio-group>
    <el-radio-group v-else :model-value="mineView" size="small" :aria-label="tr('我的任务记录范围')" @change="(value:any)=>setMineView(String(value))"><el-radio-button value="pending">{{ tr('待处理') }}</el-radio-button><el-radio-button value="all" :title="tr('全部记录')">{{shortEnglish?'All':tr('全部记录')}}</el-radio-button><el-radio-button value="completed" :title="tr('已完成')">{{shortEnglish?'Done':tr('已完成')}}</el-radio-button></el-radio-group>
    </div>
    <el-input v-model="filters.q" :prefix-icon="Search" :placeholder="tr('搜索标题或编号')" clearable :aria-label="tr('搜索标题或编号')" @keyup.enter="load()"/>
    <div class="record-shortcut"><PersonalTaskEntry :compact-label="shortEnglish" @saved="row=>{open(row);load(false)}" @open="id=>open({id})"/></div>
    <div class="search-actions">
     <el-button :icon="Filter" :aria-label="tr('筛选与排序')" aria-controls="task-filters" :aria-expanded="showFilters" @click="showFilters=!showFilters">
       {{narrow?tr('筛选'):tr('筛选与排序')}}
     </el-button>
     <el-dropdown v-if="narrow" ref="listMenu" trigger="click" @visible-change="toggleListMenu" @command="(cmd:string)=>cmd==='refresh'?load():exportRows(cmd)">
      <el-button :icon="MoreFilled" :aria-label="tr('列表工具')" :title="tr('列表工具')"/>
      <template #dropdown><el-dropdown-menu>
       <el-dropdown-item command="refresh" :icon="Refresh">{{tr('刷新任务')}}</el-dropdown-item>
       <el-dropdown-item v-if="listReady&&filteredRows.length" divided command="xlsx">{{tr('Excel 明细')}}{{selection.length?' ('+selection.length+')':''}}</el-dropdown-item>
       <el-dropdown-item v-if="listReady&&filteredRows.length" command="docx">{{tr('Word 汇报')}}{{selection.length?' ('+selection.length+')':''}}</el-dropdown-item>
      </el-dropdown-menu></template>
     </el-dropdown>
     <template v-else>
     <el-button :icon="Refresh" circle :title="tr('刷新任务')" :aria-label="tr('刷新任务')" @click="load()"/><el-dropdown v-if="listReady&&filteredRows.length" @command="exportRows"><el-button :icon="Download">{{selection.length?tr('导出 {v0} 项', {v0: selection.length}):tr('导出')}}</el-button><template #dropdown><el-dropdown-menu><el-dropdown-item command="xlsx">{{ tr('Excel 明细') }}</el-dropdown-item><el-dropdown-item command="docx">{{ tr('Word 汇报') }}</el-dropdown-item></el-dropdown-menu></template></el-dropdown>
     </template>
    </div>
   </div>
   <div v-if="narrow&&scopeSummary" class="scope-summary">
    <span>{{scopeSummary}}</span>
    <el-button text :icon="Close" :aria-label="tr('清除项目和客户筛选')" @click="clearScope"/>
   </div>
   <component v-if="showFilters" :is="narrow?'el-drawer':'div'"
    v-bind="narrow?{modelValue:true,title:tr('筛选与排序'),size:'min(420px, 100vw)',appendToBody:true}:{}"
    @close="showFilters=false">
   <div id="task-filters" class="search-line criteria" :class="{'mobile-criteria':narrow}">
    <ProjectScopeFields v-if="narrow"/>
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
    <el-checkbox v-if="!narrow" v-model="allColumns" class="display-columns">{{tr('显示全部列')}}</el-checkbox>
    <el-button v-if="canManageRecycle" size="small" @click="openRecycled">{{tr('任务回收站')}}</el-button>
   </div>
   <template v-if="narrow" #footer>
    <el-button @click="clearScope();resetTaskFilters()">{{tr('清除筛选')}}</el-button>
    <el-button type="primary" @click="showFilters=false">{{tr('查看结果')}}</el-button>
   </template>
   </component>
   <div v-if="!showFilters&&activeCriteria.length" class="criteria-summary">{{activeCriteria.join(' · ')}}</div>
   <div v-if="parkedTeam" class="saved-team-notice" role="status">
    <span>{{tr('团队草稿仅保留在本页，离开或刷新会丢失。')}}</span>
    <el-button link type="primary" @click="openNewDraft()">{{tr('继续编辑团队草稿')}}</el-button>
   </div>
   <div v-if="selection.length" class="task-batch">
    <span>{{ tr('已选') }} {{selection.length}} {{ tr('项') }}</span>
    <template v-if="pausedSelection.length||needsPrimarySelection.length">
     <span v-if="pausedSelection.length" role="status" class="paused-drafts">{{tr('以下草稿的项目已暂停，暂不能发布')}} · {{pausedSelection.map(row=>row.number||row.title||row.id).join('、')}}</span>
     <span v-if="needsPrimarySelection.length" role="status" class="paused-drafts">{{tr('发布前请指定可办理的主执行人')}} · {{needsPrimarySelection.map(row=>row.number||row.title||row.id).join('、')}}</span>
     <el-button v-if="publishableSelection.length" :disabled="batchBusy||!listReady" @click="selectPublishable">{{tr('仅选可发布项')}} ({{publishableSelection.length}})</el-button>
    </template>
    <el-button v-if="canPublishSelection" type="primary" :disabled="batchBusy" :loading="batchBusy" :title="tr('仅可发布已选中且本人有发布权限的任务草稿，一次最多100条')" @click="publishSelection">{{ tr('发布所选草稿') }}</el-button><el-button v-if="canDiscard" :title="tr('只支持本人有管理权限的未发布草稿，正式任务请使用终止操作')" type="danger" plain :disabled="batchBusy" :loading="batchBusy" @click="batchDrafts('discard',selection)">{{ tr('删除所选草稿') }}</el-button>
   </div>
  </div>
  <div v-if="rows.length" class="task-quick-filters chips" :class="{'personal-filters':personalView,'short-labels':narrow}" role="group" :aria-label="tr('任务快捷筛选')">
   <el-button v-for="item in visibleFilters" :key="item.key" size="small" :type="quickFilter===item.key?'primary':'default'"
    :aria-label="item.label+' '+item.count" :aria-pressed="quickFilter===item.key" @click="setQuickFilter(item.key)">{{shortEnglish&&compactLabels[item.key]||item.label}} <span class="quick-count">{{item.count}}</span></el-button>
   <el-dropdown v-if="extraFilters.length" ref="filterMenu" trigger="click" @visible-change="toggleFilterMenu" @command="setQuickFilter">
    <el-button size="small" :aria-label="tr('更多快捷筛选')">{{tr('更多')}}<el-icon><ArrowDown/></el-icon></el-button>
    <template #dropdown><el-dropdown-menu>
     <el-dropdown-item v-for="item in extraFilters" :key="item.key" :command="item.key">{{item.label}} {{item.count}}</el-dropdown-item>
    </el-dropdown-menu></template>
   </el-dropdown>
   <el-button v-if="filteredRows.length&&(narrow?hasCriteria:hasFilters)" size="small" text @click="resetTaskFilters">{{tr('清除筛选')}}</el-button>
  </div>
  <div v-if="personalView&&waitingCount&&nextAvailable&&quickFilter==='waiting'" class="next-work">
   <span>{{tr('可继续处理')}}</span>
   <button @click="open(nextAvailable)">{{nextAvailable.title}}</button>
   <span>{{nextAvailable.project_name}}</span>
  </div>
<template v-if="pagedRows.length">
<div v-loading="loading" class="mobile-tasks">
 <article v-for="row in pagedRows" :key="row.id">
  <div class="mobile-heading">
   <el-checkbox :aria-label="tr('选择')+row.title" :model-value="selection.some(item=>item.id===row.id)" @change="(value:unknown)=>mobileSelect(row,!!value)"/>
   <button type="button" :title="row.title" @click="openTitle(row,$event)">{{row.title}}</button>
   <StatusBadge :status="row.status"/>
  </div>
  <p class="mobile-meta">
   <PriorityBadge :priority="row.priority"/>
   <strong v-if="row.assignment_blocked">{{row.status==='draft'?tr('发布前请指定可办理的主执行人'):tr('待交接')}}</strong>
   <span v-if="row.recorded_by_self">{{tr('本人补录 · 未经评审')}}</span>
   <span v-if="row.dependency_round_changed&&!row.dependency_round_blocked">{{tr('上游轮次有变，请复核交付范围')}}</span>
   <span>{{row.project_name||nameOf(store.projects,row.project_id)}} · {{types[row.type]}} · {{nameOf(store.users,row.assignee_id)}}</span>
  </p>
  <p v-if="row.blocked_reason||row.returned_for_changes" class="overdue">{{row.returned_for_changes?tr('退回待改 '):''}}{{row.blocked_reason?tr('受阻 · ')+row.blocked_reason:''}}</p>
  <p v-if="!row.blocked_reason&&waitReason(row)" :class="personalHold(row)?'plan-hold':'overdue'">{{waitReason(row)}}</p>
  <div class="mobile-actions">
   <span v-if="dateSummary&&dateField!=='due_date'">{{dateFields[dateField]}} {{taskDay(row)}}</span>
   <span v-else-if="!dateSummary&&row.status==='accepted'&&(row.accepted_at||row.completed_at)">{{tr('实际完成时间')}} {{completionDate(row)}}</span>
   <span v-else :class="{overdue:isOverdue(row)}">{{isOverdue(row)?tr('逾期 '):row.due_date?tr('截止')+' ':''}}{{row.due_date||tr('未设期限')}}</span>
   <span v-if="reviewLabel(row)" class="review-label">{{reviewLabel(row)}}</span>
   <span v-if="row.ai_execution_confirmed">{{ tr('AI 已确认') }}</span>
   <el-button v-if="!row.dependency_blocked||row.stage_stale" text @click="open(row)">{{ tr('详情') }}</el-button>
  </div>
  <div class="task-row-actions" role="group" :aria-label="row.title+tr('的操作')" @click.stop>
   <TestTicketButton v-if="testingAction(row)" :key="'test-'+row.id" compact :task="row" :disabled="!!rowBusy||batchBusy" @changed="load(false)" @open="(id:string)=>open({id})"/>
   <el-button v-if="row.dependency_blocked&&!row.stage_stale" text type="primary" @click.stop="open(row)">{{tr('查看前置')}}</el-button>
   <el-button v-if="primaryRowAction(row)" text type="primary" :loading="rowBusy===row.id" :disabled="!!rowBusy" @click.stop="rowAction(row,primaryRowAction(row))">{{rowActionLabels[primaryRowAction(row)]}}</el-button>
   <el-button v-if="inlineProgress(row)" text type="primary" @click.stop="openTaskAction(row,'progress')">{{row.blocked_reason?tr('处理阻塞'):tr('更新进展')}}</el-button>
   <el-button v-if="inlineEdit(row)" text type="primary" @click.stop="openEdit(row)">{{ tr('编辑') }}</el-button>
   <TaskSecondaryActions :key="row.id" :actions="moreRowActions(row)" :label="name=>actionLabel(row,name)"
    :expanded="expandActions" :tone="actionType" @select="name=>rowAction(row,name)"/>
  </div>
 </article>
</div>
<el-table ref="taskTable" :default-sort="taskOrder" @sort-change="sortTaskColumn" :data="pagedRows" height="100%" v-loading="loading" @selection-change="(value:Row[])=>selection=value.filter(row=>filteredRows.some(current=>current.id===row.id))" @row-click="open" class="clickable-table desktop-tasks" row-key="id">
<el-table-column type="selection" width="45"/>
<el-table-column :label="tr('任务 / 项目')" min-width="268">
 <template #default="{row}">
  <div class="task-identity">
   <button type="button" :title="row.title" @click.stop="openTitle(row,$event)">{{row.title}}</button>
   <small>{{row.number}} · {{row.project_name||nameOf(store.projects,row.project_id)}} · {{types[row.type]}}
    <span v-if="!allColumns&&row.customer_name"> · {{row.customer_name}}</span>
    <span v-if="(mine||taskScope==='related'||row.status==='pending_review')&&relationLabel(row)"> · {{relationLabel(row)}}</span>
    <span v-if="row.recorded_by_self"> · {{tr('本人补录 · 未经评审')}}</span>
    <span v-if="row.dependency_round_changed&&!row.dependency_round_blocked"> · {{tr('上游轮次有变，请复核交付范围')}}</span>
    <span v-if="!row.blocked_reason&&waitReason(row)" :class="personalHold(row)?'plan-hold':'overdue'"> · {{waitReason(row)}}</span>
    <span v-if="dateSummary&&dateField!=='due_date'&&(!allColumns||!['created_at','completed_at'].includes(dateField))"> · {{dateFields[dateField]}} {{taskDay(row)}}</span>
    <span v-else-if="!allColumns&&!dateSummary&&mineView==='completed'&&(row.accepted_at||row.completed_at)"> · {{tr('实际完成时间')}} {{completionDate(row)}}</span>
    <strong v-if="row.returned_for_changes"> {{ tr('· 退回待改') }}</strong>
    <strong v-if="row.assignment_blocked"> · {{row.status==='draft'?tr('发布前请指定可办理的主执行人'):tr('待交接')}}</strong>
    <strong v-if="row.blocked_reason" :title="row.blocked_reason"> {{ tr('· 受阻') }} · {{row.blocked_reason}}</strong>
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
<span :class="{'overdue':isOverdue(row)}">{{row.due_date||tr('未设置')}}<span v-if="isOverdue(row)&&locale==='en-US'" class="deadline-state">{{tr('逾期')}}</span><template v-else-if="isOverdue(row)">{{tr(' · 逾期')}}</template></span>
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
<el-tag v-if="row.ai_execution_confirmed||allColumns" :type="row.ai_execution_confirmed?'success':'info'" size="small" effect="plain">{{row.ai_execution_confirmed?tr('已确认'):tr('本人办理')}}</el-tag>
</template>
</el-table-column>
<el-table-column :label="tr('操作')" :width="locale==='en-US'?282:217" fixed="right">
<template #default="{row}">
<div class="task-row-actions" role="group" :aria-label="row.title+tr('的操作')" @click.stop>
<TestTicketButton v-if="testingAction(row)" :key="'test-'+row.id" compact :task="row" :disabled="!!rowBusy||batchBusy" @changed="load(false)" @open="(id:string)=>open({id})"/>
   <el-button v-if="row.dependency_blocked&&!row.stage_stale" text type="primary" @click.stop="open(row)">{{tr('查看前置')}}</el-button>
   <el-button v-if="primaryRowAction(row)" text type="primary" :loading="rowBusy===row.id" :disabled="!!rowBusy" @click.stop="rowAction(row,primaryRowAction(row))">{{rowActionLabels[primaryRowAction(row)]}}</el-button>
<el-popover v-if="inlineProgress(row)" :visible="progressTask?.id===row.id" trigger="click" placement="left" :width="310">
<template #reference>
<el-button text type="primary" @click.stop="openProgress(row)">{{row.blocked_reason?tr('处理阻塞'):tr('更新进展')}}</el-button>
</template>
<div class="task-inline-progress" @click.stop>
<b>{{row.number||tr('任务')}} {{ tr('· 更新进度') }}</b>
<el-input-number v-model="progressForm.progress" :disabled="progressBusy" :min="0" :max="100" :step="5" :aria-label="tr('行内任务进度')"/>
<el-input v-model="progressForm.note" :disabled="progressBusy" type="textarea" :rows="2" :placeholder="tr('补充本次做了什么、下一步安排')" :aria-label="tr('行内进度说明')"/>
<p v-if="progressForm.progress===100&&!progressForm.blocked_reason" class="muted small">{{tr('进度已到 100%，提交成果后才能进入验收。')}}</p>
<el-input v-model="progressForm.blocked_reason" :disabled="progressBusy" :placeholder="tr('阻塞原因，清空表示解除')" :aria-label="tr('行内阻塞原因')"/>
<div class="dialog-actions">
<el-button v-if="row.blocked_reason&&!row.execution_reserved&&!row.dependency_blocked&&row.project_status!=='paused'" size="small" :disabled="progressBusy" @click="progressForm.blocked_reason='';saveProgress()">{{tr('解除阻塞')}}</el-button>
<el-button size="small" :disabled="progressBusy" @click="closeProgress">{{ tr('取消') }}</el-button>
<el-button size="small" :type="canContinueProgress?'default':'primary'" :loading="progressBusy" @click="saveProgress()">{{ tr('保存进度') }}</el-button>
<el-button v-if="canContinueProgress" size="small" type="primary" :loading="progressBusy" @click="saveProgress(true)">{{tr('保存并填写交付')}}</el-button>
</div>
</div>
</el-popover>
<el-button v-if="inlineEdit(row)" text type="primary" @click.stop="openEdit(row)">{{ tr('编辑') }}</el-button>
<TaskSecondaryActions :key="row.id" :actions="moreRowActions(row)" :label="name=>actionLabel(row,name)"
    :expanded="expandActions" :tone="actionType" @select="name=>rowAction(row,name)"/>
<span v-if="!row.dependency_blocked&&!testingAction(row)&&!primaryRowAction(row)&&!row.allowed_actions?.includes('edit')&&!row.allowed_actions?.includes('progress')&&!moreRowActions(row).length" class="muted">—</span>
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
<el-dialog v-model="dialog" :title="tr('新建任务')" :width="!creatingTeam?'min(510px,94vw)':store.projects.length||savedDraft ? 'min(1000px,96vw)' : 'min(420px,94vw)'" class="compact-editor-dialog" align-center :close-on-click-modal="false" :close-on-press-escape="!savingEntry" :show-close="!savingEntry" :before-close="beforeCloseDraft" :destroy-on-close="!parkedTeam">
 <div v-if="canSelectEntry" class="creation-options">
  <el-radio-group :model-value="entryMode" :aria-label="tr('办理方式')" :disabled="savingEntry" @change="changeEntry($event as EntryMode)">
   <el-radio-button value="todo">{{tr('自己做')}}</el-radio-button>
   <el-radio-button value="completed">{{tr('已做完')}}</el-radio-button>
   <el-radio-button value="team">{{tr('团队草稿')}}</el-radio-button>
  </el-radio-group>
  <p v-if="creatingTeam">{{tr('先存为草稿，核对分工后再发布。')}}</p>
  <p v-else-if="keepTeam">{{tr('团队草稿和所选附件仅保留在本页，不会随本次操作保存或上传。')}}</p>
 </div>
 <PersonalTaskEntry v-if="dialog&&canSelectEntry" v-show="!creatingTeam" ref="personalEditor" embedded :todo="entryMode==='todo'"
  @saved="showEntry" @open="id=>showEntry({id})" @cancel="cancelDraft" @record="changeEntry('completed')"/>
 <div v-if="parkedTeam||(dialog&&(visitedTeam||creatingTeam))" v-show="creatingTeam">
  <TaskForm ref="teamEditor" :busy="saving" :saved-draft-id="savedDraft?.id" @save="save" @cancel="cancelDraft"/>
 </div>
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
<TaskDetail v-if="selected" :key="selected" :id="selected" :initial-edit="selectedEdit" :initial-action="selectedAction" :next-ready="nextAvailable" @close="close" @changed="load(false)" @related="(id:string)=>open({id})"/>
</template>

<style scoped>
.creation-options{display:flex;align-items:center;flex-wrap:wrap;gap:8px 18px;margin:0 0 16px}
.creation-options p{margin:0;font-size:13px;line-height:1.5;color:var(--muted)}
.creation-options :deep(.el-radio-button__inner){padding-inline:12px}
@media(max-width:420px){.creation-options :deep(.el-radio-button__inner){font-size:13px;padding:10px 8px}}
.task-quick-filters{gap:5px;padding-top:0;flex-wrap:wrap}.task-quick-filters .el-button+.el-button{margin-left:0}.task-inline-progress{display:flex;flex-direction:column;gap:8px}.task-inline-progress .el-input-number{width:100%}.task-inline-progress .dialog-actions{padding-top:4px;margin-top:0;gap:5px;flex-wrap:wrap}.task-inline-progress .dialog-actions .el-button{margin-left:0}
</style>

<style scoped>
.record-shortcut:empty{display:none}
.saved-team-notice{display:flex;align-items:center;gap:3px 12px;justify-content:space-between;flex-wrap:wrap;font-size:13px;color:#635133}
.scope-summary{display:flex;align-items:center;gap:6px;color:#38584f;font-size:13px;overflow-wrap:anywhere;min-width:0}
.scope-summary .el-button{margin-left:auto;padding:5px;min-width:34px}
.plan-hold,.mobile-tasks p.plan-hold{color:#596b66}
.review-label{color:#2e5f53;font-weight:550}
.task-tools{padding:9px 12px 3px;display:grid;gap:6px;flex:none}
.search-line,.task-batch,.mobile-heading,.mobile-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.search-actions{display:flex;gap:8px;margin-left:auto;flex-wrap:wrap}
.next-work{display:flex;align-items:center;gap:8px;min-width:0;padding:7px 10px;background:#f1f7f4;color:#4c645c;border-left:3px solid #388263;font-size:13px}
.next-work>*{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.next-work span:first-child{flex:none}
.next-work button{background:none;border:0;font:inherit;color:#14573d;font-weight:600;cursor:pointer;padding:4px 0}
.next-work button:hover{text-decoration:underline}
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
.paused-drafts{max-width:min(100%,30rem);max-height:4.5em;overflow:auto;overflow-wrap:anywhere}
.tasks-panel .el-button+.el-button{margin-left:0}
.tasks-panel .chips{display:flex;align-items:center;gap:6px;padding:5px 12px 9px;flex:none}
.tasks-panel .chips .el-button{border-radius:3px;padding:5px 9px;background:transparent;border-color:transparent;color:#47625a;height:29px;min-height:29px}
.tasks-panel .chips .el-button:hover{background:#e5f2eb}
.tasks-panel .chips .el-button--primary{background:#e7f1ec;color:#105b46;border-color:transparent;font-weight:600}
.task-identity{white-space:normal;display:grid;grid-template-columns:minmax(0,1fr);min-width:0;gap:3px;padding:4px 0}
.task-identity button{font:inherit;background:none;border:0;padding:0;cursor:pointer;text-align:start;font-size:14px;font-weight:500;color:#1e302a;overflow-wrap:anywhere;line-height:1.55;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.task-identity button:hover,.task-identity button:focus-visible{color:#176955;text-decoration:underline}
.task-identity small{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;font-size:12px;color:#63736d;overflow-wrap:anywhere}
.task-identity strong,.overdue{color:#af3d30;white-space:normal;overflow-wrap:anywhere}
.deadline-state{display:block;font-weight:500;font-size:12px}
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
 .task-tools .task-search{display:grid;grid-template-columns:minmax(0,1fr) auto;grid-template-areas:"search tools" "scope record";align-items:center}
 .task-search>.el-input{grid-area:search}
 .task-search>.search-actions{grid-area:tools;flex-wrap:nowrap}
 .task-search>.task-scope-controls{grid-area:scope}
 .task-search>.record-shortcut{grid-area:record;justify-self:end}
 .task-search>.record-shortcut :deep(.el-button){padding-inline:8px;font-size:13px}
 .task-search :deep(.el-input__wrapper),.task-search :deep(.el-button){min-height:36px}
 .task-search>.search-actions :deep(.el-dropdown .el-button){min-width:36px}
 .mobile-criteria.search-line{padding:0;background:white;gap:14px 8px;align-items:flex-start}
 .mobile-criteria.search-line>.el-select{flex:1 1 100%;width:100%;min-width:0}
 .mobile-criteria .date-criteria{padding-block:12px;border-block:1px solid #e1e9e6;gap:8px}
 .mobile-criteria .date-criteria>.el-select{flex:1 1 100%}
 .mobile-criteria .date-range{order:0;flex:1 1 100%;min-width:0}
 .mobile-criteria .date-range :deep(.el-date-editor.el-input){flex:1;width:0}
 .mobile-criteria :deep(.el-select__wrapper){min-height:38px}
 .mobile-criteria .display-columns{display:inline-flex}
 .tasks-panel .chips{padding:4px 7px;max-width:100%;min-height:44px;gap:3px}
 .tasks-panel .chips:not(.personal-filters){display:grid;grid-template-columns:repeat(auto-fit,minmax(24%,1fr))}
 .tasks-panel .chips:not(.personal-filters) .el-button{margin:0;padding:3px 1px;min-height:36px;min-width:0;width:100%;height:auto;white-space:normal;line-height:1.3}
 .tasks-panel .chips:not(.personal-filters) .el-button.is-text{grid-column:1/-1}
 .tasks-panel .chips:not(.personal-filters) .el-button :deep(>span){min-width:0;white-space:normal;overflow-wrap:anywhere}
 .tasks-panel .chips .el-dropdown{min-width:0}
 .tasks-panel .chips .el-dropdown .el-icon{margin-inline-start:3px}
 .tasks-panel .chips .quick-count{font-variant-numeric:tabular-nums;white-space:nowrap}
 .tasks-panel .chips.personal-filters{flex-wrap:wrap;overflow:visible;gap:4px}
 .tasks-panel .chips.personal-filters.short-labels{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));padding-inline:5px;gap:2px}
 .tasks-panel .chips.personal-filters .el-button{height:auto;min-height:38px;min-width:0;padding:5px 3px;white-space:normal;line-height:1.4}
 .tasks-panel .chips.personal-filters .el-button.is-text{grid-column:1/-1}
 .tasks-panel .chips.personal-filters.short-labels .el-button:not(.is-text){height:44px}
 .tasks-panel .chips.personal-filters.short-labels .el-button:not(.is-text) :deep(>span){display:flex;flex-direction:column;gap:1px}
 .tasks-panel .chips.personal-filters.short-labels .quick-count{font-weight:600;font-variant-numeric:tabular-nums}
 .task-tools{padding:8px 9px 3px;gap:6px;max-height:44%;overflow:auto;min-width:0;grid-template-columns:minmax(0,1fr)}
 .task-tools .search-line{gap:6px}
 .search-line>.el-input{order:-1;flex:1 1 112px;min-width:0}
 .search-actions>.el-button,.search-actions .el-dropdown>.el-button{padding-inline:8px}
 .search-actions{order:-1;gap:6px}
 .search-line>.el-select{flex:0 0 calc(50% - 3px);min-width:0}
 .search-line>.task-scope-controls :deep(.el-radio-group){flex-wrap:wrap}
 .search-line>.task-scope-controls :deep(.el-radio-button__inner){padding:9px 7px}
 :lang(en) .task-search .task-scope-controls :deep(.el-radio-button__inner){padding-inline:6px}
 :lang(en) .task-search>.record-shortcut :deep(.el-button){font-size:12px;padding-inline:7px}
 :lang(en) .task-search>.search-actions .el-button{padding-inline:6px}
 .task-batch{font-size:11px;gap:3px}
 .task-batch .el-button{font-size:11px;padding:4px}
 .mobile-tasks{display:block;min-height:0;flex:1 1 0;overflow:auto}
 .mobile-tasks article{padding:10px 12px;border-top:1px solid #e7eee8}
 .mobile-heading{display:grid;grid-template-columns:16px minmax(0,1fr) auto}
 .mobile-heading button{border:0;background:none;text-align:left;padding:0;font:inherit;font-size:14px;line-height:1.5;font-weight:600;min-width:0;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;color:#1a352e;overflow-wrap:anywhere}
 .mobile-tasks p,.mobile-actions{margin:2px 0 4px 24px;line-height:1.6;color:#5c7469;font-size:12px;overflow-wrap:anywhere}
 .mobile-tasks p.overdue,.mobile-tasks p.plan-hold{white-space:normal;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
 .mobile-tasks p.overdue{color:#ae4b36}
 .mobile-meta{display:flex;align-items:center;gap:7px;min-width:0}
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
