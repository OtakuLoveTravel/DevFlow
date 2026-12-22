<script setup lang="ts">
import {t} from '../i18n'
import {useKeywordFilter} from '../composables/useKeywordFilter'
import {useQuickKeywordPagination} from '../composables/useQuickFilters'
import QuickFilters from './QuickFilters.vue'
import {computed,onMounted,reactive,ref,watch} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import {api} from '../api/client'
import {useWorkspace} from '../stores/workspace'
import {nameOf,workspaceChecklist,type Row} from '../domain'
const store=useWorkspace(),rows=ref<Row[]>([]),saving=ref(false),loading=ref(false),dialog=ref(false),editing=ref(''),form=reactive({project_id:'',customer_id:'',local_directory:''})
const checklist=computed(()=>workspaceChecklist(store.projects,rows.value)),batchDialog=ref(false),batch=ref<Row[]>([])
const directoryList=computed<Row[]>(()=>checklist.value.flatMap(project=>{
 const paths:Row[]=[]
 if(project.workspace_id)paths.push({id:project.workspace_id,project_id:project.id,local_directory:project.local_directory})
 paths.push(...project.customerDirectories)
 if(!paths.length)paths.push({project_id:project.id})
 return paths.map(path=>({...path,projectName:project.name,hasDefault:!!project.workspace_id}))
}))
const {quick:directoryQuick,quickOptions:directoryQuickOptions,keyword:directoryKeyword,
 filteredRows:filteredDirectories,page:directoryPage,pageSize:directorySize,pagedRows:directoryRows}
 =useQuickKeywordPagination(directoryList,row=>[row.projectName,row.local_directory,
  row.customer_id?nameOf(store.customers,row.customer_id):row.id?t('项目默认'):'',
  row.id?t('已配置'):t('待配置')],()=>[
  {value:'missing',label:t('待配置'),matches:row=>!row.id},
  {value:'configured',label:t('已配置'),matches:row=>!!row.id},
  {value:'default',label:t('项目默认'),matches:row=>!!row.id&&!row.customer_id},
  {value:'customer',label:t('客户专用'),matches:row=>!!row.customer_id}
 ])
