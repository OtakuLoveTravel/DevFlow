<script setup lang="ts">
import { t as tr, locale } from '../i18n'

import {computed,ref,watch} from 'vue'
import {ArrowRight,Refresh,Search,Warning,Clock,Finished,Flag,Close} from '@element-plus/icons-vue'
import {ElMessage} from 'element-plus'
import {api} from '../api/client'
import PersonalTaskEntry from './PersonalTaskEntry.vue'
import {personalSetup} from '../personal'
import {newRequestId} from '../browserCrypto'
import {executes,personalGroup,nextPersonalItem,riskOrder,waitReason,claimChangeNotice} from '../workbench'
import {businessDate,isOverdue,nameOf,types,type Row} from '../domain'
import {scopeFor,viewTasks,focusQueue,teamLoad,nextStep,waitLabel,isOpen,deadlineWeek,deadlineLabel,orderTasks,type QueueOrder,type View} from '../workbench'
import {taskClosure} from '../taskClosure'
import {useWorkspace} from '../stores/workspace'
import TaskDetail from './TaskDetail.vue'
import StatusBadge from './StatusBadge.vue'
import PriorityBadge from './PriorityBadge.vue'
import MetricDetails from './MetricDetails.vue'

const props=defineProps<{tasks:Row[],asOf:Date,loading:boolean,organization?:boolean}>()
const emit=defineEmits(['refresh'])
const store=useWorkspace()
const scope=computed(()=>scopeFor(store.user||{},store.projects,store.teams))
const views=computed(()=>scope.value.views.filter(v=>!props.organization||['team','project','organization'].includes(v.id)))
const view=ref<View>('mine')
const initialized=ref(false)
const day=computed(()=>businessDate(props.asOf.toISOString()))
const chosenTeam=ref(''),chosenProject=ref(''),keyword=ref(''),filter=ref(''),page=ref(1)
const selected=ref(''),action=ref(''),busy=ref('')
const details=ref<InstanceType<typeof MetricDetails>>()
const validTeams=computed(()=>store.teams.filter(t=>scope.value.groups.has(t.id)))
const validProjects=computed(()=>store.projects.filter(p=>scope.value.managed.has(p.id)&&scope.value.visible.has(p.id)))
watch([views,()=>props.loading],([options,loading])=>{
  const personal=!props.organization&&store.user?.role!=='viewer'&&props.tasks.some(row=>
   scope.value.visible.has(row.project_id)&&isOpen(row)&&executes(row,scope.value.id))
  const preferred:View=personal?'mine':scope.value.organization&&!props.organization?'organization':scope.value.managed.size?'project':scope.value.groups.size?'team':'mine'
  if(!options.some(v=>v.id===view.value)||!initialized.value) view.value=options.some(v=>v.id===preferred)?preferred:options[0]?.id||'mine'
  if(!loading)initialized.value=true
},{immediate:true})
watch(validTeams,teams=>{if(!teams.some(t=>t.id===chosenTeam.value))chosenTeam.value=teams[0]?.id||''},{immediate:true})
const projectOptions=computed(()=>store.projectOptions.filter(p=>validProjects.value.includes(p)))
watch(validProjects,projects=>{
  if(chosenProject.value&&!projects.some(p=>p.id===chosenProject.value))chosenProject.value=''
})
const allowed=computed(()=>views.value.some(v=>v.id===view.value))
const projectId=computed(()=>props.organization?(view.value==='project'?chosenProject.value:''):store.projectId)
const customerId=computed(()=>props.organization?'':store.customerId)
const teamId=computed(()=>view.value==='team'?chosenTeam.value:'')
const source=computed(()=>{
  if(!allowed.value||(view.value==='team'&&!teamId.value))return []
  return viewTasks(props.tasks,view.value,scope.value).filter(t=>
    (!projectId.value||t.project_id===projectId.value)&&(!teamId.value||t.owner_team_id===teamId.value))
})
const queue=computed(()=>{
  const base=focusQueue(source.value,view.value,day.value)
  if(view.value!=='mine')return base
  const group=(t:Row)=>personalGroup(t,scope.value.id)
  const claims=props.tasks.filter(t=>scope.value.visible.has(t.project_id)&&
    (!projectId.value||projectId.value===t.project_id)&&(!customerId.value||customerId.value===t.customer_id)&&group(t)==='claimable')
  const rows=base.rows.filter(t=>group(t)!=='claimable')
    .sort((a,b)=>Number(group(a)==='waiting')-Number(group(b)==='waiting'))
  return {rows,groups:[
    {label:tr('现在能做'),tone:'green',rows:rows.filter(t=>group(t)==='ready')},
    {label:tr('待我验收'),tone:'blue',rows:rows.filter(t=>group(t)==='review')},
    {label:tr('我在等'),tone:'amber',rows:rows.filter(t=>group(t)==='waiting')},
    {label:tr('可认领'),tone:'green',rows:riskOrder(claims,day.value)}
  ]}
})
const nextReady=computed(()=>!props.loading&&!props.organization&&view.value==='mine'&&selected.value?
  nextPersonalItem(queue.value.rows,scope.value.id,selected.value):undefined)
const closure=computed(()=>taskClosure(source.value,store.user?.id,props.asOf))
const recentClosed=computed(()=>[...closure.value.rows.week_closed!].sort((a,b)=>
  String(b.accepted_at||b.completed_at).localeCompare(String(a.accepted_at||a.completed_at))).slice(0,4))
