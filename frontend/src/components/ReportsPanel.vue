<script setup lang="ts">
import { t,locale } from '../i18n'
import {computed,onBeforeUnmount,onMounted,reactive,ref,watch} from 'vue'
// Element Plus 的星期栏和整周选取使用 Day.js 的周起始日。
import 'dayjs/locale/zh-cn'
import {ElMessage} from 'element-plus'
import {ArrowLeft,ArrowRight,Clock,Download,Message,MoreFilled,User,OfficeBuilding,DataAnalysis,Refresh} from '@element-plus/icons-vue'
import {api,ApiError,query,download} from '../api/client'
import {useKeywordPagination} from '../composables/useKeywordFilter'
import {useWorkspace} from '../stores/workspace'
import {type Row,today,fmtDate,weekRangeLabel} from '../domain'
import {cadenceNames,mayViewTeam,offsetPeriod,periodStart,reportSubjects,validDate,type Cadence,type ReportScope} from '../reportCenter'
import Feature04 from './Feature04.vue'
import ReportAnalysis from './ReportAnalysis.vue'
import ReportPaper from './ReportPaper.vue'
import ReportWeekDetails from './ReportWeekDetails.vue'
import DailyReportContent from './DailyReportContent.vue'
import PersonalReports from './PersonalReports.vue'

const props=defineProps<{query?:Row}>()
const emit=defineEmits<{navigate:[selection:Record<string,string>]}>()
function selectSection(destination:ReportScope|'analysis'|'activity'|'subscriptions'){
 if(destination==='subscriptions'&&viewer.value)return
 if(destination==='team'&&!teamOptions.value.length)return
 if(destination==='personal'||destination==='team')showReports(destination)
 else {linkError.value='';tab.value=destination}
 emit('navigate',{tab:destination})
}
const store=useWorkspace(),user=computed<Row>(()=>store.user||{})
const viewer=computed(()=>user.value.role==='viewer')
const mounted=ref(false),linkError=ref(''),content=ref<HTMLElement>()
const mode=ref<'report'|'analysis'|'subscriptions'|'activity'>('report'),scope=ref<ReportScope>('personal')
const cadence=ref<Cadence>('weekly')
const narrowScreen=typeof window==='undefined'?undefined:window.matchMedia?.('(max-width: 640px)')
const narrow=ref(!!narrowScreen?.matches)
const compact=computed(()=>narrow.value&&cadence.value!=='daily')
function resizeTools(){narrow.value=!!narrowScreen?.matches}
const tab=computed({
 get:()=>mode.value==='report'?cadence.value:mode.value,
 set:(value:Cadence|'analysis'|'subscriptions'|'activity')=>{
  if(viewer.value&&value==='subscriptions')return
  if(value==='analysis'||value==='subscriptions'||value==='activity')mode.value=value
  else{mode.value='report';cadence.value=value}
 }
})
const shortNames={daily:'Daily',weekly:'Weekly',monthly:'Monthly'}
const prefix=computed(()=>({daily:t('日'),weekly:locale.value==='en-US'?'week':'周',monthly:t('月')}))
const dates=reactive({weekly:periodStart('weekly'),monthly:periodStart('monthly'),daily:today()})
const date=computed({
 get:()=>dates[cadence.value],
 set:(value:string)=>{if(validDate(value))dates[cadence.value]=periodStart(cadence.value,value)}
})
const businessDate=ref(today())
const current=computed(()=>periodStart(cadence.value,businessDate.value))
function syncDay(){businessDate.value=today()}
const dateFormat=computed(()=>{
 if(cadence.value==='monthly')return t('YYYY 年 M 月')
 if(cadence.value==='daily')return 'YYYY.MM.DD'
 const end=offsetPeriod('daily',date.value,6)
 const crossesYear=end.slice(0,4)!==date.value.slice(0,4)
 if(crossesYear&&narrow.value)return 'YYYY.M.D[–'+end.split('-').map(Number).join('.')+']'
 return 'YYYY.MM.DD[ – '+end.slice(crossesYear?0:5).replaceAll('-','.')+']'
})
function shiftPeriod(by:number){date.value=offsetPeriod(cadence.value,date.value,by)}

