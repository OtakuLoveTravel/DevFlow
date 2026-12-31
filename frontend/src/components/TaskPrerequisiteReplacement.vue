<script setup lang="ts">
import {computed,onUnmounted,ref,watch} from 'vue'
import {ElMessage} from 'element-plus'
import {api} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {fmtDate,statusLabel,type Row} from '../domain'
import {t} from '../i18n'
import {useWorkspace} from '../stores/workspace'
import {loadPrerequisiteChoices} from '../taskPrerequisites'

const props=defineProps<{task:Row,disabled?:boolean}>()
const emit=defineEmits<{changed:[]}>()
const store=useWorkspace()
const viewer=store.user?.id
const canRead=computed(()=>!!viewer&&viewer===store.user?.id&&!props.task.has_hidden_dependencies)
const history=computed<Row[]>(()=>canRead.value&&store.user?.role!=='viewer'?props.task.dependency_replacements||[]:[])
const terminated=computed<Row[]>(()=>canRead.value?(props.task.dependency_tasks||[]).filter((row:Row)=>row.status==='cancelled'):[])
const relevant=computed(()=>terminated.value.length>0&&['todo','in_progress','pending_review','paused'].includes(props.task.status))
const hint=computed(()=>{
 if(!relevant.value)return ''
 const row=props.task
 if(row.project_status==='paused'||row.status==='paused')return t('暂停期间请先记录变更方案，恢复后再复核前置。')
 if(row.workflow_stage)return t('阶段任务请从最新一轮交接，不能改写来源。')
 if(row.status==='pending_review')return t('请验收人先退回并注明需补的证据，替换后重新送验。')
 if(row.execution_reserved)return t('请先确认停机并完成执行交接，再复核前置。')
 if(row.assignment_blocked)return t('待交接，请核实已有执行安排并改派主执行人')
 if(!row.can_replace_dependency||store.user?.role==='viewer')return t('前置已终止，请联系有权限的项目主管核对后续安排。')
 return ''
})
const allowed=computed(()=>relevant.value&&!hint.value&&props.task.can_replace_dependency===true)
const visible=ref(false),loading=ref(false),saving=ref(false),error=ref('')
const oldId=ref(''),newId=ref(''),reason=ref(''),confirmed=ref(false),options=ref<Row[]>([])
const replacement=computed(()=>options.value.find(row=>row.id===newId.value))
const ready=computed(()=>visible.value&&allowed.value&&!props.disabled&&!saving.value&&!loading.value&&
 terminated.value.some(row=>row.id===oldId.value)&&!!replacement.value&&!!reason.value.trim()&&confirmed.value)
