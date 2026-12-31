<script setup lang="ts">
import {locale,t} from '../i18n'
import {computed,onBeforeUnmount,ref,watch} from 'vue'
import {ElMessage} from 'element-plus'
import {CopyDocument} from '@element-plus/icons-vue'
import {api} from '../api/client'
import {fmtDate} from '../domain'
import {useWorkspace} from '../stores/workspace'

const props=defineProps<{backupId:string;createdAt:string}>()
const emit=defineEmits<{close:[]}>()
const store=useWorkspace()
const admin=computed(()=>store.user?.role==='admin')
const verifying=ref(false),error=ref('')
const counts={get users(){return t('成员')},get projects(){return t('项目')},get tasks(){return t('任务')},get report_snapshots(){return t('报告快照')},get files(){return t('附件')},get import_sources(){return t('导入原件')}}
type Trial={verified:boolean;backup_id:string;business_scope?:'team'}&Record<keyof typeof counts,number>
const result=ref<Trial|null>(null)
const commandField=ref<HTMLTextAreaElement>()
const command=computed(()=> '.venv/bin/python scripts/restore.py ./data/backups/'+props.backupId+' ../devflow-restored-'+props.backupId)
let request=0
function reset(){
 request++
 verifying.value=false
 result.value=null
 error.value=''
}
watch(()=>[props.backupId,props.createdAt,store.user?.id,admin.value],reset,{flush:'sync'})
onBeforeUnmount(reset)
async function preview(){
 if(!admin.value||verifying.value)return
 reset()
 const id=props.backupId,token=request
 verifying.value=true
 try{
  const trial:Trial=await api('/operations/backups/'+encodeURIComponent(id)+'/restore-preview','POST')
  if(token!==request)return
  if(trial?.backup_id!==id)throw new Error(t('备份记录已变化，请关闭后刷新状态。'))
  if(trial.verified!==true||!Object.keys(counts).every(key=>{
   const count=trial[key as keyof typeof counts]
   return Number.isSafeInteger(count)&&count>=0
  }))throw new Error(t('未能确认试恢复结果，请重试。'))
  result.value=trial
 }catch(e){
  if(token===request)error.value=(e as Error).message
 }finally{
  if(token===request)verifying.value=false
 }
}
async function copyCommand(){
 const field=commandField.value
 if(!field||!admin.value)return
 try{
  await navigator.clipboard.writeText(command.value)
  ElMessage.success(t('已复制恢复命令'))
 }catch{
  // 内网 HTTP 页面通常没有 Clipboard API。保留文本选择供手动复制。
  field.focus()
  field.select()
  try{
   if(document.execCommand('copy')){ElMessage.success(t('已复制恢复命令'));return}
  }catch{/* 浏览器可能关闭旧的复制接口。 */}
  ElMessage.info(t('已选中命令，请手动复制'))
 }
}
</script>

<template>
 <el-dialog v-if="admin" :model-value="true" :title="t('隔离试恢复')" width="min(680px,94vw)"
  class="compact-editor-dialog backup-restore-dialog" align-center :close-on-click-modal="false" @close="emit('close')">
  <div class="restore-body">
   <dl class="selection">
    <dt>{{ t('创建时间') }}</dt><dd>{{fmtDate(createdAt)}}{{ t('（北京时间）') }}</dd>
    <dt>{{ t('备份 ID') }}</dt><dd><code>{{backupId}}</code></dd>
   </dl>
   <div class="trial-head">
    <h3>{{ t('先验证备份') }}</h3>
    <el-button type="primary" :loading="verifying" @click="preview">{{ t('校验并试恢复') }}</el-button>
   </div>
   <p>{{ t('试恢复只写入隔离目录，完成后自动清理，当前数据不会切换。') }}</p>
   <div role="status" :aria-busy="verifying">
    <p v-if="verifying">{{ t('正在校验数据库、附件和导入原件…') }}</p>
    <p v-else-if="error" class="failure" role="alert">{{ t('试恢复未通过。') }}{{error}}</p>
    <div v-else-if="result" class="trial-result">
     <strong>{{ t('校验并试恢复通过') }}</strong>
     <p v-if="result.business_scope==='team'">{{locale==='en-US'?'The full backup was verified. Counts below cover team data only.':'已核验完整备份，下方仅显示团队数据数量。'}}</p>
     <dl>
      <div v-for="(label,key) in counts" :key="key"><dt>{{label}}</dt><dd>{{result[key]}}</dd></div>
     </dl>
    </div>
   </div>
   <h3 class="offline">{{ t('正式切换需管理员停服操作') }}</h3>
   <ol>
    <li>{{ t('停服并保留原数据卷。恢复到新的空目录，切勿覆盖当前数据。') }}</li>
    <li>{{ t('按 README 安装依赖后，在源码根目录运行下方命令。请替换实际路径，Docker 部署按挂载路径调整，详见') }} <code>docs/deploy-105.md</code></li>
    <li>{{ t('核对备份时间之后的写入、邮件和订阅记录，防止数据丢失或重复发信。确认后将应用切换到新目录再启动。') }}</li>
   </ol>
   <label for="restore-command">{{ t('离线恢复命令') }}</label>
   <textarea id="restore-command" ref="commandField" :value="command" readonly spellcheck="false"
    rows="2" @focus="commandField?.select()"/>
  </div>
  <template #footer>
   <el-button @click="emit('close')">{{ t('关闭') }}</el-button>
   <el-button :icon="CopyDocument" @click="copyCommand">{{ t('复制命令') }}</el-button>
  </template>
 </el-dialog>
</template>

<style scoped>
:global(.el-overlay-dialog>.el-dialog.backup-restore-dialog){margin:auto!important}
.restore-body{font-size:13px;line-height:1.65;color:#455e53;overflow-wrap:anywhere}
.selection,.trial-result{background:#f2f8f5;border-radius:8px;padding:12px 14px}
.selection{display:grid;grid-template-columns:auto minmax(0,1fr);gap:4px 14px}
dl,dd{margin:0}
code{font:12px ui-monospace,monospace;user-select:all}
dt{color:#557165;font-size:12px}
dd,strong,h3{color:#203f32}
.trial-head{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-top:16px}
h3{margin:0;font-size:15px}
p{margin:6px 0}
.failure{color:#ae382d}
.trial-result dl{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px;margin-top:8px}
.trial-result dd{font-size:16px;font-weight:600;font-variant-numeric:tabular-nums}
.offline{padding-top:14px;margin-top:16px;border-top:1px solid #e1e9e3}
ol{margin:7px 0 12px;padding-left:21px}
textarea{display:block;font:12px/1.65 ui-monospace,monospace;padding:9px 12px;margin-top:4px;box-sizing:border-box;width:100%;min-height:64px;resize:vertical;white-space:pre-wrap;overflow-wrap:anywhere;border:1px solid #d8e3dd;border-radius:6px;background:#f7f9f8;color:#203f32}
@media(max-width:640px){
 .trial-result dl{grid-template-columns:repeat(3,minmax(0,1fr))}
 .selection{grid-template-columns:minmax(0,1fr);gap:2px}
 textarea{min-height:124px}
}
</style>