const teamOptions=computed(()=>store.teams.filter(team=>mayViewTeam(user.value,team)))
const subjectsByTeam=computed(()=>new Map(store.teams.map(team=>[
 team.id,reportSubjects(user.value,team,store.users,store.projects)
])))
const personalOptions=computed(()=>store.teams.filter(t=>subjectsByTeam.value.get(t.id)?.length))
const availableTeams=computed(()=>scope.value==='team'?teamOptions.value:personalOptions.value)
function defaultTeam(){
 return personalOptions.value.find(t=>subjectsByTeam.value.get(t.id)?.some(m=>m.id===user.value.id))?.id||
  personalOptions.value[0]?.id||teamOptions.value[0]?.id||''
}
const reportTeam=ref(defaultTeam()),subject=ref(user.value.id||'')
const reportMembers=computed(()=>subjectsByTeam.value.get(reportTeam.value)||[])
const activeTeam=computed(()=>availableTeams.value.find(t=>t.id===reportTeam.value))
const eligible=computed(()=>!!activeTeam.value&&(scope.value==='team'||reportMembers.value.some(m=>m.id===subject.value)))
function normalizeScope(){
 if(!activeTeam.value)reportTeam.value=availableTeams.value[0]?.id||''
 if(!reportMembers.value.some(m=>m.id===subject.value)){
  subject.value=reportMembers.value.find(m=>m.id===user.value.id)?.id||reportMembers.value[0]?.id||''
 }
}
watch([scope,availableTeams,reportTeam],normalizeScope,{immediate:true,flush:'sync'})
function showReports(value:ReportScope){
 linkError.value='';scope.value=value;mode.value='report'
}

const report=ref<Row|null>(null),error=ref(''),busy=ref(false),generating=ref(false),exporting=ref(false)
const saveWarning=ref(''),autoSaved=ref(false)
const subscriptionDialog=ref<InstanceType<typeof PersonalReports>>()
const selectedSnapshot=ref(''),historyDialog=ref(false),historyBusy=ref(false),historyError=ref('')
const history=ref<Row[]>([]),detailsOpen=ref(false),sendDialog=ref(false),recipients=ref(''),sending=ref(false)
const endpoint=computed(()=>cadence.value==='daily'?'/reports/daily':'/reports/stage')
function scopeParams(){
 return {team_id:reportTeam.value,report_type:scope.value,
  ...(scope.value==='personal'?{user_id:subject.value}:{}),
  ...(cadence.value==='daily'?{}:{cadence:cadence.value})}
}
function params(){return {...scopeParams(),date:date.value}}
const filterKey=()=> ['devflow.reports','team',encodeURIComponent(user.value.id),
  user.value.team_scope_version || user.value.role].join('.')
const requestKey=computed(()=>JSON.stringify([filterKey(),mode.value,eligible.value,params()]))
const isCurrentReport=computed(()=>!viewer.value&&mode.value==='report'&&eligible.value&&!selectedSnapshot.value&&
 date.value===current.value&&(scope.value==='team'||subject.value===user.value.id))
const canSubscribeHere=computed(()=>isCurrentReport.value&&!!report.value&&
 (cadence.value==='daily'||report.value.can_generate===true))
const subscriptionLabel=computed(()=>{
 const row=report.value?.subscription
 if(!row)return t('订阅到邮箱')
 if(!row.enabled)return t('订阅已暂停')
 return row.status==='blocked'?t('投递受阻'):t('已订阅')
})
function onSubscribed(row:Row){
 if(!canSubscribeHere.value||!report.value||!row?.self_service||row.owner_id!==user.value.id||
    row.team_id!==reportTeam.value||row.cadence!==cadence.value||row.report_type!==scope.value)return
 report.value.subscription=row
}
const mayGenerate=computed(()=>!viewer.value&&eligible.value&&!!report.value&&!report.value.snapshot&&
 !selectedSnapshot.value&&(cadence.value==='daily'||report.value.can_generate===true))
const canExport=computed(()=>(cadence.value==='daily'?report.value?.snapshot:report.value?.can_export)&&!!report.value?.snapshot_id&&
 (!selectedSnapshot.value||report.value.snapshot_id===selectedSnapshot.value))
const maySend=computed(()=>!viewer.value&&scope.value==='team'&&cadence.value==='weekly'&&
 !selectedSnapshot.value&&!!report.value?.can_generate)
