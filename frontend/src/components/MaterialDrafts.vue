<script setup lang="ts">
import {fmtDate} from '../domain'
import {computed,ref,watch} from 'vue'
import {api} from '../api/client'
import {locale} from '../i18n'
import {newRequestId} from '../browserCrypto'
import {types} from '../domain'
import {officeTemplates} from '../officeTemplates'
import {tr,useContent,type Context} from '../content06'

const props=defineProps<{ctx:Context}>()
type Candidate={line:number,location:string,original:string,title:string,type:string,after:number[],warnings:string[],selected:boolean,similar?:{id:string,number:string,title:string}[]}
const {run,call,busy,error}=useContent()
const sourceLabels=computed<Record<string,string>>(()=>({
  minutes:tr('会议纪要','Minutes'),audio:tr('语音转写','Transcript'),screenshot:tr('截图','Screenshot'),
  document:tr('办公文档','Document'),manual:tr('手填','Manual')
}))
const scene=ref('office'), source=ref('minutes'), text=ref(''), file=ref<{id:string,filename:string}>()
const privateSaved=ref(false), customer=ref<string|null>(null)
let privateKey='', privateText=''
const sheet=ref(1), team=ref(props.ctx.teams[0]?.id||''), rows=ref<Candidate[]>([])
const manual=ref(false), truncated=ref(false), batch=ref(''), history=ref<any[]>([])
const batches=ref([...props.ctx.batches])
const selected=computed(()=>rows.value.filter(x=>x.selected))
const template=computed(()=>officeTemplates.find(x=>x.id===scene.value)!)
const input=computed(()=>({project_id:props.ctx.project_id,text:text.value,source:source.value,customer_id:scene.value==='personal'?null:customer.value,
  file_id:file.value?.id,sheet:sheet.value-1,scene:scene.value,scene_version:template.value.version}))
