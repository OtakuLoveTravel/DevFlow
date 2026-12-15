<script setup lang="ts">
import {t} from '../i18n'
import {useKeywordFilter} from '../composables/useKeywordFilter'
import {useQuickKeywordPagination} from '../composables/useQuickFilters'
import QuickFilters from './QuickFilters.vue'
import {computed,onMounted,reactive,ref,watch} from 'vue'
import {ElMessage} from 'element-plus'
import {api} from '../api/client'
import {useWorkspace} from '../stores/workspace'
import {nameOf,workspaceChecklist,type Row} from '../domain'
const store=useWorkspace(),rows=ref<Row[]>([]),saving=ref(false),loading=ref(false),dialog=ref(false),editing=ref(''),form=reactive({project_id:'',customer_id:'',local_directory:''})
const checklist=computed(()=>workspaceChecklist(store.projects,rows.value)),missing=computed(()=>checklist.value.filter(p=>!p.configured).length),batchDialog=ref(false),batch=ref<Row[]>([])
const {quick:projectQuick,quickOptions:projectQuickOptions,keyword:projectKeyword,filteredRows:filteredChecklist,page:projectPage,pageSize:projectSize,pagedRows:projectRows}=useQuickKeywordPagination(checklist,row=>[row.name,row.local_directory,...row.customerDirectories.flatMap((w:Row)=>[w.local_directory,nameOf(store.customers,w.customer_id)]),row.configured&&!row.local_directory?t('仅客户专用'):'',row.configured?t('已配置'):t('待配置')],()=>[{value:'missing',get label(){return t('待配置')},matches:(row:Row)=>!row.configured},{value:'configured',get label(){return t('已配置')},matches:(row:Row)=>!!row.configured}])
const {quick:directoryQuick,quickOptions:directoryQuickOptions,keyword:directoryKeyword,filteredRows:filteredDirectories,page:directoryPage,pageSize:directorySize,pagedRows:directoryRows}=useQuickKeywordPagination(rows,row=>[nameOf(store.projects,row.project_id),row.customer_id?nameOf(store.customers,row.customer_id):t('项目默认'),row.local_directory],()=>[{value:'default',get label(){return t('项目默认')},matches:(row:Row)=>!row.customer_id},{value:'customer',get label(){return t('客户专用')},matches:(row:Row)=>!!row.customer_id}])
const {keyword:batchKeyword,filteredRows:filteredBatch}=useKeywordFilter(batch,row=>[row.name,row.local_directory])
function editBatch(){batch.value=checklist.value.map(p=>({...p}));batchKeyword.value='';batchDialog.value=true}
async function saveBatch(){if(saving.value)return;const changed=batch.value.filter(p=>p.local_directory.trim()&&p.local_directory!==checklist.value.find(c=>c.id===p.id)?.local_directory);saving.value=true;try{if(changed.length)await api('/workspaces/batch','PUT',{items:changed.map(p=>({project_id:p.id,customer_id:null,local_directory:p.local_directory}))});batchDialog.value=false;await load();ElMessage.success(t('本人项目目录已保存'))}catch(e){ElMessage.error((e as Error).message);await load()}finally{saving.value=false}}
const customers=computed(()=>store.customerOptions.filter(c=>store.projectCustomers.some(r=>r.project_id===form.project_id&&r.customer_id===c.id)))
watch(()=>form.project_id,()=>{if(form.customer_id&&!customers.value.some(c=>c.id===form.customer_id))form.customer_id=''})
function edit(row?:Row){if(saving.value)return;editing.value=row?.id||'';Object.assign(form,{project_id:row?.project_id||store.projectId||store.projectOptions[0]?.id||'',customer_id:row?.customer_id||'',local_directory:row?.local_directory||''});dialog.value=true}
function close(){if(!saving.value)dialog.value=false}
async function load(){loading.value=true;try{rows.value=await api('/workspaces');store.workspaces=rows.value}catch(e){ElMessage.error((e as Error).message)}finally{loading.value=false}}
async function save(){
 if(saving.value)return
 if(!form.project_id||!form.local_directory.trim()){ElMessage.warning(t('请选择项目并填写本人本地目录'));return}
 saving.value=true
 try{await api('/workspaces','PUT',{project_id:form.project_id,customer_id:form.customer_id||null,local_directory:form.local_directory});dialog.value=false;await load();emit('saved');ElMessage.success(t('本人工作区已保存'))}
 catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}
}
async function remove(row:Row){if(saving.value)return;saving.value=true;try{await api('/workspaces/'+row.id,'DELETE');await load()}catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}}
const props=defineProps<{entry?:Row}>()
const emit=defineEmits(['saved','dismiss'])
onMounted(()=>props.entry?edit(props.entry):load())
watch(dialog,open=>{if(!open&&props.entry&&!saving.value)emit('dismiss')})
</script>
<template>
 <div v-if="!entry" class="workspace-settings"><div class="section-toolbar"><div><h3>{{ t('我的本地工作区') }}</h3><p class="muted">{{ t('目录仅本人可见。未指定客户时作为项目默认目录；客户目录优先使用。') }}</p></div>
  <slot/>
  <el-button :disabled="saving" @click="editBatch">{{ t('批量配置项目目录') }}</el-button><el-button type="primary" :disabled="saving" @click="edit()">{{ t('新增本人目录') }}</el-button></div>
 <el-alert :title="t('待配置 {v0} / {v1} 个项目。客户专用目录仅适用于对应客户。',{v0:missing,v1:checklist.length})" :type="missing?'warning':'success'" :closable="false"/>
 <div class="directory-panels"><section class="directory-section">
  <h4>{{t('授权项目')}}</h4>
  <div class="list-search-toolbar"><el-input v-model="projectKeyword" clearable :placeholder="t('搜索授权项目、目录或配置状态')" :aria-label="t('搜索授权项目、目录或配置状态')"/>
   <QuickFilters v-model="projectQuick" :options="projectQuickOptions" :label="t('项目目录快捷筛选')"/></div>
  <div class="directory-table"><el-table :data="projectRows" v-loading="loading" height="100%" :empty-text="t('暂无匹配项目')"><el-table-column prop="name" :label="t('授权项目')"/><el-table-column :label="t('配置状态')"><template #default="{row}"><el-tag :type="row.configured?'success':'warning'">{{row.configured?t('已配置'):t('待配置')}}</el-tag></template></el-table-column><el-table-column :label="t('本人目录')" min-width="155">
 <template #default="{row}">
  <template v-if="row.local_directory"><span class="scope">{{t('项目默认')}}</span><div>{{row.local_directory}}</div></template>
  <template v-else-if="row.configured">
   <span class="scope">{{t('仅客户专用')}}</span>
   <div v-for="entry in row.customerDirectories" :key="entry.id">{{nameOf(store.customers,entry.customer_id)}} · {{entry.local_directory}}</div>
  </template>
  <span v-else>—</span>
 </template>
 </el-table-column><el-table-column :label="t('操作')" width="138"><template #default="{row}"><el-button text @click="edit({project_id:row.id,id:row.workspace_id,local_directory:row.local_directory})">{{row.local_directory?t('修改'):row.configured?t('添加默认目录'):t('配置')}}</el-button></template></el-table-column></el-table></div>
  <el-pagination class="list-footer" v-model:current-page="projectPage" v-model:page-size="projectSize" :total="filteredChecklist.length" :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next, jumper"/></section>
 <section class="directory-section">
  <h4>{{ t('已保存目录及客户覆盖') }}</h4>
  <div class="list-search-toolbar"><el-input v-model="directoryKeyword" clearable :placeholder="t('搜索项目、客户或本人目录')" :aria-label="t('搜索项目、客户或本人目录')"/>
   <QuickFilters v-model="directoryQuick" :options="directoryQuickOptions" :label="t('客户目录快捷筛选')"/></div>
  <div class="directory-table"><el-table :data="directoryRows" v-loading="loading" height="100%" :empty-text="t('暂无匹配目录')"><el-table-column :label="t('项目')"><template #default="{row}">{{nameOf(store.projects,row.project_id)}}</template></el-table-column><el-table-column :label="t('客户')"><template #default="{row}">{{row.customer_id?nameOf(store.customers,row.customer_id):t('项目默认')}}</template></el-table-column><el-table-column prop="local_directory" :label="t('本人目录')" min-width="250"/><el-table-column :label="t('操作')" width="124"><template #default="{row}"><el-button text :disabled="saving" @click="edit(row)">{{ t('编辑') }}</el-button><el-button text type="danger" :disabled="saving" @click="remove(row)">{{ t('删除') }}</el-button></template></el-table-column></el-table></div>
  <el-pagination class="list-footer" v-model:current-page="directoryPage" v-model:page-size="directorySize" :total="filteredDirectories.length" :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next, jumper"/></section></div></div>
 <el-dialog class="compact-editor-dialog" align-center :model-value="dialog" :title="editing?t('编辑本人目录'):t('新增本人目录')" width="min(620px, 94vw)" :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @close="close">
  <el-form label-position="top" :disabled="saving" @submit.prevent="save"><div class="form-grid"><el-form-item :label="t('项目 *')"><el-select filterable v-model="form.project_id" :disabled="!!editing"><el-option v-for="p in store.projectOptions" :key="p.id" :label="p.name" :value="p.id"/></el-select></el-form-item><el-form-item :label="t('客户（留空为项目默认）')"><el-select filterable v-model="form.customer_id" clearable :disabled="!!editing"><el-option v-for="c in customers" :key="c.id" :label="c.name" :value="c.id"/></el-select></el-form-item></div><el-form-item :label="t('本人电脑上的目录 *')"><el-input v-model="form.local_directory" :placeholder="t('例如 /Users/me/work/product')"/></el-form-item><div class="dialog-actions"><el-button @click="close">{{ t('取消') }}</el-button><el-button native-type="submit" type="primary" :loading="saving">{{ t('保存本人目录') }}</el-button></div></el-form>
 </el-dialog>
 <el-dialog class="compact-editor-dialog" align-center :close-on-press-escape="!saving" :show-close="!saving" v-model="batchDialog" :title="t('批量配置本人项目目录')" width="min(760px,94vw)" :close-on-click-modal="false"><p>{{ t('仅更新填写的项目默认目录，留空不修改。客户专用目录保持不变。') }}</p><el-input v-model="batchKeyword" clearable :placeholder="t('搜索要配置的项目或目录')" :aria-label="t('搜索要配置的项目或目录')"/><el-form label-position="top" :disabled="saving" @submit.prevent="saveBatch"><el-form-item v-for="p in filteredBatch" :key="p.id" :label="p.name"><el-input v-model="p.local_directory" :placeholder="t('填写本人实际目录')"/></el-form-item><div class="dialog-actions"><el-button @click="batchDialog=false">{{ t('取消') }}</el-button><el-button native-type="submit" type="primary" :loading="saving">{{ t('保存已填写目录') }}</el-button></div></el-form></el-dialog>