const {keyword:batchKeyword,filteredRows:filteredBatch}=useKeywordFilter(batch,row=>[row.name,row.local_directory])
function editBatch(){batch.value=checklist.value.map(p=>({...p}));batchKeyword.value='';batchDialog.value=true}
async function saveBatch(){if(saving.value)return;const changed=batch.value.filter(p=>p.local_directory.trim()&&p.local_directory!==checklist.value.find(c=>c.id===p.id)?.local_directory);if(!changed.length){batchDialog.value=false;return}saving.value=true;try{await api('/workspaces/batch','PUT',{items:changed.map(p=>({project_id:p.id,customer_id:null,local_directory:p.local_directory}))});batchDialog.value=false;await load();ElMessage.success(t('本人项目目录已保存'))}catch(e){ElMessage.error((e as Error).message);await load()}finally{saving.value=false}}
const customers=computed(()=>store.customerOptions.filter(c=>store.projectCustomers.some(r=>r.project_id===form.project_id&&r.customer_id===c.id)))
function changeProject(){
 if(form.customer_id&&!customers.value.some(c=>c.id===form.customer_id))form.customer_id=''
}
function edit(row?:Row){if(saving.value)return;editing.value=row?.id||'';Object.assign(form,{project_id:row?.project_id||store.projectId||store.projectOptions[0]?.id||'',customer_id:row?.customer_id||'',local_directory:row?.local_directory||''});dialog.value=true}
function close(){if(!saving.value)dialog.value=false}
const failed=ref(false)
async function load(){
 loading.value=true
 failed.value=false
 try{
  rows.value=await api('/workspaces')
 }catch(e){
  failed.value=true
  ElMessage.error((e as Error).message)
 }finally{loading.value=false}
}
async function save(){
 if(saving.value)return
 if(!form.project_id||!form.local_directory.trim()){ElMessage.warning(t('请选择项目并填写本人本地目录'));return}
 saving.value=true
 try{await api('/workspaces','PUT',{project_id:form.project_id,customer_id:form.customer_id||null,local_directory:form.local_directory});dialog.value=false;if(!props.entry)await load();emit('saved');ElMessage.success(t('本人工作区已保存'))}
 catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}
}
async function remove(row:Row){
 if(saving.value||!row.id)return
 saving.value=true
 try{
  await ElMessageBox.confirm(row.local_directory,t('删除该目录配置？不会删除本地文件。'),{
   type:'warning',confirmButtonText:t('删除'),cancelButtonText:t('取消')
  })
  await api('/workspaces/'+row.id,'DELETE')
  await load()
 }catch(e){
  if(e!=='cancel'&&e!=='close')ElMessage.error((e as Error).message)
 }finally{saving.value=false}
}
const props=defineProps<{entry?:Row}>()
const emit=defineEmits(['saved','dismiss'])
onMounted(async()=>{
 await load()
 const entry=props.entry
 if(!entry)return
 if(failed.value){emit('dismiss');return}
 const current=rows.value.find(row=>row.project_id===entry.project_id&&(row.customer_id||'')===(entry.customer_id||''))
 edit(current||entry)
})
watch(dialog,open=>{if(!open&&props.entry&&!saving.value)emit('dismiss')})
</script>
<template>
 <div v-if="!entry" class="workspace-settings"><div class="section-toolbar"><div><p class="muted">{{t('目录仅自己可见，优先使用客户专用目录。')}}</p></div>
  <slot/>
  <el-button v-if="checklist.length>1" :disabled="saving||loading||failed" @click="editBatch">{{ t('批量配置项目目录') }}</el-button><el-button type="primary" :disabled="saving||loading||failed||!checklist.length" @click="edit()">{{ t('新增本人目录') }}</el-button></div>
 <div v-if="failed"><el-button @click="load">{{t('重新加载')}}</el-button></div>
 <section v-else class="directory-section">
  <div v-if="directoryList.length" class="list-search-toolbar">
   <el-input v-model="directoryKeyword" clearable :placeholder="t('搜索项目、客户或本人目录')" :aria-label="t('搜索项目、客户或本人目录')"/>
   <QuickFilters v-model="directoryQuick" :options="directoryQuickOptions" :label="t('项目目录快捷筛选')"/>
  </div>
  <div class="directory-table" v-loading="loading">
   <table v-if="directoryRows.length">
    <thead><tr><th scope="col">{{t('项目')}}</th><th scope="col">{{t('适用范围')}}</th><th scope="col">{{t('本人目录')}}</th><th scope="col">{{t('操作')}}</th></tr></thead>
    <tbody><tr v-for="row in directoryRows" :key="row.id||'project-'+row.project_id">
     <th scope="row">{{row.projectName}}</th>
     <td :class="{muted:!row.id}">{{row.id?(row.customer_id?nameOf(store.customers,row.customer_id):t('项目默认')):t('待配置')}}</td>
     <td class="directory-path">{{row.local_directory||'—'}}</td>
     <td class="directory-actions">
      <el-button text :disabled="saving" @click="edit(row)">{{row.id?t('编辑'):t('配置')}}</el-button>
      <el-button v-if="row.customer_id&&!row.hasDefault" text :disabled="saving" @click="edit({project_id:row.project_id})">{{t('添加默认目录')}}</el-button>
      <el-button v-if="row.id" text type="danger" :disabled="saving" @click="remove(row)">{{t('删除')}}</el-button>
     </td>
    </tr></tbody>
   </table>
   <p v-else-if="!loading" class="muted" role="status">{{checklist.length?t('暂无匹配目录'):t('暂无授权项目')}}</p>
  </div>
  <el-pagination v-if="filteredDirectories.length>10" class="list-footer" v-model:current-page="directoryPage" v-model:page-size="directorySize" :total="filteredDirectories.length" :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next, jumper"/>
 </section>
 </div>
 <el-dialog class="compact-editor-dialog" align-center :model-value="dialog" :title="editing?t('编辑本人目录'):t('新增本人目录')" width="min(620px, 94vw)" :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @close="close">
  <el-form label-position="top" :disabled="saving" @submit.prevent="save"><div class="form-grid"><el-form-item :label="t('项目 *')"><el-select filterable v-model="form.project_id" :disabled="!!editing" @change="changeProject"><el-option v-for="p in store.projectOptions" :key="p.id" :label="p.name" :value="p.id"/></el-select></el-form-item><el-form-item :label="t('客户（留空为项目默认）')"><el-select filterable v-model="form.customer_id" clearable :disabled="!!editing"><el-option v-for="c in customers" :key="c.id" :label="c.name" :value="c.id"/></el-select></el-form-item></div><el-form-item :label="t('本人电脑上的目录 *')"><el-input v-model="form.local_directory" :placeholder="t('例如 /Users/me/work/product')"/></el-form-item><div class="dialog-actions"><el-button @click="close">{{ t('取消') }}</el-button><el-button native-type="submit" type="primary" :loading="saving">{{ t('保存本人目录') }}</el-button></div></el-form>
 </el-dialog>
 <el-dialog class="compact-editor-dialog" align-center :close-on-press-escape="!saving" :show-close="!saving" v-model="batchDialog" :title="t('批量配置本人项目目录')" width="min(760px,94vw)" :close-on-click-modal="false"><p>{{ t('仅更新填写的项目默认目录，留空不修改。客户专用目录保持不变。') }}</p><el-input v-model="batchKeyword" clearable :placeholder="t('搜索要配置的项目或目录')" :aria-label="t('搜索要配置的项目或目录')"/><el-form label-position="top" :disabled="saving" @submit.prevent="saveBatch"><el-form-item v-for="p in filteredBatch" :key="p.id" :label="p.name"><el-input v-model="p.local_directory" :placeholder="t('填写本人实际目录')"/></el-form-item><div class="dialog-actions"><el-button @click="batchDialog=false">{{ t('取消') }}</el-button><el-button native-type="submit" type="primary" :loading="saving">{{ t('保存已填写目录') }}</el-button></div></el-form></el-dialog>
