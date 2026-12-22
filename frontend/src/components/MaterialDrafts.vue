<script setup lang="ts">
import {useAssignmentLabel} from '../composables/useAssignmentLabel'
const assignmentLabel=useAssignmentLabel()
import SimilarTaskPreview from "./SimilarTaskPreview.vue"
import {encodeRecording} from '../audio06'
import {fmtDate} from '../domain'
import {computed,ref,watch,onBeforeUnmount} from 'vue'
import {api} from '../api/client'
import {locale} from '../i18n'
import {newRequestId} from '../browserCrypto'
import {types} from '../domain'
import {officeTemplates} from '../officeTemplates'
import {tr,useContent,type Context,type MaterialPolicy as Policy} from '../content06'
import MaterialPolicy from './MaterialPolicy.vue'

const props=defineProps<{ctx:Context,locked?:boolean}>()
const emit=defineEmits<{policyUpdated:[policy:Policy]}>()
const policy=ref<InstanceType<typeof MaterialPolicy>>()
const pending=computed(()=>busy.value||!!policy.value?.busy)
type SourceState={expires_at?:string|null;shared:boolean;own:boolean;can_share:boolean;share_revision?:string|null;policy_revision?:string|null}
const sourceState=ref<SourceState>()
let deadline:ReturnType<typeof setTimeout>|undefined
function clearHistory(){
  clearTimeout(deadline)
  history.value=[]
  sourceState.value=undefined
}
function checkExpiry(id:string,at:string){
  if(id!==batch.value)return
  const remaining=Date.parse(at)-Date.now()
  if(remaining>0){
    deadline=setTimeout(()=>checkExpiry(id,at),Math.min(remaining,2_147_000_000))
    return
  }
  clearHistory()
  batch.value=''
  batches.value=batches.value.filter(b=>b.id!==id)
}
type Candidate={line:number,location:string,original:string,title:string,type:string,after:number[],warnings:string[],selected:boolean,expanded?:boolean,assignee_id?:string,acceptor_id?:string,similar?:{id:string,number:string,title:string}[]}
const {run,call,busy,error}=useContent()
const sourceLabels=computed<Record<string,string>>(()=>({
  minutes:tr('会议纪要','Minutes'),audio:tr('语音转写','Transcript'),screenshot:tr('截图','Screenshot'),
  document:tr('办公文档','Document'),manual:tr('手填','Manual')
}))
const scene=ref('office'), source=ref('minutes'), text=ref(''), file=ref<{id:string,filename:string}>()
const recording=ref<File>()
const picture=computed(()=>file.value&&/\.(png|jpg|jpeg)$/i.test(file.value.filename))
const privateSaved=ref(false), customer=ref<string|null>(null)
let privateKey='', privateText=''
const sheet=ref(1), team=ref(props.ctx.teams[0]?.id||''), rows=ref<Candidate[]>([])
const manual=ref(false), truncated=ref(false), batch=ref(''), history=ref<any[]>([])
const batches=ref([...props.ctx.batches])
const digest=ref<string>()
const savedLines=ref(new Set<string>())
let revision=0
onBeforeUnmount(()=>{revision++;clearTimeout(deadline)})
function resetPreview(){
  revision++
  digest.value=undefined
  initialPreview.value=''
  rows.value=[]
  manual.value=false
  truncated.value=false
  privateSaved.value=false
  error.value=''
}
const selected=computed(()=>rows.value.filter(x=>x.selected))
const template=computed(()=>officeTemplates.find(x=>x.id===scene.value)!)
const input=computed(()=>({project_id:props.ctx.project_id,text:text.value,source:source.value,customer_id:scene.value==='personal'?null:customer.value,
  file_id:file.value?.id,sheet:sheet.value-1,scene:scene.value,scene_version:template.value.version}))
// A successful save leaves the source visible for another extraction.
// Compare against that source, not just whether the textarea is non-empty.
const savedInput=ref(''), savedRecording=ref<File>()
const sourceKey=computed(()=>JSON.stringify(input.value))
const initialPreview=ref('')
const editKey=computed(()=>JSON.stringify([team.value,rows.value.map(row=>
  [row.line,row.title,row.type,row.selected,row.assignee_id,row.acceptor_id,row.after])]))