</template>

<style scoped>
.scope{color:var(--el-color-primary);font-weight:600}
.directory-section :deep(.cell){overflow-wrap:anywhere}
/* 外层设置页负责滚动，表格各自占满工具栏和分页之间的空间。 */
.workspace-settings{display:flex;flex:1 0 auto;flex-direction:column;gap:10px;min-width:0}
.workspace-settings>.section-toolbar{justify-content:flex-start;gap:8px;margin:0;flex-shrink:0}
.section-toolbar>div{margin-right:auto}
.section-toolbar h3{font-size:15px;margin:0 0 3px}
.section-toolbar p,.section-toolbar :slotted(.text-link){font-size:12px}
.section-toolbar>.el-button{margin-left:0}
.workspace-settings>.el-alert{flex-shrink:0;height:auto;margin:0;padding:5px 10px}
.workspace-settings :deep(.el-alert__title){font-size:12px;line-height:18px}
.directory-panels{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));flex:1;gap:18px}
.directory-section{display:flex;flex-direction:column;min-width:0;gap:6px}
.directory-section h4{margin:0;font-size:13px}
.list-search-toolbar{display:flex;align-items:center;gap:6px 12px;flex-wrap:wrap}
.list-search-toolbar .el-input{flex:1 1 210px;max-width:420px;min-width:0}
.list-search-toolbar .quick-filters{padding:0;max-width:100%}
.directory-table{flex:1 0 240px;min-height:240px;position:relative}
.directory-table>.el-table{position:absolute;inset:0}
.directory-table :deep(td.el-table__cell){padding:4px 0}
.directory-table :deep(.cell .el-button.is-text){margin:0;padding-inline:6px}
.directory-section .list-footer{padding:4px 0 0;margin:0;min-height:38px;max-width:100%;overflow-x:auto;border-top:1px solid #edf0e8}
@media(max-width:1099px){
 .directory-panels{grid-template-columns:minmax(0,1fr);grid-template-rows:repeat(2,minmax(min-content,1fr))}
}
@media(max-width:760px){
 .section-toolbar>div{width:100%}
 .directory-section :deep(.el-pagination__jump),.directory-section :deep(.el-pagination__sizes){display:none}
 .directory-section :deep(.el-pagination__total){margin-right:auto}
 .directory-section :deep(.el-pager li){min-width:24px}
 .directory-section .list-footer{flex-wrap:wrap;row-gap:4px}
}
</style>
