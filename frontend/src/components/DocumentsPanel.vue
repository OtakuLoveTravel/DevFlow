<script setup lang="ts">
import {computed, onMounted, onUnmounted, ref, watch} from 'vue'
import {ElMessage} from 'element-plus'
import {Document, Folder, Refresh, Search} from '@element-plus/icons-vue'
import {api, download} from '../api/client'
import {fmtDate} from '../domain'
import {t} from '../i18n'
import FilePreview from './FilePreview.vue'

type Project = {id:string; name:string}
type LinkedTask = {id:string; project_id:string; number:string; title:string}
type Doc = {id:string; filename:string; size:number; kind:string; updated_at:string; tasks:LinkedTask[]}
const projects=ref<Project[]>([]), documents=ref<Doc[]>([])
const project=ref(''), projectSearch=ref(''), keyword=ref('')
const page=ref(1), size=ref(20), preview=ref<Doc|null>(null)
const loading=ref(false), error=ref('')
const controller=new AbortController()
const unlinked=':unlinked'
async function load(){
 if(loading.value)return
 loading.value=true
 error.value=''
 try{
  const data=await api('/documents','GET',undefined,{signal:controller.signal})
  projects.value=data.projects
  documents.value=data.documents
  if(!choices.value.some(p=>p.id===project.value))project.value=''
  page.value=1
 }catch(e){
  if(!controller.signal.aborted){
   projects.value=[]
   documents.value=[]
   error.value=(e as Error).message
  }
 }finally{loading.value=false}
}
const screen=window.matchMedia?.('(max-width:960px)')
const narrow=ref(!!screen?.matches)
function resize(){narrow.value=!!screen?.matches}
onMounted(()=>{
 screen?.addEventListener('change',resize)
 load()
})
onUnmounted(()=>{
 screen?.removeEventListener('change',resize)
 controller.abort()
})
const names=computed(()=>new Map(projects.value.map(p=>[p.id,p.name])))
const choices=computed(()=>{
 const counts=new Map<string,number>()
 for(const doc of documents.value){
  const ids=new Set(doc.tasks.map(task=>task.project_id))
  if(!ids.size)ids.add(unlinked)
  for(const id of ids)counts.set(id,(counts.get(id)||0)+1)
 }
 const list=[{id:'',name:t('全部项目'),count:documents.value.length}]
 if(counts.has(unlinked))list.push({id:unlinked,name:t('未关联任务'),count:counts.get(unlinked)!})
 return list.concat(projects.value.map(p=>({...p,count:counts.get(p.id)||0})))
})
const filteredProjects=computed(()=>choices.value.filter(p=>!p.id||p.name.toLowerCase().includes(projectSearch.value.trim().toLowerCase())))
const current=computed(()=>choices.value.find(p=>p.id===project.value))
const rows=computed(()=>{
 const q=keyword.value.trim().toLowerCase()
 return documents.value.flatMap(doc=>{
  const tasks=project.value ? doc.tasks.filter(task=>task.project_id===project.value) : doc.tasks
  if(project.value===unlinked ? doc.tasks.length : project.value&&!tasks.length)return []
  const titles=tasks.map(task=>task.number+' '+task.title).join(' · ')
  if(q&&!doc.filename.toLowerCase().includes(q)&&!titles.toLowerCase().includes(q))return []
  const projects=[...new Set(tasks.map(task=>names.value.get(task.project_id)))].join('、')
  return [{...doc,projects,titles}]
 })
})
watch([project,keyword,size],()=>{page.value=1})
const pageRows=computed(()=>rows.value.slice((page.value-1)*size.value,page.value*size.value))
function kind(value:string){
 return value==='source'?t('来源材料'):value==='template'?t('模板文件'):t('产出文件')
}
function fileSize(bytes:number){
 if(bytes<1024)return bytes+' B'
 return bytes<1048576?(bytes/1024).toFixed(1)+' KB':(bytes/1048576).toFixed(1)+' MB'
}
async function save(doc:Doc){
 try{await download('/files/'+encodeURIComponent(doc.id)+'/download',doc.filename)}
 catch(e){ElMessage.error((e as Error).message)}
}
</script>