watch([oldId,newId,reason],()=>{confirmed.value=false},{flush:'sync'})
let generation=0
let attempt={key:'',id:''}
function close(){
 generation++
 visible.value=loading.value=false
 error.value=oldId.value=newId.value=reason.value=''
 confirmed.value=false
 options.value=[]
}
watch(allowed,value=>{if(!value)close()},{flush:'sync'})
onUnmounted(()=>{generation++})
async function open(){
 if(!allowed.value||props.disabled||saving.value||loading.value)return
 const request=++generation
 visible.value=loading.value=true
 error.value=newId.value=''
 if(terminated.value.length===1)oldId.value=terminated.value[0]!.id
 try{
  const rows=await loadPrerequisiteChoices(props.task.project_id,props.task.id)
  if(request!==generation||!allowed.value)return
  const linked=new Set(props.task.dependency_ids||[])
  options.value=rows.filter(row=>!linked.has(row.id)&&row.id&&!row.dependency_round_blocked&&Number.isInteger(row.version)&&row.version>0&&
   ['todo','in_progress','pending_review','paused','accepted'].includes(row.status))
 }catch(e){if(request===generation)error.value=(e as Error).message}
 finally{if(request===generation)loading.value=false}
}
async function save(){
 const next=replacement.value
 if(!ready.value||!next)return
 const request=generation
 const body={expected_version:props.task.version,old_dependency_id:oldId.value,
  new_dependency_id:next.id,replacement_version:next.version,reason:reason.value.trim()}
 saving.value=true
 error.value=''
 try{
  const key=JSON.stringify([props.task.id,body])
  if(key!==attempt.key)attempt={key,id:newRequestId()}
  await api('/tasks/'+props.task.id+'/replace-dependency','POST',{...body,request_id:attempt.id})
  if(request!==generation||!allowed.value)return
  close()
  ElMessage.success(t('已替换一项前置，请核对其余条件和执行授权。'))
  emit('changed')
 }catch(e){if(request===generation)error.value=(e as Error).message}
 finally{saving.value=false}
}
</script>
<template>
 <section v-if="relevant||history.length" class="dependency-replacement">
  <p v-if="hint">{{hint}}</p>
  <template v-if="relevant">
   <el-button v-if="allowed" size="small" :disabled="disabled||saving" @click="open">{{t('替换已终止的前置')}}</el-button>
   <p>{{t('交付范围有变时，请主管核实停工后终止原单，再用“关联新任务”登记新范围和仍需的前置。')}}</p>
  </template>
  <details v-if="history.length">
   <summary>{{t('前置替换记录')}} ({{history.length}})</summary>
   <p v-for="(item,index) in history" :key="index">
    <b>{{item.old_number}} → {{item.new_number}}</b> · {{fmtDate(item.created_at)}} · {{store.users.find(u=>u.id===item.actor_id)?.name||t('操作人暂不可见')}}<br>
    {{item.reason}}
   </p>
  </details>
  <el-dialog :model-value="visible" :title="t('替换已终止的前置')" width="min(540px,94vw)" append-to-body destroy-on-close
   :close-on-click-modal="false" :show-close="!saving" :close-on-press-escape="!saving" @update:model-value="close">
   <el-form label-position="top" :disabled="disabled||saving" @submit.prevent="save">
    <el-form-item :label="t('已终止的前置')">
     <el-select v-model="oldId" filterable>
      <el-option v-for="row in terminated" :key="row.id" :value="row.id" :label="row.number+' · '+row.title"/>
     </el-select>
    </el-form-item>
    <el-form-item :label="t('同项目替代任务')">
     <el-select v-model="newId" filterable :loading="loading" :no-data-text="t('暂无可替换的前置')">
      <el-option v-for="row in options" :key="row.id" :value="row.id" :label="row.number+' · '+row.title+' · '+statusLabel(row.status)"/>
     </el-select>
    </el-form-item>
    <p v-if="replacement&&replacement.status!=='accepted'">{{t('替代任务尚未验收，替换后仍需等待。')}}</p>
    <el-form-item :label="t('等效理由')">
     <el-input v-model="reason" type="textarea" :rows="3" maxlength="1000" show-word-limit
      :placeholder="t('说明替代材料如何覆盖原验收条件')"/>
    </el-form-item>
    <el-checkbox v-model="confirmed" class="confirm-replacement">{{t('已核对交付范围不变。只替换这一项，其他前置保留。原 AI 执行授权将撤销，需重新确认。')}}</el-checkbox>
    <p v-if="error" role="alert">{{error}}</p>
    <el-button v-if="error&&!options.length" :disabled="loading" @click="open">{{t('重新加载')}}</el-button>
   </el-form>
   <template #footer>
    <el-button :disabled="saving" @click="close">{{t('取消')}}</el-button>
    <el-button type="primary" :loading="saving" :disabled="!ready" @click="save">{{t('确认替换')}}</el-button>
   </template>
  </el-dialog>
 </section>
</template>
<style scoped>
.dependency-replacement{font-size:13px;line-height:1.6;overflow-wrap:anywhere}
.dependency-replacement p{margin:6px 0}
.dependency-replacement summary{cursor:pointer;color:var(--accent)}
.confirm-replacement{height:auto;white-space:normal;line-height:1.5}
[role=alert]{color:var(--el-color-danger)}
</style>
