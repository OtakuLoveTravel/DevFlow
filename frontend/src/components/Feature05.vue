<script setup lang="ts">
import {fmtDate} from '../domain'
import {syncDesktopDraft} from '../desktop'
import {getActivePinia} from 'pinia'
import {useWorkspace} from '../stores/workspace'
import FeatureWorkspace from './FeatureWorkspace.vue'
import {routerKey,type LocationQueryRaw} from 'vue-router'
import { computed,ref,watch,nextTick,onMounted,onUnmounted,inject } from 'vue'
import { locale } from '../i18n'
import { api } from '../api/client'
import { tr,label,actions,inputStatus,stepName,taskPage,progressRows } from '../execution05'
import ExecutionProgress05 from './ExecutionProgress05.vue'
import HandoffPanel from './HandoffPanel.vue'
import DeviceManager from './DeviceManager.vue'

function attention(task:Record<string,any>){
  if(task.blocked_reason)return tr('已阻塞','Blocked')
  switch(task.attention_reason){
    case 'changes_requested':return tr('退回修改','Changes requested')
    case 'pending_handoff':return tr('等待交接','Handoff pending')
    case 'failed':return tr('执行失败','Execution failed')
    case 'timeout':return tr('执行超时','Timed out')
    case 'expired':return tr('设备租约已过期','Device lease expired')
    case 'check_stop':return tr('核对停止状态','Check stop status')
    default:return task.exception?tr('需关注','Needs attention'):''
  }
}
const store=getActivePinia()?useWorkspace():undefined
const canManageDevices=computed(()=>!!store?.user?.id&&store.user.role!=='viewer')
const router=inject(routerKey,null)
const workflowLink=computed(()=>{
 const route=router?.currentRoute.value
 if(route?.path!=='/feature-05')return
 const q=route.query
 if(!('template_version' in q||'task_version' in q))return
 return {template:typeof q.template_version==='string'?q.template_version:'',
         version:typeof q.task_version==='string'?q.task_version:''}
})
const requested=computed(()=>{
 const route=router?.currentRoute.value
 if(!route||route.path!=='/feature-05'||(!workflowLink.value&&!('task' in route.query)))return undefined
 return typeof route.query.task==='string'?route.query.task:''
})
const tasks=ref<any[]>([]), selected=ref(''), query=ref(''), exceptions=ref(false)
const view=ref<any>(), ticket=ref<any>(), busy=ref(false), error=ref(''), note=ref(''), devices=ref(false)
const action=ref(''), target=ref(''), reason=ref(''), checked=ref(false)
const current=computed(()=>tasks.value.find(t=>t.id===selected.value))
const workflowHref=computed(()=>{
  const row=current.value, detail=view.value
  if(!row?.project_id||!row.id||!detail?.can_plan||detail.status?.task_id!==row.id)return ''
  return '/feature-06?project='+encodeURIComponent(row.project_id)+'&task='+encodeURIComponent(row.id)+'&tab=workflow'
})
const filtered=computed(()=>tasks.value.filter(t=>(!exceptions.value || t.blocked_reason || t.status==='paused' || t.exception) &&
  (t.number+' '+t.title).toLowerCase().includes(query.value.toLowerCase())))
