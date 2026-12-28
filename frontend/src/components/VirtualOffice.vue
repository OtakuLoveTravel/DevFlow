<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,shallowRef,watch} from 'vue'
import {useRouter} from 'vue-router'
import {api,query} from '../api/client'
import {locale,t} from '../i18n'
import {leaveLabel,overlapsLeave} from '../leave'
import {calendarDay} from '../workCalendar'
import {statusLabel} from '../domain'
import {useWorkspace} from '../stores/workspace'
import {type OfficeDesk,focusRunningSession,historicalDesks,newHandoffs,type OfficeSnapshot,type OfficeHandoff} from '../office'
import OfficeDecisions from './OfficeDecisions.vue'
import {downstreamLabels} from '../officeNext'
import OfficeDirectory from './OfficeDirectory.vue'
import {officeActions as actions,workIndex,memberTasks,agentGroups,type OfficeList} from '../officeWork'
import OfficeBrowser from './OfficeBrowser.vue'
import OfficeAgents from './OfficeAgents.vue'
import OfficeFlow from './OfficeFlow.vue'
import DeskActivity from './DeskActivity.vue'
import OfficeFloor from './OfficeFloor.vue'
import {useOfficeEnvironment} from '../officeEnvironment'
import {castFor,teamList,inDepartment} from '../officeRoster'
import OfficeInbox from './OfficeInbox.vue'
import OfficeTemplates from './OfficeTemplates.vue'

const store=useWorkspace(), router=useRouter()
const project=ref(''), selected=ref(''), loading=ref(false), error=ref('')
const snapshot=shallowRef<OfficeSnapshot|null>(null)
const environment=useOfficeEnvironment(()=>!!snapshot.value)
const events=shallowRef<OfficeHandoff[]>([])
const filter=ref(''), mode=ref('all'), screen=ref(false), tools=ref(false)
const replayId=ref('')
const tr=(zh:string,en:string)=>locale.value==='en-US'?en:zh
const department=ref(''),role=ref('')
const drawer=ref(false),tab=ref('工作队列')
const browser=ref<OfficeList|''>(''),flowTask=ref('')
const projects=computed(()=>store.projectOptions.map(p=>({id:p.id,name:p.name})))
const filtered=computed(()=>!!(project.value||department.value||role.value||filter.value||mode.value!=='all'))
const cast=computed(()=>castFor(snapshot.value?.desks??[]))
const focused=ref(''),lastSync=ref('')
const requested=computed(()=>{
 const route=router?.currentRoute?.value
 if(route?.path!=='/office'||!('task' in route.query))return undefined
 return typeof route.query.task==='string'?route.query.task:''
})
const linkedNode=computed(()=>focused.value?snapshot.value?.nodes.find(n=>n.id===focused.value):undefined)
const missing=ref(false)
const linkedDesk=computed<OfficeDesk|undefined>(()=>{
 const node=linkedNode.value
 if(!node)return
 // 已完成的任务不在在办队列中，按已授权的节点关联人定位。待认领不能归给发起人。
 const ids=node.needs_claim?[]:(node.status==='pending_review'||node.needs_review)?[node.acceptor_id]:
   ['accepted','cancelled'].includes(node.status)?[node.assignee_id,node.deliveries.at(-1)?.from_id,node.acceptor_id]:[node.assignee_id]
 for(const id of ids){
  const desk=all.value.find(d=>d.id===id)
  if(desk)return desk
 }
 return {id:node.needs_claim?'@inbox':'@history',name:node.needs_claim?t('公共收件位')+' · '+t('待认领'):tr('任务记录','Task history'),
   current:null,queue:[],waiting:[],complete:false}
})
let routePending=true
function showRequested(){
 if(!routePending)return
 routePending=false
 const id=requested.value
 if(id===undefined||screen.value||!snapshot.value)return
 if(!id||!snapshot.value.nodes.some(n=>n.id===id)){missing.value=true;return}
 clearFilters()
 focused.value=id
 selected.value=linkedDesk.value?.id??''
 tab.value='步骤回放'
 drawer.value=true
}
function inspect(id:string){
 if(screen.value||point.value>=0)return
 browser.value=''
 tools.value=false
 if(!desks.value.some(d=>d.id===id))clearFilters()
 if(id!==selected.value)focused.value=''
 selected.value=id;flowTask.value='';tab.value='工作队列';drawer.value=true
}
function browse(list:OfficeList){
 if(screen.value||point.value>=0||!snapshot.value)return
 browser.value=list
}
function confirmSearch(e:KeyboardEvent){
 if(e.isComposing)return
 // 关闭抽屉会把焦点还给查找按钮，避免同一个回车再次激活它。
 e.preventDefault()
 tools.value=false
}
function startReplay(){
 const steps=new Set(timeline.value.map(s=>s.id))
 const record=recent.value.find(h=>h.recorded!==false&&h.step_id&&steps.has(h.step_id))
 tools.value=false
 clearFilters()
 replayId.value=record?.step_id??timeline.value.at(-1)?.id??''
}
function seek(offset:number){
 const at=point.value<0?timeline.value.length-1:point.value
 replayId.value=timeline.value[at+offset]?.id??''
}

