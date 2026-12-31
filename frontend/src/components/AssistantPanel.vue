<script setup lang="ts">
import {t} from '../i18n'
import {computed,onMounted,onUnmounted,reactive,ref,watch} from 'vue';import {ElMessage} from 'element-plus';import {Plus,Promotion,Upload,VideoPause,Refresh,ChatDotRound} from '@element-plus/icons-vue';import {api,stream} from '../api/client';import {useWorkspace} from '../stores/workspace';import {type Row,availableModelProviders,fmtDate,types,nameOf,canCreateTasks,editableTaskPatch} from '../domain';import TaskForm from './TaskForm.vue'
import {blockedDraft,pausedDraft} from '../domain'
import {newRequestId} from '../browserCrypto'
import {completionIntent} from '../personal'
import PersonalTaskEntry from './PersonalTaskEntry.vue'
import FilePreview from './FilePreview.vue'
import {useKeywordFilter} from '../composables/useKeywordFilter'
const attachmentPreview=ref<Row|null>(null)
const props=defineProps<{active?:boolean}>()
defineEmits<{create:[],configure:[],openTask:[id:string]}>()
const store=useWorkspace(),conversations=ref<Row[]>([]),current=ref<Row|null>(null),config=ref<Row>({providers:[]}),provider=ref(''),model=ref(''),input=ref(''),files=ref<Row[]>([]),sending=ref(false),contextBusy=ref(false),streamText=ref(''),streamSteps=ref<string[]>([]),runId=ref(''),pendingMessage=ref<{fingerprint:string;requestId:string}|null>(null),project=ref(store.taskDefaults.project_id),customer=ref<string|null>(store.taskDefaults.customer_id),team=ref(store.teamId||store.teams[0]?.id||''),editDraft=ref<Row|null>(null),draftBusy=ref(false),selectedDrafts=ref<string[]>([]),errorText=ref(''),sensitiveUpload=ref(false),fileInput=ref<HTMLInputElement>(),messagesEnd=ref<HTMLElement>()
const {keyword:conversationKeyword,filteredRows:filteredConversations}=useKeywordFilter(conversations,row=>[row.title,row.updated_at,row.created_at])
let controller:AbortController|undefined
const providers=computed(()=>availableModelProviders(config.value))
const modelOptions=computed<string[]>(()=>providers.value.find(p=>p.name===provider.value)?.models||[])
const modelReady=computed(()=>!!model.value&&modelOptions.value.includes(model.value))
const drafts=computed(()=>(current.value?.drafts||[]).filter((draft:Row)=>draft.staged||draft.status==='draft')),messages=computed(()=>(current.value?.messages||[]).filter((message:Row)=>{
  if(sending.value&&message.id===current.value?.runs?.find((r:Row)=>r.id===runId.value)?.output_message_id)return false
  return message.role!=='assistant'||Boolean((message.content||message.text||'').trim()||message.file_ids?.length)
})),lastRun=computed(()=>current.value?.runs?.find((r:Row)=>r.id===runId.value))
const selectedProposals=computed(()=>drafts.value.filter((draft:Row)=>draft.staged&&selectedDrafts.value.includes(draft.id))),selectedTasks=computed(()=>drafts.value.filter((draft:Row)=>!draft.staged&&selectedDrafts.value.includes(draft.id)))
async function loadList(){conversations.value=await api('/conversations')}
async function select(id:string){if(contextBusy.value)return;attachmentPreview.value=null;controller?.abort();sending.value=false;streamText.value='';streamSteps.value=[];errorText.value='';try{current.value=await api('/conversations/'+id);project.value=current.value?.project_id||project.value;team.value=current.value?.owner_team_id||team.value;customer.value=current.value?.customer_id||null;selectedDrafts.value=[];const latest=(current.value?.runs||[]).at(-1);provider.value=latest?.provider||current.value?.provider||config.value.default_provider;model.value=latest?.model||current.value?.model||config.value.default_model;runId.value=latest?.id||'';if(latest?.status==='error')errorText.value=latest.error||t('上次生成失败，可重试并保留已有草稿');const activeRun=current.value?.runs?.find((r:Row)=>['running','pending'].includes(r.status));if(activeRun){runId.value=activeRun.id;resumeStream(activeRun.id)}}catch(e){ElMessage.error((e as Error).message)}}
function newConversation(){if(contextBusy.value)return;attachmentPreview.value=null;controller?.abort();current.value=null;project.value=store.taskDefaults.project_id;customer.value=store.taskDefaults.customer_id;team.value=store.teamId||store.teams[0]?.id||'';input.value='';streamText.value='';errorText.value='';files.value=[];selectedDrafts.value=[];sending.value=false;runId.value=''}
async function changeCustomer(){
 if(!current.value)return
 if(contextBusy.value||sending.value){customer.value=current.value.customer_id||null;return}
 const id=current.value.id,previous=current.value.customer_id||null,selected=customer.value||null
 if(selected===previous)return
 contextBusy.value=true;let persisted=false
 try{const result=await api('/conversations/'+id+'/context','PATCH',{customer_id:selected});persisted=true;if(current.value?.id===id)current.value.customer_id=selected;const refreshed=await api('/conversations/'+id);if(current.value?.id===id){current.value=refreshed;customer.value=refreshed.customer_id||null;ElMessage.success(t('客户已同步，更新 {v0} 条草稿{v1}',{v0:result.updated_drafts||0,v1:result.skipped_drafts?t('；{count} 条人工锁定或非草稿任务保持原样',{count:result.skipped_drafts}):''}))}}catch(error){customer.value=persisted?selected:previous;ElMessage.error((persisted?t('客户已保存，草稿列表刷新失败：'):'')+(error as Error).message)}finally{contextBusy.value=false}
}
async function ensureConversation(){if(!current.value){if(!project.value||!team.value)throw new Error(t('请先选择项目和主责团队'));current.value=await api('/conversations','POST',{title:input.value.slice(0,40)||t('新的任务讨论'),project_id:project.value,customer_id:customer.value||null,owner_team_id:team.value,provider:provider.value||undefined,model:model.value||undefined});await loadList()}return current.value!}
function scroll(){setTimeout(()=>messagesEnd.value?.scrollIntoView({behavior:'smooth',block:'end'}),50)}
async function resumeStream(id:string){if(!current.value)return;const conversationId=current.value.id;controller=new AbortController();sending.value=true;try{await stream(`/conversations/${conversationId}/runs/${id}/events`,event=>{if(event.event==='text_delta'){streamText.value+=event.data.text||event.data.delta||'';scroll()}else if(event.event==='tool_start'){streamSteps.value.push(event.data.name||event.data.tool||t('正在分析材料'))}else if(event.event==='draft_preview'){if(current.value)current.value.drafts=event.data.drafts||[];scroll()}else if(event.event==='error'){errorText.value=event.data.message||event.data.error||t('模型调用失败，已有草稿和对话已保留')}else if(event.event==='stopped'){streamSteps.value.push(t('已停止生成，部分输出已保留'))}},controller.signal)}catch(e){if((e as Error).name!=='AbortError')errorText.value=(e as Error).message}finally{sending.value=false;if(current.value?.id===conversationId){try{current.value=await api('/conversations/'+conversationId);await loadList();if(current.value?.messages?.length)streamText.value=''}catch{}}scroll()}}
const recorder=ref<InstanceType<typeof PersonalTaskEntry>>()
const completionText=computed(()=>completionIntent(input.value))
const canRecord=computed(()=>canCreateTasks(store.user,store.projects)&&store.user?.role!=='viewer'&&
 !store.user?.delegated_by&&store.projectOptions.some(p=>!p.status||p.status==='active'))