const order=ref<QueueOrder>('priority'),due=ref(''),allProjects=ref(false)
const deadlines=computed(()=>deadlineWeek(queue.value.rows,day.value))
const approaching=computed(()=>deadlines.value.flatMap(d=>d.rows))
const missingOwners=computed(()=>queue.value.rows.filter(t=>isOpen(t)&&!t.owner_ids?.length))
const unassigned=computed(()=>queue.value.rows.filter(t=>t.status==='todo'&&!t.assignee_id))
const noDeadline=computed(()=>queue.value.rows.filter(t=>isOpen(t)&&!t.due_date))
const coordination=computed(()=>[
  {label:tr('待派发'),rows:unassigned.value},
  {label:tr('缺少负责人'),rows:missingOwners.value},
  {label:tr('未设期限'),rows:noDeadline.value},
].filter(g=>g.rows.length&&!queue.value.groups.some(f=>f.label===g.label||(f.label===tr('待认领')&&g.label===tr('待派发')))))
const management=computed(()=>['organization','project','owned','team'].includes(view.value))
const needsCoordination=computed(()=>management.value?queue.value.rows.filter(t=>isOpen(t)&&(
  t.blocked_reason||t.returned_for_changes||t.status==='pending_review'||isOverdue(t,day.value)||
  !t.owner_ids?.length||!t.due_date||(t.status==='todo'&&!t.assignee_id))):[])
