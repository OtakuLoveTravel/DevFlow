<script setup lang="ts">
import TaskSuggestions from './TaskSuggestions.vue'
import TaskPrerequisites from './TaskPrerequisites.vue'
import TaskExecutorSelect from './TaskExecutorSelect.vue'
import GitHubReferencePicker from './GitHubReferencePicker.vue'
import { applyIssuePreview,githubIssueField,normalizeGitHubReference,type GitHubReference } from '../githubReference'
import { t as tr } from '../i18n'

import {exceedsAttachmentLimit,findDuplicateAttachment,type PendingAttachment} from '../composables/useDraftAttachments'
import {newRequestId} from '../browserCrypto'
import {computed,onScopeDispose,reactive,ref,watch} from 'vue';import {ElMessage} from 'element-plus';import {useWorkspace} from '../stores/workspace';import {type Row,types,taskGuides,taskFieldDefinitions,applyRecommendationBatch,applyTaskTemplate,systemTaskFieldKeys} from '../domain'
import PrioritySelect from './PrioritySelect.vue'
const props=defineProps<{initial?:Row;busy?:boolean;savedDraftId?:string}>(),emit=defineEmits(['save','cancel']);const store=useWorkspace()
const form=reactive<Row>({title:'',execution_mode:'standard',type:'development',priority:'normal',...(props.initial?{customer_id:null,project_id:props.initial.project_id||store.projectId||store.projects[0]?.id||''}:store.taskDefaults),owner_team_id:store.teamId||store.teams[0]?.id||'',owner_ids:store.user?.id?[store.user.id]:[],assignee_id:'',acceptor_id:'',description:'',deliverable:'',acceptance_criteria:'',start_date:'',due_date:'',test_date:'',review_date:'',release_date:'',require_file:false,fields:{},collaborator_ids:[],milestone_id:''})
// 只有“唯一可选”是临时建议。既有草稿、客户筛选和上次选择都保留原值。
let suggestedCustomer=!props.initial&&!form.customer_id&&store.customers.length===1?store.customers[0].id:null
if(suggestedCustomer)form.customer_id=suggestedCustomer
function selectCustomer(id?:string){
 suggestedCustomer=null
 form.customer_id=id||null
}
watch(()=>props.initial,value=>{if(value)Object.assign(form,JSON.parse(JSON.stringify(value)));if(!form.fields)form.fields={}},{immediate:true})
const attachments=ref<PendingAttachment[]>([]),attachmentInput=ref<HTMLInputElement>()
function copyTitle(title:string){
 if(!form.title&&title&&title.length<=300)form.title=title
}
const attachmentAccept='.txt,.md,.csv,.json,.docx,.xlsx,.pptx,.pdf,.png,.jpg,.jpeg'
let checkingDuplicates:Promise<void>|undefined
const waitingForSpace=ref(0)
const attachmentChecks=new AbortController()
onScopeDispose(()=>attachmentChecks.abort())
async function checkDuplicate(uid:string,file:File,candidates:PendingAttachment[]){
 const pending=()=>!attachmentChecks.signal.aborted&&!props.busy&&attachments.value.some(row=>row.uid===uid&&row.status==='pending')
 if(!pending())return
 const live=candidates.filter(row=>attachments.value.includes(row))
 const original=await findDuplicateAttachment(file,live,attachmentChecks.signal)
 if(original&&pending()&&attachments.value.includes(original))removeAttachment(uid)
}
async function addAttachments(files:File[]){
 if(props.busy)return
 for(const file of files){
  if(!file.size){ElMessage.warning(file.name+tr('：不能上传空文件'));continue}
  if(!attachmentAccept.split(',').includes('.'+file.name.split('.').at(-1)?.toLowerCase())){ElMessage.warning(file.name+tr('：不支持该文件类型'));continue}
  if(exceedsAttachmentLimit(file)){ElMessage.warning(file.name+tr('：单文件不能超过20 MiB'));continue}
  if(attachments.value.some(row=>row.file===file))continue
  // 队列已满时先等同名文件核对完，避免重复项挤掉后面的有效附件。
  if(attachments.value.length>=20&&checkingDuplicates){
   waitingForSpace.value++
   try{await checkingDuplicates}finally{waitingForSpace.value--}
   if(props.busy||attachmentChecks.signal.aborted)return
  }
  if(attachments.value.length>=20){ElMessage.warning(tr('每个任务最多选择20个附件'));break}
  const candidates=attachments.value.filter(row=>row.file.name===file.name&&row.file.size===file.size)
  const uid=newRequestId()
  attachments.value.push({uid,file,status:'pending',error:''})
  if(!candidates.length)continue
  // 只串行核对可能重复的文件。选择时先保留两份，保存时上传器还会核验一次。
  checkingDuplicates=(checkingDuplicates||Promise.resolve()).then(()=>checkDuplicate(uid,file,candidates))
 }
 const pending=checkingDuplicates
 if(pending){
  await pending
  if(checkingDuplicates===pending)checkingDuplicates=undefined
 }
}
function pasteAttachments(event:ClipboardEvent){
 if(props.initial?.id||props.busy)return
 const files=Array.from(event.clipboardData?.files||[])
 if(!files.length)for(const item of Array.from(event.clipboardData?.items||[])){if(item.kind==='file'){const file=item.getAsFile();if(file)files.push(file)}}
 if(files.length){event.preventDefault();addAttachments(files)}
}
function dropAttachments(event:DragEvent){event.preventDefault();if(props.initial?.id||props.busy)return;addAttachments(Array.from(event.dataTransfer?.files||[]))}
function selectAttachments(event:Event){const input=event.target as HTMLInputElement;addAttachments(Array.from(input.files||[]));input.value=''}
function removeAttachment(uid:string){if(props.busy)return;attachments.value=attachments.value.filter(row=>row.uid!==uid||['uploading','uploaded'].includes(row.status))}
const executorIds=computed<string[]>({
 get:()=>[...new Set([form.assignee_id,...(form.collaborator_ids||[])].filter(Boolean))],
 set:ids=>{
  const values=[...new Set(ids||[])]
  // 已有共同执行人的待认领草稿仅在明确指定主执行人时改派。
  if(!form.assignee_id&&form.collaborator_ids?.length){form.collaborator_ids=values;return}
  form.assignee_id=values[0]||''
  form.collaborator_ids=values.slice(1)
 }
})
const templateId=ref('')
const guide=computed(()=>taskGuides[form.type])
const materialsByType=new Map<string,Row>()
watch(()=>form.type,(current,previous)=>{
 templateId.value=''
 if(props.initial?.id)return
 // Issue 来源属于整份草稿，不能随类型材料一起缓存或恢复旧链接。
 const {[githubIssueField]:issue,...materials}=form.fields
 materialsByType.set(previous,materials)
 form.fields={...materialsByType.get(current)}
 if(issue)form.fields[githubIssueField]=issue
})
const availableTemplates=computed(()=>store.templates.filter(t=>t.type===form.type))
const editableFields=computed(()=>taskFieldDefinitions(form.type,form.fields||{}).filter(field=>!systemTaskFieldKeys.includes(field.key)&&['string','undefined'].includes(typeof form.fields[field.key])))
function applyTemplate(){const template=store.templates.find(t=>t.id===templateId.value);if(!template)return;form.fields={...form.fields,...applyTaskTemplate(form.fields||{},template.fields||{})}}
const projectCustomers=computed(()=>store.customerOptions)
const githubInternalTask=computed(()=>Boolean(normalizeGitHubReference(form.fields?.[githubIssueField],'issue')))

