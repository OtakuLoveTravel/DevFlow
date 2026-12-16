<script setup lang="ts">
import {computed,nextTick,onMounted,onBeforeUnmount,ref,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {api,download,query} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {useWorkspace} from '../stores/workspace'
import {fmtDate,type Row} from '../domain'
import {draftKey,moveFocus,recognize,restoreLocal,safeIntent,saveLocal,shiftDay,tr} from '../personal'
import {locale} from '../i18n'
import QuickDraft from './QuickDraft.vue'
import OnboardingPanel from './OnboardingPanel.vue'
import PersonalMobile from './PersonalMobile.vue'
import TaskDetail from './TaskDetail.vue'
import {ArrowLeft,ArrowRight,MoreFilled,Star,StarFilled,Plus,Check,Clock} from '@element-plus/icons-vue'
import {planTabs,planRows,planDate,type PlanTab} from '../planList'

const store=useWorkspace(),router=useRouter(),route=useRoute(),user=store.user!
const viewer=user.role==='viewer',plan=ref<Row>(),day=ref(''),error=ref(''),feedback=ref(''),busy=ref(false)
const quick=ref(route.query.quick==='1'),source=ref<Row>(),active=ref<Row>(),edit=ref<Row>()
const text=ref(''),saved=ref(''),link=ref(''),online=ref(navigator.onLine),now=ref(Date.now())
const drag=ref(''),install=ref<Row>(),input=ref<HTMLTextAreaElement>()
let session='',previous='',request='',timer=0,disposed=false,mic:Row|undefined
const tab=ref<PlanTab>('open'),noteOpen=ref(false),detail=ref('')
const extra=ref<''|'summary'|'entry'|'mobile'>('')
const tabs=computed(()=>plan.value?planTabs(plan.value):[])
const visible=computed(()=>plan.value?planRows(plan.value,tab.value).map(row=>({
 row,deadline:planDate(row,tab.value,plan.value!.today),priority:plan.value!.focus.indexOf(row.id)
})):[])
const groups=computed(()=>[
  ['notes',tr('私人速记','Private notes')],['running',tr('执行中与待办','My work')],
  ['review',tr('待我验收','My reviews')],['waiting',tr('等待','Waiting')],
  ['later',tr('已延后','Deferred')],['done',tr('已完成','Done')]
])
const items=computed<Row[]>(()=>groups.value.flatMap(([key])=>plan.value?.[key]||[]))
function nextReminder(){
  clearTimeout(timer)
  now.value=Date.now()
  const next=items.value.reduce((at,r)=>{
    const when=Date.parse(r.remind_at)
    return !r.completed&&when>now.value?Math.min(when,at):at
  },Infinity)
  if(Number.isFinite(next))timer=window.setTimeout(nextReminder,Math.min(next-now.value,2147483647))
}
watch(items,nextReminder)
const focus=computed<Row[]>(()=>plan.value?.focus.map((id:string)=>items.value.find(r=>r.id===id)).filter(Boolean)||[])
const carry=computed<Row[]>(()=>plan.value?.carry_focus?.map((id:string)=>items.value.find(r=>r.id===id)).filter(Boolean)||[])
const risks=computed(()=>items.value.filter(r=>!r.completed&&r.status!=='accepted'&&(
  r.phase==='blocked'||(r.due_date&&r.due_date<plan.value!.today)||(r.remind_at&&Date.parse(r.remind_at)<=now.value))))
const tomorrow=computed(()=>day.value?shiftDay(day.value,1):'')
const empty=computed(()=>tab.value==='done'?tr('还没有完成的事项','No completed items'):
  tr('当前没有待办','No open items'))
function pickTab(key:PlanTab){tab.value=key;edit.value=undefined}
function showNote(){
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
  if(command==='draft'&&!viewer)openDraft()
  else if(command==='refresh')change(day.value)
  else if(command==='export')run(()=>download('/today/export'))
  else if(command==='summary'||command==='entry'||command==='mobile')extra.value=command
}
function rowAction(command:string,r:Row){
  if(!online.value||busy.value||viewer)return
  if(command==='edit')editItem(r)
  else if(command==='reply')openTask(r)
  else if(command==='defer')update(r,{[r.number?'defer_until':'day']:tab.value==='later'?day.value:tomorrow.value})
  else if(command==='convert')openDraft(r)
  else if(command==='done')update(r,{done:!r.completed})
  else if(command==='up'||command==='down'){
    const i=plan.value!.focus.indexOf(r.id)
    if(i>=0)reorder(moveFocus(plan.value!.focus,r.id,i+(command==='up'?-1:1)))
  }
}
async function run(fn:()=>Promise<void>){
  if(busy.value)return
  busy.value=true
  feedback.value=error.value=''
  try{await fn()}catch(e){
    error.value=(e as Error).message
    if([401,428].includes((e as Row).status))forget()
    else if((e as Row).status===403)await checkSession()
  }finally{busy.value=false}
}
async function load(key=day.value){
  const result=await api('/today/plan'+query({day:key}))
  if(disposed)return
  if(result.user_id!==user.id){forget();location.reload();return}
  if(day.value!==result.day)tab.value='open'
  plan.value=result
  if(tab.value==='focus'?!focus.value.length:!tabs.value.some(t=>t.key===tab.value))tab.value='open'
  day.value=result.day
  active.value=items.value.find(r=>r.id===active.value?.id)
  edit.value=undefined
}
function change(key:string){run(()=>load(key))}
function forget(){
  plan.value=source.value=active.value=edit.value=undefined
  saved.value=session=text.value=previous=''
  mic?.abort()
  quick.value=noteOpen.value=false
  detail.value=extra.value=''
  sessionStorage.removeItem(draftKey)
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
function offer(e:Event){e.preventDefault();install.value=e}
function dictate(){
  mic?.abort()
  mic=recognize(window,locale.value,value=>text.value+=value,()=>error.value=tr('无法使用本地语音，请键入或使用系统听写','Local speech unavailable. Type or use keyboard dictation.'))
}
onMounted(()=>{
  window.addEventListener('focus',checkSession)
  window.addEventListener('online',connect)
  window.addEventListener('offline',connect)
  window.addEventListener('beforeinstallprompt',offer)
  run(async()=>{
    const me=await api('/auth/me')
    if(disposed)return
    if(me.id!==user.id){forget();location.reload();return}
    session=me.csrf_token
    await load()
    if(!quick.value&&!viewer&&!items.value.length&&!plan.value?.purpose)extra.value='entry'
    saved.value=await restoreLocal(sessionStorage,session)
    if(!saved.value)sessionStorage.removeItem(draftKey)
  })
})
onBeforeUnmount(()=>{
  disposed=true
  mic?.abort()
  clearTimeout(timer)
  window.removeEventListener('focus',checkSession)
  window.removeEventListener('online',connect)
  window.removeEventListener('offline',connect)
  window.removeEventListener('beforeinstallprompt',offer)
})
function capture(){
  if(!text.value.trim()||!online.value)return
  run(async()=>{
    const payload={text:text.value,day:day.value}
    const value=JSON.stringify(payload)
    if(value!==previous){request=newRequestId();previous=value}
    await api('/today/capture','POST',{...payload,request_id:request})
    if(saved.value===text.value)clearLocal()
    previous=text.value=''
    noteOpen.value=false
    tab.value='open'
    await load()
  })
}
function clearLocal(){sessionStorage.removeItem(draftKey);saved.value=''}
function local(){
  run(async()=>{
    await saveLocal(sessionStorage,session,text.value)
    saved.value=text.value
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
    await load()
    extra.value=''
    if(purpose==='skip')await router.push('/')
    else if(purpose==='ai')await router.push('/automation')
    else if(purpose==='projects')await router.push('/office')
    else if(purpose==='personal')showNote()
    else openDraft()
  })
}
function update(row:Row,values:Row){
  run(async()=>{
    if(row.number)await preferences({task_id:row.id,...values})
    else await api('/today/note','POST',{request_id:newRequestId(),note_id:row.id,version:row.version,...values})
    await load()
  })
}
function saveEdit(row:Row){
  const changes:Row={waiting:row.waiting||'',remind_at:row.time?new Date(row.time).toISOString():null}
  if(!row.number)changes.text=row.text
  update(row,changes)
}
function openDraft(row?:Row){
  source.value=row
  extra.value=''
  quick.value=true
  active.value=undefined
  noteOpen.value=false
}
function openTask(row:Row){
  active.value=row
  quick.value=false
  noteOpen.value=false
}
function follow(){
  run(async()=>{
    const path=safeIntent(link.value,location.origin)
    if(!path)throw new Error(tr('请粘贴本站确认链接','Paste a confirmation link from this site'))
    const id=path.split('=')[1]
    const data=await api('/workbench/intents/'+id)
    if(!safeIntent(path,location.origin,Date.parse(data.expires_at)))throw new Error(tr('链接已过期','Expired link'))
    await router.push(path)
  })
}
</script>
<template>
<div class="personal-plan">
  <p role="alert" v-if="error">{{error}}</p>
  <p role="status" v-if="feedback">{{tr('仅保存在本标签页，本次登录有效','Saved for this tab and sign-in only')}}</p>
  <p v-if="!online">{{tr('离线中，可手动保存标签页草稿。','Offline. You can save a draft in this tab.')}}</p>
  <p v-if="!plan&&busy">{{tr('正在读取计划…','Loading plan…')}}</p>
  <button v-if="!plan&&error" :disabled="busy||!online" @click="change(day)">{{tr('重试','Retry')}}</button>
  <template v-if="plan">
    <header class="day-tools">
      <div class="day-picker">
        <button class="bare" :disabled="busy||!online" :aria-label="tr('前一天','Previous day')" @click="change(shiftDay(day,-1))"><el-icon><ArrowLeft/></el-icon></button>
        <el-date-picker :key="locale" :model-value="day" :disabled="busy||!online" type="date" :clearable="false"
          value-format="YYYY-MM-DD" :format="locale==='zh-CN'?'M月D日 ddd':'ddd, MMM D'"
          :aria-label="tr('计划日期','Plan date')" :editable="false" @change="(d:string)=>d&&change(d)"/>
        <button class="bare" :disabled="busy||!online" :aria-label="tr('后一天','Next day')" @click="change(tomorrow)"><el-icon><ArrowRight/></el-icon></button>
        <button v-if="day!==plan.today" class="bare today" :disabled="busy||!online" @click="change('')">{{tr('今天','Today')}}</button>
      </div>
      <div class="day-actions">
        <button v-if="!viewer" class="primary quick-note" :disabled="busy" @click="showNote">
          <el-icon><Plus/></el-icon>{{tr('记一件事','Add note')}}
        </button>
        <el-dropdown trigger="click" :disabled="busy" placement="bottom-end" @command="more">
          <button class="bare" :disabled="busy" :aria-label="tr('计划选项','Plan options')" :title="tr('计划选项','Plan options')"><el-icon><MoreFilled/></el-icon></button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item v-if="!viewer" command="draft" :disabled="!online">{{tr('快速建单','Quick draft')}} · Alt+N</el-dropdown-item>
              <el-dropdown-item command="summary">{{tr('个人简报','Personal briefing')}}</el-dropdown-item>
              <el-dropdown-item command="refresh" :disabled="!online">{{tr('刷新','Refresh')}}</el-dropdown-item>
              <el-dropdown-item command="export" :disabled="!online">{{tr('导出个人计划','Export my plan')}}</el-dropdown-item>
              <el-dropdown-item divided command="entry">{{tr('使用引导','Getting started')}}</el-dropdown-item>
              <el-dropdown-item command="mobile" :disabled="!online">{{tr('手机确认与安装','Mobile confirmations & installation')}}</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </header>

    <section v-if="!viewer&&noteOpen" class="paper">
      <label>{{tr('私人速记 · 仅本人可见','Private note · only you')}}<textarea ref="input" maxlength="5000" rows="2" v-model="text" :disabled="busy" @keydown.ctrl.enter="capture" @keydown.meta.enter="capture"/></label>
      <div class="bar">
        <button :disabled="busy||!online||!text.trim()" class="primary" @click="capture">{{tr('保存速记','Save note')}}</button>
        <button @click="dictate">{{tr('语音输入','Dictate')}}</button>
        <button :disabled="busy||!text.trim()" @click="local">{{tr('仅存本标签页','Save in this tab only')}}</button>
        <template v-if="saved"><button @click="text=saved">{{tr('恢复本地草稿','Restore tab draft')}}</button><button @click="clearLocal">{{tr('清除本地草稿','Clear tab draft')}}</button></template>
        <button @click="noteOpen=false">{{tr('收起','Close')}}</button>
      </div>
    </section>
    <button v-else-if="!viewer&&(saved||text)" class="bare restore" @click="showNote">{{tr('继续编辑私人速记','Continue editing your note')}}</button>
    <fieldset v-if="quick||active" :disabled="busy||!online">
      <QuickDraft v-if="quick&&!viewer" :key="source?.id||'new'" :source="source" @saved="change(day)" @close="quick=false;source=undefined"/>
      <PersonalMobile v-if="active&&online" :key="active.id" :task="active" @close="active=undefined" @changed="change(day)"/>
    </fieldset>
    <TaskDetail v-if="detail&&online" :id="detail" @close="detail=''" @changed="change(day)" @related="id=>detail=id" @settings="router.push('/settings')"/>
    <section v-if="extra" class="paper">
      <div class="bar">
        <strong>{{extra==='summary'?tr('个人简报','Personal briefing'):extra==='entry'?tr('使用引导','Getting started'):tr('手机确认与安装','Mobile confirmations & installation')}}</strong>
        <button @click="extra=''">{{tr('收起','Close')}}</button>
      </div>
      <template v-if="extra==='summary'">
        <div class="bar"><span v-for="[key,label] in groups" :key="key">{{label}} · {{plan[key].length}}</span></div>
        <p>{{tr('逾期、阻塞和到期提醒','Overdue, blocked and reminders')}} · {{risks.length}}</p>
        <p v-for="r in risks" :key="r.id">{{r.title||r.text}} · {{r.due_date||fmtDate(r.remind_at)}}</p>
        <p v-for="r in plan.review" :key="r.id">
          <button @click="detail=r.id">{{tr('验收','Review')}} · {{r.number}} {{r.title}}</button>
        </p>
      </template>
      <fieldset v-else :disabled="busy||!online">
        <OnboardingPanel v-if="extra==='entry'" :count="items.length" :purpose="plan.purpose||''" @choose="choose"/>
        <template v-else>
          <input v-model="link" :placeholder="tr('粘贴本站确认链接','Paste a confirmation link')">
          <button @click="follow">{{tr('核对最新版本','Check latest version')}}</button>
          <button v-if="install" @click="install.prompt();install=undefined">{{tr('安装应用','Install app')}}</button>
          <p>{{tr('可从浏览器菜单添加到主屏幕。仅在联网登录后确认。','Use the browser menu to add to Home Screen. Sign in online before confirming.')}}</p>
        </template>
      </fieldset>
    </section>
    <div class="carry" v-if="!viewer&&carry.length">
      <button class="bare" :disabled="busy||!online" @click="reorder([...plan.focus,...carry.map(r=>r.id)])">{{tr('延续昨日重点','Carry over yesterday’s priorities')}}</button>
      <small>{{carry.map(r=>r.title||r.text).join(' · ')}}</small>
    </div>

    <nav class="plan-tabs" :aria-label="tr('事项分类','Plan filters')">
      <button v-for="g in tabs" :key="g.key" class="bare" :aria-pressed="tab===g.key" @click="pickTab(g.key)">
        {{g.label}}<span>{{g.rows.length}}</span>
      </button>
      <button v-if="focus.length" class="bare pinned-tab" :aria-pressed="tab==='focus'" @click="pickTab('focus')">
        {{tr('今日重点','Priorities')}}<span>{{focus.length}} / 3</span>
      </button>
    </nav>
    <p class="plan-empty" v-if="!visible.length">{{empty}}</p>
    <section class="day-list" :aria-label="tr('计划清单','Plan items')">
      <article v-for="{row:r,deadline,priority} in visible" :key="r.id" class="day-row" :class="{complete:tab==='done'}"
        :draggable="!viewer&&online&&!busy&&priority>=0" @dragstart="drag=r.id" @dragend="drag=''"
        @dragover.prevent @drop.prevent="!viewer&&online&&!busy&&drag&&priority>=0&&reorder(moveFocus(plan.focus,drag,priority))">
        <div class="day-item">
          <button v-if="!viewer&&tab!=='done'&&tab!=='later'" class="bare priority" :class="{picked:priority>=0}"
            :title="priority>=0?tr('取消重点','Unpin'):focus.length>=3?tr('已选满三项，请先取消一项','Unpin one priority first'):tr('加入重点','Pin')"
            :aria-label="(priority>=0?tr('取消重点','Unpin'):tr('加入重点','Pin'))+' '+(r.title||r.text)"
            :aria-pressed="priority>=0" :disabled="busy||!online||(priority<0&&focus.length>=3)" @click="togglePin(r)">
            <el-icon><StarFilled v-if="priority>=0"/><Star v-else/></el-icon>
          </button>
          <span class="item-marker" v-else><el-icon v-if="tab==='done'"><Check/></el-icon><el-icon v-else><Clock/></el-icon></span>
          <div class="item-name">
            <button v-if="r.number" class="bare subject" :disabled="!online" @click="detail=r.id">{{r.title}}</button>
            <p v-else class="subject">{{r.text}}</p>
            <small>
              <template v-if="r.number">{{r.project}} · {{r.number}}</template><template v-else>{{tr('私人速记','Private note')}}</template>
              <template v-if="r.waiting"> · {{tr('等待','Waiting for')}} {{r.waiting}}</template>
              <template v-if="r.remind_at&&tab!=='done'"> · {{tr('提醒','Reminder')}} {{fmtDate(r.remind_at)}}</template>
              <template v-if="r.phase==='blocked'"> · {{tr('受阻','Blocked')}}</template>
            </small>
          </div>
          <time v-if="deadline.text" :class="{late:deadline.late}" :datetime="tab==='later'?r.day:r.due_date">{{deadline.text}}</time>
          <el-dropdown v-if="!viewer&&(tab!=='done'||!r.number)" trigger="click" placement="bottom-end" :disabled="busy||!online" @command="(cmd:string)=>rowAction(cmd,r)">
            <button class="bare item-more" :disabled="busy||!online" :aria-label="tr('更多操作','More actions')+' '+(r.title||r.text)" :title="tr('更多操作','More actions')"><el-icon><MoreFilled/></el-icon></button>
            <template #dropdown><el-dropdown-menu>
              <el-dropdown-item v-if="!r.number" command="done">{{r.completed?tr('重新打开','Reopen'):tr('完成','Done')}}</el-dropdown-item>
              <el-dropdown-item v-if="tab!=='done'" command="edit">{{tr('编辑与提醒','Edit & remind')}}</el-dropdown-item>
              <el-dropdown-item v-if="tab!=='done'" command="defer">{{tab==='later'?tr('提前到当天','Bring forward'):tr('延后一天','Defer a day')}}</el-dropdown-item>
              <el-dropdown-item v-if="r.number" command="reply">{{tr('回复或上传照片','Reply or add a photo')}}</el-dropdown-item>
              <el-dropdown-item v-if="!r.number&&!r.converted" command="convert">{{tr('转团队草稿','Share as draft')}}</el-dropdown-item>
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
              <label>{{tr('提醒时间（本地）','Reminder (local)')}}<input v-model="edit.time" type="datetime-local"></label>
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
