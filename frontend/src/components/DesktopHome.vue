<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref} from 'vue'
import {api} from '../api/client'
import {fmtDate,statusLabel,type Row} from '../domain'
import {locale,t} from '../i18n'
import {useWorkspace} from '../stores/workspace'
import {copyInstallText} from '../pluginInstall'
import {relayPrompt,relayLabel,relayNext} from '../desktop'
import {Refresh,ArrowRight,OfficeBuilding,Bell,Document,Calendar,CopyDocument} from '@element-plus/icons-vue'

const store=useWorkspace()
const work=ref<Row>(),review=ref<Row>(),relays=ref<Row[]>([]),error=ref(''),busy=ref(false)
const message=ref('')
const reviewMode=ref(false)
const shown=computed(()=>reviewMode.value?review.value:work.value)
const moment=computed(()=>new Intl.DateTimeFormat(locale.value,{month:'short',day:'numeric',weekday:'long',timeZone:'Asia/Shanghai'}).format(new Date(work.value?.as_of||Date.now())))
const detailPath=(id:string)=>'/tasks/'+encodeURIComponent(id)
const shortcuts=computed(()=>[
 {to:'/office',title:t('虚拟办公室'),text:t('看工位、排队和任务回放'),icon:OfficeBuilding},
 {to:'/feature-02',title:t('今日计划'),text:t('挑选今天要做的三件事'),icon:Calendar},
 {to:'/feature-03',title:t('收件箱与规则'),text:t('查看待处理和退回提醒'),icon:Bell},
 {to:'/feature-06',title:t('材料与知识'),text:t('把纪要拆成待办草稿'),icon:Document},
])
let request:AbortController|undefined
const writable=computed(()=>store.user?.role!=='viewer')
async function refresh(){
 if(document.hidden||busy.value)return
 busy.value=true
 request=new AbortController()
 const {signal}=request
 try{
  const [current,waiting,list]=await Promise.all([
   api('/workbench?view=execute&limit=10','GET',undefined,{signal}),
   api('/workbench?view=review&limit=10','GET',undefined,{signal}),
   writable.value?api('/workbench/relays','GET',undefined,{signal}):[]
  ])
  if(!signal.aborted){
   work.value=current;review.value=waiting;relays.value=list;error.value=''
  }
 }catch(e){
  if(!signal.aborted){
   work.value=undefined;review.value=undefined;relays.value=[];error.value=(e as Error).message
  }
 }finally{busy.value=false}
}
onMounted(()=>{
 void refresh()
 window.addEventListener('focus',refresh)
 document.addEventListener('visibilitychange',refresh)
})
onUnmounted(()=>{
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
   <nav :aria-label="t('日常工具')">
    <RouterLink v-for="s in shortcuts" :key="s.to" :to="s.to" :title="s.text">
     <el-icon><component :is="s.icon"/></el-icon>{{s.title}}
    </RouterLink>
   </nav>
   <button class="refresh" :disabled="busy" :aria-label="t('刷新工作台')" @click="refresh">
    <el-icon :class="{'is-loading':busy}"><Refresh/></el-icon>{{t('刷新')}}
   </button>
  </div>
  <p v-if="error" role="alert">{{error}}</p>
  <div class="home-grid">
   <section>
    <header>
     <div class="tabs">
      <button :aria-pressed="!reviewMode" @click="reviewMode=false">{{t('我执行')}} <span>{{work?.counts.all??'–'}}</span></button>
      <button :aria-pressed="reviewMode" @click="reviewMode=true">{{t('待我验收')}} <span>{{review?.counts.review??'–'}}</span></button>
     </div>
     <RouterLink :to="reviewMode?'/automation':'/mine'">{{t('查看全部')}} <el-icon><ArrowRight/></el-icon></RouterLink>
    </header>
    <div v-if="message" role="status" class="notice">{{message}} <button @click="message=''">{{t('关闭')}}</button></div>
    <p v-if="shown&&!shown.items.length" class="empty">{{reviewMode?t('当前没有待验收的任务'):t('暂无待执行任务')}}</p>
    <div v-if="shown?.items?.length" class="tasks">
     <div class="task head" aria-hidden="true"><span>{{t('任务')}}</span><span>{{t('状态')}}</span><span>{{t('截止日期')}}</span><span>{{t('操作')}}</span></div>
     <article v-for="row in shown.items" :key="row.id" class="task">
      <div>
       <RouterLink :to="detailPath(row.id)" class="subject">{{row.title}}</RouterLink>
       <small>{{row.number}} · {{row.project}}<template v-if="row.delivery_version"> · v{{row.delivery_version}}</template></small>
      </div>
      <div>
       <span :class="{'in-progress':row.status==='in_progress'}">{{row.relay?relayLabel(row.relay.state):statusLabel(row.status)}}</span>
       <small v-if="row.status==='in_progress'">{{row.progress}}%</small>
      </div>
      <time>{{row.due_date||'—'}}</time>
      <div class="actions">
       <RouterLink v-if="reviewMode" :to="detailPath(row.id)">{{t('查看交付')}}</RouterLink>
       <RouterLink v-else :to="'/office?task='+row.id">{{t('步骤回放')}}</RouterLink>
       <button v-if="writable&&!reviewMode&&row.codex_prompt_available&&!row.relay&&relayPrompt(row.number)"
        :title="t('复制接力提示词')" :aria-label="t('复制接力提示词')+' '+row.number" @click="copy(row)">
         <el-icon><CopyDocument/></el-icon>{{t('复制接力提示词')}}
       </button>
      </div>
     </article>
    </div>
   </section>
   <aside v-if="writable">
    <header>
     <h2>{{t('最近接力')}}</h2>
     <RouterLink to="/automation?relay=1">{{t('自动接力')}} <el-icon><ArrowRight/></el-icon></RouterLink>
    </header>
    <p v-if="!relays.length&&!busy" class="empty">{{t('在待办中复制接力提示词，粘贴到 Codex 开始。')}}</p>
    <article v-for="r in relays.slice(0,5)" :key="r.relay_id" class="recent">
     <small>{{r.number}} · {{relayLabel(r.state)}}</small>
     <RouterLink :to="'/office?task='+r.task_id" class="subject">{{r.title}}</RouterLink>
     <span>{{relayNext(r.state,r.task_status)}}</span>
    </article>
   </aside>
  </div>
 </section>
</template>
<style scoped>
.desktop-home{width:100%;color:#1d302c;container-type:inline-size;line-height:1.55;font-size:14px;overflow-wrap:anywhere}
button{font:inherit;padding:0;border:0;background:transparent;cursor:pointer;color:inherit}
.desk-tools,nav,header,.tabs,.notice{display:flex;gap:16px;align-items:center;flex-wrap:wrap}
.desk-tools{padding:1px 0 20px;gap:14px 22px;justify-content:space-between}
strong{font-size:18px;font-weight:600}
nav{margin-right:auto;font-size:13px;gap:8px 18px}
nav a,header a,.actions a,.actions button,.refresh{display:inline-flex;align-items:center;gap:5px}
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
@container (max-width:900px){.home-grid{grid-template-columns:1fr;gap:20px}.desk-tools{padding-bottom:12px}nav{order:3;width:100%}}
@container (max-width:590px){.task{grid-template-columns:1fr 88px;align-items:start}.task.head{display:none}.actions{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:14px}}
</style>
