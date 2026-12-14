<script setup lang="ts">
import {t} from '../i18n'
import {computed,onBeforeUnmount,reactive,ref,watch} from 'vue'
import {ElMessage} from 'element-plus'
import {api,ApiError} from '../api/client'
import {backupSize} from '../backup'
import type {Row} from '../domain'
import {useWorkspace} from '../stores/workspace'
import BackupRecords from './BackupRecords.vue'

const props=defineProps<{stats:Row;disabled?:boolean}>()
const emit=defineEmits<{logs:[];refresh:[];pending:[busy:boolean]}>()
const store=useWorkspace()
const admin=computed(()=>store.user?.role==='admin')
const fields=[
 {key:'audit_retention_days',get label(){return t('系统操作日志')}},
 {key:'file_retention_days',get label(){return t('未关联附件')}}
] as const
type Key=typeof fields[number]['key']
type Counts={audits:number;files:number;backups:number;bytes:number}
type Preview=Counts&{token:string}
const presets=['30','90','180','365']
const custom=reactive<Record<Key,boolean>>({audit_retention_days:false,file_retention_days:false})
const form=reactive<Record<Key,string|null>>({audit_retention_days:null,file_retention_days:null})
const busy=ref<'saving'|'preview'|'cleanup'|''>('')
const locked=computed(()=>!admin.value||!!busy.value||props.disabled)
const preview=ref<Preview|null>(null),cleanupOpen=ref(false),historyOpen=ref(false)
const error=ref(''),cleanupError=ref('')
const history=computed<Row[]>(()=>Array.isArray(props.stats.cleanup_history)?props.stats.cleanup_history.slice(0,100):[])
const saved=(key:Key)=>props.stats[key]==null?null:String(props.stats[key])
const dirty=computed(()=>fields.some(({key})=>form[key]!==saved(key)))
const valid=computed(()=>fields.every(({key})=>{
 const text=form[key]
 return text===null||(/^\d{1,5}$/.test(text)&&Number(text)>=1&&Number(text)<=36500)
}))
const hasCandidates=computed(()=>!!preview.value&&!!(preview.value.files||preview.value.audits||preview.value.backups))
let request=0
function reset(){
 for(const {key} of fields){
  const days=saved(key)
  form[key]=days
  custom[key]=days!==null&&!presets.includes(days)
 }
 error.value=''
}
function setPeriod(key:Key,value:string){
 custom[key]=value==='custom'
 form[key]=value==='permanent'?null:custom[key]?'':value
 error.value=''
}
function closeCleanup(){
 request++
 preview.value=null
 cleanupOpen.value=false
 cleanupError.value=''
}
watch(()=>[props.stats.audit_retention_days,props.stats.file_retention_days,store.user?.id,admin.value],()=>{
 reset()
 closeCleanup()
 historyOpen.value=false
 busy.value=''
},{immediate:true,flush:'sync'})
watch(busy,value=>emit('pending',!!value),{flush:'sync'})
onBeforeUnmount(()=>{request++})
async function save(){
 if(locked.value||!dirty.value||!valid.value)return
 const token=++request
 busy.value='saving'
 error.value=''
 const body=Object.fromEntries(fields.map(({key})=>[key,form[key]===null?null:Number(form[key])]))
 try{
  await api('/operations/retention','PUT',body)
  if(token!==request)return
  ElMessage.success(t('数据保留策略已保存'))
  emit('refresh')
 }catch(e){if(token===request)error.value=(e as Error).message}
 finally{if(token===request)busy.value=''}
}
function validCounts(row:Counts){
 return [row?.audits,row?.files,row?.backups,row?.bytes].every(n=>Number.isSafeInteger(n)&&n>=0)
}
async function previewCleanup(){
 if(locked.value||dirty.value)return
 const token=++request
 cleanupOpen.value=true
 cleanupError.value=''
 preview.value=null
 busy.value='preview'
 try{
  const data:Preview=await api('/operations/cleanup/preview','POST')
  if(token!==request)return
  if(!validCounts(data)||!data.token||typeof data.token!=='string')throw new Error(t('未取得有效的清理范围，请重新预览。'))
  preview.value=data
 }catch(e){if(token===request)cleanupError.value=(e as Error).message}
 finally{if(token===request)busy.value=''}
}
async function confirmCleanup(){
 if(locked.value||!cleanupOpen.value||!preview.value||!hasCandidates.value||dirty.value)return
 const token=++request
 busy.value='cleanup'
 try{
  const result:Counts=await api('/operations/cleanup','POST',{token:preview.value.token})
  if(token!==request)return
  cleanupOpen.value=false
  if(validCounts(result))ElMessage.success(t('已清理 ')+result.audits+t(' 条系统操作日志、')+result.files+t(' 份附件、')+result.backups+t(' 份旧备份，释放文件空间 ')+backupSize(result.bytes))
  else ElMessage.warning(t('清理结果需核对，请查看清理历史。'))
  emit('refresh')
 }catch(e){
  if(token!==request)return
  if(e instanceof ApiError&&e.code==='CLEANUP_FAILED'){
   // 数据库已提交，不能继续显示操作前的占用与历史。
   cleanupOpen.value=false
   ElMessage.error(e.message)
   emit('refresh')
  }else cleanupError.value=(e as Error).message
 }finally{
  if(token===request){busy.value='';preview.value=null}
 }
}
</script>