const running=computed(()=>busy.value||generating.value||exporting.value||sending.value)
let request=0,historyRequest=0
function invalidate(){
 request++;historyRequest++;report.value=null;error.value='';busy.value=false;saveWarning.value='';autoSaved.value=false
 generating.value=false;exporting.value=false;sending.value=false
 history.value=[];historyDialog.value=false;historyBusy.value=false;historyError.value=''
 detailsOpen.value=false;sendDialog.value=false;recipients.value=''
}
watch(requestKey,()=>{selectedSnapshot.value='';invalidate()},{flush:'sync'})
watch(selectedSnapshot,invalidate,{flush:'sync'})
watch([mounted,requestKey,selectedSnapshot,linkError],()=>{
 if(!mounted.value||mode.value!=='report')return
 if(content.value)content.value.scrollTop=0
 if(eligible.value&&!linkError.value)loadReport()
})
watch(mode,()=>{if(content.value)content.value.scrollTop=0})
// 切换语言只读取当前版本，不触发自动保存，也不改变订阅、导出或历史选择。
let pendingTranslation=false,translationRequest=0
watch([locale,running],async ([language,inFlight],[previous])=>{
 if(language!==previous)pendingTranslation=true
 if(!pendingTranslation||inFlight)return
 pendingTranslation=false
 const currentReport=report.value
 if(!currentReport?.stage||mode.value!=='report'||cadence.value==='daily')return
 const id=request,translationId=++translationRequest
 try{
  const data=await api(endpoint.value+query({...params(),snapshot_id:currentReport.snapshot_id||selectedSnapshot.value}))
  if(translationId===translationRequest&&request===id&&locale.value===language&&report.value===currentReport&&data.stage)currentReport.stage=data.stage
 }catch(e){
  if(translationId===translationRequest&&request===id&&locale.value===language)ElMessage.error((e as Error).message)
 }
})
async function loadReport(){
 if(!eligible.value||mode.value!=='report'||running.value||linkError.value)return
 syncDay()
 const id=++request
 const url=endpoint.value,body=params(),snapshot_id=selectedSnapshot.value
 const read=()=>api(url+query({...body,snapshot_id}))
 const save=isCurrentReport.value
 busy.value=true;error.value='';report.value=null;autoSaved.value=false;saveWarning.value=''
 try{
  if(!save){
   const data=await read()
   if(id===request)report.value=data
   return
  }
  // 当期只请求一次。保存和读取使用同一份内容，历史链接始终只读。
  const data=await api(url+'/autosave','POST',body)
  if(id!==request)return
  report.value=data
  autoSaved.value=!!data.snapshot&&!!data.snapshot_id
 }catch(e){
  if(id!==request)return
  // 跨日、写入异常时仍可查阅原范围，不能把旧版标成已自动保存。
  if(save&&e instanceof ApiError&&(e.code==='REPORT_PERIOD_CHANGED'||e.status>=500||e.status===405)){
   try{
    const data=await read()
    if(id!==request)return
    report.value=data
    saveWarning.value=e.code==='REPORT_PERIOD_CHANGED'?e.message:
     t('自动保存未成功，当前显示')+(data.snapshot?t('上次保存的版本。'):t('实时预览。'))
   }catch(readError){if(id===request)error.value=(readError as Error).message}
  }else error.value=(e as Error).message
 }
 finally{if(id===request)busy.value=false}
}
async function generate(){
 if(!mayGenerate.value||running.value)return
 const id=++request
 generating.value=true
 try{
  const result=await api(endpoint.value+'/generate','POST',params())
  if(id===request){report.value=result;ElMessage.success(cadenceNames[cadence.value]+t('快照已保存'))}
 }catch(e){if(id===request)ElMessage.error((e as Error).message)}
 finally{if(id===request)generating.value=false}
}
async function exportReport(format:'docx'|'xlsx'){
 if(running.value||(cadence.value==='daily'&&format!=='docx')||(!mayGenerate.value&&!canExport.value))return
 const key=requestKey.value
 if(!canExport.value)await generate()
 if(key!==requestKey.value||!canExport.value||running.value)return
 const id=request
 exporting.value=true
 try{
  await download('/reports/stage/export'+query({...params(),cadence:cadence.value,snapshot_id:report.value?.snapshot_id,format}),
   (report.value?.subject_user_name||report.value?.team_name||'')+cadenceNames[cadence.value]+'.'+format)
 }catch(e){if(id===request)ElMessage.error((e as Error).message)}
 finally{if(id===request)exporting.value=false}
}
function historyLabel(row:Row){
 const start=row.date||row.start||row.week_start
 if(!validDate(start))return '—'
 return cadence.value==='weekly'?weekRangeLabel(start).split('（')[0]:cadence.value==='monthly'?start.slice(0,7):start
}
const {keyword:historyKeyword,filteredRows:filteredHistory,pagedRows:historyRows,page:historyPage,pageSize:historySize}=
 useKeywordPagination(history,row=>[historyLabel(row),row.subject_user_name,row.title,fmtDate(row.cutoff),'v'+row.revision])
async function openHistory(){
 if(historyBusy.value||!eligible.value)return
 const id=++historyRequest
 historyDialog.value=true;historyBusy.value=true;historyError.value='';historyKeyword.value='';historyPage.value=1
 try{
  const result=await api(endpoint.value+'/history'+query(scopeParams()))
  if(id===historyRequest)history.value=result
 }catch(e){if(id===historyRequest)historyError.value=(e as Error).message}
 finally{if(id===historyRequest)historyBusy.value=false}
}
function selectSnapshot(item:Row){
 historyDialog.value=false
 date.value=item.date||item.start||item.week_start
 if(item.snapshot_id===selectedSnapshot.value)loadReport()
 else selectedSnapshot.value=item.snapshot_id
}
async function sendWeek(){
 const addresses=recipients.value.split(/[,，\n]/).map(s=>s.trim()).filter(Boolean)
 if(!maySend.value||running.value||!addresses.length)return
 const id=++request
 sending.value=true
 try{
  const result=await api('/reports/weekly/generate','POST',{team_id:reportTeam.value,week_start:date.value,recipients:addresses})
  if(id!==request)return
  sendDialog.value=false;recipients.value=''
  ElMessage.success(result.delivery_warning||t('周报快照已保存，请在通知队列核对投递状态'))
  sending.value=false
  await loadReport()
 }catch(e){if(id===request)ElMessage.error((e as Error).message)}
 finally{if(id===request)sending.value=false}
}
function more(command:string){
 if(command==='history')openHistory()
 if(command==='refresh')loadReport()
 if(command==='latest')selectedSnapshot.value=''
 if(command==='save')generate()
 if(command==='current')date.value=current.value
 if(command==='print')window.print()
 if(command==='xlsx')exportReport('xlsx')
 if(command==='details')detailsOpen.value=true
 if(command==='send'){recipients.value='';sendDialog.value=true}
}