const page=ref(1),detailTitle=ref<HTMLElement>(),listHeader=ref<HTMLElement>()
const visible=computed(()=>taskPage(filtered.value,page.value))
const inResults=computed(()=>visible.value.rows.some(t=>t.id===selected.value))
const dirty=computed(()=>!!(ticket.value||action.value||target.value||reason.value||checked.value))
const draftKey=Symbol('execution')
function canDiscard(){
  return !dirty.value||typeof window==='undefined'||window.confirm(tr('放弃当前任务尚未提交的操作？','Discard the pending changes to this task?'))
}
function beforeUnload(event:BeforeUnloadEvent){
  if(!dirty.value)return
  event.preventDefault()
  event.returnValue=true
}
watch(dirty,value=>{
  syncDesktopDraft(draftKey,value)
  if(typeof window==='undefined')return
  if(value)window.addEventListener('beforeunload',beforeUnload)
  else window.removeEventListener('beforeunload',beforeUnload)
},{flush:'sync'})
const removeGuard=router?.beforeEach((to,from)=>to.fullPath===from.fullPath||canDiscard())
function updateFilter(event:Event){
  const input=event.target as HTMLInputElement
  if(busy.value||!canDiscard()){
    if(input.type==='checkbox')input.checked=exceptions.value
    else input.value=query.value
    return
  }
  clearForm()
  if(input.type==='checkbox')exceptions.value=input.checked
  else query.value=input.value
}
function changePage(index:number){
  if(busy.value||index===visible.value.index||index<1||index>visible.value.pages||!canDiscard())return
  clearForm()
  note.value=''
  page.value=index
  nextTick(()=>goTo(listHeader.value))
}
function openDevices(){
  if(busy.value||!canDiscard())return
  clearForm()
  devices.value=true
}
function reloadList(){
  if(busy.value||!canDiscard())return
  clearForm()
  void load()
}
const listed=computed(()=>new Set(tasks.value.map(t=>t.id)))
function flowDetail(node:{id:string,status:string}){
  if(!node.id||node.status==='draft'||listed.value.has(node.id))return ''
  return '/tasks/'+encodeURIComponent(node.id)
}
watch(inResults,shown=>{if(!shown)clearForm()})
watch([query,exceptions],()=>{page.value=1;if(!inResults.value)clearForm()})
watch(()=>visible.value.pages,count=>{page.value=Math.min(page.value,count)})
function goTo(element?:HTMLElement){
  element?.focus({preventScroll:true})
  element?.scrollIntoView({block:'nearest'})
}
const options=computed(()=>view.value?actions(view.value):[])
const choices=computed(()=>action.value==='dispatch'?view.value.agents.map((a:any)=>({id:a.device_id,name:a.client+' · '+a.device_id.slice(-6)})):
  action.value==='instantiate'?view.value.templates.map((a:any)=>({id:a.id,name:a.name+' v'+a.version})):
  action.value==='flow_return'?view.value.returns:action.value==='reassign'?view.value.members.filter((u:any)=>u.id!==current.value?.acceptor_id):[])