const selectedProject=computed(()=>store.projects.find(p=>p.id===form.project_id))
const customerRequired=computed(()=>!props.initial?.id&&!githubInternalTask.value)
const noCustomers=computed(()=>customerRequired.value&&!projectCustomers.value.length&&!!store.projects.length)
const projectTeams=computed(()=>store.teams.filter(t=>!selectedProject.value?.team_ids||selectedProject.value.team_ids.includes(t.id)))
const viewer=computed(()=>store.user?.role==='viewer')
const projectUsers=computed(()=>store.users.filter(u=>u.role==='admin'||!selectedProject.value?.members||
 selectedProject.value.members.some((m:Row)=>m.user_id===u.id)))
const projectOwners=computed(()=>projectUsers.value.filter(u=>
 (u.id===store.user?.id&&(!props.initial?.id||props.initial.owner_ids?.includes(u.id)))||!selectedProject.value?.members||
 selectedProject.value.members.some((m:Row)=>m.user_id===u.id)))
const acceptors=computed(()=>projectUsers.value.filter(u=>u.role!=='viewer'))
const activeManager=computed(()=>acceptors.value.find(u=>selectedProject.value?.manager_ids?.includes(u.id)))
function defaultOwners(){
 if(!viewer.value)return store.user?.id?[store.user.id]:[]
 return activeManager.value?[activeManager.value.id]:[]
}
const defaultReviewer=computed(()=> {
 for(const id of form.owner_ids||[]){
  const owner=acceptors.value.find(u=>u.id===id)
  if(owner)return owner
 }
 return activeManager.value
})
const defaultAcceptor=computed(()=>defaultReviewer.value?store.assignmentLabel(defaultReviewer.value,form):tr('请选择验收人'))
watch(()=>form.project_id,(projectId,previousProjectId)=>{
 if(previousProjectId!==undefined&&projectId!==previousProjectId){
  applyRecommendationBatch(form,[])
  delete form.dependency_ids
  delete form.strict_dependency_ids
  form.owner_ids=(form.owner_ids||[]).filter((id:string)=>projectUsers.value.some(u=>u.id===id))
  if(!form.owner_ids.length)form.owner_ids=defaultOwners()
 }
 if(viewer.value&&!props.initial?.id)form.owner_ids=defaultOwners()
 if(!projectTeams.value.some(t=>t.id===form.owner_team_id))form.owner_team_id=projectTeams.value[0]?.id||''
 if(!projectUsers.value.some(u=>u.id===form.assignee_id))form.assignee_id=''
 if(!acceptors.value.some(u=>u.id===form.acceptor_id))form.acceptor_id=''
 form.collaborator_ids=(form.collaborator_ids||[]).filter((id:string)=>projectUsers.value.some(u=>u.id===id))
},{immediate:true})
// 切换到本人办理时标题可以带过去，其余分工、说明和本地附件仅属于这个未提交的表单。
const teamDetails=()=>JSON.stringify({...form,title:''})
const defaults=teamDetails()
const pendingTeamDetails=computed(()=>attachments.value.length>0||teamDetails()!==defaults)
defineExpose({title:computed(()=>form.title),copyTitle,pendingTeamDetails})
function updatePrerequisites(dependencies:string[],strict:string[]){
 if(props.initial?.has_hidden_dependencies)return
 form.dependency_ids=dependencies
 form.strict_dependency_ids=strict
}
function attachIssue(value:GitHubReference){
 if(props.busy)return
 const preview=applyIssuePreview(form,value)
 if(preview===form)return
 Object.assign(form,preview)
 if(suggestedCustomer&&form.customer_id===suggestedCustomer)selectCustomer()
}
function submit(){if(props.busy||waitingForSpace.value)return;if(!store.projects.length)return;if(!form.owner_ids?.length){ElMessage.warning(tr('请选择任务负责人'));return}if(!form.title.trim()||!form.project_id||!form.owner_team_id){ElMessage.warning(tr('请填写标题、项目和主责团队'));return}if(customerRequired.value&&!String(form.customer_id||'').trim()){ElMessage.warning(tr('请选择所属客户'));return}const keys=['related_task_id','execution_mode','owner_ids','customer_id','title','type','priority','project_id','owner_team_id','assignee_id','acceptor_id','description','deliverable','acceptance_criteria','due_date','require_file','fields','collaborator_ids','dependency_ids','source_file_ids','milestone_id','recommendation_id'];const data:Row=Object.fromEntries(keys.filter(k=>form[k]!==undefined).map(k=>[k,form[k]]));data.fields={...form.fields};if(form.has_hidden_dependencies)delete data.dependency_ids;else if(form.strict_dependency_ids)data.strict_dependency_ids=form.strict_dependency_ids;if(!data.acceptor_id&&!props.initial?.id)data.acceptor_id=defaultReviewer.value?.id;if(!data.deliverable&&data.acceptance_criteria)data.deliverable=data.acceptance_criteria;['customer_id','due_date','assignee_id','acceptor_id','milestone_id'].forEach(k=>{if(!data[k])data[k]=null});emit('save',data,attachments.value)}
</script>
<template>
<p v-if="!store.projects.length&&!savedDraftId&&!initial?.id">{{tr('请联系项目负责人加入项目，加入后刷新页面。')}}</p>
<el-form v-else label-position="top" class="task-form compact-task-form simple-task-form" :disabled="busy" @submit.prevent="submit" @paste="pasteAttachments">
 <div v-if="form.related_task_id" class="related-hint">{{ tr('保存后双向关联，各自验收。请在原任务中按权限查看材料，附件不会自动复制。') }}</div>
 <div class="simple-task-grid">
  <el-form-item :label="tr('任务类型')"><el-select v-model="form.type"><el-option v-for="(label,value) in types" :key="value" :label="label" :value="value"/></el-select></el-form-item>
  <el-form-item :label="tr('任务标题 *')" class="task-title-input"><el-input v-model="form.title" maxlength="300" show-word-limit :placeholder="tr('用一句话描述要交付的结果')"/></el-form-item>
  <el-form-item :label="tr('所属项目 *')"><el-select filterable v-model="form.project_id" :disabled="!!(savedDraftId||initial?.id||form.related_task_id)"><el-option v-for="p in store.projectOptions" :key="p.id" :label="p.name" :value="p.id"/></el-select></el-form-item>
  <el-form-item :label="tr('主责团队 *')"><el-select filterable v-model="form.owner_team_id" :disabled="!!(savedDraftId||initial?.id)"><el-option v-for="t in projectTeams" :key="t.id" :label="t.name" :value="t.id"/></el-select></el-form-item>
  <el-form-item :label="tr('所属客户')" :required="customerRequired"><span v-if="noCustomers" class="muted small">{{tr('暂无可选客户，请联系管理员添加。')}}</span><el-select v-else filterable :model-value="form.customer_id" @update:model-value="selectCustomer" clearable :placeholder="githubInternalTask?tr('内部任务可不选择客户'):tr('请选择所属客户')"><el-option v-for="c in projectCustomers" :key="c.id" :label="c.name" :value="c.id"/></el-select></el-form-item>
  <el-form-item :label="tr('优先级')"><PrioritySelect v-model="form.priority"/></el-form-item>
  <el-form-item :label="tr('任务负责人')"><el-select v-model="form.owner_ids" multiple filterable><el-option v-for="u in projectOwners" :key="u.id" :label="store.assignmentLabel(u,form)" :value="u.id"/></el-select></el-form-item>
  <el-form-item :label="tr('执行人（可多选）')">
   <TaskExecutorSelect v-model="executorIds" :primary-id="form.assignee_id" :users="projectUsers" :task="form"
    allow-unassigned @primary="id=>form.assignee_id=id"/>
  </el-form-item>
  <el-form-item :label="tr('验收人')"><el-select v-model="form.acceptor_id" filterable clearable :placeholder="defaultReviewer?tr('默认 · ')+defaultAcceptor:defaultAcceptor"><el-option v-for="u in acceptors" :key="u.id" :label="store.assignmentLabel(u,form)" :value="u.id"/></el-select></el-form-item>
  <el-form-item :label="tr('截止时间')"><el-date-picker :calendar-project="form.project_id" v-model="form.due_date" type="date" format="YYYY-MM-DD" value-format="YYYY-MM-DD" :placeholder="tr('最晚完成日期')"/></el-form-item>
 </div>
 <TaskSuggestions v-if="!initial?.id" :project="form.project_id" :customer="form.customer_id||''" :title="form.title"/>
 <div class="form-grid">
  <el-form-item :label="tr('工作说明')"><el-input v-model="form.description" type="textarea" :rows="2" maxlength="20000" :placeholder="guide?.input"/></el-form-item>
  <el-form-item :label="tr('完成要求')"><el-input v-model="form.acceptance_criteria" type="textarea" :rows="2" :placeholder="guide?.output"/></el-form-item>
 </div>
 <TaskPrerequisites v-if="!form.staged&&form.project_id" :key="form.project_id" :task="form" @change="updatePrerequisites"/>
 <GitHubReferencePicker kind="issue" :project="form.project_id" :initial="form.fields?.[githubIssueField]" :disabled="busy" @apply="attachIssue"/>
 <details class="material-fields" :open="form.type==='ticket'">
  <summary>{{types[form.type]}}{{ tr('材料（选填）') }}</summary>
  <el-form-item v-if="availableTemplates.length" :label="tr('材料模板')">
   <el-select v-model="templateId" :placeholder="tr('选择模板，保留已填内容')" @change="applyTemplate"><el-option v-for="t in availableTemplates" :key="t.id" :value="t.id" :label="t.name"/></el-select>
  </el-form-item>
  <div class="form-grid">
   <el-form-item v-for="field in editableFields" :key="field.key" :label="field.label"><el-input v-model="form.fields[field.key]" type="textarea" :autosize="{minRows:1,maxRows:5}" maxlength="10000"/></el-form-item>
  </div>
 </details>
 <div class="task-options">
  <el-checkbox v-model="form.require_file">{{ tr('送验时必须上传产出文件') }}</el-checkbox>
  <el-select v-model="form.execution_mode" :aria-label="tr('执行方式')"><el-option :label="tr('常规任务')" value="standard">{{tr('常规任务，AI 执行需另行授权')}}</el-option><el-option :label="tr('需远程人工处理')" value="remote"/></el-select>
 </div>
 <section v-if="!initial?.id" class="task-attachment-picker" @dragover.prevent @drop="dropAttachments"><div class="attachment-heading"><b>{{ tr('任务附件') }}</b><el-button :disabled="busy||attachments.length>=20" @click="attachmentInput?.click()">{{ tr('选择附件') }}</el-button><span class="muted small">{{tr('可拖入或粘贴截图或文件，保存草稿时上传。')}}</span>
   <details class="attachment-help"><summary>{{tr('附件要求')}}</summary><span>{{tr('最多20个附件，DOCX、XLSX、PPTX 和 PDF 可超过20 MiB，其他文件每个不超过20 MiB')}}</span></details>
   <input ref="attachmentInput" type="file" :accept="attachmentAccept" multiple hidden :aria-label="tr('选择任务附件')" :disabled="busy" @change="selectAttachments"/></div>
  <ul v-if="attachments.length" class="attachment-list"><li v-for="item in attachments" :key="item.uid"><span class="attachment-name" :title="item.file.name">{{item.file.name}}</span><span class="muted small">{{(item.file.size/1024).toFixed(1)}} KB</span><span :class="{'attachment-error':item.status==='failed'}">{{{pending:tr('待上传'),uploading:tr('上传中'),uploaded:tr('已上传'),failed:tr('上传失败')}[item.status]}}</span><span v-if="item.error" class="attachment-error">{{item.error}}</span><el-button text :disabled="busy||item.status==='uploaded'||item.status==='uploading'" @click="removeAttachment(item.uid)">{{ tr('移除') }}</el-button></li></ul><el-alert v-if="savedDraftId" :title="tr('草稿已保存。上传失败的附件可以重试，成功的不会重复上传；关闭后可在任务详情继续添加。')" type="info" :closable="false"/></section><div class="dialog-actions compact-form-footer"><el-button  :disabled="busy" @click="emit('cancel')">{{ tr('取消') }}</el-button><el-button type="primary" native-type="submit" :disabled="!store.projects.length||noCustomers" :loading="busy||waitingForSpace>0">{{initial?.staged?tr('保存建议'):tr('保存草稿')}}</el-button></div></el-form></template>

