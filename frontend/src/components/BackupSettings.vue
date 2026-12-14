<script setup lang="ts">
import {t} from '../i18n'
import {computed,onBeforeUnmount,onMounted,ref,shallowRef} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import {FolderChecked,Refresh} from '@element-plus/icons-vue'
import {api} from '../api/client'
import {backupSize as bytes} from '../backup'
import {fmtDate,type Row} from '../domain'
import {useWorkspace} from '../stores/workspace'
import BackupRestoreDialog from './BackupRestoreDialog.vue'
import BackupRecords from './BackupRecords.vue'
import RetentionSettings from './RetentionSettings.vue'

type Summary={id:string;created_at:string;files:number|null;imports:number|null}
const emit=defineEmits<{logs:[]}>()
const store=useWorkspace()
const admin=computed(()=>store.user?.role==='admin')
const stats=shallowRef<Row>({})
const latest=shallowRef<Summary|null>(null)
const busy=ref<'load'|'create'|''>('')
const statusError=ref(''),backupError=ref(''),selectedId=ref('')
const retentionBusy=ref(false)
const locked=computed(()=>!!busy.value||retentionBusy.value)
const fileId=ref(''),fileError=ref(''),filesLoading=ref(false),files=shallowRef<Row[]>([])
let filesRequest=0
let disposed=false
onBeforeUnmount(()=>{disposed=true})

function closeFiles(){
 filesRequest++
 fileId.value=fileError.value=''
 files.value=[]
 filesLoading.value=false
}
async function openFiles(){
 if(!admin.value||locked.value||!latest.value||filesLoading.value)return
 const id=latest.value.id,request=++filesRequest
 fileId.value=id
 fileError.value=''
 files.value=[]
 filesLoading.value=true
 try{
  const items=await api('/operations/backups/'+encodeURIComponent(id)+'/files')
  if(!Array.isArray(items))throw new Error(t('未取得备份附件明细。'))
  if(request===filesRequest&&!disposed&&admin.value&&id===latest.value?.id)files.value=items
 }catch(e){
  if(request===filesRequest&&!disposed)fileError.value=(e as Error).message
 }finally{if(request===filesRequest)filesLoading.value=false}
}
function count(value:unknown,rows:unknown){
 if(typeof value==='number'&&Number.isSafeInteger(value)&&value>=0)return value
 return Array.isArray(rows)?rows.length:null
}
function summarize(row:Row):Summary{
 const id=row.id
 if(typeof id!=='string'||!/^[A-Za-z0-9_-]+$/.test(id)||row.storage_key&&row.storage_key!==id){
  throw new Error(t('备份标识与目录不一致，请刷新后核对。'))
 }
 return {
  id,created_at:row.created_at,
  files:count(row.file_count,row.manifest?.files),
  imports:count(row.import_source_count,row.manifest?.import_sources)
 }
}
const metrics=computed(()=>{
 const s=stats.value
 return [
  [t('数据库'),s.database||'—'],[t('附件已用 / 限额'),bytes(s.storage_bytes)+' / '+bytes(s.storage_limit_bytes)],
  [t('磁盘可用 / 总量'),bytes(s.disk_free_bytes)+' / '+bytes(s.disk_total_bytes)],
  [t('生成中的任务'),s.active_generations??'—'],[t('最新备份占用'),bytes(s.backup_bytes)],[t('全部备份占用'),bytes(s.backup_total_bytes)],
  [t('待发送通知'),s.notifications_pending??'—'],[t('需处理通知'),s.notifications_attention??'—']
 ]
})
async function read(){
 closeFiles()
 selectedId.value=''
 statusError.value=backupError.value=''
 const [status,backups]=await Promise.allSettled([api('/operations/status'),api('/operations/backups')])
 if(disposed||!admin.value)return
 if(status.status==='fulfilled'&&status.value){
  // 附件明细只在管理员点击本次备份的数量后读取。
  const {latest_backup,...values}=status.value
  stats.value=values
 }else{
  stats.value={}
  statusError.value=t('运行状态加载失败，请刷新重试。')
 }
 latest.value=null
 if(backups.status==='fulfilled'&&Array.isArray(backups.value)){
  const row=backups.value[0]
  if(row){
   try{latest.value=summarize(row)}
   catch(e){backupError.value=(e as Error).message}
  }
 }else backupError.value=t('最新备份加载失败，请刷新重试。')
}
async function refresh(){
 if(busy.value||!admin.value)return
 busy.value='load'
 try{await read()}finally{busy.value=''}
}
async function createBackup(){
 if(locked.value||!admin.value)return
 busy.value='create'
 try{
  if(latest.value||backupError.value){
   await ElMessageBox.confirm(t('新备份创建并校验成功后会替代当前备份。若需留存旧版，请先将它复制到独立存储。'),t('创建新备份'),{
    type:'warning',confirmButtonText:t('创建并替代'),cancelButtonText:t('取消')
   })
  }
  if(disposed||!admin.value)return
  const created=await api('/operations/backup','POST')
  if(disposed||!admin.value)return
  if(created?.cleanup_pending)ElMessage.warning(t('新备份已创建，旧备份清理未完成，请管理员检查存储。'))
  else ElMessage.success(t('新备份已创建'))
  await read()
 }catch(e){
  if(e!=='cancel'&&e!=='close'&&!disposed)ElMessage.error((e as Error).message)
 }finally{busy.value=''}
}
onMounted(refresh)
</script>