function restore(){
 try{
  const cached=JSON.parse(sessionStorage.getItem(filterKey())||'null')
  if(!cached)return
  if(cached.scope==='team'&&teamOptions.value.some(t=>t.id===cached.reportTeam))scope.value='team'
  if(availableTeams.value.some(t=>t.id===cached.reportTeam))reportTeam.value=cached.reportTeam
  if(reportMembers.value.some(m=>m.id===cached.subject))subject.value=cached.subject
  for(const key of Object.keys(cadenceNames) as Cadence[]){
   const value=cached.dates?.[key]||(key==='daily'?cached.day:key==='weekly'?cached.week:'')
   if(validDate(value))dates[key]=periodStart(key,value)
  }
  if(Object.hasOwn(cadenceNames,cached.cadence))cadence.value=cached.cadence
  if(['weekly','monthly','daily','subscriptions','analysis','activity'].includes(cached.tab))tab.value=cached.tab
 }catch{/* 浏览器禁用存储时使用默认范围 */}
}
function applyQuery(){
 const q=props.query
 const sectionOnly=q&&!['snapshot_id','report_type','team_id','user_id'].some(key=>key in q)
 if(sectionOnly&&(q.tab==='activity'||q.tab==='analysis'||(q.tab==='subscriptions'&&!viewer.value))){
  linkError.value='';tab.value=q.tab;return true
 }
 if(sectionOnly&&!(('date' in q)||('cadence' in q))&&(q.tab==='personal'||q.tab==='team')){
  if(q.tab==='team'&&!teamOptions.value.length){
   mode.value='report'
   linkError.value=t('报告链接无效或当前账号无权查看，请核对登录账号和报告范围。')
   return true
  }
  showReports(q.tab);return true
 }
 if(!q||!['cadence','report_type','team_id','date','user_id','snapshot_id'].some(key=>key in q))return false
 const teams=q.report_type==='team'?teamOptions.value:personalOptions.value
 const validSubject=q.report_type==='team'?!q.user_id:subjectsByTeam.value.get(q.team_id)?.some(m=>m.id===(q.user_id||user.value.id))
 mode.value='report'
 if(!['personal','team'].includes(q.report_type)||!['weekly','monthly','daily'].includes(q.cadence)||
  !teams.some(t=>t.id===q.team_id)||!validSubject||!validDate(q.date)||(q.snapshot_id&&typeof q.snapshot_id!=='string')){
  linkError.value=t('报告链接无效或当前账号无权查看，请核对登录账号和报告范围。')
  return true
 }
 linkError.value=''
 scope.value=q.report_type;reportTeam.value=q.team_id
 if(scope.value==='personal')subject.value=q.user_id||user.value.id
 tab.value=q.cadence;date.value=q.date;selectedSnapshot.value=q.snapshot_id||''
 return true
}
onMounted(()=>{
 narrowScreen?.addEventListener('change',resizeTools)
 if(typeof window!=='undefined'){
  window.addEventListener('focus',syncDay)
  window.addEventListener('pagehide',saveFilters)
 }
 restore()
 applyQuery()
 mounted.value=true
})
watch(()=>props.query,()=>{if(!applyQuery())showReports('personal')})
watch(()=>user.value.id,()=>{
 invalidate();linkError.value='';mode.value='report';scope.value='personal'
 reportTeam.value=defaultTeam();subject.value=user.value.id||'';normalizeScope()
 restore()
 applyQuery()
})
onBeforeUnmount(()=>{
 narrowScreen?.removeEventListener('change',resizeTools)
 if(typeof window!=='undefined'){
  window.removeEventListener('focus',syncDay)
  window.removeEventListener('pagehide',saveFilters)
 }
 saveFilters()
 invalidate()
})
function saveFilters(){
 if(!user.value.id||linkError.value)return
 try{
  sessionStorage.setItem(filterKey(),JSON.stringify({tab:tab.value,cadence:cadence.value,scope:scope.value,
   reportTeam:reportTeam.value,subject:subject.value,dates}))
 }catch{/* 只保留筛选项，禁用本地存储时不影响报告读取 */}
}
</script>
<template>
 <div class="report-workspace" :lang="locale">
  <div class="report-controls screen-only" :class="{'is-compact':compact&&mode==='report'&&activeTeam&&!linkError}">
   <div class="scope-line">
    <nav class="report-tabs" :aria-label="t('报告范围')">
     <button type="button" :aria-pressed="mode==='report'&&scope==='personal'" @click="selectSection('personal')"><el-icon><User/></el-icon>{{t('个人报告')}}</button>
     <button v-if="teamOptions.length" type="button" :aria-pressed="mode==='report'&&scope==='team'" @click="selectSection('team')"><el-icon><OfficeBuilding/></el-icon>{{t('团队报告')}}</button>
     <button type="button" :aria-pressed="tab==='activity'" @click="selectSection('activity')">{{locale==='en-US'?'Work log':'工作记录'}}</button>
     <button type="button" :aria-pressed="tab==='analysis'" @click="selectSection('analysis')"><el-icon><DataAnalysis/></el-icon>{{t('周期分析')}}</button>
     <button v-if="!viewer" type="button" :aria-pressed="tab==='subscriptions'" @click="selectSection('subscriptions')"><el-icon><Message/></el-icon>{{t('邮件订阅')}}</button>
    </nav>
    <div class="subjects" v-if="mode==='report'&&activeTeam&&!linkError">
     <el-select v-if="availableTeams.length>1" v-model="reportTeam" filterable :aria-label="t('选择团队')" :placeholder="t('选择团队')">
      <el-option v-for="team in availableTeams" :key="team.id" :value="team.id" :label="team.name"/>
     </el-select>
     <span v-else class="team-name">{{activeTeam.name}}</span>
     <el-select v-if="scope==='personal'&&reportMembers.length>1" v-model="subject" filterable :aria-label="t('报告成员')" :placeholder="t('选择成员')">
      <el-option v-for="member in reportMembers" :key="member.id" :value="member.id" :label="member.name+(member.id===user.id?t('（我）'):'')"/>
     </el-select>
    </div>
   </div>
   <div class="period-line" v-if="mode==='report'&&!linkError&&activeTeam">
    <div class="period" role="group" :aria-label="t('报告周期')">
     <button v-for="(name,key) in cadenceNames" :key="key" type="button" :aria-pressed="cadence===key" @click="tab=key">{{locale==='en-US'?shortNames[key]:name}}</button>
    </div>
    <div class="navigator">
     <button type="button" :aria-label="t('上一')+prefix[cadence]" @click="shiftPeriod(-1)"><el-icon><ArrowLeft/></el-icon></button>
     <el-date-picker :key="cadence" v-model="date" :type="cadence==='monthly'?'month':cadence==='weekly'?'week':'date'"
      :clearable="false" :editable="false" :show-week-number="false" :format="dateFormat" value-format="YYYY-MM-DD"
      :aria-label="cadence==='weekly'?t('选择自然周（周一至周日）'):cadenceNames[cadence]+t('日期')"
      :title="cadence==='weekly'?weekRangeLabel(date):undefined" :class="{weekly:cadence==='weekly'}"/>
     <button type="button" :aria-label="t('下一')+prefix[cadence]" @click="shiftPeriod(1)"><el-icon><ArrowRight/></el-icon></button>
    </div>
    <div class="report-actions">
     <template v-if="!compact">
      <button v-if="current!==date" type="button" class="period-reset" @click="date=current">{{cadence==='daily'?t('今天'):t('本')+prefix[cadence]}}</button>
      <button v-if="isCurrentReport&&autoSaved" type="button" class="autosaved" :disabled="running"
       :title="t('已自动保存 v')+report?.revision+' · '+fmtDate(report?.cutoff)+t('，点击刷新')" :aria-label="t('刷新并自动保存')" @click="loadReport">
       <el-icon><Refresh/></el-icon><span role="status">{{t('已自动保存')}}</span>
      </button>
      <el-button class="history" text :icon="Clock" :disabled="running" @click="openHistory">{{t('历史快照')}}</el-button>
      <el-button v-if="selectedSnapshot" text type="primary" :disabled="running" @click="selectedSnapshot=''">{{t('返回最新')}}</el-button>
      <el-button v-else-if="mayGenerate&&!isCurrentReport" :loading="generating" :disabled="running" @click="generate">{{t('保存快照')}}</el-button>
     </template>
     <el-button v-if="canSubscribeHere" :icon="Message" class="subscribe-current" :disabled="running"
      :type="report?.subscription?.status==='blocked'?'warning':report?.subscription?.enabled?'primary':'default'" plain
      :aria-label="subscriptionLabel" @click="subscriptionDialog?.openCurrent()">
      {{compact&&!report?.subscription?t('订阅'):subscriptionLabel}}
     </el-button>
     <el-button type="primary" :icon="Download" :loading="exporting" :disabled="running||(!mayGenerate&&!canExport)"
       @click="exportReport('docx')">{{mayGenerate?(compact?t('保存并导出'):t('保存并导出 Word')):compact?t('导出'):t('导出 Word')}}</el-button>
     <template v-if="cadence!=='daily'">
      <el-dropdown trigger="click" @command="more">
       <el-button class="more" :aria-label="t('更多报告操作')" :disabled="running||!report" :icon="MoreFilled"/>
       <template #dropdown>
        <el-dropdown-menu>
         <template v-if="compact">
          <el-dropdown-item v-if="isCurrentReport&&autoSaved" command="refresh">{{t('刷新并自动保存')}}</el-dropdown-item>
          <el-dropdown-item command="history">{{t('历史快照')}}</el-dropdown-item>
          <el-dropdown-item v-if="selectedSnapshot" command="latest">{{t('返回最新')}}</el-dropdown-item>
          <el-dropdown-item v-else-if="mayGenerate&&!isCurrentReport" command="save">{{t('保存快照')}}</el-dropdown-item>
          <el-dropdown-item v-if="current!==date" command="current">{{t('回到本')}}{{prefix[cadence]}}</el-dropdown-item>
         </template>
         <el-dropdown-item v-if="cadence==='weekly'" command="details">{{t('查看周报明细')}}</el-dropdown-item>
         <el-dropdown-item command="xlsx" :disabled="!mayGenerate&&!canExport">{{mayGenerate?t('保存并导出 Excel 明细'):t('导出 Excel 明细')}}</el-dropdown-item>
         <el-dropdown-item command="print">{{t('打印报告')}}</el-dropdown-item>
         <el-dropdown-item v-if="maySend" divided command="send">{{t('发送团队周报')}}</el-dropdown-item>
        </el-dropdown-menu>
       </template>
      </el-dropdown>
     </template>
    </div>
   </div>
  </div>
  <div class="report-content" ref="content">
   <div v-if="saveWarning" class="notice screen-only" role="alert">{{saveWarning}} <el-button :disabled="running" @click="loadReport">{{t('重新读取')}}</el-button></div>
   <Feature04 v-if="tab==='activity'" :key="user.id" :read-only="viewer" :selection="props.query"
     @navigate="details=>emit('navigate',{tab:'activity',...details})"/>
   <ReportAnalysis v-else-if="tab==='analysis'" :key="user.id"/>
   <PersonalReports v-else-if="tab==='subscriptions'" :key="user.id" :team-id="reportTeam" :cadence="cadence" :scope="scope"/>
   <div v-else-if="linkError" class="notice" role="alert">{{linkError}} <el-button @click="selectSection('personal')">{{t('查看个人报告')}}</el-button></div>
   <el-skeleton v-else-if="!mounted||busy" class="preview-placeholder" :rows="9" animated/>
   <el-empty v-else-if="!eligible" :description="t('当前账号暂无可选的报告团队')" :image-size="72">
    <el-button @click="selectSection('analysis')">{{t('查看周期分析')}}</el-button>
   </el-empty>
   <div v-else-if="error" class="notice" role="alert">{{error}} <el-button @click="loadReport">{{t('重试')}}</el-button></div>
   <DailyReportContent v-else-if="cadence==='daily'&&report" :report="report"/>
   <template v-else-if="report?.stage">
    <div v-if="!viewer&&!report.can_generate&&!report.snapshot" class="notice screen-only">{{t('当前仅可预览获授权的项目，保存和导出全队报告需要完整的团队项目权限。')}}</div>
    <ReportPaper :key="requestKey+selectedSnapshot" :report="report" :auto-saved="autoSaved"/>
    <div class="paper-links screen-only">
     <el-button v-if="cadence==='weekly'" text @click="detailsOpen=true">{{t('查看周报明细')}}</el-button>
     <el-button v-if="!report.snapshot" text @click="loadReport">{{t('刷新预览')}}</el-button>
     <el-button v-if="!viewer" text type="primary" :icon="Message" @click="selectSection('subscriptions')">{{t('管理邮件订阅')}}</el-button>
    </div>
   </template>
  </div>
  <PersonalReports v-if="canSubscribeHere" :key="requestKey" dialog-only ref="subscriptionDialog"
   :team-id="reportTeam" :scope="scope" :cadence="cadence" @saved="onSubscribed"/>
  <el-dialog v-model="historyDialog" :title="t('{period}历史快照',{period:cadenceNames[cadence]})" align-center destroy-on-close width="min(560px,94vw)">
   <el-skeleton v-if="historyBusy" :rows="4" animated/>
   <p v-else-if="historyError" role="alert">{{historyError}} <el-button @click="openHistory">{{t('重试')}}</el-button></p>
   <template v-else-if="history.length">
    <el-input v-model="historyKeyword" :aria-label="t('搜索历史快照')" :placeholder="t('搜索周期、版本、成员或保存日期')" clearable/>
    <button class="version" v-for="item in historyRows" :key="item.snapshot_id" type="button" @click="selectSnapshot(item)">
     <b>{{historyLabel(item)}} · v{{item.revision||1}}</b>
     <small>{{fmtDate(item.cutoff)}}</small>
    </button>
    <el-empty v-if="!historyRows.length" :description="t('暂无匹配版本')" :image-size="56"/>
    <el-pagination v-if="filteredHistory.length>historySize" v-model:current-page="historyPage" :page-size="historySize" :total="filteredHistory.length" :pager-count="5" layout="total, prev, pager, next"/>
   </template>
   <el-empty v-else :description="t('该范围暂无历史快照')" :image-size="56">
    <el-button v-if="mayGenerate" type="primary" @click="historyDialog=false;generate()">{{t('保存当前快照')}}</el-button>
   </el-empty>
  </el-dialog>
  <ReportWeekDetails v-if="detailsOpen&&report" :team-id="reportTeam" :week="date" :user-id="scope==='personal'?subject:''"
   :snapshot-id="report.snapshot_id" @close="detailsOpen=false"/>
  <el-dialog v-model="sendDialog" :title="t('发送团队周报')" width="min(490px,94vw)" :close-on-click-modal="false" align-center>
   <p>{{activeTeam?.name}} · {{weekRangeLabel(date)}}</p>
   <p>{{t('保存本周快照并加入通知队列。仅可发送给本团队有权限的主管。')}}</p>
   <el-input v-model="recipients" :aria-label="t('主管邮箱')" :placeholder="t('填写主管邮箱，多个用逗号分隔')" :disabled="sending"/>
   <template #footer>
    <el-button :disabled="sending" @click="sendDialog=false">{{t('取消')}}</el-button>
    <el-button :loading="sending" :disabled="!recipients.trim()" type="primary" @click="sendWeek">{{t('确认加入通知队列')}}</el-button>
   </template>
  </el-dialog>
 </div>
