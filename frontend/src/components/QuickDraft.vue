<script setup lang="ts">
import {useAssignmentLabel} from '../composables/useAssignmentLabel'
import SimilarTaskPreview from "./SimilarTaskPreview.vue"
import {ref, watch, computed, onBeforeUnmount} from 'vue'
import {api as client} from '../api/client'
import {useWorkspace} from '../stores/workspace'
import {applyTaskTemplate,isManager,priorities,taskFieldDefinitions,types,type Row} from '../domain'
import {newRequestId} from '../browserCrypto'
import {syncDesktopDraft} from '../desktop'
import {draftPreset,projectMatch,tr} from '../personal'
const assignmentLabel=useAssignmentLabel()
const props=defineProps<{source?:Row,purpose?:string}>()
const emit=defineEmits<{saved:[],close:[]}>()
const store=useWorkspace()
const controller=new AbortController()
const draftKey=Symbol('quick-draft')
onBeforeUnmount(()=>{
  controller.abort()
  syncDesktopDraft(draftKey,false)
})
function api(path:string,method='GET',body?:unknown){
  controller.signal.throwIfAborted()
  return client(path,method,body,{signal:controller.signal})
}
function suggestedProject(text:string){
  return projectMatch(store.projects,text,store.projectId||(store.projects.length===1?store.projects[0].id:''))
}
const raw=ref<string>(props.source?.text||''), project=ref(suggestedProject(raw.value))
const selected=ref(false),busy=ref(false),error=ref(''),options=ref<Row>(),preview=ref(false)
const rows=ref<Row[]>([]),created=ref<Row[]>([]),duplicates=ref<Row[]>([])
const initialText=raw.value
const initialRows=ref('[]')
const edited=computed(()=>rows.value.length>0&&JSON.stringify(rows.value)!==initialRows.value)
const dirty=computed(()=>!created.value.length&&(raw.value.trim()!==initialText.trim()||edited.value))
watch(dirty,dirty=>syncDesktopDraft(draftKey,dirty),{flush:'sync'})
defineExpose({dirty,busy})
function close(){
  if(busy.value)return
  if(dirty.value&&!window.confirm(tr('关闭会丢弃未保存的任务内容。确定关闭？','Close and discard unsaved task details?')))return
  emit('close')
}
function back(){
  if(edited.value&&!window.confirm(tr('返回原文会丢弃对草稿的修改。确定返回？','Go back and discard your draft edits?')))return
  rows.value=[]
}
const candidates=ref<Map<Row,Row[]>>(new Map())
// Keep review metadata separate from the fields sent to the draft endpoint.
const hints=ref<{candidates:Record<string,string[]>;similar:Row[];title:string}[]>([])
function choices(index:number,field:string){
  const ids=hints.value[index]?.candidates[field]||[]
  return options.value?.members.filter((member:Row)=>ids.includes(member.id))||[]
}
let previous='',request=''
const lines=computed(()=>props.source?[raw.value]:raw.value.split(/\n---\s*\n/).filter(s=>s.trim()))
watch(raw,value=>{ if(!selected.value)project.value=suggestedProject(value) })
watch(project,()=>{rows.value=[];options.value=undefined;candidates.value.clear();preview.value=false})
async function run(callback:()=>Promise<void>){
  if(busy.value)return
  busy.value=true
  error.value=''
  try {await callback()}catch(e){error.value=(e as Error).message}finally{busy.value=false}
}
function prepare(manual=false){
  run(async()=>{
    options.value=await api('/today/options/'+encodeURIComponent(project.value))
    candidates.value.clear()
    const draftRows=[]
    hints.value=[]
    for(const text of lines.value){
      const candidate=manual?{task:{title:text.slice(0,300),description:text,priority:'normal',project_id:project.value}}
        :await api('/today/suggest','POST',{text,project_id:project.value})
      const row={fields:{},...candidate.task}
      if(!row.type&&!props.source){
        const kind=draftPreset(props.purpose,options.value?.types||[])
        if(kind)row.type=kind
      }
      if(!row.type&&options.value?.types.length===1)row.type=options.value.types[0].id
      if(!row.owner_team_id&&options.value?.teams.length===1)row.owner_team_id=options.value.teams[0].id
      hints.value.push({candidates:candidate.candidates||{},similar:candidate.similar||[],title:row.title})
      draftRows.push(row)
    }
    initialRows.value=JSON.stringify(draftRows)
    rows.value=draftRows
    preview.value=false
  })
}
function template(row:Row,id:string) {
  const selectedTemplate=store.templates.find(t=>t.id===id && t.type===row.type)
  row.template_id=selectedTemplate?.id
  row.template_version=selectedTemplate?.version
  const values=applyTaskTemplate(row.fields,selectedTemplate?.fields||{})
  for(const {key} of taskFieldDefinitions(row.type))if(typeof values[key]==='string')row.fields[key]=values[key]
}
function recommend(row:Row){
  run(async()=>{
    const result:Row[]=await api('/recommendations','POST',{project_id:project.value,owner_team_id:row.owner_team_id,due_date:row.due_date||null})
    candidates.value.set(row,result.filter(r=>options.value?.members.some((m:Row)=>m.id===r.user_id)))
  })
}
const singleDraft=computed(()=>!props.source&&rows.value.length===1&&!hints.value[0]?.similar.length&&
  !Object.values(hints.value[0]?.candidates||{}).some(ids=>ids.length>1))