const timeline=computed(()=>(linkedNode.value?[linkedNode.value]:snapshot.value?.nodes??[]).flatMap(n=>n.steps.map(s=>({...s,node:n})))
 .sort((a,b)=>a.at.localeCompare(b.at)||a.id.localeCompare(b.id)))
const point=computed(()=>timeline.value.findIndex(s=>s.id===replayId.value))
const event=computed(()=>timeline.value[point.value<0?timeline.value.length-1:point.value])
const seating=computed(()=>{
 const data=snapshot.value
 if(!data)return []
 if(point.value<0)return data.desks
 // 回放仅用当前有权查看的团队关系确定位置，不把当前队列、假期或会话带入历史。
 const profiles=new Map(data.desks.map(d=>[d.id,d.profile]))
 return historicalDesks(data,replayId.value).map(d=>({...d,profile:profiles.get(d.id)}))
})
const all=computed(()=>seating.value.map(d=>{
 if(!screen.value&&point.value<0){
  const today=calendarDay(new Date())
  const leave=store.leaveByUser.get(d.id)?.find(period=>overlapsLeave(period,today,today))
  if(leave)d={...d,leave:leaveLabel(leave.kind)}
 }
 const active=d.parallel?.find(item=>item.id===focused.value)
 if(!active||!d.current)return focusRunningSession(d)
 // 直达并行任务只切换本地显示焦点，不调整排队顺序。
 return {...d,current:active,parallel:[d.current,...d.parallel??[]].filter(item=>item.id!==active.id)}
}))
const roster=computed(()=>all.value.filter(d=>d.profile?.active!==false||d.current||d.queue.length||d.waiting.length))
const departments=computed(()=>teamList(roster.value))
function clearFilters(){
 department.value='';role.value='';filter.value='';mode.value='all'
}
const desks=computed(()=>((focused.value||point.value>=0)&&!screen.value?all.value:roster.value).filter(d=>{
 if(!inDepartment(d,department.value))return false
 if(role.value==='lead'){
  if(!d.profile?.teams.some(team=>team.role==='manager'&&(!department.value||department.value===team.id)))return false
 }else if(role.value&&role.value!==d.profile?.role)return false
 const items=[d.current,...d.parallel??[],...d.queue,...d.waiting].filter(Boolean)
 const q=filter.value.trim().toLowerCase()
 if(q&&![d.name,...(d.profile?.teams.map(team=>team.name)??[]),...items.flatMap(i=>[i?.number,i?.title,i?.position,i?.mode,...(i?.sessions??[]).flatMap(s=>[s.session_alias,s.step_id,s.client])])].some(v=>v?.toLowerCase().includes(q)))return false
 return mode.value==='all'||mode.value==='blocked'&&items.some(i=>i?.blocked)||
  mode.value==='review'&&items.some(i=>i?.role==='review')||mode.value==='working'&&d.current||
  mode.value==='lost'&&items.some(i=>i?.sessions?.some(s=>s.current&&s.state==='unknown'))||
  mode.value==='waiting'&&d.waiting.length>0
}))
const inbox=computed(()=>point.value<0&&!department.value&&!role.value&&!filter.value.trim()&&mode.value==='all'?
 snapshot.value?.unassigned:undefined)