function memberName(id:string){
  return view.value?.progress?.names?.[id]||view.value?.members?.find((m:any)=>m.id===id)?.name||id||'—'
}
const status=computed(()=>view.value?.status)
const finished=computed(()=>['accepted','cancelled'].includes(status.value?.phase))
const timeline=computed(()=>view.value?progressRows(view.value):[])
const verify=computed(()=>['recover','abort_handoff','verify_stop'].includes(action.value)||(view.value?.attempt && ['reassign','pause','resume','cancel','instantiate'].includes(action.value)))
let generation=0
function clearForm(){ ticket.value=null; action.value='';target.value='';reason.value='';checked.value=false }
watch(action,()=>{target.value='';checked.value=false},{flush:'sync'})
function taskLocation(id:string){
  const query:LocationQueryRaw={...router?.currentRoute.value.query,task:id}
  delete query.template_version
  delete query.task_version
  return {path:'/feature-05',query}
}
async function validatePlan(row:any,detail:any,link:NonNullable<typeof workflowLink.value>){
  if(!link.template||row.blocked_reason||row.version!==detail.status.version||String(row.version)!==link.version||
    !actions(detail).includes('instantiate')||!detail.templates.some((t:any)=>t.id===link.template))return false
  const request={project_id:row.project_id,task_id:row.id,template_version:link.template}
  const plan=await api('/feature-06/preview_flow','POST',request)
  return plan.ready===true&&!plan.gaps?.length&&plan.project_id===row.project_id&&plan.task_id===row.id&&
    plan.task_version===row.version&&plan.template_version===link.template
}
async function choose(id:string){
  if(busy.value||!tasks.value.some(t=>t.id===id))return
  if(selected.value===id&&inResults.value&&view.value&&(!router||requested.value===id)){
    goTo(detailTitle.value)
    return
  }
  if(router&&requested.value!==id){
    await router.replace(taskLocation(id))
    return
  }
  if(canDiscard())await locate(id,false)
}
async function backToList(){
  if(!router||busy.value)return
  const location=taskLocation(selected.value)
  delete location.query.task
  const failure=await router.replace(location)
  if(!failure)await nextTick(()=>goTo(listHeader.value))
}
async function locate(id:string|undefined,list=true){
  clearForm();note.value='';selected.value=id??'';view.value=null
  if(id&&!filtered.value.some(t=>t.id===id)){query.value='';exceptions.value=false}
  await load(list,true)
  await nextTick()
  if(id&&selected.value===id)goTo(detailTitle.value)
}
watch([requested,workflowLink],([id])=>{
 if(router?.currentRoute.value.path==='/feature-05'){
   const reload=!!workflowLink.value||!tasks.value.length||!!(id&&!listed.value.has(id))
   void locate(id,reload)
 }
})
async function load(list=true,align=false){
  const seq=++generation
  const follow=align||visible.value.rows.some(t=>t.id===selected.value)
  try{
    const rows=list?(await api('/execution')).items:tasks.value
    if(seq!==generation)return
    const narrow=typeof window!=='undefined'&&window.matchMedia?.('(max-width:740px)')?.matches
    const id=requested.value??(selected.value||(!narrow&&rows[0]?.id)||'')
    if((requested.value!==undefined||id)&&!rows.some((t:any)=>t.id===id)){
      clearForm();tasks.value=rows;selected.value='';view.value=null
      error.value=tr('指定任务不可用或已不在可见范围，请重新选择。','The task is unavailable or outside your access. Choose another task.')
      return
    }
    const detail=id?await api('/execution/'+encodeURIComponent(id)):null
    if(seq!==generation)return
    if(detail&&detail.status.task_id!==id)throw new Error(tr('任务已变化，请重新选择。','Task changed. Choose again.'))
    const link=align?workflowLink.value:undefined
    const valid=link&&detail&&await validatePlan(rows.find((t:any)=>t.id===id),detail,link)
    if(seq!==generation)return
    if(id!==selected.value||link)clearForm()
    tasks.value=rows;selected.value=id;view.value=detail;error.value=''
    if(link){
      if(valid){
        action.value='instantiate'
        target.value=link.template
      }else error.value=tr('试排已失效或你无权运行该流程。请重新试排，尚未创建子任务。','The preview is out of date or you cannot run this workflow. Preview it again. No tasks were created.')
    }
    if(follow){
      const index=filtered.value.findIndex(t=>t.id===id)
      if(index>=0)page.value=Math.floor(index/7)+1
    }
  }catch(e){
    if(seq!==generation)return
    clearForm();view.value=null;tasks.value=[];error.value=(e as Error).message
  }
}
async function send(confirm=false){
  if(busy.value||!inResults.value||!view.value||view.value.status.task_id!==selected.value||confirm&&ticket.value?.impact.task_id!==selected.value)return
  if(!confirm&&(!action.value||!options.value.includes(action.value)||
    (action.value==='instantiate'&&!choices.value.some((item:any)=>item.id===target.value))))return
  const sending=++generation
  busy.value=true;error.value='';note.value=''
  const id=selected.value
  const payload=confirm?{...ticket.value.payload,confirmation:ticket.value.confirmation}:{
    action:action.value,reason:reason.value,target:action.value==='suggest_flow'?locale.value:action.value==='abort_handoff'?view.value.pending_handoff.id:action.value==='cancel_run'?view.value.reservation:target.value,
    stopped_clean_pushed:checked.value,expected_version:status.value.version,
    request_id:Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('')}
  try{
    const result=await api('/execution/'+encodeURIComponent(id),'POST',payload)
    if(sending!==generation||selected.value!==id)return
    if(!confirm){ticket.value={...result,payload};return}
    const suggested=payload.action==='suggest_flow'
    clearForm()
    if(router&&workflowLink.value){
      await router.replace(taskLocation(id))
      if(suggested&&selected.value===id)await load()
    }else await load()
    if(selected.value!==id)return
    if(suggested && view.value){ action.value='instantiate'; await Promise.resolve(); target.value=result.id }
    note.value=result.state==='requested'?'requested':'saved'
  }catch(e){if(sending!==generation)return;const msg=(e as Error).message;clearForm();await load();error.value=msg}
  finally{busy.value=false}
}
function syncOnReturn(){
  if(!busy.value&&!document.hidden&&!dirty.value&&!devices.value)void load()
}
onMounted(()=>{void locate(requested.value);document.addEventListener('visibilitychange',syncOnReturn)})
onUnmounted(()=>{
  generation++
  removeGuard?.()
  syncDesktopDraft(draftKey,false)
  if(typeof window!=='undefined')window.removeEventListener('beforeunload',beforeUnload)
  document.removeEventListener('visibilitychange',syncOnReturn)
})
</script>
<template>
<FeatureWorkspace :page="5">

