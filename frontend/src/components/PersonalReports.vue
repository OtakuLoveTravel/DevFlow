<script setup lang="ts">
import { t,locale } from '../i18n'
import {computed,onBeforeUnmount,onMounted,reactive,ref,watch} from 'vue'
import {ElMessage} from 'element-plus'
import {Message,Refresh} from '@element-plus/icons-vue'
import {api,ApiError} from '../api/client'
import {useWorkspace} from '../stores/workspace'
import {fmtDate,nameOf,type Row} from '../domain'
import {cadenceNames,type Cadence,type ReportScope} from '../reportCenter'
import {useQuickKeywordPagination} from '../composables/useQuickFilters'
import QuickFilters from './QuickFilters.vue'

const props=defineProps<{teamId?:string,cadence?:Cadence,scope?:ReportScope,dialogOnly?:boolean}>()
const emit=defineEmits<{saved:[row:Row]}>()
const store=useWorkspace(),rows=ref<Row[]>([]),loading=ref(false),saving=ref(false)
const loadError=ref(''),optionsError=ref(''),dialog=ref(false),editing=ref(''),saveError=ref('')
const form=reactive<Row>({self_service:true,team_id:'',report_type:'personal',cadence:'weekly',enabled:true})
const options=ref<{personal_team_ids:string[],team_ids:string[]}>({personal_team_ids:[],team_ids:[]})
const email=computed(()=>store.user?.email||'')
const verified=computed(()=>!!store.user?.email_verified&&!!email.value&&!/\.local$/i.test(email.value))
const personalTeams=computed(()=>store.teams.filter(team=>options.value.personal_team_ids.includes(team.id)))
const managedTeams=computed(()=>store.teams.filter(team=>options.value.team_ids.includes(team.id)))
const canSubscribe=computed(()=>verified.value&&(personalTeams.value.length>0||managedTeams.value.length>0))
function teamsFor(scope:ReportScope){return scope==='team'?managedTeams.value:personalTeams.value}
const currentTeam=computed(()=>store.teams.find(team=>team.id===props.teamId))
const currentSubscription=computed(()=>rows.value.find(row=>row.self_service===true&&
 row.owner_id===store.user?.id&&row.team_id===props.teamId&&row.report_type===props.scope&&row.cadence===props.cadence))