<template>
 <section v-if="admin" class="backup-settings" :aria-busy="!!busy">
  <header class="backup-heading">
   <h3>{{ t('最新备份') }}</h3>
   <div class="backup-buttons">
    <el-button :icon="Refresh" :loading="busy==='load'" :disabled="locked" @click="refresh">{{ t('刷新状态') }}</el-button>
    <el-button type="primary" :icon="FolderChecked" :loading="busy==='create'" :disabled="locked" @click="createBackup">{{ t('创建在线备份') }}</el-button>
   </div>
  </header>
  <p>{{ t('只保留最新一份应用备份。新备份创建并校验成功后会替代旧备份，如需留存请先另存副本。') }}</p>
  <div v-if="backupError" class="empty-backup warning" role="alert">{{backupError}}</div>
  <article v-else-if="latest" class="backup-summary">
   <dl>
    <div><dt>{{ t('创建时间（北京时间）') }}</dt><dd>{{fmtDate(latest.created_at)}}</dd></div>
    <div class="backup-id"><dt>{{ t('备份 ID') }}</dt><dd><code>{{latest.id}}</code></dd></div>
    <div><dt>{{ t('附件') }}</dt><dd>
     <button type="button" class="file-link" :aria-label="t('查看备份附件明细，共 ')+(latest.files??t('未知'))+t(' 份')"
      :disabled="locked||filesLoading" @click="openFiles">{{latest.files??'—'}} {{ t('份') }}</button>
    </dd></div>
    <div><dt>{{ t('导入原件') }}</dt><dd>{{latest.imports??'—'}} {{ t('份') }}</dd></div>
   </dl>
   <el-button type="primary" plain :disabled="locked" @click="selectedId=latest.id">{{ t('恢复备份') }}</el-button>
  </article>
  <div v-else class="empty-backup" role="status">{{busy==='load'?t('正在加载最新备份…'):busy==='create'?t('正在创建备份…'):t('暂无应用备份。点击「创建在线备份」保存数据库、附件和导入原件。')}}</div>
  <p v-if="latest">{{ t('点「恢复」可校验并试恢复到隔离目录。正式恢复需要管理员停服操作。') }}</p>
  <RetentionSettings @logs="emit('logs')" v-if="!statusError" :stats="stats" :disabled="!!busy"
   @pending="retentionBusy=$event" @refresh="refresh"/>
  <h3 class="status-heading">{{ t('运行状态') }}</h3>
  <p v-if="statusError" class="warning" role="alert">{{statusError}}</p>
  <template v-else>
   <p v-if="stats.storage_warning" class="warning" role="alert">{{ t('附件已用空间接近存储限额，请及时检查。') }}</p>
   <dl class="runtime">
    <div v-for="[label,value] in metrics" :key="label">
     <dt>{{label}}</dt><dd>{{value}}</dd>
    </div>
   </dl>
  </template>
  <BackupRestoreDialog v-if="latest&&latest.id===selectedId" :key="latest.id"
   :backup-id="latest.id" :created-at="latest.created_at" @close="selectedId=''"/>
  <el-dialog v-if="latest&&latest.id===fileId" :model-value="true" class="compact-editor-dialog backup-files-dialog"
   align-center width="min(900px,96vw)" :title="t('备份附件明细')" @close="closeFiles">
   <p>{{fmtDate(latest.created_at)}}{{ t('（北京时间） · 备份 ID') }} <code>{{fileId}}</code></p>
   <p v-if="filesLoading" role="status">{{ t('正在读取备份时的附件和关联任务…') }}</p>
   <p v-else-if="fileError" class="warning" role="alert">{{fileError}}
    <el-button link type="primary" @click="openFiles">{{ t('重新加载') }}</el-button>
   </p>
   <template v-else>
    <p>{{ t('共') }} {{files.length}} {{ t('份附件，显示备份时的任务关联。') }}</p>
    <BackupRecords :rows="files"/>
   </template>
  </el-dialog>
 </section>