</template>

<style scoped>
.workspace-settings{display:flex;flex:1 0 auto;flex-direction:column;gap:10px;min-width:0}
.workspace-settings>.section-toolbar{justify-content:flex-start;gap:8px;margin:0;flex-shrink:0}
.section-toolbar>div{margin-right:auto}
.section-toolbar p,.section-toolbar :slotted(.text-link){font-size:12px}
.section-toolbar>.el-button{margin-left:0}
.directory-section{display:flex;flex:1;flex-direction:column;min-width:0;gap:6px}
.list-search-toolbar{display:flex;align-items:center;gap:6px 12px;flex-wrap:wrap}
.list-search-toolbar .el-input{flex:1 1 210px;max-width:420px;min-width:0}
.list-search-toolbar .quick-filters{padding:0;max-width:100%}
.directory-table{flex:1 0 230px;position:relative;overflow:auto;font-size:13px}
table{width:100%;border-collapse:collapse;table-layout:fixed}
th,td{text-align:left;padding:9px 12px;overflow-wrap:anywhere;border-bottom:1px solid var(--line-color);line-height:1.6}
thead th{font-weight:600;background:#f4f8f6;position:sticky;top:0;z-index:1}
thead th:nth-child(1),thead th:nth-child(2){width:19%}
thead th:last-child{width:23%}
tbody th{font-weight:500}
.directory-actions .el-button{margin:0;padding-inline:6px;height:26px}
.directory-table p{text-align:center}
.directory-section .list-footer{padding:4px 0 0;margin:0;min-height:38px;max-width:100%;overflow-x:auto;border-top:1px solid #edf0e8}
@media(max-width:760px){
 .directory-table table,tbody{display:block}
 thead{display:none}
 tr{display:grid;grid-template-columns:1fr auto;align-items:center;border-bottom:1px solid var(--line-color);padding:9px 0;gap:3px 12px}
 th,td{min-width:0;padding:0;border:0}
 tbody th{font-weight:600}
 td:nth-child(2){font-size:12px;max-width:128px}
 .directory-path,.directory-actions{grid-column:1/-1}
 .directory-path{color:var(--text-muted)}
 .directory-actions .el-button:first-child{padding-left:0}
 .section-toolbar>div{width:100%}
 .directory-section :deep(.el-pagination__jump),.directory-section :deep(.el-pagination__sizes){display:none}
 .directory-section :deep(.el-pagination__total){margin-right:auto}
 .directory-section :deep(.el-pager li){min-width:24px}
 .directory-section .list-footer{flex-wrap:wrap;row-gap:4px}
}
</style>