<template>
 <section v-if="admin" class="retention">
  <header>
   <h3>{{ t('数据保留策略') }}</h3>
   <div>
    <el-button :disabled="locked||dirty" @click="emit('logs')">{{t('查看操作日志')}}</el-button>
    <el-button :disabled="locked" @click="historyOpen=true">{{ t('清理历史') }}</el-button>
    <el-button :disabled="locked||dirty" @click="previewCleanup">{{ t('手动清理') }}</el-button>
   </div>
  </header>
  <p>{{ t('默认永久保留。设置天数并保存满 24 小时后首次自动清理，以后每天一次。只清理超过保留期的系统操作日志和未关联附件。') }}</p>
  <form @submit.prevent="save">
   <div v-for="{key,label} in fields" :key="key" class="policy">
    <label :for="key">{{label}}</label>
    <select :id="key" :disabled="locked" :value="custom[key]?'custom':(form[key]??'permanent')"
     @change="setPeriod(key,($event.target as HTMLSelectElement).value)">
     <option value="permanent">{{ t('永久保留') }}</option>
     <option v-for="days in presets" :key="days" :value="days">{{days}} {{ t('天') }}</option>
     <option value="custom">{{ t('自定义') }}</option>
    </select>
    <template v-if="custom[key]">
     <input v-model="form[key]" inputmode="numeric" :aria-label="label+t('保留天数')" :disabled="locked" placeholder="1–36500"/>{{ t('天') }}
    </template>
   </div>
   <div class="policy-actions">
    <el-button v-if="dirty" :disabled="locked" @click="reset">{{ t('取消修改') }}</el-button>
    <el-button type="primary" native-type="submit" :disabled="locked||!dirty||!valid" :loading="busy==='saving'">{{ t('保存策略') }}</el-button>
   </div>
  </form>
  <p v-if="!valid" class="warning">{{ t('保留天数须为 1 到 36500 的整数。') }}</p>
  <p v-else-if="dirty">{{ t('手动清理前，请先保存或取消修改。') }}</p>
  <p v-if="error" role="alert" class="warning">{{error}}</p>
 </section>
 <el-dialog v-if="admin" v-model="historyOpen" :title="t('清理历史')" class="retention-dialog compact-editor-dialog"
  align-center width="min(900px,96vw)" destroy-on-close>
  <p>{{ t('最近') }} {{history.length}} {{ t('条记录，最多显示 100 条。空间统计不含系统操作日志。') }}</p>
  <BackupRecords :rows="history" history/>
 </el-dialog>
 <el-dialog v-if="admin" :model-value="cleanupOpen" :title="t('手动清理预览')" width="min(570px,94vw)"
  class="retention-dialog compact-editor-dialog" align-center :close-on-click-modal="false"
  :show-close="!busy" :close-on-press-escape="!busy" @close="!busy&&closeCleanup()">
  <p>{{ t('按已保存的策略清理过期系统操作日志和未关联附件，同时清理受管的旧应用备份。始终保留最新一份应用备份。') }}</p>
  <p v-if="busy==='preview'" role="status">{{ t('正在计算清理范围…') }}</p>
  <p v-else-if="cleanupError" class="warning" role="alert">{{cleanupError}}</p>
  <template v-else-if="preview">
   <dl>
    <div><dt>{{ t('系统操作日志') }}</dt><dd>{{preview.audits}} {{ t('条') }}</dd></div>
    <div><dt>{{ t('未关联附件') }}</dt><dd>{{preview.files}} {{ t('份') }}</dd></div>
    <div><dt>{{ t('旧应用备份') }}</dt><dd>{{preview.backups}} {{ t('份') }}</dd></div>
    <div><dt>{{ t('预计释放空间（不含日志）') }}</dt><dd>{{backupSize(preview.bytes)}}</dd></div>
   </dl>
   <p v-if="hasCandidates" class="warning">{{ t('清理后无法撤销，请确认以上范围。') }}</p>
   <p v-else>{{ t('当前没有可清理的数据。') }}</p>
  </template>
  <template #footer>
   <el-button :disabled="!!busy" @click="closeCleanup">{{hasCandidates?t('取消'):t('关闭')}}</el-button>
   <el-button v-if="cleanupError" type="primary" @click="previewCleanup">{{ t('重新预览') }}</el-button>
   <el-button v-else-if="hasCandidates" type="danger" :loading="busy==='cleanup'" :disabled="locked" @click="confirmCleanup">{{ t('确认清理') }}</el-button>
  </template>
 </el-dialog>
</template>

<style scoped>
:global(.el-overlay-dialog>.el-dialog.retention-dialog){margin:auto!important}
.retention{margin-top:20px}
header,form,.policy{display:flex;align-items:center;flex-wrap:wrap;gap:10px}
header{justify-content:space-between}
h3{margin:0;font-size:16px;color:#203d32}
p{margin:6px 0 10px;font-size:13px;line-height:1.65;color:#536c61;overflow-wrap:anywhere}
form{background:#f7faf8;border:1px solid #e1ebe5;padding:12px 14px;border-radius:9px;gap:12px 24px}
.policy{font-size:13px;gap:7px}
.policy-actions{margin-left:auto}
select,input{height:32px;border:1px solid #ccd9d1;border-radius:6px;background:white;color:#243f34;padding:4px 7px;font-size:13px}
input{width:84px}
select:disabled,input:disabled{background:#f1f4f3}
.warning{color:#a54120}
dl{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:16px 0;padding:15px;background:#f6f9f7;border-radius:8px}
dt{font-size:12px;color:#526b5f}
dd{font-size:15px;color:#264c3b;font-weight:600;margin:5px 0 0}
@media(max-width:680px){
 form,.policy{width:100%;gap:8px}
 .policy{display:grid;grid-template-columns:74px minmax(0,1fr) auto}
 select{grid-column:2/-1;min-width:0}
 input{grid-column:2;width:100%;min-width:0}
 .policy-actions{display:flex;flex-wrap:wrap;gap:6px}
 .policy-actions .el-button{margin-left:0}
}
</style>