watch(input,()=>{rows.value=[];manual.value=false;truncated.value=false;privateSaved.value=false},{flush:'sync'})
function appendTemplate(){
  const steps=template.value.steps
  text.value=[text.value,...steps.map(s=>s.name[locale.value])].filter(Boolean).join('\n')
}
function savePrivate(){
  run(async()=>{
    const content=selected.value.map(x=>x.title).join('\n')
    if(!content.trim()||content.length>5000)throw new Error(tr('请填写 1 至 5000 字','Enter 1 to 5000 characters'))
    if(privateText!==content){privateKey=newRequestId();privateText=content}
    await api('/today/capture','POST',{text:content,request_id:privateKey})
    privateText=''
    rows.value=[]
    privateSaved.value=true
  })
}
function upload(e:Event){
  const el=e.target as HTMLInputElement, f=el.files?.[0]
  el.value=''
  if(!f)return
  if(f.type.startsWith('audio/')){source.value='audio';file.value=undefined;manual.value=true;return}
  run(async()=>{
    file.value=undefined
    const body=new FormData()
    body.append('file',f);body.append('kind','source');body.append('shared','false')
    file.value=await api('/files','POST',body)
  })
}
function extract(){
  run(async()=>{
    rows.value=[]
    const data=await call('extract_material',input.value)
    rows.value=data.items.map((x:Candidate)=>({...x,selected:false}))
    const steps=template.value.steps
    const start=rows.value.length-steps.length
    if(start>=0&&steps.every((s,i)=>s.name[locale.value]===rows.value[start+i].original)){
      steps.forEach((s,i)=>{
        rows.value[start+i].after=s.after.map(key=>start+1+steps.findIndex(x=>x.id===key))
      })
    }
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
  run(async()=>{
    const items=selected.value.map(({line,title,type,after})=>({line,title,type,after}))
    const result=await call('create_material_drafts',{...input.value,items,owner_team_id:team.value},true)
    rows.value=[]
    batch.value=result.batch_id
    batches.value.unshift({id:batch.value,at:new Date().toISOString()})
    await readBatch()
  })
}
async function readBatch(){
  history.value=[]
  if(batch.value)history.value=(await call('batch_details',{project_id:props.ctx.project_id,batch_id:batch.value})).items
}
</script>
<template>
  <fieldset class="material-entry" :disabled="busy">
    <legend>{{tr('准备材料','Prepare materials')}}</legend>
    <div class="row06">
      <label>{{tr('模板','Template')}}<select v-model="scene" :aria-label="tr('模板','Template')">
        <option v-for="t in officeTemplates" :key="t.id" :value="t.id">{{t.name[locale]}} v{{t.version}}</option>
      </select></label>
      <label v-if="scene!=='personal'">{{tr('客户','Customer')}}<select v-model="customer" :aria-label="tr('客户','Customer')">
        <option :value="null">{{tr('无客户','Unassigned')}}</option>
        <option v-for="c in ctx.customers" :key="c.id" :value="c.id">{{c.name}}</option>
      </select></label>
      <button @click="appendTemplate">
        {{tr('追加模板步骤','Append template steps')}}
      </button>
      <label>{{tr('来源','Source')}}<select v-model="source" :aria-label="tr('来源','Source')">
        <option v-for="(label,key) in sourceLabels" :key="key" :value="key">{{label}}</option>
      </select></label>
    </div>
    <small>{{tr('上传后原件按附件权限保存。取消提取不会删除原件。语音请粘贴转写，截图请补充文字。','Uploads retain file permissions. Cancel keeps the file. Paste a transcript or describe a screenshot.')}}</small>
    <div class="row06">
      <label class="file-picker">
        <input type="file" accept=".docx,.pdf,.xlsx,.txt,.png,.jpg,.jpeg,audio/*" @change="upload">
        <span>{{tr('选择并上传材料','Choose and upload file')}}</span>
      </label>
      <small v-if="!file" role="status">{{busy?tr('处理中…','Processing…'):tr('尚未上传文件','No file uploaded')}}</small>
    </div>
    <div v-if="file" class="row06">
      {{file.filename}} <button @click="file=undefined">{{tr('移除引用','Detach')}}</button>
      <label v-if="file.filename.toLowerCase().endsWith('.xlsx')">{{tr('工作表序号','Sheet number')}} <input v-model.number="sheet" type="number" min="1" max="20"></label>
    </div>
    <textarea v-model="text" rows="5" maxlength="50000" :placeholder="tr('每行一项，可补充材料或粘贴纪要','One item per line. Add notes or paste minutes.')"/>
    <button class="primary06" @click="extract">{{tr('提取候选','Extract candidates')}}</button>
    <p v-if="manual">{{tr('没有可解析文字，请手填或使用原有 Excel 台账导入。','No readable text. Enter it manually or use the existing Excel import.')}}</p>
    <p v-if="truncated">{{tr('仅展示前 100 项，请分批处理。','First 100 items shown. Split longer inputs.')}}</p>
  </fieldset>
  <fieldset v-if="rows.length" :disabled="busy">
    <legend>{{tr('逐条确认，最多 50 项','Confirm up to 50 items')}}</legend>
    <p v-if="scene==='personal'">{{tr('选中标题将合并为一条本人私有速记，不创建项目任务。','Selected titles become one private note. No project tasks are created.')}}</p>
    <p v-else>{{tr('负责人待确认。仅建普通项目草稿，不授予 AI 权限。请先删除标题中的敏感内容。','Owners unconfirmed. Project drafts only. No AI authorization. Remove sensitive text from titles.')}}</p>
    <article v-for="row in rows" :key="row.line">
      <label><input v-model="row.selected" type="checkbox"> #{{row.line}} · {{row.location}} · {{row.original}}</label>
      <p v-if="row.warnings.length>1" role="alert">{{tr('可能含指令或超长文本，请核对原件。','Possible instruction or long text. Check the source.')}}</p>
      <div class="row06">
        <input v-model="row.title" @input="row.similar=undefined" maxlength="200" style="flex:1" :aria-label="tr('草稿标题','Draft title')">
        <select v-model="row.type" :aria-label="tr('任务类型','Task type')"><option v-for="(label,k) in types" :key="k" :value="k">{{label}}</option></select>
        <button v-if="scene!=='personal'" :disabled="!row.title.trim()" @click="checkSimilar(row)">{{tr('查相似任务','Find similar tasks')}}</button>
      </div>
      <p v-if="row.similar&&!row.similar.length">{{tr('没有匹配的可见任务','No matching visible tasks')}}</p>
      <p v-for="t in row.similar" :key="t.id"><a :href="'/tasks/'+encodeURIComponent(t.id)">{{t.number}} · {{t.title}}</a></p>
      <details v-if="rows.length>1">
        <summary>{{tr('前置行','Depends on')}} · {{row.after.join(', ')||'—'}}</summary>
        <label v-for="other in rows.filter(x=>x.line!==row.line)" :key="other.line">
          <input v-model="row.after" type="checkbox" :value="other.line"> #{{other.line}}
        </label>
      </details>
    </article>
    <div v-if="scene==='personal'" class="row06">
      <button class="primary06" :disabled="!selected.length||selected.length>50" @click="savePrivate">{{tr('保存私有速记','Save private note')}}</button>
      <button @click="rows=[]">{{tr('取消','Cancel')}}</button>
    </div>
    <div v-else class="row06">
      <select v-model="team"  :aria-label="tr('主责团队','Team')"><option v-for="t in ctx.teams" :key="t.id" :value="t.id">{{t.name}}</option></select>
      <button class="primary06" :disabled="!team||!selected.length||selected.length>50" @click="save">{{tr('创建草稿','Create drafts')}} ({{selected.length}})</button>
      <button @click="rows=[]">{{tr('取消','Cancel')}}</button>
    </div>
  </fieldset>
  <a v-if="privateSaved" href="/feature-02">{{tr('已保存，查看今日计划','Saved. Open today’s plan')}}</a>
  <p v-if="error"  role="alert">{{error}}</p>
  <label v-if="batches.length">{{tr('批次与来源','Batches and sources')}}
    <select v-model="batch" :disabled="busy" @change="run(readBatch)">
      <option value="">—</option><option v-for="b in batches" :key="b.id" :value="b.id">{{fmtDate(b.at)}} · {{b.id.slice(0,8)}}</option>
    </select>
  </label>
  <p v-for="r in history" :key="r.id">#{{r.line}} · {{r.location}} · {{r.original}} → <a :href="'/tasks/'+encodeURIComponent(r.id)">{{r.id}}</a> ({{r.after.join(', ')||'—'}})</p>
</template>

<style scoped>
.material-entry label{display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:13px;color:var(--muted);min-width:0;max-width:100%}
.material-entry small{display:block;margin-bottom:8px}
.material-entry .file-picker{position:relative;cursor:pointer;color:var(--accent)}
.material-entry .file-picker input[type=file]{position:absolute;inset:0;width:100%;height:100%;opacity:0;cursor:pointer}
.file-picker span{font-size:14px;border:1px solid var(--line);border-radius:6px;background:#fff;line-height:20px;padding:5px 10px}
.file-picker:hover span{border-color:var(--accent)}
.file-picker:focus-within span{outline:2px solid var(--accent);outline-offset:2px}
.file-picker input:disabled+span{opacity:.55}
</style>