const dirty=computed(()=>!!policy.value?.dirty||!!(text.value.trim()||recording.value||file.value)&&
  (sourceKey.value!==savedInput.value||recording.value!==savedRecording.value||
   (!!rows.value.length&&editKey.value!==initialPreview.value)))
function markSaved(){
  savedInput.value=sourceKey.value
  savedRecording.value=recording.value
}
function removeHistory(){
  clearHistory()
  batch.value=''
  batches.value=[]
  for(const row of rows.value)row.similar=undefined
}
watch(()=>props.ctx.batches,items=>{removeHistory();batches.value=[...items]})
watch([input,recording],resetPreview,{flush:'sync'})
watch(()=>[props.ctx.actor_id,props.ctx.project_id].join('/'),()=>{
  clearPersonal()
  resetPreview()
  privateText=privateKey=''
  savedInput.value='';savedRecording.value=undefined
  batch.value=''
  history.value=[]
  batches.value=[...props.ctx.batches]
  team.value=props.ctx.teams[0]?.id||''
  customer.value=null
  savedLines.value.clear()
},{flush:'sync'})
function appendTemplate(id:string){
  if(busy.value)return false
  if(id==='personal'&&scene.value!=='personal'&&(file.value||recording.value||text.value.trim())){
    error.value=tr('请先移除附件并清空当前内容，再添加个人清单。','Clear the current text and attachment before adding a private list.')
    return true
  }
  if(id!=='personal'&&scene.value==='personal'&&(file.value||recording.value||text.value.trim())){
    error.value=tr('请先保存或清空个人清单。','Save or clear your private list first.')
    return true
  }
  if(rows.value.length){
    error.value=tr('请先保存或取消当前待办，再添加示例。','Save or cancel the current tasks before adding examples.')
    return true
  }
  error.value=''
  scene.value=id
  text.value=[text.value,...template.value.steps.map(s=>s.name[locale.value])].filter(Boolean).join('\n')
  return true
}
defineExpose({appendTemplate,busy:pending,dirty,removeHistory})
function clearPersonal(){
  recording.value=undefined
  file.value=undefined
  text.value=''
  scene.value='office'
}
function locationLabel(value:string){
  const [source,...parts]=value.split(' · ')
  if(sourceLabels.value[source]){
    const [line,part]=parts
    return [sourceLabels.value[source],line&&tr('第'+line+'行','Line '+line),part&&tr('第'+part+'项','Item '+part)].filter(Boolean).join(' · ')
  }
  if(locale.value!=='en-US')return value
  return value.replace(/^页 (\d+) · /,'Page $1 · ').replace(/^段落 (\d+) · /,'Paragraph $1 · ')
    .replace(/^表格 (\d+) 行 (\d+) · /,'Table $1 row $2 · ')
}
function remove(row:Candidate){
  rows.value=rows.value.filter(r=>r!==row)
  for(const r of rows.value)r.after=r.after.filter(i=>i!==row.line)
}
const missing=computed(()=>[...new Set(selected.value.flatMap(row=>row.after))].filter(i=>!selected.value.some(r=>r.line===i)))
function taskName(line:number,list:Candidate[]=rows.value){
  const item=list.find(r=>r.line===line)
  return item?.title.trim()||tr('待填写标题','Untitled task')
}
function assignments(row:Candidate){
  const member=(id?:string)=>props.ctx.members.find(person=>person.id===id)?.name
  const executor=member(row.assignee_id),reviewer=member(row.acceptor_id)
  return [executor&&tr('执行人 ','Assignee ')+executor,reviewer&&tr('验收人 ','Reviewer ')+reviewer].filter(Boolean).join(' · ')
}
function alreadySaved(row:Candidate){return savedLines.value.has(digest.value+':'+row.line)}
const circular=computed(()=>{
  const pending=new Map(selected.value.map(row=>[row.line,row.after]))
  while(pending.size){
    const ready=[...pending].filter(([,ids])=>ids.every(id=>!pending.has(id)))
    if(!ready.length)return true
    for(const [id] of ready)pending.delete(id)
  }
  return false
})
const canSave=computed(()=>!props.locked&&!!digest.value&&!!selected.value.length&&selected.value.length<=50&&
  selected.value.every(row=>!!row.title.trim()&&!alreadySaved(row))&&
  (scene.value==='personal'||!!team.value&&!missing.value.length&&!circular.value&&
    selected.value.every(row=>!row.assignee_id||row.assignee_id!==row.acceptor_id)))