<style scoped>
.task-title-input{grid-column:span 3}
.material-fields,.related-hint{border:1px solid #dae6e1;border-radius:7px;background:#f7faf9;padding:10px 12px;color:#176955;font-size:13px;margin-bottom:8px}
.material-fields summary{cursor:pointer;font-weight:600;line-height:1.6}
.material-fields[open] summary{margin-bottom:8px}
.task-options{display:flex;align-items:center;gap:6px 14px;flex-wrap:wrap;margin-bottom:8px}
.task-options .el-select{width:155px}
@media(max-width:850px){.task-title-input{grid-column:auto}}

.simple-task-form :deep(.el-form-item){margin-bottom:10px}.simple-task-form :deep(.el-form-item__label){padding-bottom:4px;line-height:20px}.simple-task-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:0 10px}.task-mode-hint{margin:0 0 9px;line-height:1.5}@media(max-width:850px){.simple-task-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:540px){.simple-task-grid{grid-template-columns:minmax(0,1fr)}}
.attachment-help{color:#536962}.attachment-help summary{cursor:pointer;color:#176955}.attachment-help[open]{flex-basis:100%}
.task-attachment-picker{border-top:1px solid #e7ece5;padding-top:10px;margin-bottom:10px}.attachment-heading{display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:12px}.attachment-list{list-style:none;padding:0;margin:8px 0;max-height:120px;overflow:auto}.attachment-list li{display:flex;align-items:center;gap:10px;padding:3px 0;font-size:12px;flex-wrap:wrap}.attachment-name{max-width:min(360px,100%);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.attachment-list li>.el-button{margin-left:auto}.attachment-error{color:#b74e3c;font-size:11px}
</style>