let previewed=''
function previewRecord(){
 if(sending.value||contextBusy.value)return
 if(!canRecord.value){errorText.value=t('当前账号没有可补录的项目');return}
 if(files.value.length){errorText.value=t('补录不包含聊天附件，请移除附件或在原任务提交');return}
 errorText.value=''
 previewed=input.value
 recorder.value?.openForm(completionText.value??input.value.trim(),compact.value?undefined:{
  projectId:project.value,teamId:team.value,customerId:customer.value
 })
}
function recordSaved(){
 if(input.value===previewed)input.value=''
 previewed=''
}
async function send(){
 if(!input.value.trim()||sending.value||contextBusy.value)return
 if(completionText.value!==undefined){previewRecord();return}
 if(!modelReady.value)return
 errorText.value='';streamText.value='';streamSteps.value=[];sending.value=true;try{const conv=await ensureConversation();const content=input.value;const body={content,file_ids:files.value.map(f=>f.id),provider:provider.value||undefined,model:model.value||undefined};const fingerprint=JSON.stringify([conv.id,body]);if(pendingMessage.value?.fingerprint!==fingerprint)pendingMessage.value={fingerprint,requestId:newRequestId()};const response=await api(`/conversations/${conv.id}/messages`,'POST',{...body,request_id:pendingMessage.value!.requestId});pendingMessage.value=null;input.value='';files.value=[];current.value=await api('/conversations/'+conv.id);runId.value=response.run_id||response.id;await resumeStream(runId.value)}catch(e){errorText.value=(e as Error).message;sending.value=false}}