function savePrivate(){
  if(scene.value!=='personal'||!canSave.value)return
  run(async()=>{
    const current=revision
    const content=selected.value.map(x=>x.title).join('\n')
    if(!content.trim()||content.length>5000)throw new Error(tr('请填写 1 至 5000 字','Enter 1 to 5000 characters'))
    if(privateText!==content){privateKey=newRequestId();privateText=content}
    await api('/today/capture','POST',{text:content,request_id:privateKey})
    if(current!==revision)return
    for(const row of selected.value)savedLines.value.add(digest.value+':'+row.line)
    privateText=''
    markSaved()
    resetPreview()
    privateSaved.value=true
  })
}
function upload(e:Event){
  const el=e.target as HTMLInputElement, f=el.files?.[0]
  el.value=''
  if(!f)return
  recording.value=undefined
  if(f.type.startsWith('audio/')||/\.(wav|ogg|m4a|mp3|webm)$/i.test(f.name)){
    source.value='audio';file.value=undefined;recording.value=f;manual.value=!props.ctx.recognition?.audio;return
  }
  source.value=/\.(png|jpe?g)$/i.test(f.name)?'screenshot':'document'
  sheet.value=1
  run(async()=>{
    file.value=undefined
    const current=revision
    const body=new FormData()
    body.append('file',f);body.append('kind','source');body.append('shared','false')
    const uploaded=await api('/files','POST',body)
    if(current===revision)file.value=uploaded
  })
}
function recognize(){
  run(async()=>{
    const current=revision
    const project_id=props.ctx.project_id
    let result:{text:string}
    if(recording.value){
      const body=new FormData()
      try{body.append('file',await encodeRecording(recording.value),'recording.wav')}
      catch{throw Error(tr('请选择不超过 5 分钟、10 MiB 的可播放音频，或粘贴转写。','Choose playable audio up to 5 minutes and 10 MiB, or paste a transcript.'))}
      if(current!==revision)return
      result=await api('/feature-06/recognize/audio?project_id='+encodeURIComponent(project_id),'POST',body)
    }else if(picture.value){
      result=await call('recognize_screenshot',{project_id,file_id:file.value?.id,customer_id:input.value.customer_id})
    }else return
    if(current!==revision)return
    const merged=[text.value,result.text].filter(Boolean).join('\n')
    if(merged.length>50000)throw Error(tr('合并后超过 5 万字，请先分段。','Combined text exceeds 50,000 characters. Split the input.'))
    text.value=merged
    manual.value=!result.text
  })
}
function extract(){
  run(async()=>{
    if(rows.value.length)return
    const current=revision
    batch.value=''
    history.value=[]
    const data=await call('extract_material',input.value)
    if(current!==revision)return
    digest.value=data.source_digest
    rows.value=data.items.map((x:Candidate)=>({...x,selected:false}))
    const steps=template.value.steps
    const start=rows.value.length-steps.length
    if(start>=0&&steps.every((s,i)=>s.name[locale.value]===rows.value[start+i].original)){
      steps.forEach((s,i)=>{
        rows.value[start+i].after=s.after.map(key=>start+1+steps.findIndex(x=>x.id===key))
      })
    }
    initialPreview.value=editKey.value
    manual.value=data.manual
    truncated.value=data.truncated
  })
}
function checkSimilar(row:Candidate){
  run(async()=>{
    row.similar=undefined
    row.similar=(await call('search_similar_tasks',{project_id:props.ctx.project_id,customer_id:customer.value,query:row.title})).items
  })
}
function save(){
  if(scene.value==='personal'||!canSave.value)return
  run(async()=>{
    const current=revision
    const items=selected.value.map(({line,title,type,after,assignee_id,acceptor_id})=>({
      line,title:title.trim(),type,after:[...after],assignee_id:assignee_id||null,acceptor_id:acceptor_id||null
    }))
    const result=await call('create_material_drafts',{...input.value,source_digest:digest.value,items,owner_team_id:team.value},true)
    if(current!==revision)return
    for(const item of items)savedLines.value.add(digest.value+':'+item.line)
    markSaved()
    resetPreview()
    batch.value=result.batch_id
    batches.value.unshift({id:batch.value,at:new Date().toISOString()})
    await readBatch()
  })
}
async function readBatch(){
  clearHistory()
  const id=batch.value,project=props.ctx.project_id,person=props.ctx.actor_id
  if(!id)return
  const result=await call('batch_details',{project_id:project,batch_id:id})
  if(id!==batch.value||project!==props.ctx.project_id||person!==props.ctx.actor_id)return
  history.value=result.items
  sourceState.value=result
  const row=batches.value.find(b=>b.id===id)
  if(row)Object.assign(row,{own:result.own,shared:result.shared})
  if(result.expires_at)checkExpiry(id,result.expires_at)
}
async function changeSharing(){
  const state=sourceState.value
  if(!state?.can_share||!state.own||!batch.value||pending.value||props.locked)return
  if(!state.shared&&!window.confirm(tr('分享本批次所选行的原文摘录？能查看本批全部任务的项目成员可看到原文，即使你改过任务标题。请先核对下方原文。',
   'Share the selected source lines? Project members who can see all these tasks can read the original text, even if you edited their titles. Check the excerpts below first.')))return
  return run(async()=>{
    const id=batch.value
    clearHistory()
    await call('set_material_sharing',{project_id:props.ctx.project_id,batch_id:id,shared:!state.shared,
      expected_revision:state.share_revision,policy_revision:state.policy_revision},true)
    if(batch.value===id)await readBatch()
  })
}
</script>
<template>
  <fieldset class="material-entry" :disabled="pending||locked||policy?.dirty">
    <legend>{{tr('粘贴会议纪要或聊天记录','Paste meeting notes or a conversation')}}</legend>
    <textarea v-model="text" rows="6" maxlength="50000" :aria-label="tr('原文','Notes')" :placeholder="tr('例如：前端调整导出按钮，后端补充日期筛选，测试确认导出结果。','Example: Frontend updates the Export button, backend adds a date filter, testing verifies the result.')"/>
    <div class="row06 material-actions">
      <button class="primary06" :disabled="!!rows.length||(!file&&!text.trim())" @click="extract">{{tr('整理待办','Find tasks')}}</button>
      <label class="file-picker">
        <input type="file" accept=".docx,.pdf,.xlsx,.txt,.png,.jpg,.jpeg,audio/*" @change="upload">
        <span>{{tr('选择并上传材料','Choose and upload file')}}</span>
      </label>
      <small v-if="busy||!rows.length">{{busy?tr('处理中…','Processing…'):scene==='personal'?tr('仅保存到本人速记。','Save to private notes only.'):tr('先检查清单，再保存草稿。','Review the list before saving drafts.')}}</small>
    </div>
    <div v-if="scene!=='office'" class="row06">
      <span>{{template.name[locale]}}</span>
      <button v-if="scene!=='personal'" @click="scene='office'">{{tr('取消套用','Remove template')}}</button>
      <button v-else @click="clearPersonal">{{tr('清空个人清单','Clear private list')}}</button>
    </div>
    <details>
      <summary>{{scene==='personal'?tr('材料来源','Source'):tr('选择客户或注明材料来源','Customer and source')}}</summary>
      <div class="row06">
        <label v-if="scene!=='personal'">{{tr('客户','Customer')}}<select v-model="customer">
          <option :value="null">{{tr('无客户','Unassigned')}}</option>
          <option v-for="c in ctx.customers" :key="c.id" :value="c.id">{{c.name}}</option>
        </select></label>
        <label>{{tr('来源','Source')}}<select v-model="source">
          <option v-for="(label,key) in sourceLabels" :key="key" :value="key">{{label}}</option>
        </select></label>
      </div>
      <small>{{tr('上传的文件按原权限保存，取消整理不会删除文件。','Uploads retain their permissions. Canceling keeps the file.')}}</small>
    </details>
    <div v-if="recording" class="row06">
      {{recording.name}}
      <button @click="recording=undefined;manual=false">{{tr('移除','Remove')}}</button>
      <button v-if="ctx.recognition?.audio" @click="recognize">{{tr('上传到团队服务器转写','Transcribe on team server')}}</button>
      <small v-if="ctx.recognition?.audio">{{tr('点击后发送音频，最多 5 分钟。请检查转写再整理。','Send up to five minutes of audio. Check the transcript before continuing.')}}</small>
      <small v-else>{{tr('服务器未启用语音识别。音频未上传，请粘贴转写。','Speech recognition is off. Audio stays on your device. Paste a transcript.')}}</small>
    </div>
    <div v-if="file" class="row06">
      {{file.filename}} <button @click="file=undefined">{{tr('移除引用','Detach')}}</button>
      <button v-if="picture&&ctx.recognition?.screenshot" @click="recognize">{{tr('在团队服务器识别截图','Read image on team server')}}</button>
      <small v-else-if="picture">{{tr('服务器未启用图像识别，请补充截图文字。','Image recognition is off. Add the text from your screenshot.')}}</small>
      <label v-if="file.filename.toLowerCase().endsWith('.xlsx')">{{tr('工作表序号','Sheet number')}} <input v-model.number="sheet" type="number" min="1" max="20"></label>
    </div>
    <p v-if="manual&&!recording&&!picture">{{tr('没有可解析文字，请手填或使用原有 Excel 台账导入。','No readable text. Enter it manually or use the existing Excel import.')}}</p>
    <p v-if="truncated">{{tr('仅展示前 100 项，请分批处理。','First 100 items shown. Split longer inputs.')}}</p>
  </fieldset>
  <fieldset v-if="rows.length" :disabled="busy||locked">
    <legend>{{tr('检查待办，勾选要保留的项','Check the tasks you want to keep')}}</legend>
    <p v-if="scene==='personal'">{{tr('选中标题将合并为一条本人私有速记，不创建项目任务。','Selected titles become one private note. No project tasks are created.')}}</p>
    <p v-else>{{tr('可直接修改标题和分工，最多保存 50 条草稿。','Edit titles and assignments. Save up to 50 drafts.')}}</p>
    <div v-for="row in rows" :key="row.line" class="candidate">
      <div class="candidate-line" :class="{personal:scene==='personal'}">
        <label class="pick"><input v-model="row.selected" type="checkbox" :disabled="alreadySaved(row)" :aria-label="tr('选择第 ','Select item ')+row.line+tr(' 项','')"> {{row.line}}</label>
        <input v-model="row.title" @input="row.similar=undefined" maxlength="200" class="draft-title" :aria-label="tr('草稿标题','Draft title')" :placeholder="tr('填写标题','Enter title')">
        <select v-if="scene!=='personal'" v-model="row.type" :aria-label="tr('任务类型','Task type')"><option v-for="(label,k) in types" :key="k" :value="k">{{label}}</option></select>
        <button type="button" class="minor-action" :aria-expanded="!!row.expanded" :aria-controls="'candidate-details-'+row.line" @click="row.expanded=!row.expanded">{{row.expanded?tr('收起','Less'):tr('更多','More')}}</button>
      </div>
      <small v-if="!row.expanded&&scene!=='personal'&&assignments(row)" class="assignments">{{assignments(row)}}</small>
      <small v-if="alreadySaved(row)">{{tr('此项已保存','Already saved')}}</small>
      <p v-if="row.selected&&!row.title.trim()" role="alert">{{tr('请填写标题','Enter a title')}}</p>
      <p v-if="row.warnings.includes('clarification_needed')" role="alert">{{tr('这项内容尚未确定，请核对负责人和要求。','Confirm ownership and requirements before continuing.')}}</p>
      <p v-if="row.warnings.some(w=>w==='untrusted_instruction'||w==='long_line')" role="alert">{{tr('可能含指令或超长文本，请核对原件。','Possible instruction or long text. Check the source.')}}</p>
      <div v-if="row.expanded" :id="'candidate-details-'+row.line" class="more-fields">
        <div v-if="scene!=='personal'" class="people">
          <label>{{tr('执行人','Assignee')}} <select v-model="row.assignee_id">
            <option :value="undefined">{{tr('待定','Unassigned')}}</option>
            <option v-for="m in ctx.members" :key="m.id" :value="m.id" :disabled="m.id===row.acceptor_id">{{assignmentLabel(m)}}</option>
          </select></label>
          <label>{{tr('验收人','Reviewer')}} <select v-model="row.acceptor_id">
            <option :value="undefined">{{tr('待定','Unassigned')}}</option>
            <option v-for="m in ctx.members" :key="m.id" :value="m.id" :disabled="m.id===row.assignee_id">{{assignmentLabel(m)}}</option>
          </select></label>
        </div>
        <div class="row-options">
          <details>
            <summary>{{tr('核对原文','Source text')}} · {{locationLabel(row.location)}}</summary>
            <p class="original">{{row.original}}</p>
          </details>
          <details v-if="scene!=='personal'&&rows.length>1">
            <summary>{{row.after.length?tr('需先完成','After')+' · '+row.after.map(i=>taskName(i)).join(tr('、',', ')):tr('设置先后顺序','Set prerequisites')}}</summary>
            <label v-for="other in rows.filter(x=>x.line!==row.line)" :key="other.line" class="dependency">
              <input v-model="row.after" type="checkbox" :value="other.line"> {{taskName(other.line)}}
            </label>
          </details>
          <button v-if="scene!=='personal'" type="button" class="minor-action" :disabled="!row.title.trim()" @click="checkSimilar(row)">{{tr('查相似任务','Find similar tasks')}}</button>
          <button type="button" class="minor-action" @click="remove(row)">{{tr('移除','Remove')}}</button>
        </div>
        <p v-if="row.similar&&!row.similar.length">{{tr('没有匹配的可见任务','No matching visible tasks')}}</p>
        <SimilarTaskPreview v-for="t in row.similar" :key="t.id" :project="ctx.project_id" :item="t"/>
      </div>
    </div>
    <p v-if="selected.length>50" role="alert">{{tr('一次最多保存 50 项','Save up to 50 items at once')}}</p>
    <p v-if="scene!=='personal'&&missing.length" role="alert">{{tr('请同时勾选依赖的任务，或修改先后顺序','Select the required tasks or edit prerequisites')}} · {{missing.map(i=>taskName(i)).join(tr('、',', '))}}</p>
    <p v-if="scene!=='personal'&&circular" role="alert">{{tr('任务互相等待，请调整先后顺序','Tasks depend on each other. Change the order.')}}</p>
    <div class="row06">
      <label v-if="scene!=='personal'">{{tr('主责团队','Team')}} <select v-model="team"><option v-for="t in ctx.teams" :key="t.id" :value="t.id">{{t.name}}</option></select></label>
      <span>{{tr('已选','Selected')}} {{selected.length}} / {{rows.length}}</span>
      <button v-if="scene==='personal'" class="primary06" :disabled="!canSave" @click="savePrivate">{{tr('保存私有速记','Save private note')}}</button>
      <button v-else class="primary06" :disabled="!canSave" @click="save">{{tr('保存草稿','Save drafts')}}</button>
      <button @click="resetPreview">{{tr('取消','Cancel')}}</button>
    </div>
  </fieldset>
  <MaterialPolicy v-if="ctx.material_policy&&scene!=='personal'&&!rows.length" ref="policy" :policy="ctx.material_policy"
    :manager="ctx.manager" :project="ctx.project_id" @saved="removeHistory();emit('policyUpdated',$event)"/>
  <a v-if="privateSaved" href="/feature-02">{{tr('已保存，查看今日计划','Saved. Open today’s plan')}}</a>
  <p v-if="error"  role="alert">{{error}}</p>
  <label v-if="batches.length">{{tr('查看已保存的原文','Saved excerpts')}}
    <select v-model="batch" :disabled="pending||locked" @change="run(readBatch)">
      <option value="">{{tr('按保存时间选择','Choose a save time')}}</option>
      <option v-for="b in batches" :key="b.id" :value="b.id">{{fmtDate(b.at)}} {{b.own===false?tr('他人分享','Shared with you'):''}}</option>
    </select>
  </label>
  <div class="row06" v-if="sourceState">
    <small>{{sourceState.shared?tr('已分享给能查看整批任务的项目成员','Shared with project members who can see all these tasks'):tr('原文仅自己可见','Private excerpts')}}
     · {{sourceState.expires_at?tr('保留至 ','Kept until ')+fmtDate(sourceState.expires_at):tr('不限期','No expiry')}}</small>
    <button v-if="sourceState.own&&sourceState.can_share" :disabled="pending||locked||policy?.dirty" type="button" @click="changeSharing">
     {{sourceState.shared?tr('停止分享','Stop sharing'):tr('分享这批摘录','Share these excerpts')}}
    </button>
  </div>
  <div v-for="r in history" :key="r.id" class="history-line">
    <a :href="'/tasks/'+encodeURIComponent(r.id)">{{r.number}} · {{r.title}}</a>
    <small v-if="r.after.length">{{tr('需先完成','After')}} · {{r.after.map((i:number)=>taskName(i,history)).join(tr('、',', '))}}</small>
    <details><summary>{{tr('核对原文','Source text')}} · {{locationLabel(r.location)}}</summary><p class="original">{{r.original}}</p></details>
  </div>