<main class="execution">
  <header><h2>{{tr('任务执行与设备交接','Task execution and device handoffs')}}</h2>
    <input type="search" :value="query" :disabled="busy" @input="updateFilter" :aria-label="tr('搜索任务号或标题','Find a task')" :placeholder="tr('搜索任务号或标题','Find a task')" />
    <label><input type="checkbox" :checked="exceptions" :disabled="busy" @change="updateFilter"/> {{tr('只看需关注的任务','Needs attention only')}}</label>
    <button :disabled="busy" @click="reloadList">{{tr('刷新','Refresh')}}</button>
    <button v-if="canManageDevices" :disabled="busy" @click="openDevices">{{tr('管理设备','Manage devices')}}</button>
  </header>
  <p role="alert" v-if="error">{{error}}</p><p role="status" v-if="note">{{note==='requested'?tr('已发出请求，仍需本人处理。','Request recorded. The executor must respond.'):tr('操作已保存。','Saved.')}}</p>
  <div class="layout" :class="{'task-open':requested&&view&&inResults}">
    <aside :aria-label="tr('任务列表','Tasks')">
      <div class="paging" ref="listHeader" tabindex="-1">
        <small>{{tr('任务','Tasks')}} ({{filtered.length}})</small>
        <template v-if="visible.pages>1">
          <button type="button" :disabled="busy||visible.index===1" @click="changePage(visible.index-1)" :aria-label="tr('上一页','Previous page')">‹</button>
          <small aria-live="polite">{{visible.index}} / {{visible.pages}}</small>
          <button type="button" :disabled="busy||visible.index===visible.pages" @click="changePage(visible.index+1)" :aria-label="tr('下一页','Next page')">›</button>
        </template>
      </div>
      <button v-for="t in visible.rows" :key="t.id" :aria-current="t.id===selected" :disabled="busy" @click="choose(t.id)">
        <small>{{label(t.status)}}<template v-if="t.assignee_name"> · {{t.assignee_name}}</template> · {{t.number}}</small>
        <small v-if="attention(t)" class="attention">{{attention(t)}}</small><span :title="t.title">{{t.title}}</span>
      </button><p v-if="!filtered.length">{{tr('没有可见任务','No visible tasks')}}</p>
    </aside>
    <article v-if="view && current && inResults">
      <button class="back-list" :disabled="busy" @click="backToList">{{tr('返回任务列表','Back to tasks')}}</button>
      <h3 ref="detailTitle" tabindex="-1">{{current.title}}</h3>
      <ExecutionProgress05 :view="view" :task="current"/>
      <p v-if="current.blocked_reason&&!finished">{{current.blocked_reason}}</p>
      <p role="alert" v-if="status.failure&&!finished">{{label(status.failure)}}</p>
      <p role="alert" v-if="status.policy.route">{{label(status.policy.fault||'stop')}} · {{label(status.policy.route)}} · {{status.policy.acknowledged?tr('停机已核实','Shutdown verified'):tr('等待停机回执','Awaiting stop receipt')}}</p>
      <nav>
        <a :href="'/tasks/'+encodeURIComponent(current.id)">{{finished?tr('查看任务与交付记录','View task and deliveries'):status.phase==='pending_review'?tr('查看成果与验收','Review delivery'):tr('查看任务','View task')}}</a>
        <a v-if="canManageDevices&&!finished" href="/automation">{{tr('任务订阅','Task subscriptions')}}</a>
        <a v-if="workflowHref&&!finished" :href="workflowHref">{{tr('编辑流程模板','Edit templates')}}</a>
      </nav>
      <section v-if="timeline.length||status.requests?.length">
        <h3>{{tr('执行经过','Work history')}}</h3>
        <ol class="session-steps">
          <li v-for="s in timeline" :key="s.key">
            <div class="step-meta">
              <small v-if="s.sequence">{{tr('会话','Session')}} {{s.sequence}}</small>
              <strong>{{s.action?label(s.action):stepName(s.step_id)}}</strong>
              <span v-if="view.progress?.names?.[s.by]">{{view.progress.names[s.by]}}</span>
              <span v-if="s.state" :class="{failed:s.state==='failed'}">{{label(s.state)}}</span>
              <time :datetime="s.occurred_at||s.at">{{fmtDate(s.occurred_at||s.at)}}</time>
            </div>
            <p v-if="s.summary">{{s.summary}}</p>
          </li>
        </ol>
        <p v-for="r in status.requests" :key="r.at">{{label(r.action)}} · {{r.reason}} · {{fmtDate(r.at)}}</p>
      </section>
      <HandoffPanel v-if="view.handoff&&(view.handoff.snapshot||!finished)" :key="current.id" :handoff="view.handoff" :accepted="finished"/>
      <section v-if="view.flow">
        <h3>{{tr('流程与交付','Flow and deliveries')}}</h3>
        <p v-for="n in view.flow.nodes" :key="n.id">
          <a v-if="flowDetail(n)" :href="flowDetail(n)">{{n.number}} · {{n.title}}</a>
          <button v-else :disabled="busy || !n.id || n.status==='draft'" @click="choose(n.id)">{{n.number}} · {{n.title}}</button>
          {{label(n.mode)}} · {{label(n.status)}}
          <template v-if="!['cancelled','accepted'].includes(n.status)"> · {{n.ready?tr('依赖就绪','Ready'):tr('等待前置','Waiting')}}</template>
          <small v-if="n.status==='pending_review'&&view.members.some((m:any)=>m.id===n.reviewer_id)"> · {{tr('待验收','To review')}} {{memberName(n.reviewer_id)}}</small>
          <small v-else-if="view.members.some((m:any)=>m.id===n.owner_id)"> · {{memberName(n.owner_id)}}</small>
          <strong v-if="n.needs_review">{{tr('前置成果已变化，原交付待复核','Inputs changed. Review prior delivery.')}}</strong>
          <span v-if="n.after.length && n.received"><br>{{inputStatus(n,view.flow.nodes)}}</span>
          <strong v-if="n.policy?.route">{{label(n.policy.fault||'stop')}} · {{label(n.policy.route)}}</strong>
        </p>
      </section>
      <details v-if="options.length" :key="'actions-'+current.id" :open="!!ticket||!!action">
        <summary>{{finished?tr('验收后操作','After acceptance'):tr('处理任务','Manage task')}}</summary>
        <form v-if="!ticket" @submit.prevent="send()">
          <select v-model="action" :aria-label="tr('操作','Action')" required><option value="">{{tr('选择操作','Choose an action')}}</option>
            <option v-for="k in options" :key="k" :value="k">{{label(k)}}</option></select>
          <select v-if="['dispatch','instantiate','reassign','flow_return'].includes(action)" v-model="target" :aria-label="tr('目标','Target')" required>
            <option value="">{{tr('选择目标','Select target')}}</option>
            <option v-for="a in choices" :value="a.id" :key="a.id">{{a.name}}</option>
          </select>
          <p v-if="view.pending_handoff&&['recover','abort_handoff'].includes(action)">{{tr('交接版本','Handoff version')}} v{{view.pending_handoff.version}} → v{{status.version}} · {{label(view.pending_handoff.state)}}</p>
          <p v-if="action==='abort_handoff'">{{tr('终止后原交接不可接收，保留证据并允许重新领取。','Aborting keeps the evidence and allows a new claim. The old transfer cannot be received.')}}</p>
          <p v-if="action==='recover'">{{tr('核对新任务要求与原证据一致后，按当前版本重新开放接收。','Verify the evidence against current requirements before reopening the transfer.')}}</p>
          <input v-if="action==='recover'" v-model="target" required :placeholder="tr('已核对的提交哈希','Verified commit hash')">
          <input v-if="action && !['suggest_flow','dispatch','instantiate','advance','cancel_run'].includes(action)" v-model="reason" required maxlength="300" :placeholder="tr('填写公开原因','Public reason')">
          <label v-if="verify"><input v-model="checked" type="checkbox" required>{{tr('已人工核实停机、工作区干净且提交已推送','I verified shutdown, clean workspace and pushed commit')}}</label>
          <p v-if="action==='instantiate'&&target">{{tr('先核对分工。确认后将创建子任务并发布可开始的步骤。','Check the assignments first. Confirmation creates subtasks and publishes the ready steps.')}}</p>
          <button type="submit" :disabled="busy||!action">{{tr('核对影响','Review impact')}}</button>
        </form>
        <div v-else>
          <p v-if="ticket.payload.action==='suggest_flow'">{{tr('仅保存可编辑模板。确认实际派发前可在流程编辑器调整分工。','This saves an editable template. Adjust assignments before dispatch.')}}</p>
          <strong>{{label(ticket.payload.action)}} <template v-if="target && choices.length">· {{choices.find((item:any)=>item.id===target)?.name}}</template> <template v-if="ticket.payload.reason">· {{ticket.payload.reason}}</template></strong>
          <p>{{tr('批准人','Approver')}} {{memberName(ticket.impact.approver)}} · {{tr('执行人','Executor')}} {{memberName(ticket.impact.executor)}} <small v-if="ticket.impact.attempt">· {{tr('尝试','Attempt')}} {{ticket.impact.attempt}}</small></p>
          <p>{{ticket.impact.manager?tr('可管理任务','Task manager'):tr('本人执行权限','Executor')}} · {{tr('任务版本','Task version')}} {{ticket.impact.version}}</p>
          <p v-if="ticket.impact.delivery">{{tr('交付版本','Delivery')}} {{ticket.impact.delivery.version}}</p>
          <p v-for="n in ticket.impact.skipped" :key="'skip-'+n.id">{{tr('条件分支未选中，不创建任务','Unselected branch, no task created')}} · {{n.title}} <span v-if="n.condition">({{n.condition.field}} = {{n.condition.value}})</span></p>
          <p v-if="ticket.payload.action==='flow_return'">
            {{ticket.impact.returns.find((r:any)=>r.id===ticket.payload.target)?.name}} ·
            {{tr('退回交付版本','Return delivery')}} v{{ticket.impact.returns.find((r:any)=>r.id===ticket.payload.target)?.delivery_version}}
          </p>
          <p v-for="n in ticket.impact.affected" :key="n.id">
            {{n.title}} · {{memberName(n.owner_id)}} · {{label(n.mode)}}
            <small v-if="n.recommendation">
              {{n.recommendation.basis==='reviewer'?tr('指定验收人','Designated reviewer'):n.recommendation.basis==='skill'?tr('技能匹配','Skills match'):tr('按负荷分配','By workload')}}
              · {{tr('项目在办及本次已分派','Open and proposed tasks')}} {{n.recommendation.assigned}}
            </small>
            <small v-if="n.after.length"><br>{{tr('前置','Inputs')}} · {{n.after.map((id:string)=>ticket.impact.affected.find((s:any)=>(s.node_id??s.id)===id)?.title??id).join(' / ')}}</small>
          </p>
          <button :disabled="busy" @click="send(true)">{{ticket.payload.action==='instantiate'?tr('确认创建并发布就绪步骤','Confirm creation and publish ready steps'):tr('确认执行','Confirm')}}</button>
          <button :disabled="busy" @click="clearForm()">{{tr('取消','Cancel')}}</button>
        </div>
      </details>
      <details :key="'records-'+current.id">
        <summary>{{tr('编号、版本与设备记录','Identifiers, versions and devices')}}</summary>
        <p>{{current.number}} · {{tr('任务版本','Task version')}} v{{status.version}}
          <template v-if="status.delivery"> · {{tr('交付版本','Delivery')}} v{{status.delivery.version}} · {{fmtDate(status.delivery.at)}}</template>
        </p>
        <p v-for="s in status.sessions" :key="s.cursor">{{tr('会话','Session')}} {{s.sequence}} · {{s.session_alias}} · {{s.step_id}} · {{s.attempt_id}} · {{s.current?tr('最近一次执行','Latest attempt'):tr('历史','History')}}</p>
        <template v-if="view.flow"><p v-for="n in view.flow.nodes.filter((n:any)=>n.delivery_version)" :key="n.id">{{n.number}} · {{n.title}} · {{tr('交付版本','Delivery')}} v{{n.delivery_version}}</p></template>
        <p v-if="status.state!=='unknown'">{{tr('设备状态','Device status')}} · {{label(status.state)}}</p>
        <p v-if="status.failure&&finished">{{label(status.failure)}}</p>
        <p v-if="status.policy.timeout_minutes">{{tr('并发上限','Concurrency')}} {{status.policy.concurrency}} · {{tr('超时分钟','Timeout in minutes')}} {{status.policy.timeout_minutes}} · {{tr('重试次数','Retries')}} {{status.policy.retries}} / {{status.policy.retry_limit}} · {{fmtDate(status.policy.deadline)}}</p>
        <p v-if="status.device">{{status.device.client}} · {{label(status.device.mode)}} · {{tr('设备心跳','Device heartbeat')}} {{fmtDate(status.device.last_seen_at)}}</p>
        <p v-if="status.since">{{fmtDate(status.since)}} → {{fmtDate(status.expires_at)}}</p>
      <p v-if="status.cost!=null">{{tr('本次执行费用（执行端上报）','Attempt cost reported by executor')}} · {{status.cost.currency}} {{status.cost.amount_micros / 1000000}} · {{status.cost.source}}</p>
      <p>{{tr('设备在线或持有租约不能证明正在工作。请求停止后，原端仍可能运行。','Connectivity and leases do not prove activity. Work may continue after a stop request.')}}</p>
      <details v-if="view.own && (view.agents.length || view.conflicts?.length)">
        <summary>{{tr('可用设备与限制','Device availability')}} · {{view.agents.length}} {{tr('可用','available')}}</summary>
        <p v-for="d in [...view.agents,...(view.conflicts||[])]" :key="d.device_id">
          {{d.client}} · {{d.device_id.slice(-6)}} · {{label(d.reason)}}
        </p>
      </details>
        <nav v-if="finished">
          <a v-if="canManageDevices" href="/automation">{{tr('任务订阅','Task subscriptions')}}</a>
          <a v-if="workflowHref" :href="workflowHref">{{tr('编辑流程模板','Edit templates')}}</a>
        </nav>
      </details>
    </article>
    <p v-else-if="view&&visible.rows.length&&!inResults">{{tr('请从本页选择任务查看进度。','Select a task on this page to see its progress.')}}</p>
  </div>
  <DeviceManager v-if="devices&&canManageDevices" :tasks="tasks" @close="devices=false" @changed="load()"/>