</template>
<style scoped>
.report-workspace{height:100%;min-height:0;display:flex;flex-direction:column;gap:6px}
.report-controls{border:1px solid #dee8e2;background:white;border-radius:11px;padding:0 12px;flex:none;container:report-tools / inline-size}
.scope-line,.report-tabs,.subjects,.period-line,.navigator,.report-actions,.period,.paper-links{display:flex;align-items:center;gap:10px}
.scope-line,.period-line{flex-wrap:wrap}
.scope-line{justify-content:space-between}
.report-tabs{flex-flow:row wrap;gap:0 18px;max-width:100%}
button{font-family:inherit}
nav button,.period button,.navigator button,.period-reset,.version{display:inline-flex;align-items:center;justify-content:center;gap:6px;background:none;border:0;color:#4d635a;font-size:13px;cursor:pointer;padding:0;white-space:nowrap}
nav button{position:relative;height:44px;font-size:14px}
nav button[aria-pressed=true]{color:#176955;font-weight:650}
nav button[aria-pressed=true]::after{content:"";position:absolute;bottom:-1px;left:0;right:0;height:2px;background:#176955;border-radius:3px}
nav button:hover,.navigator button:hover,.period button:hover,.version:hover,.period-reset:hover{color:#176955}
nav .el-icon{font-size:16px}
.subjects{justify-content:flex-end;max-width:100%;min-width:0}
.subjects .el-select{width:168px;min-width:0}.team-name{font-size:13px;color:#536c62;max-width:205px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.period-line{border-top:1px solid #e8eeeb;padding:5px 0}
.period{background:#edf3f0;border-radius:8px;padding:3px;gap:1px}
.period button{height:27px;width:54px;border-radius:6px}
.period button[aria-pressed=true]{color:#fff;background:#176955;font-weight:550}
.navigator{gap:0}
.navigator button{width:28px;height:32px;border-radius:6px}
.navigator button:hover{background:#edf5f1}
.navigator :deep(.el-date-editor){width:130px}
.navigator :deep(.el-date-editor.weekly){width:183px}
.navigator :deep(.el-input__wrapper){box-shadow:none;padding:0 4px}
.navigator :deep(.el-input__inner){text-align:center;font-size:13px;color:#2e433c;font-weight:500}
.period-reset{color:#176955;margin-right:auto;height:32px}
.report-actions{justify-content:flex-end;flex:auto;gap:7px}
.report-actions .el-button,.paper-links .el-button{padding-inline:11px;margin-left:0}
.autosaved{display:flex;align-items:center;gap:4px;border:0;background:none;color:#4e7164;font-size:12px;cursor:pointer;padding:0 3px;height:32px;white-space:nowrap}
.autosaved:hover{color:#176955}
.autosaved .el-icon{font-size:15px}
.report-actions .more{padding:7px 9px}
.report-content{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain}
.preview-placeholder{background:#fff;max-width:940px;margin:0 auto;padding:44px}
.paper-links{justify-content:center;padding:12px 0}
.notice{display:flex;align-items:center;justify-content:center;gap:8px;flex-wrap:wrap;background:#fff8ec;color:#86501f;padding:13px;font-size:13px;border-radius:7px;margin-bottom:10px}
.version{width:100%;padding:14px 3px;border-bottom:1px solid #e1ebe6;justify-content:space-between;flex-wrap:wrap}
.version small{font-size:12px}
@media(max-width:1180px){
 .autosaved span{display:none}
}
@media(max-width:1090px){
 .report-controls{padding:0 13px}.report-tabs{gap:17px}.period-line{gap:6px}.period button{width:46px}
 .report-actions{gap:5px}.report-actions .el-button{padding-inline:8px}.subjects .el-select{width:130px}
}
@container report-tools (max-width:760px){
 .report-actions :deep(.el-button:not(.more) .el-icon){display:none}
 .report-actions :deep(.el-button .el-icon+span){margin-left:0}
 .navigator :deep(.el-input__prefix){display:none}
 .navigator :deep(.el-date-editor.weekly){width:149px}
 .navigator :deep(.weekly .el-input__wrapper){padding:0}
 .navigator :deep(.weekly .el-input__inner){font-size:12px}
 .navigator button{width:23px}
 .report-actions .el-button{padding-inline:6px}
}
@container report-tools (max-width:640px){
 .period button{width:38px}
 .navigator button{width:19px}
 .navigator :deep(.el-input__inner){font-size:12px}
 .report-actions .el-button{padding-inline:5px;font-size:12px}
 .report-actions{gap:4px}
}
@media(max-width:800px){
 .scope-line{gap:0 12px}.subjects{justify-content:flex-start;flex-wrap:wrap;gap:7px}
 .subjects:has(.el-select){margin:6px 0}
 .report-actions{margin-left:0}
}
@media(max-width:640px){
 .report-workspace{gap:9px}.report-controls{padding:0 10px}.report-tabs{width:100%;justify-content:space-between;gap:2px}
 nav button{font-size:13px;height:41px}nav .el-icon{display:none}
 .subjects{width:100%}.subjects .el-select{flex:1 1 110px}
 .subjects:not(:has(.el-select)){display:none}
 .period-line{gap:6px 0}
 .period button{width:42px;height:30px}
 .navigator{margin-left:auto}.navigator button{width:23px;height:34px}
 .navigator :deep(.el-input__prefix){display:none}.navigator :deep(.el-input__wrapper){padding:0}
 .navigator :deep(.el-date-editor.weekly){width:146px}.navigator :deep(.el-date-editor){width:96px}
 .navigator :deep(.el-input__inner){font-size:12px}
 .period-reset{margin-right:0}
 .report-actions{flex:1 1 100%;justify-content:flex-end;gap:5px}
 .report-actions .el-button{padding-inline:7px;font-size:12px}
 .report-actions :deep(.el-button:not(.more) .el-icon){display:none}
 .report-actions :deep(.el-button .el-icon+span){margin-left:0}
 .report-actions .history{margin-right:auto}
 .preview-placeholder{padding:24px}
 .paper-links{gap:3px;flex-wrap:wrap}.paper-links .el-button{padding:4px}
 .report-controls.is-compact{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:6px;padding-bottom:7px}
 .is-compact .scope-line,.is-compact .period-line{display:contents}
 .is-compact .report-tabs{grid-column:1/-1;border-bottom:1px solid #e8eeeb}
 .is-compact .subjects{display:flex;flex-wrap:nowrap;gap:4px;margin:0}
 .is-compact .subjects:has(.el-select) .team-name{display:none}
 .is-compact .subjects .el-select{width:0;flex:1 1 0}
 .is-compact .subjects :deep(.el-select__wrapper){padding-inline:7px;gap:2px;font-size:12px}
 .is-compact .period{justify-self:end}
 .is-compact .report-actions{grid-column:1/-1;justify-self:stretch;gap:7px}
 .is-compact .navigator{grid-column:1/-1;margin:0;justify-content:space-between;min-width:0;width:100%;max-width:none}
 .is-compact .navigator :deep(.el-date-editor){min-width:0;flex:1;width:auto}
 .is-compact .navigator :deep(.el-input__inner){font-size:13px;font-variant-numeric:tabular-nums}
 .is-compact .navigator button{flex:none;width:36px;height:36px}
}
@media(max-width:385px){.period button{width:36px}.report-actions{flex-wrap:wrap}
 .is-compact .navigator button{width:32px}
 .is-compact .report-actions .el-button{padding-inline:5px}
}
.report-workspace:lang(en) .period button{width:auto;padding-inline:9px}
.report-workspace:lang(en) .report-tabs,.report-workspace:lang(en) .report-actions{flex-wrap:wrap}
@media(max-width:640px){
 .report-workspace:lang(en) .report-controls.is-compact{grid-template-columns:minmax(0,1fr)}
 .report-workspace:lang(en) .is-compact .navigator,.report-workspace:lang(en) .is-compact .period{justify-self:center}
 .report-workspace:lang(en) .report-tabs{gap:0 10px;justify-content:center}
 .report-workspace:lang(en) .report-tabs button{height:32px}
}
</style>
