<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref} from 'vue'
import {api,query} from '../api/client'
import {fmtDate,statusLabel,isOverdue,today,type Row} from '../domain'
import {locale,t} from '../i18n'
import {useWorkspace} from '../stores/workspace'
import {copyInstallText} from '../pluginInstall'
import {relayPrompt,relayPhase,relayLabel,relayNext} from '../desktop'
import {Refresh,ArrowRight,CopyDocument} from '@element-plus/icons-vue'
import PersonalTaskEntry from './PersonalTaskEntry.vue'

const store=useWorkspace()
const work=ref<Row>(),review=ref<Row>(),relays=ref<Row[]>([]),error=ref(''),busy=ref(false)
const message=ref('')
const reviewMode=ref(false),relayFailed=ref(false),workFailed=ref(false),reviewFailed=ref(false)
let initialized=false
const deliveryPath=(row:Row)=>row.delivery_id?{path:detailPath(row.id),query:{delivery:row.delivery_id}}:detailPath(row.id)
const shown=computed(()=>reviewMode.value?review.value:work.value)
const day=ref(today())
let midnight:ReturnType<typeof setTimeout>
function scheduleDay(){
 clearTimeout(midnight)
 day.value=today()
 const next=Date.parse(day.value+'T00:00:00+08:00')+86400000
 midnight=setTimeout(()=>{scheduleDay();void refresh()},Math.max(1000,next-Date.now()))
}
function deadline(row:Row){
 if(!row.due_date)return t('未设期限')
 if(isOverdue(row,day.value))return t('已逾期')
 if(row.due_date===day.value&&row.status!=='paused'&&row.project_status!=='paused')return t('今天到期')
 return ''
}
const moment=computed(()=>new Intl.DateTimeFormat(locale.value,{month:'short',day:'numeric',weekday:'long',timeZone:'Asia/Shanghai'}).format(new Date(day.value+'T00:00:00+08:00')))
const detailPath=(id:string)=>'/tasks/'+encodeURIComponent(id)
let request:AbortController|undefined
const writable=computed(()=>store.user?.role!=='viewer')
const plan=ref<Row>(),planFailed=ref(false)
const scoped=computed(()=>!!(store.projectId||store.customerId||store.teamId))
const priorities=computed(()=>{
 if(!plan.value||scoped.value)return []
 const groups=['notes','running','review','waiting']
 const rows=new Map(groups.flatMap(key=>plan.value![key]||[]).map((row:Row)=>[row.id,row]))
 return (plan.value.focus as string[]).slice(0,3).map(id=>rows.get(id)).filter((row):row is Row=>!!row)
})
// 个人接力接口返回所有项目，不含客户和团队。细分范围只展示页面中可核对的任务。
const pageOnly=computed(()=>!!(store.customerId||store.teamId))
const recent=computed(()=>{
 const listed=new Set([...(work.value?.items||[]),...(review.value?.items||[])].map(row=>row.id))
 return relays.value.filter(row=>(!store.projectId||row.project_id===store.projectId)&&
   (!pageOnly.value||listed.has(row.task_id))).slice(0,5)
})
const showGuide=computed(()=>writable.value&&store.projects.length>0&&plan.value&&!plan.value.purpose&&!plan.value.active_count&&
 !plan.value.focus?.length&&work.value?.items.length===0&&review.value?.items.length===0)
