<script setup lang="ts">
import {computed,nextTick,onMounted,onUnmounted,ref,shallowRef,watch} from 'vue'
import {useRouter} from 'vue-router'
import {api,query} from '../api/client'
import {locale,t} from '../i18n'
import {statusLabel} from '../domain'
import {useWorkspace} from '../stores/workspace'
import {decisionSince,type OfficeDesk,type OfficeNode,officeControlActions,focusRunningSession,historicalDesks,newHandoffs,type OfficeSnapshot,type OfficeHandoff} from '../office'
import OfficeDecisions from './OfficeDecisions.vue'
import {downstreamLabels} from '../officeNext'
import OfficeDirectory from './OfficeDirectory.vue'
import DeskActivity from './DeskActivity.vue'
import {officeDemo} from '../officeDemo'
import OfficeFloor from './OfficeFloor.vue'
import {preferences,teamList,inDepartment} from '../officeRoster'
import OfficeScene from './OfficeScene.vue'
import OfficeInbox from './OfficeInbox.vue'
import OfficeFocus from './OfficeFocus.vue'
import OfficeTemplates from './OfficeTemplates.vue'

const store=useWorkspace(), router=useRouter()
const demoHtml=computed(()=>officeDemo(locale.value))
const project=ref(''), selected=ref(''), loading=ref(false), error=ref('')
const snapshot=shallowRef<OfficeSnapshot|null>(null)
const events=shallowRef<OfficeHandoff[]>([])
const filter=ref(''), mode=ref('all'), screen=ref(false), demo=ref(false)
const replayId=ref('')
const tr=(zh:string,en:string)=>locale.value==='en-US'?en:zh
const department=ref(''),role=ref('')
const preferenceKey='office-display:'+store.user?.id
const settings=ref(preferences(null))
try{settings.value=preferences(localStorage.getItem(preferenceKey))}catch{/* Storage unavailable */}
watch(settings,value=>{
 try{localStorage.setItem(preferenceKey,JSON.stringify(value))}catch{/* Keep in memory */}
},{deep:true})
const view=ref('floor'),drawer=ref(false),tab=ref('工作队列'),showDisplay=ref(false)
const focused=ref(''),lastSync=ref('')
const sceneRoot=ref<HTMLElement>()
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
 view.value='scene'
 focused.value=id
 selected.value=linkedDesk.value?.id??''
 tab.value='步骤回放'
 drawer.value=true
 void nextTick(()=>{
  if(focused.value===id&&drawer.value&&!screen.value)
   sceneRoot.value?.querySelector<HTMLElement>('.of-seat[aria-pressed="true"]')?.scrollIntoView({block:'nearest'})
 })
}
function inspect(id:string){
 if(screen.value||point.value>=0)return
 if(!desks.value.some(d=>d.id===id))clearFilters()
 if(id!==selected.value)focused.value=''
 selected.value=id;tab.value='工作队列';drawer.value=true
}
function seek(offset:number){
 const at=point.value<0?timeline.value.length-1:point.value
 replayId.value=timeline.value[at+offset]?.id??''
}

const timeline=computed(()=>(linkedNode.value?[linkedNode.value]:snapshot.value?.nodes??[]).flatMap(n=>n.steps.map(s=>({...s,node:n})))
 .sort((a,b)=>a.at.localeCompare(b.at)||a.id.localeCompare(b.id)))