</template>

<style scoped>
:global(.el-overlay-dialog>.el-dialog.backup-files-dialog){margin:auto!important}
.file-link{font:inherit;color:#126c54;text-decoration:underline;text-underline-offset:3px;border:none;background:none;padding:3px 8px;margin:-3px -8px;cursor:pointer}
.file-link:disabled{cursor:default;color:#64786e}
.backup-settings{flex:none;min-width:0;padding:16px 0;color:#233d34}
.backup-heading,.backup-buttons,.backup-summary{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.backup-heading,.backup-summary{justify-content:space-between}
.backup-buttons .el-button{margin:0}
h3{margin:0;font-size:16px;color:#203d32}
.status-heading{margin-top:20px}
p,.empty-backup{color:#536c61;font-size:13px;line-height:1.65;margin:7px 0;overflow-wrap:anywhere}
.backup-summary,.empty-backup{margin-top:14px;padding:18px;border:1px solid #d7e6de;border-radius:10px;background:#f7fbf9}
dl{display:grid;margin:0;gap:16px}
.backup-summary dl{flex:1;min-width:0;grid-template-columns:minmax(160px,1fr) minmax(245px,1.6fr) repeat(2,minmax(74px,.55fr))}
dt{font-size:12px;color:#567266}
dd{margin:7px 0 0;font-size:14px;font-weight:550;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
code{font-size:13px;font-weight:500;user-select:all}
.runtime{grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-top:14px}
.runtime div{padding:15px 16px;border:1px solid #e2ebe6;border-radius:9px}
.warning{color:#a04a16}
@media(max-width:1120px){
 .runtime{grid-template-columns:repeat(2,minmax(0,1fr))}
 .backup-summary dl{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media(max-width:680px){
 code{font-size:12px}
 .backup-heading,.backup-summary{display:grid;grid-template-columns:minmax(0,1fr)}
 .backup-buttons{gap:6px}
 .backup-buttons .el-button{padding:6px 8px;flex:auto}
 .backup-summary,.runtime div,.empty-backup{padding:12px}
 .backup-summary dl>div:nth-child(-n+2){grid-column:1/-1}
 .runtime,.backup-summary dl{gap:10px}
 .status-heading{margin-top:20px}
}
</style>
