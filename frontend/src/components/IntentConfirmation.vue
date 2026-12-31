<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {ElMessage} from 'element-plus'
import {api,download,query} from '../api/client'
import {fmtDate,nameOf,type Row} from '../domain'
import {t} from '../i18n'
import {relayReviewEndpoint} from '../desktop'
import {useAutomationData} from '../automation'
import {useWorkspace} from '../stores/workspace'
import DeliveryEvidence from './DeliveryEvidence.vue'
import FilePreview from './FilePreview.vue'

const props=defineProps<{intent:string;relayReview?:boolean}>()
const store=useWorkspace()
const path=computed(()=>props.relayReview
  ? relayReviewEndpoint(props.intent)
  : (/^[A-Za-z0-9_-]{1,160}$/.test(props.intent)?'/workbench/intents/'+props.intent:''))
const {value:item,error,loading}=useAutomationData<Row>(()=>path.value,()=>store.user?.id)
const {value:files}=useAutomationData<Row[]>(()=>item.value?.delivery?.file_ids?.length?
  '/files'+query({task_id:item.value.task_id}):'',()=>store.user?.id)
const labels=computed<Record<string,string>>(()=>({
  authorize_relay:t('授权 Codex 自动接力'),resume_here:t('确认接力'),start_here:t('在此对话处理'),publish:t('确认发布'),authorize:t('允许智能体执行'),revoke:t('撤销执行授权'),
  accept:t('验收通过'),reject:t('退回修改'),return_accepted:t('验收后退回')
}))
const action=computed(()=>item.value?.action)
const automatic=computed(()=>action.value==='authorize_relay')
const needsInstructions=computed(()=>action.value==='authorize'||(automatic.value&&item.value?.relay?.needs_instructions))
const minutes=ref(30),handoffs=ref(1)
const review=computed(()=>['accept','reject','return_accepted'].includes(action.value))
const noDelivery=computed(()=>review.value&&item.value?.delivery_id===null&&item.value?.delivery===null)
const valid=computed(()=>path.value&&(!props.relayReview||automatic.value&&item.value?.relay?.relay_id===props.intent)&&item.value?.id===props.intent&&item.value?.task_id&&item.value.task?.id===item.value.task_id&&
  item.value?.task?.version===item.value?.expected_version&&Object.hasOwn(labels.value,action.value)&&
  (!automatic.value||item.value.relay?.state==='pending'&&item.value.relay.task_id===item.value.task_id&&
    item.value.relay.project_id===item.value.task.project_id&&item.value.relay.version===item.value.expected_version)&&
  (!review.value||noDelivery.value||!!item.value.delivery_id&&item.value.delivery_id===item.value.delivery?.id))
const needsReason=computed(()=>['reject','return_accepted'].includes(action.value))
const input=ref(''),busy=ref(false),failure=ref(''),done=ref(false),preview=ref<Row|null>(null)
const needsRoundCheck=computed(()=>action.value==='accept'&&item.value?.task?.has_strict_dependencies)
const roundConfirmed=ref(false)
watch(item,()=>{roundConfirmed.value=false})
const canSubmit=computed(()=>valid.value&&!busy.value&&!done.value&&!failure.value&&
  (!needsRoundCheck.value||roundConfirmed.value)&&
  (!(needsReason.value||needsInstructions.value)||!!input.value.trim()))