const point=computed(()=>timeline.value.findIndex(s=>s.id===replayId.value))
const event=computed(()=>timeline.value[point.value<0?timeline.value.length-1:point.value])
const all=computed(()=>(point.value>=0&&snapshot.value?historicalDesks(snapshot.value,replayId.value):snapshot.value?.desks??[]).map(d=>{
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
// 不把任务最后更新时间、设备心跳或断联时间当成当前等待的开始时间。
const waitingMinutes=computed(()=>{
 const minutes=new Map<string,number>()
 const data=snapshot.value
 if(!data)return minutes
 const cutoff=point.value>=0?timeline.value[point.value]:undefined
 const end=Date.parse(cutoff?.at??data.as_of)
 const nodes=new Map(data.nodes.map(n=>[n.id,n]))
 for(const desk of all.value)for(const item of desk.waiting){
  const node=nodes.get(item.id)
  if(!node||minutes.has(item.id))continue
  const at:OfficeNode=cutoff?{...node,status:item.status,transfer:item.transfer,needs_claim:!!item.needs_claim,
    blocked:item.blocked||item.status==='paused',sessions:[],steps:node.steps.filter(s=>s.at<cutoff.at||(s.at===cutoff.at&&s.id<=cutoff.id))}:node
  if(!at.blocked&&!at.transfer&&!at.needs_claim&&at.status!=='pending_review')continue
  const since=decisionSince(at)
  if(!since)continue
  const duration=end-Date.parse(since)
  if(duration>=0)minutes.set(item.id,duration/60000)
 }
 return minutes
})
function waitLabel(id:string){
 const value=waitingMinutes.value.get(id)
 if(value===undefined)return tr('等待起点未记录','Wait start not recorded')
 const minutes=Math.floor(value)
 return minutes<1?tr('等待不足 1 分钟','Waiting < 1 min'):tr('已等待 '+minutes+' 分钟','Waiting '+minutes+' min')
}
const desks=computed(()=>(view.value==='scene'&&!screen.value?all.value:roster.value).filter(d=>{
 if(!inDepartment(d,department.value))return false
 if(role.value==='lead'){
  if(!d.profile?.teams.some(team=>team.role==='manager'&&(!department.value||department.value===team.id)))return false
 }else if(role.value&&role.value!==d.profile?.role)return false
 const items=[d.current,...d.parallel??[],...d.queue,...d.waiting].filter(Boolean)
 const q=filter.value.trim().toLowerCase()
 if(q&&![d.name,...(d.profile?.teams.map(team=>team.name)??[]),...items.flatMap(i=>[i?.number,i?.title,i?.position,i?.mode,...(i?.sessions??[]).flatMap(s=>[s.session_alias,s.step_id,s.client])])].some(v=>v?.toLowerCase().includes(q)))return false
 return mode.value==='all'||mode.value==='blocked'&&d.waiting.some(i=>i.blocked)||
  mode.value==='review'&&items.some(i=>i?.role==='review')||mode.value==='working'&&d.current||
  mode.value==='lost'&&items.some(i=>i?.sessions?.some(s=>s.current&&s.state==='unknown'))||
  mode.value==='waiting'&&d.waiting.some(i=>(waitingMinutes.value.get(i.id)??0)>60)
}))
const visible=computed(()=>screen.value?all.value.map((d,i)=>({
 ...d,queue:d.queue.map(i=>({...i,number:''})),waiting:d.waiting.map(i=>({...i,number:''})),name:t('工位')+' '+(i+1),current:d.current?{...d.current,title:'',position:null,number:t('进行中')}:null
})):all.value)
const memberView=computed(()=>view.value==='floor'||screen.value||view.value==='members'||view.value==='scene')
watch([view,screen,project],()=>{clearFilters();showDisplay.value=false;drawer.value=false;missing.value=false},{flush:'sync'})
watch(drawer,open=>{if(!open)focused.value=''},{flush:'sync'})
watch(requested,()=>{
 if(router.currentRoute.value.path!=='/office')return
 drawer.value=false;focused.value='';selected.value='';missing.value=false;replayId.value=''
 routePending=requested.value!==undefined
 if(requested.value!==undefined&&project.value){project.value='';return}
 if(requested.value!==undefined){clear();void refresh()}
})
watch(snapshot,data=>{
 if(!data)return
 if(department.value&&department.value!=='@other'&&!departments.value.some(([id])=>id===department.value))department.value=''
 if(drawer.value&&focused.value){
  if(!linkedNode.value){drawer.value=false;selected.value='';missing.value=true}
  else selected.value=linkedDesk.value?.id??''
 }else if(drawer.value&&!desks.value.some(d=>d.id===selected.value))drawer.value=false
})
const counts=computed(()=>({
 running:desks.value.filter(d=>d.current).length,
 queue:desks.value.reduce((sum,d)=>sum+d.queue.length,0),
 waiting:desks.value.reduce((sum,d)=>sum+d.waiting.length,0)
}))
const mine=computed(()=>all.value.find(d=>d.id===store.user?.id)??null)
const chosen=computed(()=>{
 if(drawer.value&&focused.value)return linkedDesk.value
 const match=desks.value.find(d=>d.id===selected.value)
 if(drawer.value)return match
 return match??desks.value.find(d=>d.id===mine.value?.id)??desks.value[0]
})
const names=computed(()=>new Map<string,string>([['@inbox',t('公共收件位')],...all.value.map(d=>[d.id,d.name] as const)]))
const recent=computed(()=>snapshot.value?.handoffs.slice().reverse()??[])
const history=computed(()=>recent.value.filter(e=>e.to_id===chosen.value?.id||e.from_id===chosen.value?.id))
const actions:Record<string,string>={...officeControlActions,session_signal:'会话上报',claim:'认领',set_owners:'负责人',publish:'分派',reassign:'改派',start:'开始',submit:'提交验收',reject:'退回',accept:'验收通过',return_accepted:'验收后退回',progress:'更新进度',pause:'暂停',resume:'继续',cancel:'终止',record_test:'登记测试',authorize_relay:'授权自动接力',claim_codex_relay:'自动领取',reserve_codex_successor:'申请启动后继会话',revoke_relay:'撤销接力',save_handoff:'保存交接',confirm_handoff_stop:'确认停机',receive_handoff:'接力领取',release:'上线'}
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
 replayId.value=''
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
  events.value=point.value>=0?[]:newHandoffs(snapshot.value?.handoffs??null,data.handoffs,snapshot.value?.as_of)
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
function visibilityChanged(){
 if(document.hidden){routePending=routePending||!!focused.value;stop();clear()}
 else void refresh()
}
onMounted(()=>{
 document.addEventListener('visibilitychange',visibilityChanged)
 void refresh()
})
onUnmounted(()=>{
 stop()
 document.removeEventListener('visibilitychange',visibilityChanged)
})
</script>

<template>
 <div ref="sceneRoot" class="office" :class="{wall:screen}">
  <header>
   <select v-if="!screen" v-model="project" :aria-label="t('筛选项目')">
    <option value="">{{ t('全部项目') }}</option>
    <option v-for="p in store.projectOptions" :key="p.id" :value="p.id">{{p.name}}</option>
   </select>
   <template v-if="!screen&&snapshot&&view==='floor'">
    <button class="office-action" @click="view='scene'">{{tr('查看动画与回放','Animation and replay')}}</button>
    <button :aria-expanded="showDisplay" aria-controls="office-display" @click="showDisplay=!showDisplay">{{tr('布局与外观','Layout and appearance')}}</button>
   </template>
   <button v-if="!screen&&view==='scene'" class="office-action" @click="view='floor';replayId=''">{{tr('返回团队总览','Team overview')}}</button>
   <span class="sync" v-if="snapshot">{{t('可见工位 {count}',{count:desks.length})}}　{{t('同步于 {time}',{time:clock(snapshot.as_of)})}}</span>
   <button type="button" :disabled="loading" @click="refresh">{{loading&&!snapshot?t('加载中'):t('刷新')}}</button>
  </header>
  <p class="empty" v-if="!snapshot&&!error" role="status">{{t('正在读取工位')}}</p>
  <p v-if="error"  role="alert">{{t(error)}} <span v-if="lastSync">{{t('同步于 {time}',{time:clock(lastSync)})}}</span></p>
  <button v-if="screen&&!snapshot" @click="screen=false">{{t('退出大屏')}}</button>
  <template v-if="snapshot">
   <p v-if="missing&&!screen" role="alert">{{tr('所选任务不可用或不在当前可见范围内。','The selected task is unavailable or outside your access.')}}</p>
   <header class="filters">
    <select v-if="!screen" v-model="view" :aria-label="t('展示方式')" @change="replayId=''">
     <option value="floor">{{tr('团队总览','Team overview')}}</option>
     <option value="scene">{{t('虚拟办公室')}}</option>
     <option value="members">{{t('员工列表')}}</option>
     <option value="positions">{{t('岗位实例')}}</option>
     <option value="projects">{{t('项目泳道')}}</option>
    </select>
    <template v-if="!screen&&(view==='floor'||view==='members')">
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
    </template>
    <input v-if="!screen&&memberView" v-model="filter" type="search" :placeholder="t('员工、岗位、工具、任务或会话')" :aria-label="t('员工、岗位、工具、任务或会话')">
    <select v-if="memberView" v-model="mode" :aria-label="t('工位筛选')">
     <option value="all">{{t('全部工位')}}</option>
     <option value="working">{{t('进行中')}}</option>
     <option value="blocked">{{t('阻塞')}}</option>
     <option value="review">{{t('待验收')}}</option>
     <option value="lost">{{t('信号未知')}}</option>
     <option value="waiting">{{tr('已等待超过一小时','Waiting over one hour')}}</option>
    </select>
    <small v-if="!screen&&view==='members'">{{t('工作工位')}} {{counts.running}} · {{t('排队项')}} {{counts.queue}} · {{t('等待项')}} {{counts.waiting}}</small>
    <button v-if="!screen&&memberView&&(department||role||filter||mode!=='all')&&desks.length" @click="clearFilters">{{t('清除筛选')}}</button>
    <button class="wall-toggle" @click="screen=!screen;filter='';demo=false;replayId=''">{{screen?t('退出大屏'):t('脱敏大屏')}}</button>
   </header>
   <header v-if="!screen&&view==='floor'" v-show="showDisplay" id="office-display" class="display">
    <label>{{tr('布局','Layout')}} <select v-model="settings.layout">
     <option value="map">{{tr('办公分布图','Floor plan')}}</option><option value="auto">{{tr('自动列表','Auto list')}}</option><option value="teams">{{tr('部门分区','Departments')}}</option>
     <option value="grid">{{tr('工位网格','Desk grid')}}</option><option value="compact">{{tr('紧凑总览','Compact')}}</option>
    </select></label>
    <label>{{tr('人物样式','Avatars')}} <select v-model="settings.portrait">
     <option value="studio">{{tr('插画','Illustration')}}</option><option value="pixel">{{tr('像素','Pixel')}}</option><option value="initial">{{tr('姓名首字','Initials')}}</option>
    </select></label>
    <label>{{tr('工位配色','Desk colours')}} <select v-model="settings.theme">
     <option value="mint">{{tr('薄荷','Mint')}}</option><option value="oak">{{tr('暖木','Oak')}}</option><option value="night">{{tr('深蓝','Midnight')}}</option>
    </select></label>
   </header>
   <div class="empty" v-if="memberView&&!desks.length&&all.length">{{t('没有符合条件的工位')}} <button @click="clearFilters">{{t('清除筛选')}}</button></div>
   <OfficeDecisions v-if="!screen&&point<0" :snapshot="snapshot" @task="open"
    @execution="id=>router.push({path:'/feature-05',query:{task:id}})"/>
   <OfficeFloor v-if="view==='floor'||(screen&&view!=='scene')" :desks="desks" :handoffs="screen?[]:events" :authorized="screen?[]:snapshot.handoffs" :department="department" :settings="settings" :masked="screen" @select="inspect"/>
   <OfficeDirectory v-else-if="!screen&&view!=='scene'" :snapshot="snapshot" :desks="desks" :projects="store.projectOptions.map(p=>({id:p.id,name:p.name}))" :lanes="view==='projects'" :positions="view==='positions'" @select="inspect" @open="open"/>
   <OfficeScene v-else :key="String(screen)" :desks="visible"
    :matches="desks.length===all.length?undefined:desks.map(d=>d.id)"
    :accepted-by="!liveRecheck&&event?.action==='accept'?event.actor_id:undefined"
    :inbox-count="point<0?snapshot.unassigned?.length:undefined" :handoffs="screen?[]:events"  :authorized="snapshot.handoffs" :selected="chosen?.id??''" :replay="!screen&&point>=0?handover:undefined" :history-mode="point>=0" :masked="screen" @select="inspect">
    <div class="of-summary" v-if="!screen&&event">
     <div><small>{{t(point<0?'最新进展':'历史')}}</small>
      <strong>{{event.node.number}} {{event.delivery_version?'v'+event.delivery_version:handover?.version?'v'+handover.version:''}} · {{livePhase||[names.get(event.actor_id),t(actions[event.action]??event.action)].join(' ')}} · {{event.node.title}}</strong>
     </div>
     <div><small>{{t('下一步 · 接手人')}}</small><strong>{{nextStep}}</strong>
      <details v-if="downstream.length>1" :key="event.id" class="next-steps">
       <summary>{{locale==='en-US'?'Other follow-up tasks':'其他后续任务'}} ({{downstream.length-1}})</summary>
       <div v-for="item in downstream.slice(1)" :key="item">{{item}}</div>
      </details></div>
     <nav>
      <button :disabled="point===0||timeline.length<2" @click="seek(-1)" :aria-label="t('上一步')">←</button>
      <button :disabled="point<0||point===timeline.length-1" @click="seek(1)" :aria-label="t('下一步')">→</button>
      <time>{{clock(event.at)}}</time>
      <input type="range" min="0" :max="timeline.length-1" :value="point<0?timeline.length-1:point" :aria-label="t('回看工作事件')"
       @input="replayId=timeline[Number(($event.target as HTMLInputElement).value)]?.id??''"/>
      <span>{{point<0?timeline.length:point+1}} / {{timeline.length}}</span>
      <button v-if="point>=0" @click="replayId=''">{{t('回到最新')}}</button>
     </nav>
    </div>
   </OfficeScene>
   <small v-if="view==='scene'">{{t('摸鱼中仅表示任务队列为空，不用于考勤。')}}</small>
   <template v-if="!screen&&point<0">
   <el-drawer v-if="chosen&&drawer" v-model="drawer" size="min(620px,96vw)" :title="chosen.name">
    <header class="tabs">
     <button v-for="key in focused?['步骤回放','会话与尝试','交付版本']:['工作队列','步骤回放','会话与尝试','交付版本','交接记录']" :key="key" :aria-pressed="tab===key" @click="tab=key">{{t(key)}}</button>
    </header>
    <template v-if="tab==='工作队列'">
     <p class="empty" v-if="!sections.some(g=>g.items.length)">{{t('无可见在办')}}</p>
     <section v-for="group in sections.filter(g=>g.items.length)" :key="group.label">
      <h4>{{group.label}} ({{group.items.length}})</h4>
      <button class="item" v-for="item in group.items" :key="item.id" @click="open(item.id)">
       <span>{{item.number}} · {{item.title}}</span>
       <small>{{rechecks.has(item.id)?tr('交付待复核','Recheck delivery'):item.transfer?t(item.transfer==='ready'?'已停机，等待接力':'交接冻结，等待停机'):item.needs_claim?t('待认领'):item.blocked?t('阻塞'):item.role==='review'?t('待验收'):statusLabel(item.status)}}
        <span v-if="item.execution && executionLabels[item.execution.state]"> · {{t(executionLabels[item.execution.state])}}</span>
        <template v-if="group.items===chosen.waiting"> · {{waitLabel(item.id)}}</template>
        · {{clock(item.updated_at)}}
       </small>
      </button>
     </section>
    </template>
    <template v-else-if="tab==='交接记录'">
     <p v-if="!history.length">{{t('暂无可见交接记录')}}</p>
     <button class="item" v-for="h in history" :key="h.id" @click="openRecord(h)">
      {{h.number}} {{t(actions[h.kind??'submit']??h.kind??'')}} {{h.version?'v'+h.version:''}} · {{names.get(h.from_id)}} → {{h.recorded===false?t('历史接收人未知'):names.get(h.to_id)}} · {{clock(h.at)}}
     </button>
    </template>
    <DeskActivity v-else :snapshot="snapshot" :desk="chosen" :initial="focused" :linked="!!focused" :tab="tab" @open="open"/>
   </el-drawer>
   <details v-if="recent.length">
    <summary>{{t('交接记录')}} ({{recent.length}})</summary>
    <div class="recent">
     <button class="item" v-for="e in recent" :key="e.id" @click="openRecord(e)">
      <span>{{e.number}} {{t(actions[e.kind??'submit']??e.kind??'')}} {{e.version?'v'+e.version:''}} · {{names.get(e.from_id)}} → {{e.recorded===false?t('历史接收人未知'):names.get(e.to_id)}}</span>
      <small>{{clock(e.at)}}</small>
     </button>
    </div>
   </details>
   <div v-if="store.user"  class="panels">
    <OfficeFocus :desk="mine" :user-id="store.user.id" @open="open"/>
    <OfficeInbox :desk="mine" @open="open"/>
   </div>
   </template>
  </template>
  <button v-if="!screen" class="demo" @click="demo=!demo">{{demo?t('关闭演示'):t('合成演示 · 18 个时点与 11 次递送')}}</button>
  <iframe v-if="demo&&!screen" sandbox="allow-scripts" :title="t('合成演示')" :srcdoc="demoHtml" style="width:100%;height:850px;border:0"></iframe>
  <details v-if="!screen"><summary>{{t('查看流程模板与预演')}}</summary><OfficeTemplates/></details>
 </div>
</template>
<style scoped>
.office{display:grid;grid-template-columns:minmax(0,1fr);gap:10px;color:#1d302c;font-size:14px;line-height:1.5;padding-bottom:16px}
.office.wall{position:fixed;inset:0;z-index:5000;background:white;padding:16px;overflow:auto;align-content:start}
header,.item,.of-summary nav{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
header span,small,.of-summary nav,.empty{font-size:13px;color:#667772}
.display label{font-size:13px;color:#526e65}
.display{gap:8px 20px;padding:4px 0}
header .office-action,header button[aria-expanded=true]{color:#116552;font-weight:600}
header button[aria-expanded=true]{border-color:#6fa397}
header input{flex:1 1 185px;min-width:0}
header select{max-width:min(240px,100%);text-overflow:ellipsis}
.sync,.wall-toggle{margin-inline-start:auto}
button,select,input{font:inherit;min-width:0;max-width:100%;box-sizing:border-box}
button,summary,select{cursor:pointer}
header button,header select,header input,.of-summary button,.empty button{border:1px solid #dfe7e4;border-radius:6px;background:white;color:#1d302c;padding:5px 10px;min-height:32px}
button:enabled:hover,button:focus-visible{background:#f1f7f5;color:#166553}
button:disabled{opacity:.55;cursor:default}
header.tabs{gap:4px;border-bottom:1px solid #dfe7e4;padding-bottom:8px}
.tabs button{font-size:13px;border-color:transparent}
.tabs button[aria-pressed=true]{background:#eaf5f1;color:#166553;font-weight:600}
.of-summary{padding:10px 14px;display:grid;grid-template-columns:3fr 2fr;gap:8px 16px;color:#1d302c;overflow-wrap:anywhere}
.next-steps summary{cursor:pointer;color:var(--accent);padding:4px 0}
.next-steps div{padding:3px 0}
.of-summary strong{display:block;font-weight:500}
.of-summary nav{grid-column:1/-1;font-variant-numeric:tabular-nums}
.of-summary input{flex:1;min-width:80px;accent-color:#166553}
.of-summary button{min-height:28px;padding:3px 8px}
.panels{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px;border-block:1px solid #dfe7e4;padding:12px 0}
.panels>section,details{min-width:0;overflow-wrap:anywhere}
details{border-top:1px solid #dfe7e4;padding:10px 0 0}
h4{margin:16px 0 4px;font-size:13px;color:#667772}
.item,.demo,details>button{font:inherit;text-align:left;justify-content:space-between;border:0;background:none;padding:8px 0;width:100%;color:#166553;overflow-wrap:anywhere}
.item+.item{border-top:1px solid #dfe7e4}
.item span{min-width:0}
.demo{width:fit-content}
.recent{min-width:0}
summary{font-weight:600}details[open] summary{margin-bottom:8px}
.empty{margin:0;padding:16px 0;text-align:center}
[role=alert]{margin:0;color:#994522}
@media(max-width:720px){
 .panels,.of-summary{grid-template-columns:minmax(0,1fr)}
 header select{flex:1;max-width:100%}
 .filters{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
 .filters input,.filters small{grid-column:1/-1}
 .filters select,.filters button{width:100%}
 .display label{display:grid;gap:3px;flex:1 1 85px;min-width:0}
 .display select{width:100%;padding-inline:4px}
 header input{order:3;flex-basis:100%}
 .sync{order:4;flex-basis:100%}
 .office.wall{padding:8px}
 .of-summary nav{gap:5px}
}
</style>