</main>
</FeatureWorkspace>
</template>
<style scoped>

aside button .attention{color:#995517;font-weight:600;margin-left:6px}
nav{margin-bottom:12px}nav a{color:#176955}header,form,nav{display:flex;flex-wrap:wrap;align-items:center;gap:10px}h2{margin-right:auto}
.layout{display:grid;grid-template-columns:minmax(215px,28%) minmax(0,1fr);gap:14px}
aside{align-self:start}
.paging{display:flex;align-items:center;gap:8px;min-height:38px;border-bottom:1px solid var(--line)}
.paging small:first-child{margin-right:auto}
.execution .layout .paging button{padding:0 9px;font-size:18px;min-height:26px;line-height:24px;border:none}
.execution .layout aside>button{width:100%}
aside>button span{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.execution .layout .back-list{display:none}
h3[tabindex],.paging{scroll-margin-block:72px}
h3[tabindex]:focus,.paging:focus{outline:none}
article,aside{min-width:0;padding:0}
aside{gap:0;border-top:1px solid var(--line);padding-right:14px}
article nav{font-size:13px;gap:8px 18px}
article details>summary{padding:8px 0;color:var(--muted);cursor:pointer}
article details[open]>summary{font-weight:600;color:var(--ink)}
header label{margin-right:auto}

.session-steps{padding:0;margin:0;list-style:none}
.session-steps li{padding:9px 0;border-bottom:1px solid var(--line)}
.step-meta{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px}
.step-meta span{color:var(--accent);font-size:13px}
.step-meta span.failed{color:#9f3217}
.step-meta time{margin-left:auto;font-size:13px;color:var(--muted);font-variant-numeric:tabular-nums}
.session-steps li p{margin:4px 0 0;white-space:pre-wrap}
@container (max-width:560px){.step-meta time{width:100%}}
.execution .layout aside>button{border:0;border-bottom:1px solid var(--line);border-radius:0;display:block;text-align:left;flex-shrink:0;height:auto;white-space:normal;overflow-wrap:anywhere;line-height:1.55;padding:10px 9px}
.execution .layout aside>button[aria-current=true]{box-shadow:inset 3px 0 var(--accent);background:#eff7f4;color:var(--accent)}
article p{margin:7px 0;overflow-wrap:anywhere}
@container (max-width:680px){.layout{grid-template-columns:minmax(0,1fr)}aside{padding-right:0}.execution .layout .back-list{display:inline-block;color:var(--accent);border:none;padding-left:0}}
button,input,select{border:1px solid #bdcfce;border-radius:6px;background:#fff;padding:8px;color:inherit;max-width:100%}
button{cursor:pointer;text-align:left}button:disabled{opacity:.55}
section h3{font-size:15px;margin:12px 0 4px}section{margin-top:18px;border-top:1px solid #d6e4df}p,small{font-size:14px}p[role=alert]{color:#9f3217}
@media(max-width:740px){
  .layout{grid-template-columns:1fr}
  .layout.task-open>aside,.layout:not(.task-open)>article,.layout>p{display:none}
  .execution .layout .back-list{display:inline-block;color:var(--accent);border:none;padding-left:0}
  .execution{padding:8px}
}
</style>
