<script setup lang="ts">
import {computed,nextTick,onMounted,onBeforeUnmount,ref,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {ElMessage} from 'element-plus'
import {api,download,query} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {useWorkspace} from '../stores/workspace'
import {syncDesktopDraft} from '../desktop'
import {fmtDate,isManager,type Row} from '../domain'
import {draftKey,moveFocus,personalSetup,recognize,restoreLocal,saveLocal,shiftDay,tr} from '../personal'
import {locale} from '../i18n'
import {useNarrowScreen} from '../composables/useNarrowScreen'
import QuickDraft from './QuickDraft.vue'
import PersonalTaskEntry from './PersonalTaskEntry.vue'
import OnboardingPanel from './OnboardingPanel.vue'
import PersonalMobile from './PersonalMobile.vue'
import TaskDetail from './TaskDetail.vue'
import PlanBrief from './PlanBrief.vue'
import {planBrief,type BriefItem} from '../planBrief'
import {ArrowLeft,ArrowRight,MoreFilled,Star,StarFilled,Plus,Check,Clock,CircleCheck,EditPen,Document,FolderOpened} from '@element-plus/icons-vue'
import {waitReason,nextPersonalItem} from '../workbench'
import {planTabs,planRows,planDate,planPaused,reviewAge,reviewTarget,canClearWait,defaultPlanTab,myReviews,type PlanTab} from '../planList'

const store=useWorkspace(),router=useRouter(),route=useRoute(),user=store.user!
const narrow=useNarrowScreen()
const shortEnglish=computed(()=>narrow.value&&locale.value==='en-US')
const viewer=user.role==='viewer',plan=ref<Row>(),day=ref(''),error=ref(''),feedback=ref(''),busy=ref(false)
const setup=computed(()=>personalSetup(store.user,store.projects))
const canDraft=computed(()=>setup.value==='ready')
const quick=ref(route.query.quick==='1'),source=ref<Row>(),active=ref<Row>(),edit=ref<Row>()
const text=ref(''),saved=ref(''),online=ref(navigator.onLine),now=ref(Date.now())
const drag=ref(''),input=ref<HTMLTextAreaElement>()
let session='',previous='',request='',timer=0,disposed=false,mic:Row|undefined
const tab=ref<PlanTab>('open'),noteOpen=ref(false),detail=ref(''),detailAction=ref('')
const extra=ref<''|'summary'|'entry'>('')
const inline=ref<InstanceType<typeof QuickDraft>>()
const todo=ref<InstanceType<typeof PersonalTaskEntry>>()
const record=ref<InstanceType<typeof PersonalTaskEntry>>()
const noteKey=Symbol('note')
const editedNote=computed(()=>!!text.value.trim()&&text.value!==saved.value)
const dirty=computed(()=>!!inline.value?.dirty||!!todo.value?.dirty||!!record.value?.dirty||editedNote.value)
function protectDraft(event:BeforeUnloadEvent){
  if(!dirty.value)return
  event.preventDefault()
  event.returnValue=true
}
function canLeaveDraft(includeNotes=false){
  if(inline.value?.busy||todo.value?.busy||record.value?.busy)return false
  return (!inline.value?.dirty&&!todo.value?.dirty&&!record.value?.dirty&&(!includeNotes||!editedNote.value))||
    window.confirm(tr('有未保存的内容。要放弃修改吗？','Discard your unsaved changes?'))
}
watch(editedNote,enabled=>syncDesktopDraft(noteKey,enabled),{flush:'sync'})
watch(dirty,enabled=>{
  if(enabled)window.addEventListener('beforeunload',protectDraft)
  else window.removeEventListener('beforeunload',protectDraft)
},{flush:'sync'})
const removeGuard=router.beforeEach?.((to,from)=>to.path===from.path||canLeaveDraft(true))
const reviewIds=computed(()=>plan.value?myReviews(plan.value):new Set<string>())
const nextReady=computed(()=>plan.value&&detail.value&&!busy.value&&!error.value&&day.value===plan.value.today?
  nextPersonalItem(planRows(plan.value,'open'),user.id,detail.value):undefined)
const tabs=computed(()=>plan.value?planTabs(plan.value):[])
const slice=ref('')
const brief=computed(()=>plan.value?planBrief(plan.value,now.value):[])
const selectedSlice=computed(()=>slice.value?brief.value.flatMap(group=>group.items).find(item=>item.key===slice.value&&item.tab===tab.value):undefined)
const visible=computed(()=>plan.value?(selectedSlice.value?.rows||planRows(plan.value,tab.value)).map(row=>({
 row,deadline:planDate(row,tab.value,plan.value!.today,day.value),priority:plan.value!.focus.indexOf(row.id)
})):[])
const groups=computed(()=>[
  ['notes',tr('私人速记','Private notes')],['running',tr('执行中与待办','My work')],
  ['review',tr('待我验收','My reviews')],['waiting',tr('等待','Waiting')],
  ['later',tr('已延后','Deferred')],['done',tr('已完成','Done')]
])
const items=computed<Row[]>(()=>groups.value.flatMap(([key])=>plan.value?.[key]||[]))
const starter=computed(()=>canDraft.value&&!items.value.length&&day.value===plan.value?.today&&
 !quick.value&&!noteOpen.value&&!extra.value&&!text.value&&!saved.value)
const readyForNext=computed(()=>tab.value==='open'&&!visible.value.length&&!quick.value&&!noteOpen.value&&!extra.value)
const accessHint=computed(()=>{
  if(setup.value==='project'&&user.role==='admin')return tr('先建一个项目就能添加待办。','Create a project to start adding tasks.')
  if(setup.value==='team'&&isManager(user)){
   if(!store.teams.length&&user.role==='admin')return tr('先建一个团队，再到「项目与授权」为项目邀请团队。','Create a team and invite it under Projects.')
   return tr('项目还没有关联团队。请项目负责人在「项目与授权」中邀请团队。','A project lead can invite a team under Projects.')
  }
  if(setup.value==='paused')return tr('项目已暂停。可以先写私人速记，项目恢复后再添加待办。','All projects are paused. You can still write a private note.')
  if(setup.value==='team')return tr('项目尚未关联团队。请联系项目负责人关联团队，也可以先写私人速记。','Ask a project lead to link a team. You can still write private notes.')
  if(setup.value==='project')return tr('可以先写私人速记。需要建单时，请联系项目负责人加入项目。','You can write private notes. Ask a project lead for access to create tasks.')
  return ''
})
function nextReminder(){
  clearTimeout(timer)
  now.value=Date.now()
  const next=items.value.reduce((at,r)=>{
    const when=Date.parse(r.remind_at)
    return !r.completed&&when>now.value?Math.min(when,at):at
  },items.value.some(r=>r.status==='pending_review'&&r.latest_delivery_at)?now.value+60000:Infinity)
  if(Number.isFinite(next))timer=window.setTimeout(nextReminder,Math.min(next-now.value,2147483647))
}
watch(items,nextReminder)
watch(noteOpen,open=>{if(!open)mic?.abort()})
function beginDrag(event:DragEvent,id:string){
  drag.value=id
  event.dataTransfer?.setData('application/x-devflow-priority','priority')
}
const focus=computed<Row[]>(()=>plan.value?.focus.map((id:string)=>items.value.find(r=>r.id===id)).filter(Boolean)||[])
const carry=computed<Row[]>(()=>plan.value?.carry_focus?.map((id:string)=>items.value.find(r=>r.id===id)).filter(Boolean)||[])
const tomorrow=computed(()=>day.value?shiftDay(day.value,1):'')
const empty=computed(()=>tab.value==='done'?tr('还没有完成的事项','No completed items'):
  tr('当前没有待办','No open items'))
const list=ref<HTMLElement>()
const located=ref('')
function pickTab(key:PlanTab){tab.value=key;edit.value=undefined;slice.value='';located.value=''}
async function locateHold(id:string){
 // 只在本人的计划内定位，不根据链接读取任意任务，也不自动更改等待状态。
 const group=tabs.value.find(g=>g.rows.some(r=>r.id===id))
 if(!group){ElMessage.info(tr('此项不在当前计划中','This item is no longer in your plan.'));return}
 pickTab(group.key)
 located.value=id
 await nextTick()
 const item=list.value?.querySelector<HTMLElement>('.is-located')
 item?.scrollIntoView({block:'nearest'})
 item?.focus({preventScroll:true})
}
function drill(item:BriefItem){
 pickTab(item.tab)
 slice.value=item.key
 extra.value=''
}
watch(selectedSlice,value=>{if(!value)slice.value=''})
function showNote(){
  if(!canLeaveDraft())return
  edit.value=undefined
  feedback.value=error.value=''
  noteOpen.value=true
  extra.value=''
  quick.value=false
  active.value=undefined
  void nextTick(()=>input.value?.focus())
}
function togglePin(r:Row){
  if(viewer||!plan.value||!online.value)return
  const pinned:string[]=plan.value.focus
  if(pinned.includes(r.id))reorder(pinned.filter(id=>id!==r.id))
  else if(pinned.length<3)reorder([...pinned,r.id])
}
function editItem(r:Row){
  edit.value={...r,time:r.remind_at?new Date(Date.parse(r.remind_at)-new Date(r.remind_at).getTimezoneOffset()*60000).toISOString().slice(0,16):''}
}
function more(command:string){
  if(command==='refresh')change(day.value)
  else if(command==='note')showNote()
  else if(command==='draft')openDraft()
  else if(command==='export')run(()=>download('/today/export'))
  else if(command==='summary'||command==='entry'){
    if(!canLeaveDraft())return
    noteOpen.value=quick.value=false
    active.value=edit.value=undefined
    feedback.value=error.value=''
    extra.value=command
  }
}
function rowAction(command:string,r:Row){
  if(!online.value||busy.value||viewer)return
  if(command==='resume'&&canClearWait(r))update(r,{waiting:''},true)
  else if(command==='edit')editItem(r)
  else if(command==='reply')openTask(r)
  else if(command==='defer')update(r,{[r.number?'defer_until':'day']:tab.value==='later'?day.value:tomorrow.value},tab.value==='later')
  else if(command==='convert')openDraft(r)
  else if(command==='done')update(r,{done:!r.completed})
  else if(command==='up'||command==='down'){
    const i=plan.value!.focus.indexOf(r.id)
    if(i>=0)reorder(moveFocus(plan.value!.focus,r.id,i+(command==='up'?-1:1)))
  }
}
async function run(fn:()=>Promise<void>){
  if(disposed||busy.value)return
  busy.value=true
  feedback.value=error.value=''
  try{await fn()}catch(e){
    if(disposed)return
    error.value=(e as Error).message
    if([401,428].includes((e as Row).status))forget()
    else if((e as Row).status===403)await checkSession()
  }finally{busy.value=false}
}
async function load(key=day.value){
  const result=await api('/today/plan'+query({day:key}))
  if(disposed)return
  if(result.user_id!==user.id){forget();location.reload();return}
  const dayChanged=!plan.value||day.value!==result.day
  if(dayChanged){slice.value='';located.value=''}
  plan.value=result
  if(dayChanged||(tab.value==='focus'?!focus.value.length:!tabs.value.some(t=>t.key===tab.value)))tab.value=defaultPlanTab(result)
  day.value=result.day
  active.value=items.value.find(r=>r.id===active.value?.id)
  edit.value=undefined
}
function change(key:string){
 if((todo.value?.busy||todo.value?.dirty)&&!canLeaveDraft())return
 run(()=>load(key))
}
function refreshAccess(){run(async()=>{await store.refresh();await load()})}
function added(row:Row){
 if(row.recorded_by_self){recorded(row);return}
 run(async()=>{
   await load('')
   if(!disposed&&plan.value){
     const tab=planTabs(plan.value).find(group=>group.rows.some(item=>item.id===row.id))
     pickTab(tab?.key||'open')
   }
 })
}
function start(row:Row){
 if(!row.can_start||!online.value||viewer)return
 run(async()=>{
   try{
     await api('/tasks/'+row.id+'/start','POST',{expected_version:row.version})
   }catch(e){
     if([403,404,409].includes((e as Row).status))await load()
     throw e
   }
   await load()
 })
}
function openRecord(){
 if(busy.value||!online.value||todo.value?.busy)return
 const current=todo.value?.forRecord()
 record.value?.openForm(current?.title,current?.context)
}
function recorded(row:Row){
 run(async()=>{await load(row.completed_at);pickTab('done')})
}
function forget(){
  plan.value=source.value=active.value=edit.value=undefined
  saved.value=session=text.value=previous=''
  mic?.abort()
  quick.value=noteOpen.value=false
  detail.value=extra.value=''
  clearLocal()
}
async function checkSession(){
  if(disposed||!session||!navigator.onLine)return
  try{
    const me=await api('/auth/me')
    if(disposed||me.id===user.id&&me.csrf_token===session)return
  }catch(e){
    if(disposed||![401,403,428].includes((e as Row).status))return
  }
  forget()
  location.reload()
}
function connect(){online.value=navigator.onLine;void checkSession()}
function dictate(){
  mic?.abort()
  mic=recognize(window,locale.value,value=>{text.value=(text.value+value).slice(0,5000)},()=>error.value=tr('无法使用本地语音，请键入或使用系统听写','Local speech unavailable. Type or use keyboard dictation.'))
}
onMounted(()=>{
  window.addEventListener('focus',checkSession)
  window.addEventListener('online',connect)
  window.addEventListener('offline',connect)
  initialize()
})
function initialize(){
  run(async()=>{
    const me=await api('/auth/me')
    if(disposed)return
    if(me.id!==user.id){forget();location.reload();return}
    session=me.csrf_token
    await load()
    if(disposed||!session)return
    if(!quick.value&&!viewer){
      if(route.query.note==='1')showNote()
      else if(typeof route.query.locate==='string')await locateHold(route.query.locate)
      else if(route.query.tab==='focus'&&focus.value.length)tab.value='focus'
      else if(route.query.guide==='1'&&canDraft.value)extra.value='entry'
    }
    const secret=session
    try{
      const restored=await restoreLocal(sessionStorage,secret)
      if(disposed||session!==secret)return
      saved.value=restored
      if(!restored)clearLocal()
    }catch{ /* Storage may be disabled. Online notes remain available. */ }
  })
}
onBeforeUnmount(()=>{
  disposed=true
  removeGuard?.()
  window.removeEventListener('beforeunload',protectDraft)
  syncDesktopDraft(noteKey,false)
  mic?.abort()
  clearTimeout(timer)
  window.removeEventListener('focus',checkSession)
  window.removeEventListener('online',connect)
  window.removeEventListener('offline',connect)
})
function capture(){
  if(!text.value.trim()||!online.value)return
  run(async()=>{
    mic?.abort()
    const payload={text:text.value,day:day.value}
    const value=JSON.stringify(payload)
    if(value!==previous){request=newRequestId();previous=value}
    await api('/today/capture','POST',{...payload,request_id:request})
    if(disposed||!session)return
    if(saved.value===payload.text)clearLocal()
    previous=text.value=''
    noteOpen.value=false
    tab.value='open'
    await load()
  })
}
function clearLocal(){
  saved.value=''
  try{sessionStorage.removeItem(draftKey)}catch{ /* Storage is unavailable. */ }
}
function local(){
  run(async()=>{
    mic?.abort()
    const secret=session,content=text.value
    const current=()=>!disposed&&secret===session
    await saveLocal(sessionStorage,secret,content,current)
    if(!current())return
    saved.value=content
    feedback.value='local'
  })
}
function preferences(values:Row){
  return api('/today/preferences','POST',{request_id:newRequestId(),day:day.value,version:plan.value!.version,...values})
}
function reorder(ids:string[]){
  run(async()=>{await preferences({focus:ids});await load()})
}
function choose(purpose:string){
  run(async()=>{
    await preferences({purpose})
    if(disposed||!session)return
    await load()
    if(disposed||!session)return
    extra.value=''
    if(purpose==='ai')await router.push('/feature-01')
    else if(purpose==='projects')await router.push('/office')
    else if(purpose==='personal')showNote()
    else openDraft()
  })
}
function update(row:Row,values:Row,fromWait=false){
  run(async()=>{
    if(row.number){
      try{await preferences({task_id:row.id,task_version:row.version,...values})}
      catch(e){
        if([404,409].includes((e as Row).status))await load()
        throw e
      }
    }
    else await api('/today/note','POST',{request_id:newRequestId(),note_id:row.id,version:row.version,...values})
    await load()
    if(fromWait&&plan.value){
      const group=planTabs(plan.value).find(g=>g.rows.some(r=>r.id===row.id))
      if(group)pickTab(group.key)
    }
  })
}
function saveEdit(row:Row){
  const changes:Row={waiting:row.waiting||'',remind_at:row.time?new Date(row.time).toISOString():null}
  if(!row.number)changes.text=row.text
  update(row,changes)
}
function openDraft(row?:Row){
  if(quick.value&&row?.id===source.value?.id)return
  if(!canLeaveDraft())return
  source.value=row
  extra.value=''
  quick.value=true
  active.value=undefined
  noteOpen.value=false
}
let detailTrigger:HTMLElement|undefined
function showDetail(id:string,action=''){
  if(!detail.value){
    const current=list.value?.ownerDocument.activeElement
    detailTrigger=current instanceof HTMLElement&&list.value?.contains(current)?current:undefined
  }
  detail.value=id
  detailAction.value=action||(reviewIds.value.has(id)?'deliveries':'')
}
function closeDetail(navigating=false){
  detail.value=''
  const trigger=detailTrigger
  detailTrigger=undefined
  if(!navigating&&trigger)void nextTick(()=>{if(trigger.isConnected)trigger.focus({preventScroll:true})})
}
function openTask(row:Row){
  if(!canLeaveDraft())return
  extra.value=''
  active.value=row
  quick.value=false
  noteOpen.value=false
}
</script>
<template>
<div class="personal-plan">
  <p role="alert" v-if="error">{{error}}</p>
  <p role="status" v-if="feedback&&noteOpen">{{tr('仅保存在本标签页，本次登录有效','Saved for this tab and sign-in only')}}</p>
  <p v-if="!online">{{tr('离线中，可手动保存标签页草稿。','Offline. You can save a draft in this tab.')}}</p>
  <p v-if="!plan&&busy">{{tr('正在读取计划…','Loading plan…')}}</p>
  <button v-if="!plan&&error" :disabled="busy||!online" @click="initialize">{{tr('重试','Retry')}}</button>
  <template v-if="plan">
    <header class="day-tools">
      <div class="day-picker">
        <button class="bare" :disabled="busy||!online" :aria-label="tr('前一天','Previous day')" @click="change(shiftDay(day,-1))"><el-icon><ArrowLeft/></el-icon></button>
        <el-date-picker :key="locale" :model-value="day" :disabled="busy||!online" type="date" :clearable="false"
          value-format="YYYY-MM-DD" :format="day.slice(0,4)===plan.today.slice(0,4)?(locale==='zh-CN'?'M月D日 ddd':'ddd, MMM D'):(locale==='zh-CN'?'YYYY年M月D日':'MMM D, YYYY')"
          :aria-label="tr('计划日期','Plan date')" :editable="false" @change="(d:string)=>d&&change(d)"/>
        <button class="bare" :disabled="busy||!online" :aria-label="tr('后一天','Next day')" @click="change(tomorrow)"><el-icon><ArrowRight/></el-icon></button>
        <button v-if="day!==plan.today" class="bare today" :disabled="busy||!online" @click="change('')">{{tr('今天','Today')}}</button>
        <button v-if="items.length&&!quick&&!noteOpen" class="bare brief-toggle" :aria-label="tr('个人简报','Personal briefing')" :disabled="busy"
          :aria-expanded="extra==='summary'" @click="extra==='summary'?extra='':more('summary')">{{shortEnglish?'Briefing':tr('个人简报','Personal briefing')}}</button>
      </div>
      <div class="day-actions">
        <PersonalTaskEntry v-if="canDraft&&!quick" ref="record" :compact-label="shortEnglish" :hidden-trigger="starter" :day="day" :disabled="busy||!online" @saved="recorded" @open="id=>showDetail(id)"/>
        <button v-if="canDraft&&!quick&&!starter" class="bare new-draft secondary-entry" :disabled="busy||!online" @click="openDraft()">{{tr('新建草稿','New draft')}}</button>
        <button v-if="!viewer&&!noteOpen&&!starter" :class="canDraft&&!quick?'bare new-draft secondary-entry':'primary quick-note'" :disabled="busy" :title="tr('私人速记，仅自己可见','A private note only you can see')" @click="showNote">
          {{tr('记一件事','Add note')}}
        </button>
        <button v-if="canDraft&&!quick&&!starter" class="primary quick-note" :disabled="busy||!online" @click="todo?.openForm()">
          <el-icon><Plus/></el-icon>{{tr('添加待办','Add a task')}}
        </button>
        <el-dropdown trigger="click" :disabled="busy" placement="bottom-end" @command="more">
          <button class="bare" :disabled="busy" :aria-label="tr('计划选项','Plan options')" :title="tr('计划选项','Plan options')"><el-icon><MoreFilled/></el-icon></button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item v-if="canDraft&&!quick&&!starter&&!noteOpen" command="note" class="plan-secondary-entry">{{tr('记一件事','Add note')}}</el-dropdown-item>
              <el-dropdown-item v-if="canDraft&&!quick&&!starter" command="draft" class="plan-secondary-entry" :disabled="!online">{{tr('新建草稿','New draft')}}</el-dropdown-item>
              <el-dropdown-item command="refresh" :disabled="!online">{{tr('刷新','Refresh')}}</el-dropdown-item>
              <el-dropdown-item command="export" :disabled="!online">{{tr('导出个人计划','Export my plan')}}</el-dropdown-item>
              <el-dropdown-item v-if="canDraft" divided command="entry">{{tr('使用引导','Getting started')}}</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </header>

    <div v-if="canDraft&&!quick" :class="{'plan-start':starter}">
      <PersonalTaskEntry ref="todo" :key="String(starter)" todo :inline="starter" :day="day" hidden-trigger :disabled="busy||!online"
       @saved="added" @record="openRecord" @open="id=>showDetail(id)"/>
      <div class="start-links" v-if="starter">
        <button :disabled="busy||!online||todo?.busy" @click="openRecord">
          <el-icon><CircleCheck/></el-icon>
          <b>{{tr('补录已完成','Log completed work')}}</b>
          <span>{{tr('已经做完，没有原任务','Done, with no existing task')}}</span>
        </button>
        <button :disabled="busy" @click="showNote">
          <el-icon><EditPen/></el-icon>
          <b>{{tr('记一件事','Add a note')}}</b>
          <span>{{tr('私人速记，仅自己可见','A private note only you can see')}}</span>
        </button>
        <button :disabled="busy||!online" @click="openDraft()">
          <el-icon><Document/></el-icon>
          <b>{{tr('快速建单','Quick draft')}}</b>
          <span>{{tr('整理成草稿，稍后再发布','Save drafts to publish later')}}</span>
        </button>
        <button :disabled="busy||!online" @click="router.push('/mine?queue=claimable')">
          <el-icon><FolderOpened/></el-icon>
          <b>{{tr('查看可认领任务','Find available tasks')}}</b>
          <span>{{tr('接手团队已发布的工作','Pick up work from your team')}}</span>
        </button>
      </div>
    </div>
    <section v-if="!viewer&&noteOpen" class="paper">
      <label>{{tr('私人速记 · 仅本人可见','Private note · only you')}}<textarea ref="input" maxlength="5000" rows="2" v-model="text" :disabled="busy" @keydown.ctrl.enter="capture" @keydown.meta.enter="capture"/></label>
      <div class="bar">
        <button :disabled="busy||!online||!text.trim()" class="primary" @click="capture">{{tr('保存速记','Save note')}}</button>
        <button :disabled="busy" @click="dictate">{{tr('语音输入','Dictate')}}</button>
        <button :disabled="busy||!text.trim()" @click="local">{{tr('仅存本标签页','Save in this tab only')}}</button>
        <template v-if="saved"><button :disabled="busy" @click="text=saved">{{tr('恢复本地草稿','Restore tab draft')}}</button><button :disabled="busy" @click="clearLocal">{{tr('清除本地草稿','Clear tab draft')}}</button></template>
        <button @click="noteOpen=false;error='';feedback=''">{{tr('收起','Close')}}</button>
      </div>
    </section>
    <button v-else-if="!viewer&&(saved||text)" class="bare restore" @click="showNote">{{tr('继续编辑私人速记','Continue editing your note')}}</button>
    <fieldset v-if="quick||active" :disabled="busy||!online">
      <QuickDraft v-if="quick&&!viewer" ref="inline" class="inline-capture" :key="source?.id||'new'" :source="source" :purpose="plan.purpose" @saved="change(day)" @close="quick=false;source=undefined"/>
      <PersonalMobile v-if="active" :online="online" :key="active.id" :task="active" @close="active=undefined" @changed="change(day)"/>
    </fieldset>
    <TaskDetail v-if="detail&&online" :key="detail" :id="detail" :initial-action="detailAction" :next-ready="nextReady" @close="closeDetail" @changed="change(day)" @related="showDetail" @settings="tab=>router.push({path:'/settings',query:{tab}})"/>
    <PlanBrief v-if="extra==='summary'&&items.length" :groups="brief" :selected="slice" :other-day="day!==plan.today"
      @pick="drill" @close="extra=''"/>
    <fieldset v-else-if="extra==='entry'&&canDraft" :disabled="busy||!online">
      <OnboardingPanel :purpose="plan.purpose||''" @choose="choose" @close="extra=''"/>
    </fieldset>
    <div class="carry" v-if="!viewer&&carry.length">
      <button class="bare" :disabled="busy||!online" @click="reorder([...plan.focus,...carry.map(r=>r.id)])">{{tr('延续昨日重点','Carry over yesterday’s priorities')}}</button>
      <small>{{carry.map(r=>r.title||r.text).join(' · ')}}</small>
    </div>

    <nav v-if="!starter&&(items.length||canDraft)" class="plan-tabs" :aria-label="tr('事项分类','Plan filters')">
      <div class="plan-groups">
      <button v-for="g in tabs" :key="g.key" class="bare" :aria-pressed="tab===g.key" @click="pickTab(g.key)">
        {{g.label}}<span>{{g.rows.length}}</span>
      </button>
      </div>
      <button v-if="focus.length" class="bare pinned-tab" :aria-pressed="tab==='focus'" @click="pickTab('focus')">
        {{tr('今日重点','Priorities')}}<span>{{focus.length}} / 3</span>
      </button>
      <small v-else-if="plan.overloaded&&tab!=='done'&&tab!=='later'" class="load-warning" role="status">{{tr('共 ','')}}{{plan.active_count}}{{tr(' 项未完成',' open in total')}}</small>
      <button v-if="canDraft" class="bare claim-link" :disabled="busy||!online" @click="router.push('/mine?queue=claimable')">
        {{tr('可认领','Available to claim')}}<el-icon><ArrowRight/></el-icon>
      </button>
    </nav>
    <div v-if="selectedSlice" class="brief-filter" role="status">
      <span>{{selectedSlice.label}} · {{visible.length}}</span>
      <button class="bare" @click="slice=''">{{tr('清除筛选','Clear filter')}}</button>
    </div>
    <p v-if="readyForNext&&plan.review.length" class="plan-empty">
      {{tr('有交付结果等你确认。','A delivery needs your review.')}}
      <button class="primary" @click="pickTab('review')">{{tr('去验收','Review now')}} ({{plan.review.length}})</button>
    </p>
    <p v-else-if="readyForNext&&plan.waiting.length" class="plan-empty">
      {{tr('当前没有可直接开始的待办。','There is no work ready to start.')}}
      <button @click="pickTab('waiting')">{{tr('查看等待中的事项','View waiting items')}} ({{plan.waiting.length}})</button>
    </p>
    <p v-else-if="readyForNext&&plan.later.length" class="plan-empty">
      <button @click="pickTab('later')">{{tr('查看已延后的事项','View deferred items')}} ({{plan.later.length}})</button>
    </p>
    <p v-else-if="readyForNext&&accessHint" class="plan-empty">
      {{accessHint}}
      <button v-if="setup==='project'&&user.role==='admin'" class="primary" @click="router.push('/')">{{tr('创建第一个项目','Create your first project')}}</button>
      <button v-else-if="setup==='team'&&isManager(user)" @click="router.push('/organization?tab='+(store.teams.length?'projects':'teams'))">
       {{store.teams.length?tr('项目与授权','Projects'):tr('团队','Teams')}}
      </button>
      <button :disabled="busy||!online" @click="refreshAccess">{{tr('重新检查','Check again')}}</button>
    </p>
    <p v-else-if="readyForNext&&plan.done.length" class="plan-empty">
      {{tr('当前待办已处理完。','All caught up.')}}
      <button @click="pickTab('done')">{{tr('查看已完成','View completed')}} ({{plan.done.length}})</button>
    </p>
    <p v-else-if="!starter&&!visible.length&&(items.length||(!quick&&!noteOpen&&!extra))" class="plan-empty">{{empty}}</p>
    <section ref="list" class="day-list" :inert="!!detail&&online" :aria-hidden="!!detail&&online||undefined" :aria-label="tr('计划清单','Plan items')">
      <article v-for="{row:r,deadline,priority} in visible" :key="r.id" class="day-row" :class="{complete:tab==='done','is-located':located===r.id}" :tabindex="located===r.id?-1:undefined"
        :draggable="!viewer&&online&&!busy&&priority>=0" @dragstart="beginDrag($event,r.id)" @dragend="drag=''"
        @dragover.prevent @drop.prevent="!viewer&&online&&!busy&&drag&&priority>=0&&reorder(moveFocus(plan.focus,drag,priority))">
        <div class="day-item">
          <button v-if="!viewer&&tab!=='done'&&tab!=='later'" class="bare plan-star" :class="{picked:priority>=0}"
            :title="priority>=0?tr('取消重点','Unpin'):focus.length>=3?tr('已选满三项，请先取消一项','Unpin one priority first'):tr('加入重点','Pin')"
            :aria-label="(priority>=0?tr('取消重点','Unpin'):tr('加入重点','Pin'))+' '+(r.title||r.text)"
            :aria-pressed="priority>=0" :disabled="busy||!online||(priority<0&&focus.length>=3)" @click="togglePin(r)">
            <el-icon><StarFilled v-if="priority>=0"/><Star v-else/></el-icon>
          </button>
          <span class="item-marker" v-else><el-icon v-if="tab==='done'"><Check/></el-icon><el-icon v-else><Clock/></el-icon></span>
          <div class="item-name">
            <button v-if="r.number" class="bare subject" :title="r.title" :aria-label="reviewIds.has(r.id)?tr('查看交付','View delivery')+' '+r.title:undefined" :disabled="!online" @click="showDetail(r.id)">{{r.title}}</button>
            <p v-else class="subject">{{r.text}}</p>
            <small :class="{'task-summary':r.number&&!r.waiting}">
              <template v-if="r.number">{{r.project}}<span class="item-number"> · {{r.number}}</span></template><template v-else>{{tr('私人速记','Private note')}}</template>
              <span class="short-meta" v-if="r.recorded_by_self"> · {{tr('本人补录','Self-recorded')}}</span>
              <span class="short-meta" v-else-if="r.status==='accepted'&&r.review_confirmed===false"> · {{tr('无验收时间','No review date')}}</span>
              <template v-if="planPaused(r)"> · {{r.status==='paused'?tr('已暂停','Paused'):tr('项目已暂停','Project paused')}}</template>
              <template v-else-if="reviewIds.has(r.id)"> · {{tr('待我验收','My review')}}</template>
              <template v-else-if="r.status==='pending_review'&&!r.stage_stale&&!r.dependency_blocked"> · {{reviewTarget(r,store.users)}}</template>
              <template v-else-if="r.returned_for_changes"> · {{tr('退回待改','Changes requested')}}</template>
              <template v-else-if="r.status==='in_progress'"> · {{tr('进行中','In progress')}}</template>
              <template v-else-if="r.can_start"> · {{tr('待开始','To do')}}</template>
              <span class="short-meta" v-if="r.status==='pending_review'&&!r.stage_stale&&!r.dependency_blocked&&!planPaused(r)&&reviewAge(r.latest_delivery_at,now)"> · {{reviewAge(r.latest_delivery_at,now)}}</span>
              <template v-if="r.blocked_reason&&r.blocked_until"> · {{tr('预计解除','Expected to clear')}} {{r.blocked_until}}</template>
              <template v-if="r.waiting"> · {{tr('等待','Waiting for')}} {{r.waiting}}</template>
              <template v-if="r.remind_at&&tab!=='done'"> · <strong v-if="Date.parse(r.remind_at)<=now">{{tr('提醒已到','Reminder due')}}</strong><template v-else>{{tr('提醒','Reminder')}}</template> {{fmtDate(r.remind_at)}}</template>
              <template v-if="!planPaused(r)&&waitReason(r)"> · {{waitReason(r)}}</template>
              <template v-else-if="!planPaused(r)&&r.phase==='blocked'"> · {{tr('受阻','Blocked')}}</template>
            </small>
          </div>
          <time v-if="deadline.text" :class="{late:deadline.late}" :datetime="tab==='later'?r.day:r.due_date">{{deadline.text}}</time>
          <div class="item-actions" v-if="!viewer&&tab==='later'">
            <button class="bare" :disabled="busy||!online" @click="rowAction('defer',r)">
              {{day===plan.today?tr('移回今天','Move to today'):tr('提前到当天','Bring forward')}}
            </button>
          </div>
          <div class="item-actions" v-else-if="!viewer&&(canClearWait(r)||r.can_start||r.can_progress||r.can_submit_own||reviewIds.has(r.id)||!r.number)">
            <button v-if="canClearWait(r)" class="bare" :disabled="busy||!online" @click="rowAction('resume',r)">{{tr('取消等待','Clear wait')}}</button>
            <button v-else-if="!viewer&&reviewIds.has(r.id)" class="bare" :disabled="busy||!online" @click="showDetail(r.id,'deliveries')">{{tr('查看交付并验收','Review delivery')}}</button>
            <button v-if="!viewer&&!canClearWait(r)&&r.can_start" class="bare" :disabled="busy||!online" @click="start(r)">{{tr('开始做','Start')}}</button>
            <button v-if="!viewer&&!canClearWait(r)&&r.can_submit_own" class="bare" :disabled="busy||!online" @click="showDetail(r.id,'submit_own')">
             {{r.status==='todo'?tr('我已做完','Done already'):tr('提交验收','Submit for review')}}
            </button>
            <button v-if="!viewer&&!canClearWait(r)&&r.can_progress&&!r.can_start" class="bare" :disabled="busy||!online" @click="showDetail(r.id,'progress')">{{r.blocked_reason?tr('处理阻塞','Resolve blocker'):tr('更新进展','Update progress')}}</button>
            <button v-if="!viewer&&!r.number" class="bare" :disabled="busy||!online" @click="rowAction('done',r)">{{r.completed?tr('重新打开','Reopen'):tr('完成','Done')}}</button>
          </div>
          <el-dropdown v-if="!viewer&&(tab!=='done'||(canDraft&&!r.number&&!r.converted))" trigger="click" placement="bottom-end" :disabled="busy||!online" @command="(cmd:string)=>rowAction(cmd,r)">
            <button class="bare item-more" :disabled="busy||!online" :aria-label="tr('更多操作','More actions')+' '+(r.title||r.text)" :title="tr('更多操作','More actions')"><el-icon><MoreFilled/></el-icon></button>
            <template #dropdown><el-dropdown-menu>
              <el-dropdown-item v-if="r.can_start&&r.can_progress" @click="showDetail(r.id,'progress')">{{tr('更新进展','Update progress')}}</el-dropdown-item>
              <el-dropdown-item v-if="tab!=='done'" command="edit">{{tr('编辑与提醒','Edit & remind')}}</el-dropdown-item>
              <el-dropdown-item v-if="tab!=='done'&&tab!=='later'" command="defer">{{tr('延后一天','Defer a day')}}</el-dropdown-item>
              <el-dropdown-item v-if="r.number" command="reply">{{tr('回复或上传照片','Reply or add a photo')}}</el-dropdown-item>
              <el-dropdown-item v-if="canDraft&&!r.number&&!r.converted" command="convert">{{tr('转团队草稿','Share as draft')}}</el-dropdown-item>
              <el-dropdown-item v-if="priority>0" command="up">{{tr('上移重点','Move priority up')}}</el-dropdown-item>
              <el-dropdown-item v-if="priority>=0&&priority<focus.length-1" command="down">{{tr('下移重点','Move priority down')}}</el-dropdown-item>
            </el-dropdown-menu></template>
          </el-dropdown>
        </div>
        <form v-if="edit?.id===r.id&&edit" @submit.prevent="saveEdit(edit)">
          <fieldset :disabled="busy||!online">
            <textarea v-if="!r.number" v-model="edit.text" required maxlength="5000"/>
            <div class="bar">
              <label>{{tr('等待对象','Waiting for')}}<input v-model="edit.waiting" maxlength="150"></label>
              <label>{{tr('提醒时间（本地）','Reminder (local)')}}<el-date-picker v-model="edit.time" type="datetime" format="YYYY-MM-DD HH:mm" value-format="YYYY-MM-DDTHH:mm" style="max-width:100%"/></label>
              <button type="button" @click="edit.time=shiftDay(plan.today,1)+'T09:00'">{{tr('明早提醒','Tomorrow at 9')}}</button>
              <button class="primary">{{tr('保存','Save')}}</button>
              <button type="button" @click="edit=undefined">{{tr('取消','Cancel')}}</button>
            </div>
          </fieldset>
        </form>
      </article>
    </section>
  </template>
</div>
</template>
<style src="../personal.css"></style>