const needsReview=computed(()=>viewTasks(props.tasks,'review',scope.value).filter(t=>t.status==='pending_review').length)
const userNames=computed(()=>new Map(store.users.map(user=>[user.id,user.name])))
function person(t:Row){return t.assignee_name||userNames.value.get(t.assignee_id)||tr('待认领')}
function project(t:Row){return t.project_name||nameOf(store.projects,t.project_id)}
function pickDeadline(date:string){
  filter.value=''
  due.value=due.value===date?'':date
}
function pickGroup(label:string){
  due.value=''
  filter.value=filter.value===label?'':label
}
function clearFilter(){filter.value='';due.value=''}
watch(locale,()=>{filter.value=''})
watch(day,()=>{due.value=''})
const currentFilter=computed(()=>due.value?due.value.slice(5)+tr(' 到期'):filter.value)
const filtered=computed(()=>{
  const group=queue.value.groups.find(g=>g.label===filter.value)||coordination.value.find(g=>g.label===filter.value)
  const term=keyword.value.trim().toLocaleLowerCase()
  const subset=filter.value===tr('需要协调')?needsCoordination.value:due.value?(deadlines.value.find(d=>d.date===due.value)?.rows||[]):filter.value?(group?.rows||[]):queue.value.rows
  const matches=term?subset.filter(t=>[t.number,t.title,project(t),person(t),...(t.collaborator_ids||[]).map((id:string)=>userNames.value.get(id)),t.blocked_reason].some(x=>x?.toLocaleLowerCase().includes(term))):subset
  return orderTasks(matches,order.value)
})
const size=8
const paged=computed(()=>filtered.value.slice((page.value-1)*size,page.value*size))
const taskList=ref<HTMLElement>(),insights=ref<HTMLElement>(),insightList=ref<HTMLElement>()
watch([filter,due,keyword,order],()=>page.value=1)
watch(filtered,rows=>page.value=Math.min(page.value,Math.max(1,Math.ceil(rows.length/size))))
const selectionKey=computed(()=>JSON.stringify([scope.value.id,allowed.value,view.value,projectId.value,teamId.value,customerId.value]))
watch(selectionKey,()=>{clearFilter();allProjects.value=false;keyword.value='';page.value=1;selected.value='';action.value=''})
watch([selectionKey,filter,due,keyword,order,page],()=>{
  if(taskList.value)taskList.value.scrollTop=0
},{flush:'post'})
watch(selectionKey,()=>{
  if(insights.value)insights.value.scrollTop=0
  if(insightList.value)insightList.value.scrollTop=0
},{flush:'post'})
const portfolio=computed(()=>{
  const tasks=new Map<string,Row[]>()
  for(const t of source.value) if(t.status!=='draft'){
    if(!tasks.has(t.project_id))tasks.set(t.project_id,[])
    tasks.get(t.project_id)!.push(t)
  }
  return validProjects.value.filter(p=>!projectId.value||p.id===projectId.value).map(p=>{
    const rows=tasks.get(p.id)||[], open=rows.filter(isOpen), complete=rows.length-open.length
    const risk=open.filter(t=>isOverdue(t,day.value)||t.blocked_reason)
    const milestone=store.milestones.filter(m=>m.project_id===p.id&&m.due_date>=day.value).sort((a,b)=>a.due_date.localeCompare(b.due_date))[0]
    return {id:p.id,name:p.name,rows,risk,open,complete,milestone,percent:rows.length?Math.round(100*complete/rows.length):0}
  }).filter(p=>p.rows.length||(!customerId.value && p.milestone)).sort((a,b)=>b.risk.length-a.risk.length||b.open.length-a.open.length)
})
const projectRows=computed(()=>allProjects.value?portfolio.value:portfolio.value.slice(0,4))
const summary=ref<Row|null>(null),error=ref('')
let revision=0
async function analytics(){
  const current=++revision
  summary.value=null;error.value=''
  if(!allowed.value||props.loading||view.value!=='organization')return
  const url='/dashboard/organization-signals'
  try{const data=await api(url);if(current===revision)summary.value=data}
  catch(e){if(current===revision)error.value=(e as Error).message}
}
watch([selectionKey,()=>props.asOf,()=>props.loading],analytics,{immediate:true})
const members=computed(()=>{
  const team=validTeams.value.find(t=>t.id===teamId.value)
  const ids=new Set([team?.manager_id,...(team?.members||[]).map((m:Row)=>m.user_id)])
  for(const t of source.value){ids.add(t.assignee_id);for(const id of t.collaborator_ids||[])ids.add(id)}
  return teamLoad(source.value,store.users.filter(u=>ids.has(u.id)))
})
const notices=computed(()=>view.value==='organization'?[
 {label:tr('邮件失败或待核对'),count:summary.value?.mail_attention,to:'/settings?tab=notifications'},
 {label:tr('报告订阅受阻'),count:summary.value?.blocked_subscriptions,to:'/reports?tab=subscriptions'}
].filter(n=>n.count>0):[])
const todayLabel=computed(()=>new Intl.DateTimeFormat(locale.value,{timeZone:'Asia/Shanghai',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(props.asOf))
function reason(t:Row){
  if(waitReason(t))return waitReason(t)
  if(t.returned_for_changes)return tr('退回待改')
  if(t.blocked_reason)return tr('受阻 · ')+t.blocked_reason
  if(t.status==='pending_review')return waitLabel(t,props.asOf).replace(tr('待验收')+' · ','')
  if(t.status==='draft')return tr('待发布')
  if(!t.assignee_id)return tr('待认领')
  return ''
}
function open(t:Row,name=''){
  if(busy.value)return
  action.value=name;selected.value=t.id
}
function canCompleteNow(t:Row){
  return view.value==='mine'&&t.status==='todo'&&t.allowed_actions?.includes('submit_own')===true&&
    ['ready','claimable'].includes(personalGroup(t,scope.value.id))
}
function rowStep(t:Row){
  // 管理者从团队清单协调工作，不默认代替他人执行。
  const step=nextStep(t)
  const manager=['team','project','organization','owned'].includes(view.value)
  const can=(action:string)=>t.allowed_actions?.includes(action)
  const executor=t.assignee_id===store.user?.id||t.collaborator_ids?.includes(store.user?.id)
  if(manager&&filter.value===tr('需要协调')&&!t.owner_ids?.length&&can('set_owners')&&t.status!=='pending_review'&&t.assignee_id)return {label:tr('设负责人'),action:'set_owners'}
  if(manager&&filter.value===tr('缺少负责人')&&can('set_owners'))return {label:tr('设负责人'),action:'set_owners'}
  if(manager&&t.status==='todo'&&!t.assignee_id&&can('reassign'))return {label:tr('派发'),action:'reassign'}
  if(manager&&!executor&&step.action!=='accept'&&(isOverdue(t,day.value)||!t.due_date)&&can('reschedule'))return {label:tr('调整计划'),action:'reschedule'}
  if(!executor&&['start','submit','progress'].includes(step.action))return {label:tr('查看详情'),action:''}
  return step
}
async function handle(t:Row){
  if(busy.value)return
  const name=rowStep(t).action
  if(name==='accept')return open(t,'deliveries')
  if(!['claim','claim_start','start'].includes(name))return open(t,name)
  busy.value=t.id
  try{
    const combined=name==='claim_start'
    await api('/tasks/'+t.id+'/'+(combined?'claim-start':name),'POST',{
      expected_version:t.version,...(combined?{request_id:newRequestId()}:{})})
    if(combined){clearFilter();action.value='';selected.value=t.id}
    ElMessage.success(name==='claim'?tr('认领成功'):tr('已开始执行'))
    emit('refresh')
  }catch(e){
    const notice=name==='start'?'':claimChangeNotice(e)
    if(notice){ElMessage.warning(notice);emit('refresh')}
    else ElMessage.error((e as Error).message)
  }finally{busy.value=''}
}
function drill(title:string,rows:Row[],note=tr('当前视角和所选范围内的任务')){
  details.value?.open(title,rows,note)
}

</script>
<template>
 <el-empty v-if="!allowed" :description="tr('暂无可管理的项目或团队')"/>
 <section v-else class="role-board" :aria-label="tr('角色工作台')">
  <header class="perspectives">
   <div class="role-switch" role="group" :aria-label="tr('工作视角')">
    <button v-for="v in views" :key="v.id" :aria-pressed="view===v.id" @click="view=v.id">
     {{v.label}}<span v-if="v.id==='review'&&needsReview" :aria-label="tr('待我验收')">{{needsReview}}</span>
    </button>
   </div>
   <select v-model="view" class="mobile-view" :aria-label="tr('切换工作视角')">
    <option v-for="v in views" :key="v.id" :value="v.id">{{v.label}}{{v.id==='review'&&needsReview?' ('+needsReview+')':''}}</option>
   </select>
   <div class="board-tools">
    <PersonalTaskEntry v-if="!organization&&view==='mine'" @saved="t=>{open(t);emit('refresh')}" @open="id=>open({id})"/>
    <span class="refreshed">{{todayLabel}} {{ tr('更新') }}</span>
    <el-button :loading="loading" :icon="Refresh" text circle :aria-label="tr('刷新总览')" :title="tr('刷新总览')" @click="emit('refresh')"/>
    <slot name="tools"/>
   </div>
  </header>
  <div v-if="view==='team'||(organization&&view==='project')" class="context-control">
   <label v-if="view==='team'">{{ tr('主责团队') }}
    <el-select v-model="chosenTeam" filterable :aria-label="tr('主责团队')" style="width:175px">
     <el-option v-for="t in validTeams" :key="t.id" :label="t.name" :value="t.id"/>
    </el-select>
   </label>
   <label v-else>{{ tr('项目') }}
    <el-select v-model="chosenProject" filterable clearable :aria-label="tr('选择分析项目')" :placeholder="tr('全部项目')" style="width:200px">
     <el-option v-for="p in projectOptions" :key="p.id" :label="p.name" :value="p.id"/>
    </el-select>
   </label>
  </div>
  <div v-if="notices.length" class="notices" :aria-label="tr('组织异常')">
   <el-icon><Warning/></el-icon>{{ tr('全组织') }}
   <template v-for="notice in notices" :key="notice.label">
    <RouterLink v-if="scope.admin" :to="notice.to">{{notice.label}} {{notice.count}} {{ tr('项') }} <el-icon><ArrowRight/></el-icon></RouterLink>
    <span v-else>{{notice.label}} {{notice.count}} {{ tr('项') }}</span>
   </template>
  </div>
  <div class="focus-strip" role="group" :aria-label="tr('按重点筛选任务')">
   <button v-if="needsCoordination.length||filter===tr('需要协调')" :aria-pressed="filter===tr('需要协调')" @click="pickGroup(tr('需要协调'))">
    <span>{{tr('需要协调')}}</span><strong>{{needsCoordination.length}}</strong>
   </button>
   <button v-for="g in queue.groups" :key="g.label" :class="g.tone" :aria-pressed="filter===g.label" @click="pickGroup(g.label)">
    <span>{{g.label}}</span>
    <strong :class="{zero:!g.rows.length}">{{g.rows.length}}</strong>
   </button>
  </div>

  <div class="board-layout">
   <section class="board-card priority-card">
    <div class="card-title">
     <h3>{{view==='review'?tr('待我验收'):view==='mine'?(currentFilter||tr('我的待办')):tr('优先处理')}} <span aria-live="polite">{{filtered.length}}</span></h3>
     <div class="list-controls">
      <el-input v-model="keyword" clearable :prefix-icon="Search" :placeholder="tr('搜索任务、项目或成员')" :aria-label="tr('搜索优先处理事项')"/>
      <select v-model="order" :aria-label="tr('任务排序')">
       <option value="priority">{{ tr('优先级与风险') }}</option>
       <option value="due">{{ tr('截止时间') }}</option>
       <option value="recent">{{ tr('最近更新') }}</option>
      </select>
     </div>
    </div>
    <div v-if="currentFilter" class="current-filter">
     <button @click="clearFilter" :aria-label="tr('取消筛选 ')+currentFilter">{{currentFilter}} <el-icon><Close/></el-icon></button>
     <button @click="clearFilter">{{ tr('查看全部') }}</button>
    </div>
    <div ref="taskList" class="task-list" role="region" tabindex="0" :aria-label="view==='review'?tr('待我验收任务列表'):tr('优先处理任务列表')">
    <article v-for="t in paged" :key="t.id" class="work-item">
     <button class="item-main" @click="open(t)" :title="[t.number,t.title].filter(Boolean).join(' ')">
      <span class="item-copy">
       <b>{{t.title}}</b>
       <small>
        <span v-if="t.number" class="number">{{t.number}}</span>
        <span>{{types[t.type]||tr('任务')}}</span>
        <PriorityBadge :priority="t.priority"/>
        <span>{{project(t)}}</span>
        <span v-if="t.assignee_id">{{person(t)}}</span>
        <span v-if="filter===tr('需要协调')&&!t.owner_ids?.length">{{tr('缺少负责人')}}</span>
        <span v-if="reason(t)" :class="{warning:t.blocked_reason||t.returned_for_changes}" :title="reason(t)">{{reason(t)}}</span>
       </small>
      </span>
     </button>
     <div class="task-state">
      <span v-if="t.status==='in_progress'" class="progress-label">
       <progress :aria-label="tr('任务进度')" :value="t.progress??0" max="100"/>{{t.progress??0}}%
      </span>
      <StatusBadge v-else :status="t.status"/>
      <small :class="{late:isOverdue(t,day),today:businessDate(t.due_date)===day}" :title="t.due_date||tr('未设期限')">{{deadlineLabel(t,day)}}</small>
     </div>
     <RouterLink v-if="management&&t.blocked_reason&&!rowStep(t).action" class="text-link next-step" :to="'/office?task='+encodeURIComponent(t.id)">{{tr('查看进度')}}</RouterLink>
     <div v-else class="item-steps">
      <el-button :loading="busy===t.id" :disabled="!!busy||loading" text type="primary" class="next-step" @click="handle(t)">
       {{t.blocked_reason&&rowStep(t).action==='progress'?tr('处理阻塞'):rowStep(t).label}}
      </el-button>
      <el-button v-if="canCompleteNow(t)" :disabled="!!busy||loading" text type="primary" class="next-step" @click="open(t,'submit_own')">{{tr('我已做完')}}</el-button>
     </div>
    </article>
    <div v-if="!paged.length&&!loading" class="board-empty">
     <el-icon><Finished/></el-icon>
     <b>{{keyword||currentFilter?tr('当前条件下没有任务'):tr('当前没有待处理事项')}}</b>
     <button v-if="keyword||currentFilter" class="text-link" @click="keyword='';clearFilter()">{{ tr('清除筛选') }}</button>
     <template v-else-if="!organization&&personalSetup(store.user,store.projects)==='ready'&&(view==='mine'||!tasks.length)">
      <PersonalTaskEntry todo @saved="t=>{open(t);emit('refresh')}" @open="id=>open({id})"/>
      <RouterLink class="text-link" to="/feature-02">{{tr('今日计划')}}</RouterLink>
     </template>
     <RouterLink v-else class="text-link" to="/tasks">{{ tr('前往任务中心') }}</RouterLink>
    </div>
    </div>
    <footer v-if="filtered.length>size" class="queue-footer">
     <span>{{ tr('共') }} {{filtered.length}} {{ tr('项') }}</span>
     <el-pagination v-model:current-page="page" :pager-count="5" :page-size="size" :total="filtered.length" size="small" layout="prev,pager,next"/>
    </footer>
   </section>

   <aside ref="insights" class="insights" :aria-label="tr('到期与工作进展')">
    <div v-if="error" class="board-card error" role="alert">{{error}} <el-button text @click="analytics">{{ tr('重试') }}</el-button></div>
    <section class="board-card agenda">
     <div class="card-title">
      <h3>{{ tr('未来 7 天') }}</h3>
      <button @click="drill(tr('未来 7 天到期'),approaching,tr('含今天，以北京时间的截止日期为准，只统计待开始、进行中和待验收任务。'))">{{approaching.length}} {{ tr('项到期') }} <el-icon><ArrowRight/></el-icon></button>
     </div>
     <div class="week" role="group" :aria-label="tr('选择到期日')">
      <button v-for="(d,index) in deadlines" :key="d.date" :class="{first:index===0,hasItems:d.rows.length}"
       :title="d.date" :aria-label="d.date+tr(' 到期 ')+d.rows.length+tr(' 项')" :aria-pressed="due===d.date" @click="pickDeadline(d.date)">
       <span>{{index===0?tr('今'):locale==='en-US'?d.weekday:'周'+d.weekday}}</span>
       <strong>{{Number(d.date.slice(-2))}}</strong>
       <em>{{d.rows.length||'–'}}</em>
      </button>
     </div>
     <div class="delivery">
      <button @click="drill(tr('本周完成'),closure.rows.week_closed,tr('按实际完成日统计本周已完成工作，含本人补录。'))">
       {{ tr('本周完成') }} <b>{{closure.totals.week_closed_count}}</b>
      </button>
      <button @click="drill(tr('按期完成率'),closure.rows.due_tasks,tr('按北京时间统计已过截止日的有效任务，包含未完成任务。'))">
       {{ tr('按期完成率') }} <b>{{closure.totals.due_rate==null?tr('暂无样本'):closure.totals.due_rate+'%'}}</b> <small v-if="closure.totals.due_tasks_count">{{closure.totals.due_met_count}}/{{closure.totals.due_tasks_count}}</small>
      </button>
     </div>
    </section>
    <section v-if="management&&coordination.length" class="board-card coordinate">
     <div class="card-title"><h3>{{ tr('需要协调') }}</h3></div>
     <div class="chips">
      <button v-for="g in coordination" :key="g.label" :aria-pressed="filter===g.label" @click="pickGroup(g.label)">{{g.label}} <b>{{g.rows.length}}</b></button>
     </div>
    </section>
    <section v-if="view==='team'" class="board-card workload">
     <div class="card-title"><h3>{{tr('成员待办')}}</h3></div>
     <div ref="insightList" class="insight-list" role="region" tabindex="0" :aria-label="tr('成员待办')">
     <button v-for="u in members" :key="u.id" class="member" :disabled="!u.tasks.length" @click="drill(u.name+tr(' · 当前待办'),u.tasks)">
      <b>{{u.name}}</b><span>{{tr('待办')}} {{u.tasks.length}}</span>
      <small v-if="u.blocked" class="late">{{tr('受阻')}} {{u.blocked}}</small>
      <small v-if="u.review">{{tr('待验收')}} {{u.review}}</small>
     </button>
     <p v-if="!members.length" class="note">{{tr('当前团队无可见成员。')}}</p>
     </div>
    </section>
    <section v-else-if="['organization','project'].includes(view)&&projectRows.length" class="board-card portfolio">
     <div class="card-title"><h3>{{ tr('项目进展') }}</h3><small>{{ tr('已完成 / 有效任务') }}</small></div>
     <div ref="insightList" class="insight-list" role="region" tabindex="0" :aria-label="tr('项目进展列表')">
     <div v-for="p in projectRows" :key="p.id" class="portfolio-entry">
      <button class="project-link" @click="drill(p.name,p.rows,tr('当前范围内的有效任务，不包含草稿、暂停和已终止任务。'))">
       <span>{{p.name}}</span><small>{{p.complete}} / {{p.rows.length}}</small>
      </button>
      <div v-if="p.rows.length" class="project-status">
       <progress :aria-label="p.name+tr('完成率')" :value="p.percent" max="100"/>
       <button v-if="p.risk.length" class="late" @click="drill(p.name+tr(' · 风险'),p.risk,tr('已逾期或受阻的任务，按任务去重。'))">{{p.risk.length}} {{ tr('项风险') }}</button>
       <small v-else>{{p.percent}}%</small>
      </div>
      <small v-if="p.milestone" class="milestone"><el-icon><Flag/></el-icon> {{p.milestone.due_date.slice(5)}} · {{p.milestone.name}}</small>
     </div>
     </div>
     <button v-if="portfolio.length>4" class="more" :aria-expanded="allProjects" @click="allProjects=!allProjects">{{allProjects?tr('收起项目'):tr('查看全部 ')+portfolio.length+tr(' 个项目')}}</button>
    </section>
    <section v-else-if="closure.totals.effective_count" class="board-card delivery-log">
     <div class="card-title">
      <h3>{{view==='review'?tr('已验收记录'):tr('交付进展')}}</h3>
      <button @click="drill(tr('交付进展'),closure.rows.effective,tr('已完成数除以有效任务数，排除草稿、终止和暂停。本人补录计入完成数。'))">{{ view==='review'?tr('已验收'):tr('已完成') }} {{closure.totals.closed_count}} / {{closure.totals.effective_count}} <el-icon><ArrowRight/></el-icon></button>
     </div>
     <progress :aria-label="tr('完成进度')" max="100" :value="closure.totals.closure_rate"/>
     <button v-for="t in recentClosed" :key="t.id" class="recent" @click="open(t)">
      <el-icon><Finished/></el-icon><span>{{t.title}}</span><small>{{t.recorded_by_self?tr('本人补录')+' · ':''}}{{businessDate(t.accepted_at||t.completed_at).slice(5)}}</small>
     </button>
     <p v-if="!recentClosed.length" class="note">{{ view==='review'?tr('本周暂无验收记录'):tr('本周暂无完成记录') }}</p>
    </section>
   </aside>
  </div>
  <TaskDetail v-if="selected" @related="id=>{selected=id;action=''}" :id="selected" :initial-action="action" :next-ready="nextReady" @close="selected=''" @changed="emit('refresh')"/>
  <MetricDetails :key="selectionKey" ref="details"/>
 </section>
</template>
<style scoped>
.role-board{--ink:var(--text-strong);--sub:var(--text-muted);--line:var(--line-color);--main:#126550;--soft:var(--surface-subtle);color:var(--ink);min-width:0;font-size:13px;padding-bottom:18px;container-type:inline-size}
.role-board :where(button:not(.el-button),select){font:inherit;cursor:pointer;color:inherit;border:0;background:none;text-align:left;padding:0}
.role-board button:focus-visible,.role-board select:focus-visible{outline:2px solid #4d9683;outline-offset:2px}
.role-board select{font-size:12px;background:white;border:1px solid #d9e4dd;border-radius:4px;padding:0 8px;height:32px;max-width:100%;color:#3f5a50;min-width:0}
.role-board small{font-size:12px;color:var(--sub)}
.role-board .late{color:#b94333}
.role-board .today{color:#a45e12}
.role-board .el-icon{vertical-align:middle}
.perspectives,.role-switch,.board-tools,.card-title,.list-controls,.task-state,.item-main,.progress-label,.item-copy small,.project-link,.project-status,.queue-footer,.current-filter,.notices,.chips,.context-control label,.recent,.member{display:flex;align-items:center}
.perspectives,.queue-footer,.card-title,.project-link{justify-content:space-between}
.perspectives{gap:8px;margin:0 0 8px;border-bottom:1px solid #dae5dd}
.role-switch{gap:21px;min-width:0}
.role-switch button{position:relative;white-space:nowrap;color:#53695f;font-size:14px;padding:11px 0 14px;line-height:1.4}
.role-switch button:hover,.role-switch button[aria-pressed=true]{color:var(--main);font-weight:600}
.role-switch button[aria-pressed=true]::after{position:absolute;content:"";bottom:-1px;background:var(--main);left:0;right:0;height:2px}
.role-switch span{font-size:12px;margin-left:5px;color:var(--main)}
.mobile-view{display:none}
.board-tools{flex:none;gap:6px;padding-bottom:5px}
.board-tools :deep(.el-button){margin:0}
.refreshed{font-size:12px;color:var(--sub)}
.context-control{margin-bottom:12px}
.context-control label{gap:10px}
.notices{flex-wrap:wrap;font-size:12px;gap:5px 12px;border:1px solid #f2dfc0;color:#935319;background:#fff9e9;border-radius:9px;padding:10px 12px;margin-bottom:12px}
.notices a{color:inherit;text-decoration:none}
.focus-strip{display:flex;align-items:center;gap:6px;margin:0 0 12px;border-bottom:1px solid var(--line);padding-bottom:8px;min-width:0;flex-wrap:wrap}
.focus-strip button{display:flex;align-items:center;gap:8px;padding:6px 11px;border-radius:4px;white-space:nowrap;font-size:13px;color:var(--sub);min-width:0}
.focus-strip button:hover{background:var(--soft)}
.focus-strip button[aria-pressed=true]{background:#e5f0eb;color:var(--main);font-weight:600}
.focus-strip strong{font-size:15px;line-height:1.3;font-weight:600;font-variant-numeric:tabular-nums;color:var(--ink)}
.focus-strip strong.zero{color:#74817c}
.focus-strip .red strong:not(.zero){color:#b7392b}
.focus-strip .amber strong:not(.zero){color:#905511}
.board-card{min-width:0;border-radius:0;background:white}
.board-layout{display:grid;grid-template-columns:minmax(0,1fr) clamp(300px,30%,380px);gap:22px;align-items:start}
.card-title{min-height:42px;padding:7px 0 10px;gap:8px}
.card-title h3{margin:0;font-size:15px;line-height:1.45;font-weight:650;white-space:nowrap}
.card-title h3 span{font-size:13px;color:var(--sub);font-weight:400;margin-left:5px}
.card-title button,.more{font-size:12px;color:var(--main)}
.priority-card .card-title{padding-bottom:8px}
.list-controls{min-width:0;gap:9px;width:min(60%,342px)}
.list-controls .el-input{min-width:0;flex:1}
.current-filter{padding:0 17px 12px;gap:12px;font-size:12px;color:var(--main)}
.current-filter button:first-child{padding:6px 9px;background:#e6f4ee;border-radius:7px}
.current-filter .el-icon{margin-left:6px}
.work-item{display:grid;grid-template-columns:minmax(0,1fr) 83px 85px;align-items:center;gap:10px;border-top:1px solid #edf2ee;padding:10px 2px}
.work-item:hover,.member:hover,.recent:hover{background:#f8fbf9}
.item-main{gap:10px;align-items:flex-start;min-width:0;width:100%;text-align:left}
.item-main:hover b,.project-link:hover span,.recent:hover span{color:var(--main);text-decoration:underline;text-underline-offset:3px}
.item-copy{display:block;min-width:0;flex:1}
.item-copy b{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;font-weight:600;line-height:1.5;font-size:14px;overflow:hidden;overflow-wrap:anywhere}
.item-copy small{gap:3px 7px;margin-top:5px;line-height:1.55;flex-wrap:wrap}
.item-copy small span{white-space:nowrap;max-width:100%;text-overflow:ellipsis;overflow:hidden}
.item-copy small span+span:not(.priority-badge):before{content:"·";color:#8b9f94;margin-right:7px}
.item-copy small .warning{color:#a25b16}
.task-state{flex-direction:column;gap:5px;white-space:nowrap}
.task-state small{font-variant-numeric:tabular-nums}
.progress-label{color:var(--main);gap:6px;font-size:12px;padding:3px 0}
progress{appearance:none;height:5px;min-width:0;border:0;border-radius:6px;background:#e8f0eb;overflow:hidden}
progress::-webkit-progress-bar{background:#e8f0eb}
progress::-webkit-progress-value{background:#43a187;border-radius:6px}
progress::-moz-progress-bar{background:#43a187}
.progress-label progress{width:40px}
.item-steps{display:flex;flex-direction:column;align-items:flex-end;min-width:0}
.item-steps .el-button+.el-button{margin-left:0}
.item-steps .el-button{white-space:normal;height:auto;line-height:1.35;text-align:right}
.role-board .next-step{padding:5px 4px;box-shadow:none;color:var(--main);font-size:12px;justify-content:flex-end}
.next-step .el-icon{margin-left:3px}
.board-empty{display:flex;flex-direction:column;align-items:center;gap:12px;padding:60px 12px;color:var(--sub);border-top:1px solid var(--line)}
.board-empty .el-icon{font-size:27px;color:#41947e}
.queue-footer{border-top:1px solid var(--line);padding:10px 17px;color:var(--sub);font-size:12px;flex-wrap:wrap;gap:6px}
.insights{display:grid;min-width:0;gap:14px;border-left:1px solid var(--line);padding-left:21px}
.insights .board-card+.board-card{border-top:1px solid var(--line);padding-top:9px}
.item-copy .number{font-variant-numeric:tabular-nums}
.week{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:4px;padding:3px 13px 15px}
.week button{display:grid;justify-items:center;border-radius:8px;padding:8px 0 6px;gap:6px;font-size:11px;color:var(--sub)}
.week strong{font-weight:600;font-size:15px;color:var(--ink)}
.week em{font-size:11px;font-style:normal;min-width:20px;text-align:center;color:#92a69d;border-radius:5px;line-height:18px}
.week .first,.week button:hover{background:#edf6f1}
.week .first span{font-weight:600;color:var(--main)}
.week .hasItems em{background:#dff0e7;color:var(--main);font-weight:600}
.week button[aria-pressed=true],.week button[aria-pressed=true] strong{background:var(--main);color:white}
.delivery{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;border-top:1px solid var(--line);padding:13px 12px}
.delivery button{display:flex;flex-direction:column;align-items:flex-start;min-width:0;gap:4px;font-size:13px;line-height:1.4;color:var(--sub);overflow-wrap:normal;text-wrap:balance}
.delivery button+button{padding-left:12px;border-left:1px solid var(--line)}
.delivery b{color:var(--ink);font-size:17px;white-space:nowrap;font-variant-numeric:tabular-nums}
.delivery button:hover b,.card-title button:hover,.more:hover{text-decoration:underline}
.chips{gap:7px;flex-wrap:wrap;padding:0 16px 15px}
.chips button{padding:6px 9px;font-size:12px;background:#f3f7f4;border-radius:6px;color:#425e52}
.chips button:hover,.chips button[aria-pressed=true]{color:#126852;background:#e1f1e9}
.chips b{margin-left:3px}
.portfolio-entry{padding:10px 0 12px;margin:0 17px}
.portfolio-entry+.portfolio-entry{border-top:1px solid #eff3f0}
.project-link{width:100%;gap:8px;line-height:1.4}
.project-link span,.recent span{font-weight:550;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.project-link small,.recent small{white-space:nowrap}
.project-status{display:flex;align-items:center;gap:14px;margin-top:7px;font-size:12px}
.project-status progress{flex:1}
.project-status button{font-weight:550}
.project-status button:hover{text-decoration:underline}
.milestone{display:block;line-height:1.4;margin-top:7px;overflow-wrap:anywhere}
.more{padding:10px 0 13px;width:100%;text-align:center;border-top:1px solid var(--line)}
.workload .member{display:grid;grid-template-columns:minmax(0,1fr) auto;padding:10px 17px;width:100%;gap:4px;border-top:1px solid #f0f3f0;overflow-wrap:anywhere}
.member span,.member small:last-child{text-align:right}
.note{font-size:12px;line-height:1.6;color:var(--sub);margin:6px 17px 14px}
.delivery-log progress{display:block;margin:2px 17px 12px;width:calc(100% - 34px)}
.recent{display:flex;gap:9px;width:100%;padding:10px 17px;border-top:1px solid #eff3f0}
.recent small{margin-left:auto}
.recent .el-icon{color:var(--main)}
.error{padding:12px;color:#ad4934}
.task-list:focus-visible,.insight-list:focus-visible{outline:2px solid #4d9683;outline-offset:-2px}
/* 以页面实际余高决定是否分栏滚动，组织页嵌入和小屏都可回到自然文档流。 */
@container overview (min-width:894px) and (min-height:520px){
 .role-board{height:100%;display:flex;flex-direction:column;padding-bottom:0}
 .perspectives,.context-control,.notices,.focus-strip,.card-title,.current-filter,.queue-footer,.more{flex:none}
 .board-layout{flex:1 1 0;min-height:0;grid-template-rows:minmax(0,1fr);container:overview-lists / size}
 .priority-card,.insights{max-height:100%;min-height:0}
 .priority-card{display:flex;flex-direction:column}
 .task-list,.insights{min-height:0;overflow:auto;overscroll-behavior:contain}
 .insights{grid-template-columns:minmax(0,1fr);grid-auto-rows:max-content}
 .queue-footer :deep(.el-pagination){padding:0;min-height:28px}
}
/* 右栏足够高时保留到期日与协调操作，仅滚动项目或成员。 */
@container overview-lists (min-height:490px){
 .insights:has(.portfolio,.workload){display:flex;flex-direction:column;overflow:visible}
 .agenda,.coordinate,.error{flex:none}
 .portfolio,.workload{display:flex;flex-direction:column;min-height:0}
 .insight-list{min-height:0;overflow:auto;overscroll-behavior:contain}
}
@container (max-width:1050px){
 .role-switch{gap:15px}.role-switch button{font-size:13px}
 .board-layout{gap:12px}.focus-strip button{padding:7px 10px;gap:8px}
 .work-item{grid-template-columns:minmax(0,1fr) 77px 75px;gap:5px;padding-left:14px}
 .item-main{gap:7px}.refreshed{display:none}
}
@container (max-width:893px){
 .board-layout{grid-template-columns:minmax(0,1fr)}
 .insights{grid-template-columns:repeat(auto-fit,minmax(min(299px,100%),1fr));align-items:start}
 .insights{padding-left:0;border-left:0}.role-switch{gap:12px}
}
@media(max-width:940px){
 .insights{padding-left:0;border-left:0}
 .board-layout{grid-template-columns:minmax(0,1fr)}
}
@container (max-width:730px){
 .role-switch{display:none}
 .role-board .mobile-view{display:block;font-size:13px;max-width:135px;color:var(--main);font-weight:600}
 .perspectives{padding-bottom:9px;gap:4px;flex-wrap:wrap;margin-bottom:10px}
 .board-tools{padding-bottom:0;gap:2px}
 .board-tools :deep(.el-button){font-size:12px}
 .board-tools :deep(.analysis-trigger){padding:0 9px}
 .focus-strip{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));margin-bottom:5px;gap:0;padding-bottom:7px}
 .focus-strip button:first-child:nth-last-child(5){grid-column:1/-1;justify-content:flex-start}
 .focus-strip button{padding:6px 2px;justify-content:center;gap:4px;font-size:12px;white-space:normal}
 :lang(en) .focus-strip{grid-template-columns:repeat(2,minmax(0,1fr))}
 .focus-strip strong{font-size:14px}
 .priority-card .card-title{padding:9px 0;flex-wrap:wrap;gap:10px}
 .list-controls{width:100%}
 .card-title{padding:10px 0}
 .role-board .list-controls select{max-width:114px}
 .work-item{grid-template-columns:minmax(0,1fr) auto;gap:7px;padding:12px 1px 9px}
 .item-main{grid-column:1/-1}
 .item-steps{flex-direction:row;gap:4px;align-items:center}
 .task-state{flex-direction:row;gap:10px}
 .item-copy small{gap:3px 6px}
 .queue-footer{padding:10px}
 .queue-footer>span{display:none}
 .queue-footer :deep(.el-pagination){margin:auto;max-width:100%;overflow-x:auto}
}
@container (max-width:340px){
 .focus-strip{grid-template-columns:repeat(2,minmax(0,1fr))}
 .board-tools :deep(.analysis-trigger .el-icon){display:none}
 .role-board .mobile-view{max-width:116px}
 .delivery{padding:12px;gap:10px}
 .delivery b{font-size:15px}
}
</style>