const showRelayPanel=computed(()=>writable.value&&(relayFailed.value||recent.value.length>0))
async function refresh(){
 if((document.hidden&&work.value)||busy.value)return
 busy.value=true
 request=new AbortController()
 const {signal}=request
 try{
  const scope={project_id:store.projectId,customer_id:store.customerId,team_id:store.teamId,limit:10}
  // 接力、今日计划与两份任务清单独立读取。账号失效仍按原逻辑清空整个工作台。
  function optional(failure:unknown){
   if([401,428].includes((failure as Row)?.status))throw failure
   return null
  }
  const [current,waiting,list,today]=await Promise.all([
   api('/workbench'+query({view:'execute',due_first:true,...scope}),'GET',undefined,{signal}).catch(optional),
   api('/workbench'+query({view:'review',phase:'review',...scope}),'GET',undefined,{signal}).catch(optional),
   writable.value?api('/workbench/relays?include_pending=true','GET',undefined,{signal}).catch(optional):[],
   writable.value&&!scoped.value?api('/today/plan','GET',undefined,{signal}).catch(optional):undefined
  ])
  if(!signal.aborted){
   work.value=current??undefined;review.value=waiting??undefined;relays.value=list??[];error.value=''
   workFailed.value=!current;reviewFailed.value=!waiting;relayFailed.value=!list
   if(!initialized&&(current||waiting)){
    reviewMode.value=!current?.items?.length&&!!waiting?.items?.length
    initialized=true
   }
   plan.value=today?.user_id===store.user?.id?today:undefined
   planFailed.value=writable.value&&!scoped.value&&!plan.value
  }
 }catch(e){
  if(!signal.aborted){
   work.value=undefined;review.value=undefined;relays.value=[];plan.value=undefined;error.value=(e as Error).message
   workFailed.value=reviewFailed.value=relayFailed.value=planFailed.value=false
  }
 }finally{busy.value=false}
}
onMounted(()=>{
 scheduleDay()
 void refresh()
 window.addEventListener('focus',refresh)
 document.addEventListener('visibilitychange',refresh)
})
onUnmounted(()=>{
 clearTimeout(midnight)
 request?.abort()
 window.removeEventListener('focus',refresh)
 document.removeEventListener('visibilitychange',refresh)
})
async function copy(row:Row){
 const prompt=relayPrompt(row.number)
 if(!prompt)return
 message.value=await copyInstallText(prompt)?t('已复制，请粘贴到 Codex 对话中'):prompt
}
</script>
<template>
 <section class="desktop-home">
  <div class="desk-tools">
   <strong>{{moment}}</strong>
   <PersonalTaskEntry v-if="writable" @saved="refresh" @open="id=>$router.push(detailPath(id))"/>
   <RouterLink v-if="writable" to="/feature-02?note=1">{{t('记一件事')}}</RouterLink>
   <RouterLink v-if="showGuide" to="/feature-02?guide=1">{{t('首次使用')}}</RouterLink>
   <RouterLink v-if="writable&&!showRelayPanel" to="/automation?relay=1">{{t('自动接力')}}</RouterLink>
   <span v-if="scoped">{{t('仅显示筛选范围内的任务')}}</span>
   <button class="refresh" :disabled="busy" :aria-label="t('刷新工作台')" @click="refresh">
    <el-icon :class="{'is-loading':busy&&!work}"><Refresh/></el-icon>{{t('刷新')}}
   </button>
  </div>
  <p v-if="error" role="alert">{{error}}</p>
  <p v-else-if="planFailed" role="status">{{t('暂时无法读取今日重点，其他任务仍可查看。')}}</p>
  <section v-if="priorities.length" class="priorities">
   <RouterLink to="/feature-02?tab=focus">{{t('今日重点')}}</RouterLink>
   <ol>
    <li v-for="row in priorities" :key="row.id">
     <RouterLink :to="row.number?detailPath(row.id):'/feature-02?tab=focus'">{{row.title||row.text}}</RouterLink>
    </li>
   </ol>
  </section>
  <div class="home-grid">
   <section>
    <header>
     <div class="tabs">
      <button :aria-pressed="!reviewMode" @click="reviewMode=false">{{t('我执行')}} <span>{{work?.counts.all??'–'}}</span></button>
      <button :aria-pressed="reviewMode" @click="reviewMode=true">{{t('待我验收')}} <span>{{review?.counts.review??'–'}}</span></button>
     </div>
     <RouterLink v-if="!reviewMode||writable" :to="reviewMode?'/mine?queue=review':'/mine'">{{t('查看全部')}} <el-icon><ArrowRight/></el-icon></RouterLink>
    </header>
    <div v-if="message" role="status" class="notice">{{message}} <button @click="message=''">{{t('关闭')}}</button></div>
    <p v-if="reviewMode?reviewFailed:workFailed" role="alert">{{reviewMode?t('暂时无法读取待验收任务，请刷新重试。'):t('暂时无法读取执行任务，请刷新重试。')}}</p>
    <p v-if="shown&&!shown.items.length" class="empty">{{reviewMode?t('当前没有待验收的任务'):t('暂无待执行任务')}}</p>
    <div v-if="shown?.items?.length" class="tasks">
     <div class="task head" aria-hidden="true"><span>{{t('任务')}}</span><span>{{t('状态')}}</span><span>{{t('截止日期')}}</span><span>{{t('操作')}}</span></div>
     <article v-for="row in shown.items" :key="row.id" class="task">
      <div>
       <RouterLink :to="detailPath(row.id)" class="subject">{{row.title}}</RouterLink>
       <small>{{row.number}} · {{row.project}}<template v-if="row.delivery_version"> · v{{row.delivery_version}}</template></small>
      </div>
      <div>
       <span :class="{'in-progress':row.status==='in_progress'}">{{row.relay?relayLabel(relayPhase(row.relay)):statusLabel(row.status)}}</span>
       <small v-if="row.status==='in_progress'">{{row.progress}}%</small>
       <small v-if="row.blocked_reason">{{row.blocked_reason}}</small>
      </div>
      <div class="deadline" :class="{overdue:isOverdue(row,day)}">
       {{deadline(row)}}<time v-if="row.due_date" :datetime="row.due_date">{{row.due_date}}</time>
      </div>
      <div class="actions">
       <RouterLink v-if="reviewMode||row.status==='pending_review'" :to="deliveryPath(row)">{{row.delivery_id?t('查看交付'):t('查看任务')}}</RouterLink>
       <RouterLink v-else-if="row.handling==='personal'&&row.allowed_actions?.includes('submit_own')" :to="{path:detailPath(row.id),query:{action:'submit_own'}}">{{t('我已做完')}}</RouterLink>
       <RouterLink v-else-if="['todo','paused'].includes(row.status)&&!row.relay" :to="detailPath(row.id)">{{t('查看任务')}}</RouterLink>
       <RouterLink v-else :to="'/office?task='+row.id">{{t('查看进度')}}</RouterLink>
       <button v-if="writable&&!reviewMode&&row.codex_prompt_available&&!row.relay&&relayPrompt(row.number)"
        :title="t('复制接力提示词')" :aria-label="t('复制接力提示词')+' '+row.number" @click="copy(row)">
         <el-icon><CopyDocument/></el-icon>{{t('复制接力提示词')}}
       </button>
      </div>
     </article>
    </div>
   </section>
   <aside v-if="showRelayPanel">
    <header>
     <h2>{{pageOnly?t('本页任务的接力'):t('最近接力')}}</h2>
     <RouterLink to="/automation?relay=1">{{t('自动接力')}} <el-icon><ArrowRight/></el-icon></RouterLink>
    </header>
    <p v-if="relayFailed" role="alert">{{t('暂时无法读取接力记录，请刷新重试。')}}</p>
    <article v-for="r in recent" :key="r.relay_id" class="recent">
     <small>{{r.number}} · {{relayLabel(relayPhase(r),r.task_status)}}</small>
     <RouterLink :to="'/office?task='+r.task_id" class="subject">{{r.title}}</RouterLink>
     <RouterLink v-if="r.state==='pending'" :to="{path:'/automation',query:{relay:'1',review:r.relay_id}}">{{t('查看并确认')}}</RouterLink>
     <span v-else-if="r.task_status!=='accepted'">{{relayNext(relayPhase(r),r.task_status)}}</span>
    </article>
   </aside>
  </div>
 </section>