const currentError=ref(''),currentReady=ref(false)
const currentWarning=computed(()=>props.dialogOnly&&currentSubscription.value?blocked(currentSubscription.value):'')
const resuming=computed(()=>props.dialogOnly&&currentSubscription.value?.enabled===false)
// 从报告切换账号、团队或周期后，旧弹窗的异步结果不能再改写新表单。
let session=0
watch([()=>props.teamId,()=>props.scope,()=>props.cadence,()=>store.user?.id,email,verified,()=>currentTeam.value?.id],()=>{
 if(props.dialogOnly){
  session++;dialog.value=false;currentReady.value=false;loading.value=false;saving.value=false
 }
},{flush:'sync'})
onBeforeUnmount(()=>{session++})
const choices=computed(()=>form.self_service?teamsFor(form.report_type):store.teams)
const available=computed(()=>{
 const team=store.teams.find(t=>t.id===form.team_id)
 const members=team?.members?[...team.members.map((m:Row)=>m.user_id),team.manager_id]:null
 return store.users.filter(u=>!members||members.includes(u.id))
})
const days=computed(()=>[t('星期一'),t('星期二'),t('星期三'),t('星期四'),t('星期五'),t('星期六'),t('星期日')])
const deliveryNames=computed<Record<string,string>>(()=>({
 pending:t('已排队'),sending:t('发送中'),retry:t('等待重试'),preview:t('仅预览'),sent:t('已发送'),uncertain:t('待核对'),
 needs_attention:t('需要处理'),failed:t('发送失败'),blocked:t('投递受阻')
}))
function reportName(row:Row){
 return (row.report_type==='team'?t('团队'):t('个人'))+(locale.value==='en-US'?' ':'')+cadenceNames[row.cadence as Cadence]
}
function schedule(row:Row){
 if(row.cadence==='monthly')return row.month_day?t('每月 ')+row.month_day+t(' 日'):t('每月最后一天')
 return row.cadence==='daily'?t('周一至周五'):locale.value==='en-US'?t('每周')+days.value[row.weekday]:t('每周')+days.value[row.weekday]?.slice(2)
}
function blocked(row:Row){
 const errors=(row.deliveries||[]).filter((item:Row)=>['failed','uncertain','needs_attention','preview','blocked'].includes(item.status))
 return [...new Set(errors.map((item:Row)=>item.error||deliveryNames.value[item.status]).concat(
  row.last_error||row.blocked_reason||row.delivery_blocked_reason||'').filter(Boolean))].join('、')
}
function lastPeriod(row:Row){
 if(row.last_month)return row.last_month.slice(0,7)+t(' 月报')
 if(row.last_week)return row.last_week+t(' 当周')
 return row.last_day
}
const {quick:subscriptionQuick,quickOptions:subscriptionQuickOptions,keyword:subscriptionKeyword,
 filteredRows:filteredSubscriptions,page:subscriptionPage,pageSize:subscriptionSize,pagedRows:subscriptionRows}=
 useQuickKeywordPagination(rows,row=>[
  nameOf(store.teams,row.team_id),row.subject_user_names,(row.subject_user_ids||[]).map((id:string)=>nameOf(store.users,id)),
  reportName(row),row.recipients,blocked(row),...(row.deliveries||[]).map((r:Row)=>deliveryNames.value[r.status]),
  row.enabled?t('已启用'):t('已暂停'),row.time,schedule(row)
 ],()=>[
  {value:'enabled',label:t('已启用'),matches:row=>row.enabled===true},
  {value:'paused',label:t('已暂停'),matches:row=>row.enabled===false},
  {value:'blocked',label:t('需要处理'),matches:row=>!!blocked(row)}
 ])