async function stop(){if(!current.value||!runId.value)return;try{await api(`/conversations/${current.value.id}/runs/${runId.value}/stop`,'POST');controller?.abort();sending.value=false;current.value=await api('/conversations/'+current.value.id);for(let i=0;i<10&&['pending','running'].includes(lastRun.value?.status);i++){await new Promise(resolve=>setTimeout(resolve,250));if(current.value)current.value=await api('/conversations/'+current.value.id)}}catch(e){ElMessage.error((e as Error).message)}}
async function retry(){
 if(!current.value||!runId.value||sending.value||contextBusy.value)return
 if(!modelReady.value){ElMessage.warning(t('选择模型'));return}
 const id=current.value.id
 contextBusy.value=true
 try{
   const result=await api(`/conversations/${id}/runs/${runId.value}/retry`,'POST',{provider:provider.value,model:model.value})
   streamText.value='';streamSteps.value=[];errorText.value='';runId.value=result.run_id||result.id
 }catch(e){ElMessage.error((e as Error).message);return}
 finally{contextBusy.value=false}
 await resumeStream(runId.value)
}
async function upload(event:Event){const element=event.target as HTMLInputElement,file=element.files?.[0];if(!file)return;const data=new FormData();data.append('file',file);data.append('kind','source');data.append('shared','false');data.append('sensitive',String(sensitiveUpload.value));try{files.value.push(await api('/files','POST',data));ElMessage.success(t('材料已上传，原文按权限保护'))}catch(e){ElMessage.error((e as Error).message)}finally{element.value=''}}
async function saveDraft(data:Row){if(!editDraft.value)return;draftBusy.value=true;try{const patch=editableTaskPatch(editDraft.value,data);if(!Object.keys(patch).length){editDraft.value=null;ElMessage.info(t('没有需要保存的修改'));return}if(editDraft.value.staged)await api('/drafts/'+(editDraft.value.draft_id||editDraft.value.id),'PATCH',{expected_version:editDraft.value.version,patch});else{let version=editDraft.value.version;if(Object.hasOwn(patch,'execution_mode')){const changed=await api('/tasks/'+editDraft.value.id+'/set_execution_mode','POST',{execution_mode:patch.execution_mode,expected_version:version});version=changed.version;delete patch.execution_mode}if(Object.keys(patch).length)await api('/tasks/'+editDraft.value.id,'PATCH',{...patch,expected_version:version})}editDraft.value=null;if(current.value)current.value=await api('/conversations/'+current.value.id);ElMessage.success(t('人工修改已保存，后续生成将保留这些字段'))}catch(e){ElMessage.error((e as Error).message)}finally{draftBusy.value=false}}
async function confirmDrafts(){if(draftBusy.value||contextBusy.value||!selectedProposals.value.length||selectedTasks.value.length)return;draftBusy.value=true;try{const proposals=selectedProposals.value;const result=await api('/drafts/confirm','POST',{draft_ids:proposals.map((draft:Row)=>draft.draft_id||draft.id),versions:Object.fromEntries(proposals.map((draft:Row)=>[draft.draft_id||draft.id,draft.version]))});const results=Array.isArray(result)?result:result.results||[];for(const row of results)if(row.task&&!row.already_confirmed&&row.ok!==false)store.rememberTask(row.task);const failed=results.filter((row:Row)=>row.ok===false);if(failed.length)ElMessage.warning(failed.map((row:Row)=>row.message||row.code).join('；'));else ElMessage.success(t('已确认创建任务草稿，尚未发布'));if(current.value)current.value=await api('/conversations/'+current.value.id);selectedDrafts.value=[]}catch(error){ElMessage.error((error as Error).message)}finally{draftBusy.value=false}}
const selectedBlocked=computed(()=>selectedTasks.value.some(blockedDraft))
async function publishDrafts(){
 if(selectedBlocked.value)return
 if(selectedProposals.value.length){ElMessage.warning(t('请先确认创建任务，再核对是否发布'));return}
 if(draftBusy.value||contextBusy.value||!selectedTasks.value.length)return
 draftBusy.value=true
 try{
  const result=await api('/drafts/publish','POST',{task_ids:selectedTasks.value.map((d:Row)=>d.id),versions:Object.fromEntries(selectedTasks.value.map((d:Row)=>[d.id,d.version]))})
  const items:Row[]=Array.isArray(result)?result:result.results||[]
  const failed=items.filter(r=>!r.ok)
  const existing=items.filter(r=>r.ok&&r.already_published).length
  const counts=t('本次发布 {published} 条，已发布 {existing} 条，未发布 {failed} 条',{published:items.length-failed.length-existing,existing,failed:failed.length})
  if(failed.length)ElMessage.warning([counts,...new Set(failed.map(r=>t(r.message||r.code)))].join('。'))
  else ElMessage.success(existing?counts:t('选中草稿已发布'))
  if(current.value)current.value=await api('/conversations/'+current.value.id)
  selectedDrafts.value=[]
 }catch(e){ElMessage.error((e as Error).message)}finally{draftBusy.value=false}
}
const loaded=ref(false)
const noModel=computed(()=>loaded.value&&!providers.value.length)
const compact=computed(()=>noModel.value&&!current.value&&!conversations.value.length&&!input.value&&!files.value.length)
async function loadModels(){
 config.value=await api('/model-config')
 if(current.value)return
 provider.value=config.value.default_provider||'openai'
 model.value=modelOptions.value.includes(config.value.default_model)?config.value.default_model:modelOptions.value[0]||''
}
onMounted(async()=>{
 try{await loadList();await loadModels()}
 catch(e){ElMessage.error((e as Error).message)}
 finally{loaded.value=true}
})
watch(()=>props.active,async active=>{
 if(!active||!noModel.value)return
 try{await loadModels()}catch(e){ElMessage.error((e as Error).message)}
})
onUnmounted(()=>controller?.abort())
</script>
<template><div class="assistant-workspace" :class="{'assistant-unavailable':compact}"><aside v-if="conversations.length||current" class="conversation-sidebar"><el-button :icon="Plus" type="primary" plain :disabled="contextBusy" @click="newConversation">{{ t('新建会话') }}</el-button><div class="conversation-caption">{{ t('历史会话 · 仅本人可见') }}</div><el-input v-model="conversationKeyword" clearable :placeholder="t('搜索会话')" :aria-label="t('搜索本人会话')" size="small"/><button v-for="conv in filteredConversations" :key="conv.id" class="conversation-item" :class="{active:current?.id===conv.id}" @click="select(conv.id)"><el-icon><ChatDotRound/></el-icon><div><b>{{conv.title||t('任务讨论')}}</b><span>{{fmtDate(conv.updated_at||conv.created_at)}}</span></div></button><el-empty v-if="!filteredConversations.length" :description="t('暂无匹配记录')" :image-size="45"/></aside><div class="chat-panel">
 <div v-if="providers.length||current" class="chat-topbar">
  <b v-if="current">{{current.title||t('任务讨论')}}</b>
  <div v-if="providers.length" class="model-switch"><el-select filterable v-model="provider" :aria-label="t('模型供应商')" :placeholder="t('模型供应商')" :disabled="sending||contextBusy" style="width:125px" @change="model=modelOptions[0]||''"><el-option v-for="p in providers" :key="p.name" :label="p.name==='openai'?'OpenAI':'Anthropic'" :value="p.name"/></el-select><el-select filterable v-model="model" :aria-label="t('选择模型')" :disabled="sending||contextBusy" :placeholder="t('选择模型')" style="width:165px"><el-option v-for="m in modelOptions" :key="m" :label="m" :value="m"/></el-select></div></div><div class="chat-messages">
  <div v-if="!providers.length" class="model-note" role="status">
   <template v-if="store.user?.role==='admin'">
    <el-button text type="primary" @click="$emit('configure')">{{t('配置模型')}}</el-button>
   </template>
   <span v-else>{{t('暂无可用模型，请联系管理员配置。')}}</span>
   <el-button v-if="canCreateTasks(store.user,store.projects)" type="primary" @click="$emit('create')">{{t('手工新建任务')}}</el-button>
   <el-button v-if="canRecord" @click="previewRecord">{{t('补录已完成')}}</el-button>
  </div>
  <div v-else-if="!messages.length&&!sending" class="prompt-actions">
   <button type="button" @click="input=t('请根据附件提取需求和验收线索，先列出出处与待确认问题，再拆分为任务草稿。')">{{t('从需求材料起草')}}</button>
   <button type="button" @click="input=t('请帮我整理以下缺陷，补齐复现步骤、影响范围和验证方式：')">{{t('整理缺陷与开发计划')}}</button>
   <button v-if="canRecord" type="button" @click="previewRecord">{{t('补录已完成')}}</button>
  </div>
 <article v-for="message in messages" :key="message.id" class="chat-message" :class="message.role"><div class="message-avatar"><template v-if="message.role==='user'">{{store.user?.name?.slice(0,1)}}</template><el-icon v-else><ChatDotRound/></el-icon></div><div class="message-content"><div class="message-label">{{message.role==='user'?t('你'):t('任务助手')}} <span>{{message.model||''}}</span></div><div class="preserve-text">{{message.content||message.text}}</div><div v-if="message.file_ids?.length" class="message-files"><el-button v-for="id in message.file_ids" :key="id" size="small" @click="attachmentPreview={id,filename:t('附件在线预览')}">{{ t('在线查看附件') }} {{id.slice(0,8)}}</el-button></div></div></article><article v-if="streamText||sending" class="chat-message assistant"><div class="message-avatar"><el-icon><ChatDotRound/></el-icon></div><div class="message-content"><div class="message-label">{{ t('任务助手') }} <span v-if="sending" class="generating-dot">{{ t('正在生成') }}</span></div><div v-for="(step,index) in streamSteps" :key="index" class="tool-step">✓ {{step}}</div><div class="preserve-text">{{streamText||t('正在分析上下文…')}}</div></div></article><el-alert v-if="errorText" :title="errorText.includes('模型服务返回 HTTP 403') ? t('模型访问被拒绝，请切换模型后重试')+' ('+(lastRun?.model||model)+', HTTP 403)' : errorText"  type="error" :closable="false" show-icon><template #default>{{ t('会话与已有草稿已保留。') }}<el-button v-if="runId" :disabled="contextBusy||sending" text type="primary" @click="retry">{{ t('重试生成') }}</el-button></template></el-alert><div ref="messagesEnd"></div></div><div v-if="drafts.length" class="draft-strip"><div class="section-toolbar"><div><b>{{ t('任务建议') }} <el-tag size="small">{{drafts.length}}</el-tag></b><p class="muted small">{{ t('仅显示待确认建议和待发布草稿；发布后可在任务中心继续跟进。') }}</p></div><div class="inline-controls"><el-button v-if="canCreateTasks(store.user,store.projects)&&drafts.some((draft:Row)=>draft.staged)" type="primary" :disabled="!selectedProposals.length||!!selectedTasks.length||contextBusy" :loading="draftBusy" @click="confirmDrafts">{{ t('确认创建任务') }} {{selectedProposals.length||''}}</el-button><el-button v-if="canCreateTasks(store.user,store.projects)&&drafts.some((draft:Row)=>!draft.staged)" type="primary" :disabled="!selectedTasks.length||!!selectedProposals.length||selectedBlocked" :loading="draftBusy" @click="publishDrafts">{{ t('发布已创建草稿') }} {{selectedTasks.length||''}}</el-button></div></div><el-checkbox-group v-model="selectedDrafts"><div v-for="draft in drafts" :key="draft.id" class="draft-card"><el-checkbox :value="draft.id" :disabled="draftBusy||contextBusy||(!draft.staged&&draft.status!=='draft')"><b>{{draft.title}}</b></el-checkbox><p v-if="pausedDraft(draft)" class="small muted">{{t('项目已暂停，可保留草稿，恢复后再核对发布')}}</p><p v-else-if="draft.assignment_blocked" class="small muted">{{t('发布前请指定可办理的主执行人')}}</p><el-tag size="small" effect="plain">{{draft.staged?t('待确认 · 未创建任务'):types[draft.type]||draft.type}}</el-tag><span class="draft-metadata">{{ t('客户：') }}{{draft.customer_id?(draft.customer_name||nameOf(store.customers,draft.customer_id)):t('未指定客户')}} {{ t('· 负责人：') }}{{(draft.owner_names||draft.owner_ids?.map((id:string)=>nameOf(store.users,id))||[]).join('、')||t('未设置')}} {{ t('· 执行人：') }}{{[...new Set([draft.assignee_id,...(draft.collaborator_ids||[])].filter(Boolean))].map(id=>nameOf(store.users,id)).join('、')||t('未分配')}} {{ t('· 截止：') }}{{draft.due_date||t('未设置')}}</span><el-button text type="primary" @click="editDraft=draft">{{ t('查看与修改') }}</el-button><div v-if="draft.locked_fields?.length" class="small muted">{{ t('已保护人工字段：') }}{{draft.locked_fields.join('、')}}</div></div></el-checkbox-group></div><div v-if="!compact" class="chat-composer"><div class="composer-surface"><div class="composer-context"><el-select filterable v-model="project" size="small" :aria-label="t('会话所属项目')" :placeholder="t('任务项目')" :disabled="!!current" style="width:170px"><el-option v-for="p in store.projectOptions" :key="p.id" :label="p.name" :value="p.id"/></el-select><el-select filterable clearable v-model="customer" size="small" :aria-label="t('会话所属客户')" :placeholder="t('未指定客户')" :disabled="sending||contextBusy" @change="changeCustomer" style="width:180px"><el-option v-for="c in store.customerOptions" :key="c.id" :label="c.name" :value="c.id"/></el-select><el-select filterable v-model="team" size="small" :aria-label="t('会话主责团队')" :placeholder="t('主责团队')" :disabled="!!current" style="width:155px"><el-option v-for="t in store.teams" :key="t.id" :label="t.name" :value="t.id"/></el-select><el-tag v-for="(f,index) in files" :key="f.id" closable size="small" @close="files.splice(index,1)">{{f.filename}}{{f.sensitive?t(' · 敏感'):''}}</el-tag></div><el-input v-model="input" type="textarea" :autosize="{minRows:2,maxRows:6}" resize="none" :aria-label="t('发送给任务助手的消息')" :placeholder="t('输入问题或粘贴材料')" @keydown.ctrl.enter.prevent="send"/><div class="composer-bottom"><div><el-button text :icon="Upload" :disabled="!providers.length" @click="fileInput?.click()">{{ t('添加材料') }}</el-button><input ref="fileInput" type="file" accept=".docx,.pdf,.txt,.md" hidden @change="upload"/><el-checkbox v-if="providers.length" v-model="sensitiveUpload" size="small">{{ t('材料含敏感数据') }}</el-checkbox><span v-if="modelReady" class="muted small">{{ t('Ctrl + Enter 发送') }}</span></div><el-button v-if="sending" :icon="VideoPause" @click="stop">{{ t('停止生成') }}</el-button><div v-else class="inline-controls"><el-button v-if="!errorText&&runId&&['error','stopped'].includes(lastRun?.status)" :disabled="contextBusy" :icon="Refresh" @click="retry">{{ t('重试生成') }}</el-button><el-button v-if="completionText!==undefined" type="primary" :disabled="contextBusy" @click="send">{{t('预览补录')}}</el-button><el-button v-else type="primary" :icon="Promotion" :disabled="!modelReady||!input.trim()||contextBusy" @click="send">{{ t('发送') }}</el-button></div></div></div></div></div></div><el-dialog :model-value="!!editDraft" :title="editDraft?.staged?t('编辑待确认建议'):t('编辑任务草稿')" width="760px" :close-on-click-modal="false" destroy-on-close @close="editDraft=null"><TaskForm v-if="editDraft" :initial="editDraft" :busy="draftBusy" @save="saveDraft" @cancel="editDraft=null"/></el-dialog><PersonalTaskEntry ref="recorder" hidden-trigger @saved="recordSaved" @open="id=>$emit('openTask',id)"/><FilePreview :file="attachmentPreview" @close="attachmentPreview=null"/></template>

