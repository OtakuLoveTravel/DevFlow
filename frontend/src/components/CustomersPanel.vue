<script setup lang="ts">
import {t} from '../i18n'
import {computed,reactive,ref,watch} from 'vue'
import DeploymentsPanel from './DeploymentsPanel.vue'
import QuickFilters from './QuickFilters.vue'
import ListPageHeader from './ListPageHeader.vue'
import {useQuickFilter} from '../composables/useQuickFilters'
import {ElMessage} from 'element-plus'
import {api} from '../api/client'
import {useWorkspace} from '../stores/workspace'
import type {Row} from '../domain'
import {usePagination} from '../composables/usePagination'
import {matchesKeyword} from '../composables/useKeywordFilter'
const props=defineProps<{mode?:'customers'|'branches'}>()
const store=useWorkspace(),saving=ref(false),customerDialog=ref(false),linkDialog=ref(false),editing=ref(''),editingLink=ref(false)
const canEdit=computed(()=>!!store.user&&store.user.role!=='viewer')
watch(canEdit,allowed=>{
 if(!allowed){customerDialog.value=false;linkDialog.value=false}
},{flush:'sync'})
const implementationCustomer=ref<Row|null>(null),implementationProject=ref<Row|null>(null)
const implementationProjects=computed<Row[]>(()=>store.projectCustomers.filter(row=>row.customer_id===implementationCustomer.value?.id).map(row=>({...row,project_name:store.projects.find(project=>project.id===row.project_id)?.name||row.project_id})))
const form=reactive({name:'',description:''}),link=reactive({project_id:'',customer_id:'',git_branch:''})
const customerKeyword=ref(''),branchKeyword=ref(''),implementationKeyword=ref('')
const customerBase=computed<Row[]>(()=>store.customers.filter(row=>(!store.customerId||row.id===store.customerId)&&(!store.projectId||store.projectCustomers.some(link=>link.project_id===store.projectId&&link.customer_id===row.id))&&matchesKeyword(customerKeyword.value,row.name,row.description)))
const branchBase=computed<Row[]>(()=>store.projectCustomers.filter(row=>(!store.projectId||row.project_id===store.projectId)&&(!store.customerId||row.customer_id===store.customerId)&&matchesKeyword(branchKeyword.value,store.projects.find(project=>project.id===row.project_id)?.name,store.customers.find(customer=>customer.id===row.customer_id)?.name,row.git_branch)))
const {quick:customerQuick,quickOptions:customerQuickOptions,filteredRows:customerRows}=useQuickFilter(customerBase,()=>[{value:'linked',get label(){return t('已关联项目')},matches:(row:Row)=>store.projectCustomers.some(link=>link.customer_id===row.id)},{value:'unlinked',get label(){return t('待关联项目')},matches:(row:Row)=>!store.projectCustomers.some(link=>link.customer_id===row.id)}])
const {quick:branchQuick,quickOptions:branchQuickOptions,filteredRows:branchRows}=useQuickFilter(branchBase,()=>[{value:'configured',get label(){return t('分支已配置')},matches:(row:Row)=>!!String(row.git_branch||'').trim()},{value:'missing',get label(){return t('分支待配置')},matches:(row:Row)=>!String(row.git_branch||'').trim()},{value:'missing_git',get label(){return t('缺少Git地址')},matches:(row:Row)=>!String(store.projects.find(project=>project.id===row.project_id)?.git_url||'').trim()}])
const filteredImplementationProjects=computed<Row[]>(()=>implementationProjects.value.filter(row=>(!store.projectId||row.project_id===store.projectId)&&matchesKeyword(implementationKeyword.value,row.project_name,row.git_branch)))
const {page:customerPage,pageSize:customerSize,pagedRows:customerPaged}=usePagination(customerRows),{page:branchPage,pageSize:branchSize,pagedRows:branchPaged}=usePagination(branchRows)
watch([customerKeyword,customerQuick],()=>customerPage.value=1);watch([branchKeyword,branchQuick],()=>branchPage.value=1)
watch(()=>[store.projectId,store.customerId],()=>{customerPage.value=1;branchPage.value=1})
watch(implementationCustomer,()=>implementationKeyword.value='')
function edit(row?:Row){if(!canEdit.value||saving.value)return;editing.value=row?.id||'';Object.assign(form,{name:row?.name||'',description:row?.description||''});customerDialog.value=true}
function closeCustomer(){if(!saving.value)customerDialog.value=false}
function editLink(row?:Row){if(!canEdit.value||saving.value)return;editingLink.value=!!row;Object.assign(link,{project_id:row?.project_id||store.projectId||store.projectOptions[0]?.id||'',customer_id:row?.customer_id||'',git_branch:row?.git_branch||''});linkDialog.value=true}
function closeLink(){if(!saving.value)linkDialog.value=false}
async function save(){
 if(!canEdit.value||saving.value)return
 if(!form.name.trim()){ElMessage.warning(t('请填写客户名称'));return}
 saving.value=true
 try{await api('/customers'+(editing.value?'/'+editing.value:''),editing.value?'PATCH':'POST',{...form});customerDialog.value=false;await store.refresh();ElMessage.success(t('客户已保存'))}
 catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}
}
async function saveLink(){
 if(!canEdit.value||saving.value)return
 if(!link.project_id||!link.customer_id){ElMessage.warning(t('请选择项目和客户'));return}
 saving.value=true
 try{const existing=store.projectCustomers.some(r=>r.project_id===link.project_id&&r.customer_id===link.customer_id);await api(`/projects/${link.project_id}/customers${existing?'/'+link.customer_id:''}`,existing?'PATCH':'POST',{customer_id:link.customer_id,git_branch:link.git_branch});linkDialog.value=false;await store.refresh();ElMessage.success(t('项目客户分支已保存'))}
 catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}
}
</script>
<template>
 <div class="list-workspace customer-workspace" :class="{'dual-list-workspace':!mode}">
 <template v-if="mode!=='branches'">
  <ListPageHeader :title="t('客户档案')" :description="t('同一客户在不同产品仓库中可以使用不同的分支。')">
   <template #actions>
    <el-input class="list-keyword-input" v-model="customerKeyword" :placeholder="t('搜索客户名称或说明')" :aria-label="t('搜索客户')" clearable/>
    <el-button v-if="canEdit" type="primary" :disabled="saving" @click="edit()">{{ t('新增客户') }}</el-button>
   </template>
   <QuickFilters v-model="customerQuick" :options="customerQuickOptions" :label="t('客户快捷筛选')"/>
  </ListPageHeader>
  <el-table :data="customerPaged" :height="mode?'100%':340"><el-table-column prop="name" :label="t('客户')"/><el-table-column prop="description" :label="t('说明')"/><el-table-column :label="t('操作')"><template #default="{row}"><el-button v-if="canEdit" text :disabled="saving" @click="edit(row)">{{ t('编辑') }}</el-button><el-button text @click="implementationCustomer=row">{{ t('客户项目') }}</el-button></template></el-table-column></el-table>
 <el-pagination v-model:current-page="customerPage" v-model:page-size="customerSize" :total="customerRows.length" :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next, jumper"/></template>
 <template v-if="mode!=='customers'">
  <ListPageHeader :title="t('项目客户与 Git 分支')">
   <template #actions>
    <el-input class="list-keyword-input" v-model="branchKeyword" :placeholder="t('搜索项目、客户或 Git 分支')" :aria-label="t('搜索分支')" clearable/>
    <el-button v-if="canEdit" type="primary" :disabled="saving" @click="editLink()">{{ t('新增项目客户分支') }}</el-button>
   </template>
   <QuickFilters v-model="branchQuick" :options="branchQuickOptions" :label="t('分支快捷筛选')"/>
  </ListPageHeader>
  <el-table :data="branchPaged" :height="mode?'100%':340"><el-table-column :label="t('项目')"><template #default="{row}">{{store.projects.find(p=>p.id===row.project_id)?.name}}</template></el-table-column><el-table-column :label="t('客户')"><template #default="{row}">{{store.customers.find(c=>c.id===row.customer_id)?.name}}</template></el-table-column><el-table-column prop="git_branch" :label="t('Git 分支')"/><el-table-column v-if="canEdit" :label="t('操作')"><template #default="{row}"><el-button text :disabled="saving" @click="editLink(row)">{{ t('编辑分支') }}</el-button></template></el-table-column></el-table>
 <el-pagination v-model:current-page="branchPage" v-model:page-size="branchSize" :total="branchRows.length" :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next, jumper"/></template>
 </div>
 <el-dialog :model-value="!!implementationCustomer" :title="(implementationCustomer?.name||t('客户'))+t(' · 客户项目')" width="min(880px,96vw)" destroy-on-close @close="implementationCustomer=null"><p class="muted">{{ t('实施信息按客户与项目单独维护，与实施管理中的同一条记录同步。') }}</p><el-input v-model="implementationKeyword" :placeholder="t('搜索关联项目或分支')" :aria-label="t('搜索客户关联项目')" clearable class="spaced-input"/><el-table :data="filteredImplementationProjects" max-height="calc(100dvh - 260px)"><el-table-column prop="project_name" :label="t('项目')"/><el-table-column prop="git_branch" :label="t('客户分支')"/><el-table-column :label="t('操作')" width="140"><template #default="{row}"><el-button text @click="implementationProject={...row,customer_name:implementationCustomer?.name}">{{ t('实施信息') }}</el-button></template></el-table-column></el-table><el-empty v-if="!filteredImplementationProjects.length" :description="implementationKeyword?t('没有匹配的关联项目'):t('该客户尚未关联项目，请先维护项目客户关系')"/></el-dialog>
 <el-dialog :model-value="!!implementationProject" :title="(implementationProject?.customer_name||t('客户'))+' / '+(implementationProject?.project_name||t('项目'))+t(' · 实施信息')" width="min(1180px,96vw)" append-to-body destroy-on-close @close="implementationProject=null"><DeploymentsPanel v-if="implementationProject" :key="implementationProject.id||implementationProject.project_id" :customer-id="implementationProject.customer_id" :project-id="implementationProject.project_id" :project-customer-id="implementationProject.id"/></el-dialog>
 <el-dialog v-if="canEdit" class="compact-editor-dialog" align-center :model-value="customerDialog" :title="editing?t('编辑客户'):t('新增客户')" width="min(560px, 94vw)" :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @close="closeCustomer">
  <el-form label-position="top" :disabled="saving" @submit.prevent="save"><el-form-item :label="t('客户名称 *')"><el-input v-model="form.name"/></el-form-item><el-form-item :label="t('说明')"><el-input v-model="form.description" type="textarea" :rows="3"/></el-form-item><div class="dialog-actions"><el-button @click="closeCustomer">{{ t('取消') }}</el-button><el-button native-type="submit" type="primary" :loading="saving">{{ t('保存客户') }}</el-button></div></el-form>
 </el-dialog>
 <el-dialog v-if="canEdit" class="compact-editor-dialog" align-center :model-value="linkDialog" :title="editingLink?t('编辑项目客户分支'):t('新增项目客户分支')" width="min(600px, 94vw)" :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @close="closeLink">
  <el-form label-position="top" :disabled="saving" @submit.prevent="saveLink"><div class="form-grid"><el-form-item :label="t('产品 / Git 仓库 *')"><el-select filterable v-model="link.project_id" :disabled="editingLink"><el-option v-for="p in store.projectOptions" :key="p.id" :label="p.name" :value="p.id"/></el-select></el-form-item><el-form-item :label="t('客户 *')"><el-select filterable v-model="link.customer_id" :disabled="editingLink"><el-option v-for="c in store.customerOptions" :key="c.id" :label="c.name" :value="c.id"/></el-select></el-form-item></div><el-form-item :label="t('Git 分支')"><el-input v-model="link.git_branch" :placeholder="t('例如 customer/main')"/></el-form-item><div class="dialog-actions"><el-button @click="closeLink">{{ t('取消') }}</el-button><el-button native-type="submit" type="primary" :loading="saving">{{ t('保存项目客户分支') }}</el-button></div></el-form>
 </el-dialog>
</template>