async function load(){
 if(loading.value)return
 const id=session
 loading.value=true;loadError.value='';optionsError.value=''
 try{
  const [list,scopes]=await Promise.allSettled([api('/report-subscriptions'),api('/report-subscriptions/options')])
  if(id!==session)return
  if(list.status==='fulfilled'&&Array.isArray(list.value))rows.value=list.value
  else{rows.value=[];loadError.value=list.status==='rejected'?list.reason.message:t('订阅列表读取失败，请重试。')}
  if(scopes.status==='fulfilled'&&Array.isArray(scopes.value?.personal_team_ids)&&Array.isArray(scopes.value?.team_ids)){
   options.value=scopes.value
  }else{
   options.value={personal_team_ids:[],team_ids:[]}
   optionsError.value=scopes.status==='rejected'?scopes.reason.message:t('订阅权限读取失败，请重试。')
  }
  return !loadError.value&&!optionsError.value
 }finally{if(id===session)loading.value=false}
}
function changeScope(){
 form.team_id=choices.value.find(team=>team.id===form.team_id)?.id||choices.value[0]?.id||''
 form.addresses='';form.subject_user_ids=[];saveError.value=''
}
function edit(row?:Row,cadence:Cadence=props.cadence||'weekly'){
 if(saving.value||props.dialogOnly)return
 const defaultScope=props.scope==='team'&&managedTeams.value.length||!personalTeams.value.length?'team':'personal'
 const teams=teamsFor(defaultScope)
 const team=teams.find(t=>t.id===props.teamId)||teams[0]
 // 只有从现有行点编辑才允许修改原订阅，新增时切换团队不能覆盖原记录。
 fillForm(row,team?.id||'',defaultScope,cadence)
 dialog.value=true
}
function fillForm(existing:Row|undefined,teamId:string,scope:ReportScope,cadence:Cadence){
 editing.value=existing?.id||'';saveError.value=''
 Object.assign(form,{
  self_service:existing?!!existing.self_service:true,team_id:existing?.team_id||teamId,
  cadence:existing?.cadence||cadence,report_type:existing?.report_type||scope,
  weekday:existing?.weekday??4,month_day:existing?.month_day??0,time:existing?.time||'17:30',enabled:existing?.enabled??true,
  subject_user_ids:[...existing?.subject_user_ids||[]],addresses:(existing?.recipients||[]).join(', ')
 })
}
async function openCurrent(){
 if(!props.dialogOnly||saving.value||(loading.value&&dialog.value))return
 const {teamId,scope,cadence}=props
 const id=++session
 loading.value=false;editing.value='';currentError.value='';saveError.value=''
 currentReady.value=false;dialog.value=true
 if(!verified.value)return
 if(!store.user?.id||!teamId||!currentTeam.value||!scope||!['team','personal'].includes(scope)||
    !cadence||!Object.hasOwn(cadenceNames,cadence)){
  currentError.value=t('请返回报告中心，重新选择团队、报告范围和周期。')
  return
 }
 if(!await load()||session!==id||!dialog.value)return
 if(!teamsFor(scope).some(team=>team.id===teamId)){
  currentError.value=scope==='team'?t('当前没有订阅此团队报告的权限，请联系管理员核对团队及全部项目的管理权限。'):
   t('当前没有订阅此团队个人报告的权限，请联系管理员核对团队成员身份。')
  return
 }
 fillForm(currentSubscription.value,teamId,scope,cadence)
 currentReady.value=true
}
defineExpose({openCurrent})
function canReceive(row:Row){
 return !row.self_service||(verified.value&&teamsFor(row.report_type).some(team=>team.id===row.team_id))
}
const duplicate=computed(()=>!!form.self_service&&rows.value.some(item=>item.self_service&&
 item.id!==editing.value&&item.team_id===form.team_id&&item.report_type===form.report_type&&
 item.cadence===form.cadence&&(!item.owner_id||item.owner_id===store.user?.id)))