const work=computed(()=>workIndex(desks.value,inbox.value))
watch([screen,project],()=>{
 browser.value=''
 events.value=[]
 clearFilters();tools.value=false;drawer.value=false;missing.value=false;replayId.value=''
},{flush:'sync'})
watch(drawer,open=>{if(!open){focused.value='';flowTask.value=''}},{flush:'sync'})
watch(requested,()=>{
 if(router.currentRoute.value.path!=='/office')return
 browser.value=''
 tools.value=false;drawer.value=false;focused.value='';selected.value='';missing.value=false;replayId.value=''
 routePending=requested.value!==undefined
 if(requested.value!==undefined&&project.value){project.value='';return}
 if(requested.value!==undefined){clear();void refresh()}
})
watch(snapshot,data=>{
 if(!data)return
 if(replayId.value&&point.value<0)replayId.value=''
 if(department.value&&department.value!=='@other'&&!departments.value.some(([id])=>id===department.value))department.value=''
 if(drawer.value&&focused.value){
  if(!linkedNode.value){drawer.value=false;selected.value='';missing.value=true}
  else selected.value=linkedDesk.value?.id??''
 }else if(drawer.value&&!desks.value.some(d=>d.id===selected.value))drawer.value=false
})
const mine=computed(()=>all.value.find(d=>d.id===store.user?.id)??null)
const chosen=computed(()=>{
 if(drawer.value&&focused.value)return linkedDesk.value
 const match=desks.value.find(d=>d.id===selected.value)
 if(drawer.value)return match
 return match??desks.value.find(d=>d.id===mine.value?.id)??desks.value[0]
})
const names=computed(()=>new Map<string,string>([['@inbox',t('公共收件位')],...all.value.map(d=>[d.id,d.name] as const)]))
const recent=computed(()=>snapshot.value?.handoffs.slice().reverse()??[])
const related=computed(()=>drawer.value&&!focused.value&&snapshot.value&&chosen.value?memberTasks(snapshot.value,chosen.value):[])
const agents=computed(()=>chosen.value?agentGroups(chosen.value,related.value):[])
function showFlow(id:string){
 if(!related.value.some(n=>n.id===id))return
 flowTask.value=id
 tab.value='个人流转'
}
watch(related,nodes=>{if(flowTask.value&&!nodes.some(n=>n.id===flowTask.value))flowTask.value=''})
const handover=computed(()=>event.value?snapshot.value?.handoffs.find(h=>h.step_id===event.value?.id):undefined)
const rechecks=computed(()=>new Set(snapshot.value?.nodes.filter(n=>n.needs_review).map(n=>n.id)))
const liveRecheck=computed(()=>point.value<0&&event.value?.node.needs_review===true)
const livePhase=computed(()=>{
 const task=event.value?.node
 const signal=event.value?.signal
 if(liveRecheck.value)return tr('需要重新核对前置成果','Check prerequisite deliveries again')
 if(point.value>=0&&signal)return signal.session_alias+' · '+signal.summary
 if(point.value>=0||task?.status!=='in_progress')return ''
 if(task.transfer)return t(task.transfer==='ready'?'已停机，等待接力':'交接冻结，等待停机')
 return task.sessions.find(s=>s.current&&s.state==='running')?.summary??''
})
const downstream=computed(()=>{
 const task=event.value?.node
 if(point.value>=0||!task||task.status!=='accepted'||!snapshot.value||screen.value)return []
 return downstreamLabels(task,snapshot.value.nodes,names.value,locale.value)
})
const nextStep=computed(()=>{
 const e=event.value
 if(!e)return '—'
 const task=e.node
 const target=names.value.get(handover.value?.to_id??'')
 if(point.value<0&&task.status==='cancelled')return t('终止')
 if(liveRecheck.value){
  const reviewer=names.value.get(task.acceptor_id??'')||tr('验收人未知','Reviewer unknown')
  return tr('交付待复核','Recheck delivery')+' · '+reviewer
 }
 if(point.value<0&&task.status==='accepted')return downstream.value[0]||t('验收通过')
 if(point.value>=0&&e.action==='authorize_relay')return t('等待自动领取')
 if(point.value>=0&&e.action==='reserve_codex_successor')return t('等待后继会话领取')
 if(point.value>=0&&e.action==='revoke_relay')return t('已撤销')
 if(point.value>=0&&e.action==='save_handoff')return t('确认停机')
 if(point.value>=0&&e.action==='confirm_handoff_stop')return t('等待接力')
 if(point.value>=0&&['receive_handoff','claim_codex_relay'].includes(e.action))return names.value.get(e.actor_id)??t('历史接收人未知')
 if(point.value>=0&&e.signal)return e.signal.state==='running'?(names.value.get(e.actor_id)??'—'):t('历史接收人未知')
 if(point.value<0&&task.transfer)return (names.value.get(task.assignee_id??'')??'—')+' · '+t(task.transfer==='ready'?'等待接力':'确认停机')
 if(e.action==='accept'&&point.value>=0)return t('验收通过')
 if(handover.value?.to_id==='@inbox')return t('待认领')
 if(target)return target+' · '+t(e.action==='submit'?'待验收':'待处理')
 if(point.value>=0)return t('历史接收人未知')
 return names.value.get((task.status==='pending_review'?task.acceptor_id:task.assignee_id)??'')??t('待认领')
})
const executionLabels:Record<string,string>={
 leased:'已持有执行权',pending:'等待设备领取',failed:'派单失败',expired:'派单或租约已过期',
 inactive:'租约已结束',invalid:'租约已失效',revoked:'凭证已失效'
}
const clock=(value:string)=>new Date(value).toLocaleString(locale.value,{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',timeZone:'Asia/Shanghai'})
function openRecord(record:OfficeHandoff){
 const match=snapshot.value?.nodes.find(n=>n.id===record.task_id)
 if(!match)return
 const version=record.version
 const delivery=version?match.deliveries.find(d=>d.version===version):undefined
 return open(record.task_id,delivery?.id)
}
function open(id:string,delivery?:string){
 if(!snapshot.value?.nodes.some(n=>n.id===id))return
 return router.push({path:'/tasks/'+encodeURIComponent(id),query:delivery?{delivery}:undefined})
}
const sections=computed(()=>[
 {label:t('当前在做'),items:chosen.value?.current?[chosen.value.current,...(chosen.value.parallel??[])]:[]},
 {label:t('排队中'),items:chosen.value?.queue??[]},
 {label:t('等待与验收'),items:chosen.value?.waiting??[]}
])
let controller:AbortController|undefined, timer:number|undefined
function clear(){
 browser.value=''
 replayId.value=''
 tools.value=false
 drawer.value=false
 snapshot.value=null
 events.value=[]
}
function stop(){
 window.clearTimeout(timer)
 controller?.abort()
 controller=undefined
 loading.value=false
}
async function refresh(){
 stop()
 if(document.hidden)return
 const request=new AbortController()
 controller=request
 loading.value=true
 const timeout=window.setTimeout(()=>request.abort(),15000)
 try{
  const data:OfficeSnapshot=await api('/team-flow'+query({project_id:project.value}),'GET',undefined,{signal:request.signal})
  if(controller!==request)return
  if(data.viewer_id!==store.user?.id){
   clear()
   window.location.reload()
   return
  }
  events.value=screen.value||point.value>=0?[]:newHandoffs(snapshot.value?.handoffs??null,data.handoffs,snapshot.value?.as_of)
  const first=!snapshot.value
  lastSync.value=data.as_of
  snapshot.value=data
  if(first)showRequested()
  error.value=''
 }catch{
  if(controller!==request)return
  clear()
  error.value='无法同步工位，请检查登录状态或项目权限'
 }finally{
  window.clearTimeout(timeout)
  if(controller===request){
   loading.value=false
   timer=window.setTimeout(refresh,5000)
  }
 }
}
function reset(){
 clear()
 selected.value=''
 error.value=''
 lastSync.value=''
 void refresh()
}
watch(project,reset)
function exitWall(e:KeyboardEvent){
 if(e.key==='Escape'&&screen.value)screen.value=false
}
function visibilityChanged(){
 if(document.hidden){routePending=routePending||!!focused.value;stop();clear()}
 else void refresh()
}
onMounted(()=>{
 document.addEventListener('visibilitychange',visibilityChanged)
 document.addEventListener('keydown',exitWall)
 void refresh()
})
onUnmounted(()=>{
 stop()
 document.removeEventListener('visibilitychange',visibilityChanged)
 document.removeEventListener('keydown',exitWall)
})
</script>

<template>
 <div class="office" :class="{wall:screen}">
  <p v-if="!snapshot&&!error" class="empty" role="status">{{t('正在读取工位')}}</p>
  <p v-if="error" role="alert">{{t(error)}} <span v-if="lastSync">{{t('同步于 {time}',{time:clock(lastSync)})}}</span>
   <button type="button" :disabled="loading" @click="refresh">{{t('刷新')}}</button>
  </p>
  <button v-if="screen&&!snapshot" @click="screen=false">{{t('退出大屏')}}</button>
  <template v-if="snapshot">
   <p v-if="missing&&!screen" role="alert">{{tr('所选任务不可用或不在当前可见范围内。','The selected task is unavailable or outside your access.')}}</p>
   <OfficeFloor :key="String(screen)" :desks="desks" :environment="environment" :cast="cast" :handoffs="events" :authorized="snapshot.handoffs"
    :department="department" :masked="screen" :selected="drawer?chosen?.id:undefined" :history-mode="point>=0"
    :replay="point>=0?handover:undefined" :inbox-count="inbox?.length" :work="work" @browse="browse"
    :accepted-by="!liveRecheck&&event?.action==='accept'?event.actor_id:undefined" @select="inspect">
    <button v-if="screen" class="lens" type="button" :aria-label="t('退出大屏')" :title="t('退出大屏')" @click="screen=false">
     <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M5 5L19 19M5 19L19 5"/></svg>
    </button>
    <button v-else-if="point<0" type="button" class="lens" :class="{filtered}" :aria-label="tr('查找与记录','Find and review')"
     :title="tr('查找与记录','Find and review')" @click="tools=true">
     <svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="10.5" cy="10.5" r="7"/><path d="M16 16L21 21"/></svg>
    </button>
    <template #empty>
     <div class="vacant" role="status">
      {{!screen&&filtered?t('没有符合条件的工位'):tr('暂无可见工位','No visible desks')}}
      <button v-if="!screen&&filtered" @click="clearFilters();project=''">{{t('清除筛选')}}</button>
     </div>
    </template>
   </OfficeFloor>
    <div class="of-summary" v-if="!screen&&point>=0&&event">
     <div><small>{{t('历史')}}</small>
      <strong>{{event.node.number}} {{event.delivery_version?'v'+event.delivery_version:handover?.version?'v'+handover.version:''}} · {{livePhase||[names.get(event.actor_id),t(actions[event.action]??event.action)].join(' ')}} · {{event.node.title}}</strong>
     </div>
     <div><small>{{t('下一步 · 接手人')}}</small><strong>{{nextStep}}</strong></div>
     <nav>
      <button :disabled="point===0||timeline.length<2" @click="seek(-1)" :aria-label="t('上一步')">←</button>
      <button :disabled="point===timeline.length-1" @click="seek(1)" :aria-label="t('下一步')">→</button>
      <time>{{clock(event.at)}}</time>
      <input type="range" min="0" :max="timeline.length-1" :value="point" :aria-label="t('回看工作事件')"
       @input="replayId=timeline[Number(($event.target as HTMLInputElement).value)]?.id??''"/>
      <span>{{point+1}} / {{timeline.length}}</span>
      <button @click="replayId=''">{{t('回到最新')}}</button>
     </nav>
    </div>
   <template v-if="!screen&&point<0">
    <el-dialog v-if="browser" :model-value="true" @update:model-value="browser=''" width="min(760px,96vw)" align-center
     :title="browser==='people'?t('员工列表'):tr('任务查询','Find tasks')">
     <OfficeBrowser :scoped="!!(department||role||filter.trim()||mode!=='all')" :initial="browser" :snapshot="snapshot" :desks="desks" :projects="projects" :work="work" @select="inspect" @open="open"/>
    </el-dialog>
    <el-drawer v-if="tools" v-model="tools" size="min(580px,96vw)" :title="tr('查找与记录','Find and review')">
     <div class="lookup">
      <header class="filters">
       <input v-model="filter" type="search" :placeholder="t('员工、岗位、工具、任务或会话')" :aria-label="t('员工、岗位、工具、任务或会话')" @keydown.enter="confirmSearch"/>
       <select v-model="project" :aria-label="t('筛选项目')">
        <option value="">{{ t('全部项目') }}</option>
        <option v-for="p in store.projectOptions" :key="p.id" :value="p.id">{{p.name}}</option>
       </select>
       <select v-model="department" :aria-label="tr('部门','Department')">
        <option value="">{{tr('全部部门','All departments')}}</option>
        <option v-for="[id,name] in departments" :key="id" :value="id">{{name}}</option>
        <option v-if="roster.some(d=>!d.profile?.teams.length)" value="@other">{{tr('未显示部门','No visible team')}}</option>
       </select>
       <select v-model="role" :aria-label="tr('角色','Role')">
        <option value="">{{tr('全部角色','All roles')}}</option>
        <option value="lead">{{tr('部门负责人','Team lead')}}</option>
        <option v-for="(name,key) in {admin:'管理员',manager:'主管',member:'成员',viewer:'只读成员'}" :key="key" :value="key">{{t(name)}}</option>
       </select>
       <select v-model="mode" :aria-label="t('工位筛选')">
        <option value="all">{{t('全部工位')}}</option>
        <option value="working">{{t('进行中')}}</option>
        <option value="blocked">{{t('阻塞')}}</option>
        <option value="review">{{t('待验收')}}</option>
        <option value="lost">{{t('信号未知')}}</option>
        <option value="waiting">{{tr('等待处理','Waiting')}}</option>
       </select>
      </header>
      <header>
       <small>{{t('可见工位 {count}',{count:desks.length})}}</small>
       <button v-if="filtered" @click="clearFilters();project=''">{{t('清除筛选')}}</button>
       <button v-if="timeline.length" class="replay" @click="startReplay">{{tr('交接回放','Replay handoffs')}}</button>
       <button @click="screen=true">{{t('脱敏大屏')}}</button>
      </header>
      <OfficeDecisions :snapshot="snapshot" @task="open" @execution="id=>router.push({path:'/feature-05',query:{task:id}})"/>
      <details v-if="event" class="progress">
       <summary>{{t('最新进展')}}</summary>
       <strong>{{event.node.number}} · {{event.node.title}}</strong>
       <p>{{livePhase||[names.get(event.actor_id),t(actions[event.action]??event.action)].join(' ')}}</p>
       <small>{{t('下一步 · 接手人')}}</small>
       <p>{{nextStep}}</p>
       <p v-for="item in downstream.slice(1)" :key="item">{{item}}</p>
      </details>
      <details v-if="recent.length">
       <summary>{{t('交接记录')}} ({{recent.length}})</summary>
       <div class="recent">
        <button class="item" v-for="e in recent" :key="e.id" @click="openRecord(e)">
         <span>{{e.number}} {{t(actions[e.kind??'submit']??e.kind??'')}} {{e.version?'v'+e.version:''}} · {{names.get(e.from_id)}} → {{e.recorded===false?t('历史接收人未知'):names.get(e.to_id)}}</span>
         <small>{{clock(e.at)}}</small>
        </button>
       </div>
      </details>
      <OfficeInbox v-if="store.user" :desk="mine" @open="open"/>
      <details v-for="key in ['员工列表','岗位实例','项目泳道']" :key="key">
       <summary>{{t(key)}}</summary>
       <OfficeDirectory :snapshot="snapshot" :desks="desks" :projects="projects"
        :lanes="key==='项目泳道'" :positions="key==='岗位实例'" @select="inspect" @open="open"/>
      </details>
      <details><summary>{{t('查看流程模板与预演')}}</summary><OfficeTemplates/></details>
      <small v-if="environment.city">
       {{environment.city}} · {{environment.timezone||tr('本机时间','Local time')}}
       <template v-if="environment.weather">
        · {{environment.weather.temperature}} °C · <a href="https://open-meteo.com/" target="_blank" rel="noopener noreferrer">Open-Meteo</a>
       </template>
       <template v-else> · {{tr('暂无天气数据','Weather unavailable')}}</template>
      </small>
      <small>{{t('同步于 {time}',{time:clock(snapshot.as_of)})}}</small>
     </div>
    </el-drawer>
    <el-drawer v-if="chosen&&drawer" v-model="drawer" size="min(660px,96vw)" :title="store.assignmentLabel(chosen)">
     <header class="tabs">
      <button v-for="key in focused?['步骤回放','任务流转','会话与尝试','交付版本']:['工作队列','Agent 任务','个人流转','步骤回放','会话与尝试','交付版本']" :key="key" :aria-pressed="tab===key" @click="tab=key">{{t(key)}}</button>
     </header>
     <template v-if="tab==='工作队列'">
      <div v-if="agents.length" class="picks">
       <button @click="tab='Agent 任务'">{{tr('参与执行的 Agent','Participating agents')}} · {{agents.length}} →</button>
       <small>{{agents.slice(0,3).map(g=>g.name).join(' / ')}}{{agents.length>3?' …':''}}</small>
      </div>
      <p class="empty" v-if="!sections.some(g=>g.items.length)">{{t('无可见在办')}}</p>
      <section v-for="group in sections.filter(g=>g.items.length)" :key="group.label">
       <h4>{{group.label}} ({{group.items.length}})</h4>
       <div class="queue-row" v-for="item in group.items" :key="item.id">
        <button class="item" @click="open(item.id)">
        <span>{{item.number}} · {{item.title}}</span>
        <small>{{rechecks.has(item.id)?tr('交付待复核','Recheck delivery'):item.transfer?t(item.transfer==='ready'?'已停机，等待接力':'交接冻结，等待停机'):item.needs_claim?t('待认领'):item.blocked?t('阻塞'):item.role==='review'?t('待验收'):statusLabel(item.status)}}
         <span v-if="item.execution && executionLabels[item.execution.state]"> · {{t(executionLabels[item.execution.state])}}</span>
         · {{clock(item.updated_at)}}
        </small>
        </button>
        <button class="flow-link" @click="showFlow(item.id)">{{tr('查看流转','View timeline')}} →</button>
       </div>
      </section>
     </template>
     <OfficeAgents v-else-if="tab==='Agent 任务'" :groups="agents" @open="open" @flow="showFlow"/>
     <OfficeFlow v-else-if="tab==='个人流转'" :snapshot="snapshot" :nodes="related" :member-id="chosen.id" :initial="flowTask" @select="flowTask=$event" @open="open"/>
     <OfficeFlow v-else-if="tab==='任务流转'&&linkedNode" :snapshot="snapshot" :nodes="[linkedNode]" single @open="open"/>
     <DeskActivity v-else :snapshot="snapshot" :desk="chosen" :initial="focused||flowTask" :linked="!!focused" :tab="tab" @select="flowTask=$event" @open="open"/>
    </el-drawer>
   </template>
  </template>
 </div>
</template>
<style scoped>
.office{display:flex;flex-direction:column;flex:1 1 auto;min-height:360px;gap:6px;color:#1d302c;font-size:14px;line-height:1.5}
.office.wall{position:fixed;inset:0;z-index:5000;background:white;padding:12px;overflow:auto}
.lens{position:relative;border:0;flex:none;width:40px;height:40px;border-radius:50%;background:transparent;display:grid;place-items:center;pointer-events:auto;color:#1e564e}
.lens:before{content:"";position:absolute;left:-2px;height:18px;width:1px;background:#30473e2b}
.lens svg{width:20px;height:20px;stroke:currentColor;stroke-width:2;stroke-linecap:round;fill:none}
.lens.filtered:after{content:'';position:absolute;right:2px;top:0;width:9px;height:9px;background:#ef9c39;border-radius:50%;border:2px solid white}
.vacant{pointer-events:auto;position:absolute;top:60%;left:50%;transform:translate(-50%,-50%);background:#fffef1ef;padding:12px 18px;border-radius:14px;text-align:center}
.vacant button,[role=alert] button{color:#166553;border:0;background:none}
.lookup{display:flex;flex-direction:column;gap:16px}
.lookup .filters{display:grid;grid-template-columns:1fr 1fr}
.lookup .filters input{grid-column:1/-1}
.lookup .replay{margin-inline-start:auto}
header,.item,.of-summary nav{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
header span,small,.of-summary nav,.empty{font-size:13px;color:#667772}
header input{flex:1 1 185px;min-width:0}
header select{max-width:100%;text-overflow:ellipsis}
button,select,input{font:inherit;min-width:0;max-width:100%;box-sizing:border-box}
button,summary,select{cursor:pointer}
header button,header select,header input,.of-summary button,.empty button{border:1px solid #dfe7e4;border-radius:6px;background:white;color:#1d302c;padding:5px 10px;min-height:32px}
button:enabled:hover,button:focus-visible{background:#f1f7f5;color:#166553}
button:disabled{opacity:.55;cursor:default}
header.tabs{gap:4px;border-bottom:1px solid #dfe7e4;padding-bottom:8px}
.tabs button{font-size:13px;border-color:transparent}
.tabs button[aria-pressed=true]{background:#eaf5f1;color:#166553;font-weight:600}
.of-summary{padding:10px 14px;display:grid;grid-template-columns:3fr 2fr;gap:8px 16px;color:#1d302c;overflow-wrap:anywhere}
.progress p{margin:4px 0 8px}
.of-summary strong{display:block;font-weight:500}
.of-summary nav{grid-column:1/-1;font-variant-numeric:tabular-nums}
.of-summary input{flex:1;min-width:80px;accent-color:#166553}
.of-summary button{min-height:28px;padding:3px 8px}
.office-inbox{border-block:1px solid #dfe7e4;padding:12px 0}
.office-inbox,details{min-width:0;overflow-wrap:anywhere}
details{border-top:1px solid #dfe7e4;padding:10px 0 0}
h4{margin:16px 0 4px;font-size:13px;color:#667772}
.item,details>button{font:inherit;text-align:left;justify-content:space-between;border:0;background:none;padding:8px 0;width:100%;color:#166553;overflow-wrap:anywhere}
.picks,.queue-row{display:flex;align-items:center;gap:8px}
.picks{background:#f1f7f5;padding:10px 12px;margin-top:12px;border-radius:7px;flex-wrap:wrap}
.picks button,.flow-link{border:0;color:#166553;background:none;font-size:13px;padding:5px 0;flex:none}
.picks small{overflow-wrap:anywhere}
.queue-row .item{display:grid;gap:3px}
.item+.item,.queue-row+.queue-row{border-top:1px solid #dfe7e4}
.item span{min-width:0}
.recent{min-width:0}
summary{font-weight:600}details[open] summary{margin-bottom:8px}
.empty{margin:0;padding:16px 0;text-align:center}
[role=alert]{margin:0;color:#994522}
@media(max-width:720px){
 .of-summary{grid-template-columns:minmax(0,1fr)}
 .office.wall{padding:8px}
 .of-summary nav{gap:5px}
}
</style>