</template>
<style scoped>
.desktop-home{width:100%;color:#1d302c;container-type:inline-size;line-height:1.55;font-size:14px;overflow-wrap:anywhere}
button{font:inherit;padding:0;border:0;background:transparent;cursor:pointer;color:inherit}
.desk-tools,nav,header,.tabs,.notice{display:flex;gap:16px;align-items:center;flex-wrap:wrap}
.desk-tools{padding:1px 0 14px;gap:8px 18px}
.desk-tools .refresh{margin-left:auto}
.desk-tools a,.priorities>a{font-size:13px;color:var(--accent)}
.priorities{display:flex;gap:6px 16px;align-items:baseline;flex-wrap:wrap;padding:0 0 14px}
.priorities ol{margin:0;padding-left:22px;flex:1 1 230px;min-width:0}
.priorities li{padding:3px 0}
.priorities li a{display:block;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;color:inherit}
.priorities li a:hover,.priorities li a:focus-visible{white-space:normal;text-decoration:underline}
strong{font-size:18px;font-weight:600}
header a,.actions a,.actions button,.refresh{display:inline-flex;align-items:center;gap:5px}
nav a{color:#4c625a}
.el-icon{font-size:15px}
button.refresh{height:32px;padding:0 10px;border:1px solid #d4dfd9;border-radius:6px;font-size:13px;color:#3b574d}
button:disabled{opacity:.5}
.home-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(220px,26%);gap:28px;align-items:start}
.home-grid:has(>section:only-child){grid-template-columns:1fr}
header{justify-content:space-between;min-height:43px;border-bottom:1px solid #dfe7e4;gap:8px}
header a,.actions a,.actions button,.notice button{color:#166553;font-size:13px}
.tabs{gap:20px}
.tabs button{height:43px;color:#5f706a;white-space:nowrap;border-bottom:2px solid transparent;margin-bottom:-1px}
.tabs button[aria-pressed=true]{color:#166553;border-bottom-color:#166553;font-weight:600}
.tabs button span{font-size:13px;margin-left:3px}
.task{display:grid;grid-template-columns:minmax(0,1fr) minmax(66px,14%) 86px minmax(105px,17%);gap:12px;align-items:center;padding:12px 10px;border-bottom:1px solid #e6ece9}
.task.head{padding:8px 10px;color:#586963;background:#f6f8f7;font-size:13px}
.subject{display:block;color:#1d302c;font-weight:550}
small,.recent span,time{display:block;color:#667772;font-size:13px;font-weight:400}
small{margin-top:4px}
.deadline{color:#476356;font-size:13px;line-height:1.5}
.overdue,.overdue time{color:#a54123}
.in-progress{color:#166553}
.actions{display:grid;gap:5px;justify-items:start}
.actions button{text-align:left}
a:hover,.actions button:hover{color:#125241;text-decoration:underline}
h2{font-size:15px;margin:0;font-weight:600}
.recent{padding:12px 0;border-bottom:1px solid #e6ece9}
.recent small{margin:0 0 5px}.recent span{color:#426559;margin-top:6px}
.notice{padding:10px;color:#166553;justify-content:space-between;font-size:13px}
[role=alert]{color:#a54123}
.empty{font-size:13px;color:#667772;padding:24px 0;margin:0}
@container (max-width:900px){.home-grid{grid-template-columns:1fr;gap:20px}.desk-tools{padding-bottom:12px}}
@container (max-width:590px){.task{grid-template-columns:minmax(0,1fr) 88px;align-items:start}.task.head{display:none}.actions{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:14px}}
</style>