const invalidScope=computed(()=>form.self_service&&!choices.value.some(team=>team.id===form.team_id))
async function save(){
 if(saving.value||duplicate.value)return
 if(props.dialogOnly&&(!dialog.value||!currentReady.value||
    !form.self_service||form.team_id!==props.teamId||form.report_type!==props.scope||form.cadence!==props.cadence||
    editing.value!==(currentSubscription.value?.id||'')))return
 if(form.self_service&&!verified.value){saveError.value=t('请先绑定并验证本人邮箱。');return}
 if(!form.team_id||invalidScope.value){saveError.value=t('请选择有权订阅的团队。');return}
 if(!form.self_service&&(!editing.value||(form.report_type==='personal'&&!form.subject_user_ids.length))){
  saveError.value=t('请选择报告成员。');return
 }
 if(!Number.isInteger(form.weekday)||form.weekday<0||form.weekday>6||!Number.isInteger(form.month_day)||
  form.month_day<0||form.month_day>31||!/^([01]\d|2[0-3]):[0-5]\d$/.test(form.time||'')){
  saveError.value=t('请选择有效发送日和发送时间。');return
 }
 const payload:Row={cadence:form.cadence,report_type:form.report_type,team_id:form.team_id,
  weekday:form.weekday,time:form.time,enabled:resuming.value||form.enabled}
 if(form.self_service)Object.assign(payload,{self_service:true,month_day:form.month_day})
 else if(form.report_type==='personal')payload.subject_user_ids=form.subject_user_ids
 else payload.recipients=String(form.addresses).split(/[,，\n]/).map(t=>t.trim()).filter(Boolean)
 const id=session
 saving.value=true;saveError.value=''
 try{
  const result=await api('/report-subscriptions'+(editing.value?'/'+editing.value:''),editing.value?'PATCH':'POST',payload)
  if(id!==session)return
  dialog.value=false;subscriptionQuick.value='all';subscriptionKeyword.value=''
  if(!props.dialogOnly)await load()
  if(id!==session)return
  if(result?.status==='blocked')ElMessage.warning(t('订阅已保存，但暂时无法发信。')+(result.last_error||t('请联系管理员核对发信配置。')))
  else ElMessage.success(payload.enabled?t('报告订阅已保存'):t('报告订阅已暂停'))
  emit('saved',result)
 }catch(e){
  if(id!==session)return
  if(props.dialogOnly&&e instanceof ApiError&&['SUBSCRIPTION_EXISTS','FORBIDDEN','NOT_FOUND'].includes(e.code)){
   // 其他窗口可能已经创建订阅，重新读取后再由本人确认，不能将新增请求自动改为覆盖。
   currentError.value=e.message;currentReady.value=false
  }else saveError.value=(e as Error).message
 }
 finally{if(id===session)saving.value=false}
}
async function toggle(row:Row){
 if(saving.value||(!row.enabled&&!canReceive(row)))return
 saving.value=true
 try{
  const result=await api('/report-subscriptions/'+row.id,'PATCH',{enabled:!row.enabled})
  await load()
  if(result?.status==='blocked')ElMessage.warning(result.last_error||t('请核对投递状态'))
  else ElMessage.success(row.enabled?t('订阅已暂停'):t('订阅已恢复'))
 }catch(e){ElMessage.error((e as Error).message)}
 finally{saving.value=false}
}
function canRetry(row:Row,item:Row){
 return row.self_service&&row.enabled&&canReceive(row)&&item.can_retry!==false&&!item.sent_at&&!item.locked_until&&
  ['needs_attention','preview','failed'].includes(item.status)
}
async function retry(row:Row,item:Row){
 if(saving.value||!canRetry(row,item))return
 saving.value=true
 try{
  await api('/notifications/'+item.id+'/retry','POST')
  await load();ElMessage.success(t('已加入重试队列，请稍后刷新状态'))
 }catch(e){ElMessage.error((e as Error).message)}
 finally{saving.value=false}
}
onMounted(()=>{if(!props.dialogOnly)load()})
</script>
<template>
 <section v-if="!dialogOnly" class="panel subscriptions">
  <header>
   <div>
    <h2>{{t('我的邮件订阅')}}</h2>
    <p v-if="verified" class="address"><el-icon><Message/></el-icon>{{email}} <span>{{t('已验证')}}</span></p>
    <p v-else>{{t('报告只发送到本人已验证的邮箱。')}}<RouterLink class="text-link" to="/settings?tab=account">{{t('绑定并验证邮箱 →')}}</RouterLink></p>
   </div>
   <el-button :icon="Refresh" :loading="loading" :disabled="saving" @click="load">{{t('刷新状态')}}</el-button>
  </header>
  <div class="subscribe-actions">
   <el-button v-for="(name,key) in cadenceNames" :key="key" :type="key==='weekly'?'primary':'default'"
    :disabled="!canSubscribe||loading||saving||!!loadError" @click="edit(undefined,key)">{{t('订阅')}}{{name}}</el-button>
   <small>{{t('发送时间均为北京时间')}}</small>
  </div>
  <p v-if="optionsError||loadError" class="issue" role="alert">{{optionsError||loadError}} <el-button text @click="load">{{t('重试')}}</el-button></p>
  <p v-else-if="!loading&&!personalTeams.length&&!managedTeams.length" class="issue">{{t('当前没有可订阅的团队。已有订阅仍可暂停。')}}</p>
  <el-skeleton v-if="loading" :rows="4" animated/>
  <template v-else-if="rows.length">
   <div class="search">
    <QuickFilters v-model="subscriptionQuick" :options="subscriptionQuickOptions" :label="t('报告订阅快捷筛选')"/>
    <el-input v-model="subscriptionKeyword" clearable :placeholder="t('搜索报告、团队或投递状态')" :aria-label="t('搜索报告订阅')"/>
   </div>
   <article v-for="row in subscriptionRows" :key="row.id" class="sub-row">
    <div>
     <h3>{{reportName(row)}} <small>{{nameOf(store.teams,row.team_id)}}</small></h3>
     <p>{{schedule(row)}} {{row.time}}</p>
     <small v-if="!row.self_service">{{row.report_type==='team'?((row.recipients||[]).join('、')||t('仅生成快照')):(row.subject_user_ids||[]).map((id:string)=>nameOf(store.users,id)).join('、')}}</small>
    </div>
    <div>
     <b :class="{paused:!row.enabled}">{{row.enabled?t('已启用'):t('已暂停')}}</b>
     <p>{{lastPeriod(row)?t('已生成 ')+lastPeriod(row):t('尚未生成快照')}}</p>
    </div>
    <div class="deliveries">
     <p v-for="item in row.deliveries" :key="item.id">
      <span v-if="!row.self_service">{{nameOf(store.users,item.recipient_user_id)}} · </span>
      {{deliveryNames[item.status]||t('状态未知')}} {{item.sent_at?fmtDate(item.sent_at):''}}
      <el-button v-if="canRetry(row,item)" text type="primary" :disabled="saving" @click="retry(row,item)">{{t('重试投递')}}</el-button>
     </p>
     <p v-if="!row.deliveries?.length">{{t('暂无投递记录')}}</p>
     <p v-if="blocked(row)" class="issue">{{blocked(row)}}</p>
     <p v-if="row.self_service&&verified&&!canReceive(row)" class="issue">{{t('当前无此报告权限，请修改订阅范围。')}}</p>
    </div>
    <div class="actions">
     <el-button text :disabled="saving" @click="edit(row)">{{t('编辑')}}</el-button>
     <el-button text type="primary" :disabled="saving||(!row.enabled&&!canReceive(row))" @click="toggle(row)">{{locale==='en-US'?(row.enabled?t('暂停订阅'):t('恢复订阅')):(row.enabled?'暂停':'恢复')}}</el-button>
    </div>
   </article>
   <el-empty v-if="!filteredSubscriptions.length" :image-size="60" :description="t('暂无匹配的报告订阅')">
    <el-button @click="subscriptionQuick='all';subscriptionKeyword=''">{{t('重置筛选')}}</el-button>
   </el-empty>
   <el-pagination v-if="filteredSubscriptions.length>subscriptionSize" v-model:current-page="subscriptionPage" :page-size="subscriptionSize" :total="filteredSubscriptions.length" :pager-count="5" layout="total, prev, pager, next"/>
  </template>
  <div v-else-if="!loadError&&!optionsError" class="empty">
   <el-icon><Message/></el-icon>
   <h3>{{t('还没有订阅报告')}}</h3>
   <p v-if="!verified">{{t('完成邮箱验证后即可选择周期和发送时间。')}}</p>
   <p v-else-if="canSubscribe">{{t('选择上方的周报、月报或日报，设置发送时间。')}}</p>
  </div>
 </section>

 <el-dialog v-model="dialog" align-center :close-on-press-escape="!saving" :show-close="!saving" :close-on-click-modal="false"
  :title="editing?t('编辑报告订阅'):dialogOnly?t('订阅当前报告'):t('订阅')+cadenceNames[form.cadence as Cadence]" width="min(500px,94vw)" destroy-on-close>
  <template v-if="dialogOnly&&!currentReady">
   <p v-if="!verified">{{t('报告只发送到本人已验证的邮箱。请先到「我的账号」')}}<RouterLink class="text-link" to="/settings?tab=account">{{t('绑定并验证邮箱')}}</RouterLink>。</p>
   <p v-else-if="loading" role="status">{{t('正在核对当前报告的订阅和权限…')}}</p>
   <p v-else role="alert" class="issue">{{currentError||loadError||optionsError}}</p>
   <div class="dialog-actions">
    <el-button @click="dialog=false">{{t('关闭')}}</el-button>
    <el-button v-if="verified&&!loading" type="primary" @click="openCurrent">{{t('重试')}}</el-button>
   </div>
  </template>
  <el-form v-else :disabled="saving" label-position="top" @submit.prevent="save">
   <div v-if="form.self_service" class="recipient">
    <strong v-if="dialogOnly">{{currentTeam?.name}} · {{reportName(form)}}</strong>
    <p v-if="verified">{{t('收件邮箱')}}　{{email}}</p>
    <p v-else>{{t('请先')}}<RouterLink class="text-link" to="/settings?tab=account">{{t('绑定并验证邮箱')}}</RouterLink>。</p>
    <p v-if="verified">{{resuming?t('本订阅已暂停。恢复后'):t('启用后')}}{{t('，系统将按计划自动保存报告并发送到本人邮箱。')}}</p>
    <p v-if="currentWarning" class="issue">{{t('订阅提示')}}　{{currentWarning}}</p>
   </div>
   <template v-if="!dialogOnly">
   <el-form-item v-if="form.self_service&&managedTeams.length&&personalTeams.length" :label="t('报告范围')">
    <el-radio-group v-model="form.report_type" @change="changeScope">
     <el-radio-button value="personal">{{t('我的报告')}}</el-radio-button><el-radio-button value="team">{{t('团队报告')}}</el-radio-button>
    </el-radio-group>
   </el-form-item>
   <el-form-item v-else :label="t('报告范围')">{{form.report_type==='team'?t('团队报告'):form.self_service?t('我的报告'):t('成员个人报告')}}</el-form-item>
   <el-form-item :label="t('团队')">
    <el-select v-model="form.team_id" filterable :aria-label="t('订阅团队')" @change="form.addresses='';form.subject_user_ids=[]">
     <el-option v-for="team in choices" :key="team.id" :value="team.id" :label="team.name"/>
    </el-select>
    <span v-if="invalidScope" class="issue">{{t('当前无此报告权限，请选择有权订阅的团队。')}}</span>
   </el-form-item>
   <el-form-item v-if="!form.self_service&&form.report_type==='personal'" :label="t('报告成员（各自接收本人报告）')">
    <el-select v-model="form.subject_user_ids" multiple filterable>
     <el-option v-for="member in available" :key="member.id" :label="member.name" :value="member.id"/>
    </el-select>
   </el-form-item>
   <el-form-item v-if="!form.self_service&&form.report_type==='team'" :label="t('主管收件邮箱（逗号分隔，留空只生成快照）')">
    <el-input v-model="form.addresses" type="textarea" :rows="2"/>
   </el-form-item>
   <el-form-item :label="t('报告周期')">
    <el-radio-group v-model="form.cadence">
     <el-radio-button value="weekly">{{t('周报')}}</el-radio-button><el-radio-button v-if="form.self_service" value="monthly">{{t('月报')}}</el-radio-button>
     <el-radio-button value="daily">{{t('日报')}}</el-radio-button>
    </el-radio-group>
   </el-form-item>
   </template>
   <div class="schedule">
    <el-form-item :label="t('发送日')">
     <span v-if="form.cadence==='daily'">{{t('周一至周五')}}</span>
     <el-select v-else-if="form.cadence==='monthly'" v-model="form.month_day" :aria-label="t('月报发送日')">
      <el-option :label="t('每月最后一天')" :value="0"/>
      <el-option v-for="day in 31" :key="day" :label="t('每月 ')+day+t(' 日')" :value="day"/>
     </el-select>
     <el-select v-else v-model="form.weekday" :aria-label="t('周报发送日')">
      <el-option v-for="(d,i) in days" :key="d" :label="d" :value="i"/>
     </el-select>
    </el-form-item>
    <el-form-item :label="t('时间（北京时间）')">
     <el-time-picker v-model="form.time" :aria-label="t('发送时间')" :clearable="false" format="HH:mm" value-format="HH:mm"/>
    </el-form-item>
   </div>
   <p v-if="form.cadence==='monthly'&&form.month_day>28" class="muted small">{{t('当月没有所选日期时，改在当月最后一天发送。')}}</p>
   <el-checkbox v-if="editing&&!resuming" v-model="form.enabled">{{t('启用订阅')}}</el-checkbox>
   <p v-if="duplicate" role="status" class="issue">{{t('这个团队已订阅同类报告。可切换团队或范围，也可返回列表编辑原订阅。')}}</p>
   <p v-else-if="saveError" role="alert" class="issue">{{saveError}}</p>
   <div class="dialog-actions">
    <el-button @click="dialog=false">{{t('取消')}}</el-button>
    <el-button native-type="submit" type="primary" :loading="saving" :disabled="form.self_service&&(!verified||invalidScope||duplicate)">
     {{resuming?t('恢复订阅'):form.enabled?t('保存订阅'):t('暂停订阅')}}
    </el-button>
   </div>
  </el-form>
 </el-dialog>