function review(){
  if(!navigator.onLine||created.value.length)return
  run(async()=>{
    duplicates.value=await api('/today/duplicates','POST',{project_id:project.value,titles:rows.value.map(r=>r.title.trim())})
    if(singleDraft.value&&!duplicates.value.length)await saveDrafts()
    else preview.value=true
  })
}
function submit(){
  if(!preview.value||!navigator.onLine||created.value.length)return
  run(saveDrafts)
}
async function saveDrafts(){
    const tasks=rows.value.map(r=>({...r,due_date:r.due_date||null,assignee_id:r.assignee_id||null,acceptor_id:r.acceptor_id||null}))
    const payload={tasks,note_id:props.source?.id,version:props.source?.version,confirmed:true}
    const fingerprint=JSON.stringify(payload)
    if(previous!==fingerprint){request=newRequestId();previous=fingerprint}
    const response=await api('/today/drafts','POST',{request_id:request,...payload})
    created.value=response.items
    emit('saved')
}
</script>
<template>
<section class="paper">
  <div class="bar"><h3>{{source?tr('转团队草稿','Share as draft'):tr('快速建单','Quick draft')}}</h3>
    <button :disabled="busy" @click="close">{{tr('关闭','Close')}}</button></div>
  <p v-if="error" role="alert">{{error}}</p>
  <template v-if="created.length">
    <p>{{tr('草稿已保存，未发布','Drafts saved, unpublished')}}</p>
    <p class="muted">{{tr('点开下面的任务核对分工，选择「确认发布」后才会进入待办。','Open a task below, check the assignments, then publish it to make it available.')}}</p>
    <router-link v-for="item in created" :key="item.id" :to="'/tasks/'+item.id">{{item.number}} · {{item.title}}</router-link>
  </template>
  <p v-else-if="!store.projects.length&&!rows.length">{{tr('请联系项目负责人加入项目，加入后刷新页面。','Ask a project lead to add you, then refresh the page.')}}</p>
  <fieldset v-else :disabled="busy">
    <p v-if="source">{{tr('请先删去私人内容。下方标题、描述和核对字段将分享给有权查看草稿的成员。','Remove personal details. Authorized readers will see the title, description and confirmed fields.')}}</p>
    <template v-if="!rows.length">
      <p class="muted">{{tr('这里只生成草稿，核对后再发布。给自己安排工作可用「添加待办」。','This saves drafts for later publication. Use Add a task for your own work.')}}</p>
      <textarea v-model="raw" maxlength="10000" rows="4" :placeholder="tr('粘贴对话，多单用单独一行 --- 分隔（最多 20 单）','Paste text. Separate up to 20 tasks with --- on its own line.')"/>
      <label>{{tr('所属项目','Project')}}<select v-model="project" @change="selected=true">
        <option value="">{{tr('选择项目','Choose project')}}</option>
        <option v-for="p in store.projects" :key="p.id" :value="p.id">{{p.name}}{{store.projects.filter((other:Row)=>other.name===p.name).length>1?' · '+p.id:''}}</option>
      </select></label>
      <div class="bar"><button v-for="manual in [false,true]" :key="String(manual)" :disabled="!project||!raw.trim()||!lines.length||lines.length>20" @click="prepare(manual)">
        {{manual?tr('手工填写','Enter manually'):tr('整理成任务','Suggest fields')}}</button></div>
    </template>
    <form v-else-if="options" @submit.prevent="preview?submit():review()">
      <details><summary>{{tr('核对原文','Check original text')}}</summary><p style="white-space:pre-wrap;overflow-wrap:anywhere">{{raw}}</p></details>
      <p>{{store.projects.find(p=>p.id===project)?.name}}</p>
      <fieldset v-for="(row,i) in rows" :key="i" :disabled="preview">
        <legend v-if="rows.length>1">#{{i+1}}</legend>
        <label>{{tr('标题','Title')}} *<input v-model.trim="row.title" required maxlength="300"></label>
        <div v-if="hints[i]?.similar.length&&hints[i].title===row.title" class="suggestions">
          <span>{{tr('相似任务，请先核对','Check similar tasks')}}</span>
          <SimilarTaskPreview v-for="task in hints[i].similar" :key="task.id" :project="project" :item="task"/>
        </div>
        <label>{{tr('描述','Description')}}<textarea v-model="row.description" rows="3"/></label>
        <div class="columns">
          <label>{{tr('类型','Type')}} *<select v-model="row.type" :class="{missing:!row.type}" required @change="row.fields={};template(row,'')"><option v-for="t in options.types" :key="t.id" :value="t.id">{{types[t.id]}}</option></select></label>
          <label>{{tr('优先级','Priority')}}<select v-model="row.priority"><option v-for="(v,k) in priorities" :key="k" :value="k">{{v}}</option></select></label>
          <label>{{tr('团队','Team')}} *<select v-model="row.owner_team_id" :class="{missing:!row.owner_team_id}" @change="candidates.delete(row)" required><option v-for="t in options.teams" :key="t.id" :value="t.id">{{t.name}}</option></select></label>
          <label>{{tr('截止日期','Due date')}}<el-date-picker :calendar-project="project" v-model="row.due_date" @change="candidates.delete(row)" value-format="YYYY-MM-DD" :teleported="false" style="width:100%"/></label>
          <label v-for="field in ['assignee_id','acceptor_id']" :key="field">{{field==='assignee_id'?tr('执行人','Assignee'):tr('验收人','Reviewer')}}
            <small v-if="!row[field]&&choices(i,field).length">{{tr('匹配到多人，请选择','Multiple matches. Choose a person.')}}</small>
            <select v-model="row[field]" ><option value="">—</option>
              <optgroup v-if="choices(i,field).length" :label="tr('与原文匹配','Matches in text')">
                <option v-for="m in choices(i,field)" :key="m.id" :value="m.id">{{assignmentLabel(m,row)}} · {{m.id}}</option>
              </optgroup>
              <option v-for="m in options.members.filter((item:Row)=>!hints[i]?.candidates[field]?.includes(item.id))" :key="m.id" :value="m.id">{{assignmentLabel(m,row)}}{{options.members.some((other:Row)=>other.id!==m.id&&other.name===m.name)?' · '+m.id:''}}</option></select>
          </label>
        </div>
        <template v-if="store.user && isManager(store.user) && !preview">
          <button type="button" @click="recommend(row)">{{tr('推荐执行人','Recommend assignees')}}</button>
          <button v-for="c in candidates.get(row)" :key="c.user_id" type="button" @click="row.assignee_id=c.user_id">{{assignmentLabel({id:c.user_id,name:c.name},row)}}<template v-if="c.date_conflicts"> · {{tr('同日到期','Due same day')}} {{c.date_conflicts}}</template></button>
        </template>
        <label>{{tr('验收标准','Acceptance criteria')}}<textarea v-model="row.acceptance_criteria" /></label>
        <details v-if="row.type" :open="preview&&!!(row.template_id||Object.values(row.fields).some(Boolean))">
         <summary>{{tr('模板与补充材料','Template and supporting details')}}</summary>
         <label v-if="store.templates.some(t=>t.type===row.type)">{{tr('模板','Template')}}<select :value="row.template_id||''" @change="template(row,($event.target as HTMLSelectElement).value)"><option value="">—</option><option v-for="t in store.templates.filter(t=>t.type===row.type)" :key="t.id" :value="t.id">{{t.name}} v{{t.version}}</option></select></label>
        <label v-for="f in taskFieldDefinitions(row.type)" :key="f.key">{{f.label}}<input v-model="row.fields[f.key]"></label>
        </details>
      </fieldset>
      <template v-if="preview">
        <p v-if="duplicates.length||new Set(rows.map(r=>r.title.trim().toLowerCase())).size<rows.length" role="alert">{{tr('存在同名任务，请核对','Duplicate titles. Check before saving.')}} {{duplicates.map(d=>d.number).join(', ')}}</p>
        <button type="button" @click="preview=false">{{tr('返回修改','Edit')}}</button>
      </template>
      <button v-if="!preview" type="button" @click="back">{{tr('返回原文与项目','Back to text and project')}}</button>
      <button class="primary" type="submit">{{preview||singleDraft?tr('确认仅保存草稿','Confirm and save drafts only'):tr('核对草稿','Review drafts')}}</button>
    </form>
  </fieldset>
</section>
</template>
<style scoped>
.suggestions{display:grid;gap:4px;margin:0 0 10px;font-size:13px;color:#667772}
</style>