async function confirm(){
  if(!canSubmit.value)return
  busy.value=true
  const text=input.value.trim()
  const body=automatic.value?{max_handoffs:handoffs.value,duration_minutes:minutes.value,
    ...(needsInstructions.value?{ai_instructions:text}:{})}:action.value==='authorize'?{ai_instructions:text}:needsReason.value||action.value==='accept'&&text?{reason:text}:{}
  try{
    await api(path.value+'/confirm','POST',needsRoundCheck.value?{...body,round_evidence_confirmed:true}:body)
    done.value=true
  }catch(e){
    failure.value=(e as Error).message||t('操作结果未知，请到任务详情核对。')
  }finally{busy.value=false}
}
async function saveFile(file:Row){
  try{await download('/files/'+file.id+'/download',file.filename)}
  catch(e){ElMessage.error((e as Error).message)}
}
</script>
<template>
<section class="plugin-panel">
  <RouterLink v-if="props.relayReview" to="/automation?relay=1">{{t('返回自动接力')}}</RouterLink>
  <RouterLink v-else to="/automation">{{t('返回任务订阅')}}</RouterLink>
  <p v-if="loading" role="status">{{t('正在核对任务版本…')}}</p>
  <p v-else-if="error||!valid||!item" role="alert">{{ error || t('操作链接无效，请回到客户端重新发起。') }}</p>
  <template v-else>
    <h2>{{ labels[action] }}</h2>
    <p>{{ t('当前账号') }} · {{ store.user?.name }}</p>
    <RouterLink :to="'/tasks/'+item.task_id">{{item.task.number}} · {{item.task.title}}</RouterLink>
    <div v-if="done&&automatic" role="status">
      <p>{{t('已授权。发起会话将自动领取，后继会话无需再次确认。')}}</p>
      <RouterLink :to="'/office?task='+item.task_id">{{t('查看虚拟办公室')}}</RouterLink> ·
      <RouterLink to="/automation?relay=1">{{t('管理接力授权')}}</RouterLink>
    </div>
    <p v-else-if="done" role="status">{{ ['start_here','resume_here'].includes(action)?t('已确认。请返回发起请求的对话，继续处理本任务。'):t('操作已完成，请返回客户端刷新任务。') }}</p>
    <p v-else-if="failure" role="alert">{{ failure }}　{{t('请查看最新任务状态，必要时重新发起操作。')}}</p>
    <template v-else>
      <p>{{nameOf(store.projects,item.task.project_id)}} · {{t('执行人')}} {{nameOf(store.users,item.task.assignee_id)}} · {{t('验收人')}} {{nameOf(store.users,item.task.acceptor_id)}}</p>
      <p>{{ t('确认期限') }}　{{fmtDate(item.expires_at)}}</p>
      <div class="notice">
        <p>{{ item.task.description }}</p>
        <p v-if="item.task.deliverable">{{t('完成要求')}}　{{item.task.deliverable}}</p>
        <p v-if="item.task.acceptance_criteria">{{t('验收标准')}}　{{item.task.acceptance_criteria}}</p>
        <p v-if="(['start_here','resume_here'].includes(action)||automatic&&!needsInstructions)&&item.task.ai_instructions">{{t('执行说明')}}　{{ item.task.ai_instructions }}</p>
      </div>
      <fieldset v-if="automatic" class="relay-settings">
        <legend>{{t('仅授权此任务和当前配对设备')}}</legend>
        <b>{{item.relay.device_name}} · {{item.relay.device_id.slice(-8)}}</b>
        <p>{{t('分支')}} <code>{{item.relay.branch}}</code> · <code>{{item.relay.commit}}</code></p>
        <div class="relay-limits">
          <label>{{t('有效期（分钟）')}} <select v-model="minutes"><option v-for="n in [5,15,30,60,120]" :key="n" :value="n">{{n}}</option></select></label>
          <label>{{t('最多接力次数')}} <select v-model="handoffs"><option v-for="n in 8" :key="n" :value="n">{{n}}</option></select></label>
        </div>
        <p>{{t('允许 Codex 自动领取、读取任务材料、执行、上报、创建后继会话、移交和送验。每次接力都要核对停机和代码同步。')}}</p>
        <p>{{t('不授权其他任务、自动验收、推送或部署。可在「Codex 自动接力」中撤销。请保持 Codex 打开。')}}</p>
      </fieldset>
      <p v-if="action==='resume_here'&&item.handoff" style="overflow-wrap:anywhere">{{t('确认接力')}} · {{item.handoff.branch}} · {{item.handoff.commit}} · {{item.handoff.next}}</p>
      <p v-if="['start_here','resume_here'].includes(action)" role="alert">{{ t('仅确认本人刚在对话中发起的请求。确认后插件获得此任务 15 分钟租约，可读取任务文件、上传产出、回报进度、送验、续期或释放。不会开启后台调度。') }}</p>
      <p v-if="noDelivery" role="alert">{{ t('此历史任务没有交付记录。请先核对原始资料和验收标准，再确认操作。') }}</p>
      <DeliveryEvidence v-if="item.delivery" :delivery="item.delivery" :files="files||[]" @preview="preview=$event" @download="saveFile"/>
      <p v-if="action==='return_accepted'" role="alert">{{t('退回后保留验收历史。任务将恢复执行，未分配的任务回到待开始。请说明修改要求。')}}</p>
      <p v-if="action==='revoke'" role="alert">{{t('撤销后，本人在此任务上的 AI 执行授权失效。')}}</p>
      <p v-if="action==='publish'">{{ t('发布会通知相应成员，不会自动确认 AI 执行。') }}</p>
      <template v-if="needsRoundCheck">
        <p>{{t('请逐项核对本轮材料，缺件或版本不一致时请退回补齐。')}}</p>
        <label><input type="checkbox" v-model="roundConfirmed" :disabled="busy"/> {{t('已确认材料齐全且对应本轮成果')}}</label>
      </template>
      <label v-if="needsInstructions||needsReason||action==='accept'">
        {{needsInstructions?t('执行说明 *'):needsReason?t('退回原因 *'):t('验收意见')}}
        <textarea v-model="input" rows="5" :disabled="busy" :maxlength="needsInstructions?20000:2000"
          :placeholder="needsInstructions?t('请写清目标、允许修改的范围和验证方式。'):''"/>
      </label>
      <button type="button" class="primary" :disabled="!canSubmit" @click="confirm">{{labels[action]}}</button>
      <RouterLink to="/automation">{{t('取消')}}</RouterLink>
      <FilePreview :file="preview" @close="preview=null"/>
    </template>
  </template>
</section>
</template>
<style scoped>
@import './pluginPanel.css';
.notice p{white-space:pre-wrap}
label{display:block;margin:16px 0}
textarea{display:block;width:100%;padding:10px;border:1px solid #b7cbc3;border-radius:3px}
button{margin-right:14px}
.relay-settings{border:1px solid #b7d4c9;background:#f5faf8;border-radius:8px;padding:16px;min-width:0;margin:14px 0}
.relay-settings legend{color:#165c48;font-weight:600}
.relay-limits{display:flex;gap:18px;flex-wrap:wrap}
.relay-limits select{padding:5px;border:1px solid #aac6bb;border-radius:4px;background:white}
</style>