</template>

<style scoped>
.material-entry label{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:13px;color:var(--muted);min-width:0;max-width:100%}
.material-entry small{display:block}
summary{cursor:pointer;color:var(--accent);font-size:13px;width:fit-content}
.material-entry details{margin-top:12px}
.material-entry textarea{line-height:1.6}
.material-entry .file-picker{position:relative;cursor:pointer;color:var(--accent)}
.material-entry .file-picker input[type=file]{position:absolute;inset:0;width:100%;height:100%;opacity:0;cursor:pointer;min-height:0;padding:0;border:0;box-sizing:border-box}
.file-picker span{box-sizing:border-box;max-width:100%;white-space:normal;overflow-wrap:anywhere;font-size:14px;border:1px solid var(--line);border-radius:6px;background:#fff;line-height:20px;padding:5px 10px}
.file-picker:hover span{border-color:var(--accent)}
.file-picker:focus-within span{outline:2px solid var(--accent);outline-offset:2px}
.file-picker input:disabled+span{opacity:.55}
.candidate{container-type:inline-size;min-width:0;padding:10px 0;border-bottom:1px solid var(--line)}
.candidate-line{display:grid;grid-template-columns:auto minmax(0,1fr) minmax(98px,auto) auto;align-items:center;gap:10px}
.candidate-line.personal{grid-template-columns:auto minmax(0,1fr) auto}
.candidate .draft-title,.candidate-line select{box-sizing:border-box;min-width:0;width:100%}
.candidate label{display:inline-flex;align-items:center;gap:5px;font-size:13px;color:var(--muted);min-width:0;overflow-wrap:anywhere}
.candidate .pick input,.candidate .dependency input{width:16px;height:16px;cursor:pointer;flex:none}
.candidate .assignments{display:block;margin:6px 0 0 40px;color:var(--muted);overflow-wrap:anywhere}
.more-fields{margin:10px 0 0 40px}
.people,.row-options,.history-line{display:flex;flex-wrap:wrap;gap:6px 18px;align-items:baseline;margin:6px 0}
.row-options details[open],.history-line details[open]{flex-basis:100%}
.candidate .dependency{display:flex;margin:8px 0}
.candidate button.minor-action{border:0;background:transparent;padding:6px;color:var(--accent);font-size:14px;white-space:nowrap}
.candidate .more-fields select{font-size:14px;max-width:170px;min-width:0}
.original{white-space:pre-wrap;overflow-wrap:anywhere}
.history-line{margin:9px 0}
@container (max-width:460px){
  .candidate-line{grid-template-columns:auto minmax(0,1fr) auto;gap:6px}
  .candidate-line select{grid-area:2/2;width:fit-content}
  .candidate-line button{grid-area:1/3}
  .people{display:grid;grid-template-columns:1fr}
  .people label{display:grid;grid-template-columns:auto minmax(0,1fr)}
  .more-fields{margin-left:0}
}
</style>