<template>
 <div class="panel document-browser" v-loading="loading">
  <aside v-if="documents.length" :aria-label="t('项目列表')">
   <h3>{{t('项目列表')}}</h3>
   <el-input v-model="projectSearch" :prefix-icon="Search" clearable :placeholder="t('搜索项目')" :aria-label="t('搜索项目')"/>
   <div class="projects">
    <button v-for="p in filteredProjects" :key="p.id" :aria-pressed="project===p.id" @click="project=p.id">
     <el-icon><Folder/></el-icon><span :title="p.name">{{p.name}}</span><small>{{p.count}}</small>
    </button>
   </div>
  </aside>
  <section :aria-label="t('文档列表')" :class="{empty:!documents.length}">
   <header>
    <template v-if="documents.length">
    <h3 :title="current?.name">{{current?.name}}</h3>
    <el-select class="project-picker" :placeholder="t('全部项目')" v-model="project" filterable :aria-label="t('项目列表')">
     <el-option v-for="p in choices" :key="p.id" :label="p.name" :value="p.id"/>
    </el-select>
    <span class="count">{{t('共 {count} 份文档',{count:rows.length})}}</span>
    <el-input v-model="keyword" clearable :prefix-icon="Search" :aria-label="t('搜索文档名称、任务编号或标题')" :placeholder="t('搜索文档名称、任务编号或标题')"/>
    </template>
    <el-button :icon="Refresh" :disabled="loading" @click="load">{{t('刷新')}}</el-button>
   </header>
   <el-alert v-if="error" type="error" :title="error" :closable="false"/>
   <p v-if="!loading&&!error&&!rows.length" class="zero-documents" role="status">{{keyword.trim()?t('暂无匹配记录'):t('暂无可见文档')}}</p>
   <div v-if="rows.length" class="table-area">
    <el-table :data="pageRows" row-key="id" height="100%">
     <el-table-column :label="t('文档名称')" :min-width="narrow?150:188">
      <template #default="{row}">
       <button class="filename" :title="row.filename" @click="preview=row"><el-icon><Document/></el-icon><span>{{row.filename}}</span></button>
       <small v-if="narrow" class="mobile-meta">{{row.projects||t('未关联任务')}} · {{kind(row.kind)}}</small>
       <small class="mobile-meta">{{fmtDate(row.updated_at)}} · {{fileSize(row.size)}}</small>
      </template>
     </el-table-column>
     <template v-if="!narrow">
     <el-table-column :label="t('类型')" width="108"><template #default="{row}">{{kind(row.kind)}}</template></el-table-column>
     <el-table-column prop="projects" :label="t('所属项目')" min-width="112" show-overflow-tooltip><template #default="{row}">{{row.projects||'—'}}</template></el-table-column>
     <el-table-column :label="t('关联任务')" min-width="140" show-overflow-tooltip><template #default="{row}">{{row.titles||t('未关联任务')}}</template></el-table-column>
     <el-table-column :label="t('文件大小')" width="88"><template #default="{row}">{{fileSize(row.size)}}</template></el-table-column>
     <el-table-column width="170">
      <template #header><span :title="t('按上传时间从新到旧排列')">{{t('更新时间')}} ↓</span></template>
      <template #default="{row}">{{fmtDate(row.updated_at)}}</template>
     </el-table-column>
     </template>
     <el-table-column fixed="right" :label="t('操作')" width="90" align="center">
      <template #default="{row}"><el-button link type="primary" @click="save(row)">{{t('下载')}}</el-button></template>
     </el-table-column>
    </el-table>
   </div>
   <el-pagination v-if="rows.length>10" v-model:current-page="page" v-model:page-size="size" :total="rows.length" :page-sizes="[10,20,50,100]" layout="sizes, prev, pager, next, jumper"/>
  </section>
  <FilePreview :file="preview" @close="preview=null"/>
 </div>
</template>

<style scoped>
.document-browser{display:grid;grid-template-columns:clamp(210px,20%,300px) minmax(0,1fr);grid-template-rows:minmax(0,1fr);flex:1;min-height:0;overflow:hidden}
section.empty{grid-column:1/-1}section.empty header{justify-content:flex-end}
.zero-documents{margin:52px auto;color:var(--text-muted);font-size:14px}
aside,section{display:flex;flex-direction:column;min-width:0;min-height:0}
aside{padding:12px 10px 0;border-right:1px solid #e1e9e4;gap:10px;background:#fbfdfc}
h3{font-size:14px;margin:0;line-height:22px;min-width:0}
.projects{overflow:auto;min-height:0;padding-bottom:8px}
.projects button,.filename{border:0;cursor:pointer;background:none;font:inherit;text-align:left;color:inherit;display:flex;align-items:center;gap:8px;width:100%;padding:0}
.projects button{padding:9px 8px;border-radius:6px;font-size:13px;margin-bottom:2px}
.projects button:hover{background:#f0f5f3}
.projects button[aria-pressed=true]{color:#126852;background:#e3f2eb;font-weight:600}
.projects small{margin-left:auto;font-variant-numeric:tabular-nums}
.projects button span,.filename span,h3{white-space:nowrap;text-overflow:ellipsis;overflow:hidden}
header{display:flex;align-items:center;gap:10px;padding:10px 12px;flex:none}
header h3{max-width:34%}
.count,.mobile-meta{font-size:12px;color:#63796e}
.count{white-space:nowrap}
header .el-input{margin-left:auto;flex:1 1 300px;max-width:360px;min-width:150px}
.project-picker,.mobile-meta{display:none}
.table-area{flex:1;min-height:0;position:relative}
.table-area>.el-table{position:absolute;inset:0}
.filename{color:#126852;min-height:30px;font-weight:500}
.filename:hover span{text-decoration:underline}
.el-pagination{border-top:1px solid #edf1ee;flex:none}
@media(max-width:960px){
 .document-browser{grid-template-columns:minmax(0,1fr)}
 aside,header h3{display:none}
 header{flex-wrap:wrap;gap:6px;padding:8px}
 .project-picker{display:flex;flex:1 1 60%;min-width:0}
 .mobile-meta{display:block;line-height:18px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
 header .el-input{flex:1 1 55%;max-width:none}
}
</style>