</template>
<style scoped>
.subscriptions{background:#fff;color:#25463b;padding:22px 24px;font-size:13px;line-height:1.65;overflow-wrap:anywhere}
header,.subscribe-actions,.search,.actions,.address{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
header,.search{justify-content:space-between}
h2,h3,p{margin:0}
h2{font-size:18px;margin-bottom:5px}
h3{font-size:14px}
.address span,.sub-row b{color:#176955;border-radius:5px;font-weight:500;background:#ebf7f2;padding:3px 7px;font-size:12px}
.sub-row .paused{color:#63736e;background:#eef1f0}
.subscribe-actions{margin:17px 0 22px;padding-bottom:18px;border-bottom:1px solid #e4ebe7}
small,.sub-row p{color:#64746c;font-size:12px;font-weight:400}
small{margin-left:4px}.subscribe-actions .el-button,.actions .el-button{margin:0}
.search{margin-bottom:8px}.search .el-input{width:min(100%,255px)}
.sub-row{display:grid;grid-template-columns:minmax(135px,1.1fr) minmax(120px,.8fr) minmax(130px,1.3fr) auto;gap:12px;align-items:center;border-bottom:1px solid #e4ebe7;padding:18px 0}
.sub-row p{margin-top:5px}.actions{gap:0}
.empty{text-align:center;padding:38px 6px;color:#627970}
.empty .el-icon{font-size:32px;color:#4d927f}
.empty h3{margin:7px 0 3px}
.issue,.sub-row .issue{color:#a04a21;font-size:13px}
.schedule{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.schedule :deep(.el-date-editor){width:100%}
.recipient{padding:12px 14px;border-radius:8px;color:#235746;background:#edf7f2;font-size:13px;line-height:1.6;margin-bottom:16px;overflow-wrap:anywhere}
.recipient strong{display:block;font-size:14px;margin-bottom:4px}
.recipient p+p{margin-top:5px}
.issue{overflow-wrap:anywhere}
@media(max-width:460px){
 .schedule{grid-template-columns:minmax(0,1fr);gap:0}
}
@media(max-width:760px){
 .subscriptions{padding:16px}.sub-row{grid-template-columns:1fr 1fr;gap:8px}
 .deliveries{grid-column:1/-1}.actions{grid-column:1/-1;justify-content:flex-end}
 .search .el-input{width:100%}.subscribe-actions{gap:6px;margin:12px 0}
 .subscribe-actions .el-button{padding-inline:9px}.subscribe-actions small{margin-left:0}
}
</style>