<style scoped>
.assistant-workspace {
  min-height: 0;
  height: 100%;
  border-color: var(--line-color);
  color: var(--text-primary,#223d35);
}
.conversation-sidebar { width: 204px; padding: 16px 12px; background: #f7faf8; border-color: #e7eaf1; }
.conversation-sidebar > .el-button { height: 36px; background: var(--el-color-primary); color: #fff; border-color: var(--el-color-primary); border-radius: 8px; }
.conversation-caption { font-size: 12px; color: var(--text-muted); padding: 24px 4px 12px; letter-spacing: 0; }
.conversation-item { color: #8290aa; padding: 12px 9px; border-radius: 8px; }
.conversation-item:hover { background: #edf4ef; }
.conversation-item.active { background: #e7f3ed; color: var(--el-color-primary); }
.conversation-item b { color: #324e45; font-size: 13px; max-width: 148px; }
.conversation-item.active b { color: var(--el-color-primary); }
.conversation-item span { color: #9299a9; font-size: 11px; }
.conversation-item:focus-visible, .prompt-actions button:focus-visible { outline: 2px solid var(--el-color-primary); outline-offset: -2px; }
.chat-panel { min-height: 0; overflow: hidden; background: #fff; }
.chat-topbar { flex-shrink: 0; padding: 16px 24px; border-color: #eceef3; }
.chat-topbar .inline-controls { min-width: 0; }
.chat-topbar b { color: var(--text-primary,#223d35); font-size: 14px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 300px; }
.model-switch :deep(.el-select__placeholder) { font-size: 12px; }
.chat-messages { min-height: 100px; max-height: none; padding: 28px max(24px, calc((100% - 860px) / 2)); overscroll-behavior: contain; }
.chat-message { gap: 10px; margin-bottom: 28px; align-items: flex-start; }
.message-avatar { width: 28px; height: 28px; margin-top: 2px; }
.message-content { flex: 0 1 auto; max-width: calc(100% - 38px); padding: 14px 16px; border: 1px solid var(--line-color); border-radius: 4px 14px 14px; font-size: 14px; color: #424c64; background: #fff; }
.chat-message.assistant .message-content { flex: 1; }
.message-label { color: #727c90; font-size: 11px; font-weight: 500; margin-bottom: 10px; }
.message-label > span { color: #9299a9; font-size: 11px; overflow-wrap: anywhere; }
.preserve-text { line-height: 1.85; }
.chat-message.user { justify-content: flex-end; padding-left: 38px; }
.chat-message.user .message-avatar, .chat-message.user .message-label { display: none; }
.chat-message.user .message-content { max-width: 85%; background: var(--el-color-primary); border-color: var(--el-color-primary); color: #fff; border-radius: 14px 14px 4px; padding: 12px 16px; }
.tool-step { color: #737f95; background: #f5f7fb; font-size: 12px; }
.generating-dot:before { background: var(--el-color-primary); }
.message-avatar { background: var(--el-color-primary); color: #fff; border-radius: 50%; }
.prompt-actions, .model-note { display:flex; align-items:center; flex-wrap:wrap; gap:8px 12px; color:var(--text-muted); font-size:13px; }
.assistant-unavailable .chat-messages {flex:auto;min-height:0;padding:12px 20px 20px}
.assistant-unavailable .model-note {line-height:1.6;justify-content:space-between;gap:12px}
.prompt-actions button { font:inherit; background:#fff; border:1px solid var(--line-color); color:var(--el-color-primary); cursor:pointer; border-radius:5px; padding:7px 10px; }
.prompt-actions button:hover {background:#eff6f1}
.chat-composer { flex-shrink: 0; padding: 8px max(24px, calc((100% - 860px) / 2)) 20px; border-top: 0; background: #fff; }
.composer-context { gap: 8px; margin: 8px 0 0; padding-bottom: 8px; border-bottom: 1px solid #f0f2f6; }
.composer-context > .el-select { flex: 1 1 140px; min-width: 0; max-width: 220px; }
.composer-context :deep(.el-select__wrapper) { background: #f7faf8; box-shadow: none !important; }
.composer-context :deep(.el-select__placeholder) { font-size: 12px; }
.composer-surface { padding: 4px 12px 10px; border: 1px solid var(--line-color); border-radius: 7px; box-shadow: 0 3px 12px #2538580d; transition: border-color .2s, box-shadow .2s; }
.composer-surface:focus-within { border-color: #70a798; box-shadow: 0 0 0 3px #246c590a; }
.chat-composer :deep(.el-textarea__inner) { min-height: 70px !important; box-shadow: none; background: transparent; padding: 10px 0; color: var(--text-primary,#223d35); font-size: 14px; line-height: 1.7; border-radius: 0; }
.chat-composer :deep(.el-textarea__inner::placeholder) { color: #a1a8b7; }
.composer-bottom { gap: 12px; padding-top: 6px; }
.composer-bottom > div { gap: 10px; flex-wrap: wrap; }
.composer-bottom .small { color: #9299a9; font-size: 11px; }
.composer-bottom :deep(.el-checkbox__label) { color: var(--text-muted); font-size: 11px; }
.composer-bottom :deep(.el-button) { border-radius: 5px; }
.composer-bottom :deep(.el-button--primary) { min-width: 76px; }
.composer-bottom :deep(.el-button--primary.is-disabled) { background: #c7cbd4; border-color: #c7cbd4; }
.draft-strip { flex-shrink: 0; background: #f7faf8; border-color: var(--line-color); }
.draft-strip .section-toolbar b { color: #324e45; font-size: 13px; }
.draft-card { border-color: var(--line-color); flex-wrap: wrap; }
.draft-card > .draft-metadata { flex: 1 1 100%; font-size: 12px; color: #727c90; line-height: 1.6; overflow-wrap: anywhere; }
@media (max-width: 1100px) {
  .chat-topbar { align-items: flex-start; flex-wrap: wrap; gap: 12px; }
  .model-switch { flex-direction: row; flex-wrap: wrap; }
  .chat-topbar b { max-width: 240px; }
  .composer-bottom .small { display: none; }
}
@media (max-width: 640px) {
  .assistant-workspace { display: flex; flex-direction: column; }
  .conversation-sidebar { width: 100%; flex-shrink: 0; padding: 10px 12px; max-height: 132px; border-bottom-color: var(--line-color); }
  .conversation-sidebar > :deep(.el-input) { width: calc(100% - 128px); margin-left: 10px; }
  .conversation-sidebar > .el-button { width: 112px; }
  .conversation-item { max-width: 148px; padding: 8px; margin-top: 6px; }
  .chat-topbar { padding: 12px; gap: 10px; }
  .chat-topbar b { max-width: 200px; }
  .model-switch { width: 100%; }
  .model-switch > .el-select { flex: 1; width: 0 !important; }
  .chat-messages { padding: 18px 12px; }
  .message-content { padding: 12px; font-size: 13px; }
  .chat-message.user { padding-left: 0; }
  .chat-message.user .message-content { max-width: 90%; }
  .chat-composer { padding: 6px 12px 12px; }
  .composer-context { gap: 6px; margin-inline: 0; }
  .composer-context > .el-select { flex: 1 1 85px; width: 0 !important; }
  .composer-surface { padding-inline: 10px; border-radius: 12px; }
  .composer-bottom { align-items: flex-end; gap: 6px; }
  .composer-bottom > div { gap: 4px; }
  .composer-bottom :deep(.el-button) { padding-inline: 10px; font-size: 12px; }
  .draft-strip { max-height: 160px; padding-inline: 12px; }
}
</style>
