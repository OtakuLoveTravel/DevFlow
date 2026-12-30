<script setup lang="ts">
import {t} from '../i18n'
import {computed,onMounted,reactive,ref,watch} from 'vue'
import {ElMessage} from 'element-plus'
import {api,query} from '../api/client'
import {useWorkspace} from '../stores/workspace'
import {nameOf,fmtDate,readableDeploymentSource,customerDeploymentProjects,type Row} from '../domain'
import {usePagination} from '../composables/usePagination'
import {timeValue} from '../composables/tableSort'
import QuickFilters from './QuickFilters.vue'
import ListPageHeader from './ListPageHeader.vue'
import {useQuickFilter} from '../composables/useQuickFilters'
import {matchesKeyword} from '../composables/useKeywordFilter'
const props=defineProps<{customerId?:string;projectId?:string;projectCustomerId?:string}>()
const store=useWorkspace(),rows=ref<Row[]>([]),loading=ref(false),saving=ref(false),dialog=ref(false),editing=ref(''),form=reactive<Row>({}),revealed=ref<Row>({}),revealing=ref(''),clearServer=ref(false),clearDatabase=ref(false),sourceOpen=ref(false),sourceText=ref(''),sourceLoading=ref(false)
const canEdit=computed(()=>!!store.user&&store.user.role!=='viewer')
function canEditRow(row:Row){return canEdit.value&&row.can_edit===true}
// 交给选择器的 disabled 必须是布尔值，新增时的空 ID 会被组件当作已禁用。
const assignmentsLocked=computed(()=>!!editing.value&&form.can_manage_deployers===false)
const keyword=ref('')
const filteredRows=computed(()=>rows.value.filter(row=>{
 const projectId=props.projectId||(props.customerId?'':store.projectId),customerId=props.customerId||store.customerId
 const detail=canEditRow(row)?[row.server_username,row.database_address,row.database_username,row.database_schema,...textFields.map(field=>row[field.key])]:[]
 return (!projectId||row.project_id===projectId)&&(!customerId||row.customer_id===customerId)&&(!props.projectCustomerId||row.project_customer_id===props.projectCustomerId)&&matchesKeyword(keyword.value,row.name,nameOf(store.projects,row.project_id),nameOf(store.customers,row.customer_id),row.server_ip,row.deploy_directory,states[row.status]||row.status,environments[row.environment]||row.environment,row.implementation_owner_names,row.deployer_names,...detail)
}))
const scopedRows=computed(()=>rows.value.filter(row=>{
 const projectId=props.projectId||(props.customerId?'':store.projectId),customerId=props.customerId||store.customerId
 return (!projectId||row.project_id===projectId)&&(!customerId||row.customer_id===customerId)&&(!props.projectCustomerId||row.project_customer_id===props.projectCustomerId)
}))
function latestMaintenance(components:Row[]){
 let latest:string|undefined,latestTime=-Infinity
 for(const row of components){
  const time=timeValue(row.updated_at)
  if(time!==null&&time>latestTime){latest=row.updated_at;latestTime=time}
 }
 return latest
}
const groupedRows=computed<Row[]>(()=>{
 const groups=new Map<string,Row>()
 for(const row of scopedRows.value){const key=JSON.stringify([row.project_id,row.customer_id||null]);let group=groups.get(key);if(!group){group={id:key,project_id:row.project_id,customer_id:row.customer_id,project_customer_id:row.project_customer_id,components:[]};groups.set(key,group)}group.components.push(row)}
 const unique=(values:any[])=>Array.from(new Set(values.filter(Boolean)))
 return Array.from(groups.values()).map(group=>{const components:Row[]=group.components,statuses=unique(components.map(r=>states[r.status]||r.status||t('未填写'))),env=unique(components.map(r=>environments[r.environment]||r.environment||t('未填写')))
 return {...group,status_label:statuses.length===1?statuses[0]:t('混合（{states}）',{states:statuses.join(t('、'))}),environment_label:env.join(t('、')),server_count:unique(components.map(r=>r.server_ip?.trim())).length,implementation_owner_names:unique(components.flatMap(r=>r.implementation_owner_names||r.implementation_owner_ids?.map((id:string)=>nameOf(store.users,id))||[])),deployer_names:unique(components.flatMap(r=>r.deployer_names||r.deployer_ids?.map((id:string)=>nameOf(store.users,id))||[])),updated_at:latestMaintenance(components)}})
})
const keywordGroups=computed(()=>{const matches=new Set(filteredRows.value.map(r=>r.id));return groupedRows.value.filter(group=>matchesKeyword(keyword.value,nameOf(store.projects,group.project_id),nameOf(store.customers,group.customer_id),group.status_label,group.environment_label,group.implementation_owner_names,group.deployer_names)||group.components.some((r:Row)=>matches.has(r.id)))})
const {quick,quickOptions,filteredRows:filteredGroups}=useQuickFilter(keywordGroups,()=>[
 {value:'deployed',get label(){return t('全部已部署')},matches:(group:Row)=>group.components.length>0&&group.components.every((row:Row)=>row.status==='deployed')},
 {value:'pending',get label(){return t('待维护')},matches:(group:Row)=>group.components.some((row:Row)=>['not_deployed','deploying','update_pending','failed'].includes(row.status))},
 {value:'mine',get label(){return t('本人负责')},matches:(group:Row)=>group.components.some((row:Row)=>[...(row.implementation_owner_ids||[]),...(row.deployer_ids||[])].includes(store.user?.id))},
 {value:'production',get label(){return t('生产环境')},matches:(group:Row)=>group.components.some((row:Row)=>row.environment==='production')}
])
const {page,pageSize,pagedRows,tableSort,onSortChange}=usePagination(filteredGroups)
const groupOpen=ref(false),selectedGroupId=ref(''),fixedPair=ref<Row|null>(null)
const activeGroup=computed(()=>groupedRows.value.find(group=>group.id===selectedGroupId.value))
const groupHasEditableRows=computed(()=>activeGroup.value?.components.some(canEditRow)??false)
function openGroup(group:Row){selectedGroupId.value=group.id;groupOpen.value=true}
function componentName(row:Row){const name=String(row.name||t('未命名组件'));if(/ · .* · .*:\d+ · [a-f0-9]{8}$/i.test(name))return name.split(' · ')[0]||t('部署组件');return name.replace(/(?:[-_\s]+)?[a-f0-9]{8,64}(?:[-_\s]+.*)?$/i,'').replace(/(?:[-_\s]+)?(?:Sheet\d*|工作表).*?(?:行|row|R)\s*\d+.*$/i,'').trim()||t('部署组件')}
watch([keyword,quick],()=>page.value=1)
const detailTab=ref('connection'),detailLoading=ref(false)
let detailRequest=0,loadRequest=0
const states:Record<string,string>={get not_deployed(){return t('未部署')},get deploying(){return t('部署中')},get deployed(){return t('已部署')},get update_pending(){return t('待更新')},get failed(){return t('部署失败')},get disabled(){return t('已停用')}}
const environments:Record<string,string>={get development(){return t('开发')},get test(){return t('测试')},get staging(){return t('预发布')},get production(){return t('生产')},get custom(){return t('自定义')}}
const managedProjects=computed(()=>customerDeploymentProjects(store.projectOptions,store.projectCustomers,store.user?.id,props.customerId).filter(project=>!props.projectId||project.id===props.projectId))
const projectMembers=computed(()=>{const project=store.projects.find(p=>p.id===form.project_id);return store.users.filter(u=>!project?.members||project.members.some((m:Row)=>m.user_id===u.id))})
const customers=computed(()=>store.customerOptions.filter(c=>store.projectCustomers.some(r=>r.project_id===form.project_id&&r.customer_id===c.id)))
const textFields=[{key:'startup_instructions',get label(){return t('启动说明')}},{key:'backup_instructions',get label(){return t('备份说明')}},{key:'restart_instructions',get label(){return t('重启说明')}},{key:'update_instructions',get label(){return t('更新说明')}},{key:'build_instructions',get label(){return t('打包说明')}},{key:'notes',get label(){return t('备注')}}]
async function load(){const request=++loadRequest;loading.value=true;try{const result=await api('/deployments'+query({project_id:props.projectId||(props.customerId?undefined:store.projectId),customer_id:props.customerId||store.customerId,project_customer_id:props.projectCustomerId}));if(request===loadRequest)rows.value=result}catch(e){if(request===loadRequest)ElMessage.error((e as Error).message)}finally{if(request===loadRequest)loading.value=false}}
async function open(row?:Row,group?:Row){
 if(!canEdit.value||saving.value||(row&&!canEditRow(row)))return
 fixedPair.value=group||null
 const request=++detailRequest
 detailTab.value=row?'connection':'basic'
 detailLoading.value=!!row
 dialog.value=true
 clearSource()
 revealed.value={}
 clearServer.value=false
 clearDatabase.value=false
 editing.value=row?.id||''
 Object.keys(form).forEach(k=>delete form[k])
 Object.assign(form,{project_id:props.projectId||(managedProjects.value.some(p=>p.id===store.projectId)?store.projectId:managedProjects.value[0]?.id)||'',customer_id:props.customerId||null,project_customer_id:props.projectCustomerId||null,name:'',environment:'production',status:'not_deployed',deployer_ids:[],implementation_owner_ids:[],server_ip:'',server_username:'',server_password:'',database_address:'',database_username:'',database_password:'',database_schema:'',deploy_directory:'',backup_instructions:'',startup_instructions:'',restart_instructions:'',update_instructions:'',build_instructions:'',notes:''})
 if(group)Object.assign(form,{project_id:group.project_id,customer_id:group.customer_id,project_customer_id:group.project_customer_id||null})
 if(!row)return
 try{
  const result=await api('/deployments/'+row.id)
  if(request!==detailRequest||!dialog.value)return
  if(!canEditRow(result)){
   // 打开档案期间权限发生变化，只保留最新的只读摘要。
   rows.value=rows.value.map(item=>item.id===row.id?result:item)
   dialog.value=false
   return
  }
  Object.assign(form,result)
 }catch(e){
  if(request===detailRequest){
   ElMessage.error((e as Error).message)
   dialog.value=false
   await load()
  }
 }finally{
  if(request===detailRequest)detailLoading.value=false
 }
}
async function save(){if(!dialog.value||!canEdit.value||(editing.value&&!canEditRow(form))||detailLoading.value||saving.value)return;if(!form.project_id||!form.customer_id||!form.name.trim()){ElMessage.warning(t('请选择已关联的项目、客户并填写实施名称'));return}if(props.customerId&&(!managedProjects.value.some(p=>p.id===form.project_id)&&!editing.value)){ElMessage.warning(t('请选择当前客户关联且由你负责的项目'));return}if(props.customerId)form.customer_id=props.customerId;if(props.projectId)form.project_id=props.projectId;if(props.projectCustomerId)form.project_customer_id=props.projectCustomerId;saving.value=true;try{const keys=['project_id','customer_id','project_customer_id','name','environment','status','deployer_ids','implementation_owner_ids','server_ip','server_username','database_address','database_username','database_schema','deploy_directory',...textFields.map(f=>f.key)];const data=Object.fromEntries(keys.map(k=>[k,form[k]]));for(const kind of ['server','database'])if(form[kind+'_password'])data[kind+'_password']=form[kind+'_password'];if(assignmentsLocked.value){delete data.project_id;delete data.customer_id;delete data.project_customer_id;delete data.deployer_ids;delete data.implementation_owner_ids}if(clearServer.value)data.server_password=null;if(clearDatabase.value)data.database_password=null;if(editing.value)data.expected_version=form.version;await api('/deployments'+(editing.value?'/'+editing.value:''),editing.value?'PATCH':'POST',data);dialog.value=false;await load();ElMessage.success(t('实施信息已保存'))}catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}}
let sourceRequest=0
function clearSource(){sourceRequest++;sourceOpen.value=false;sourceText.value='';sourceLoading.value=false}
async function viewSource(){if(!dialog.value||!canEditRow(form)||!editing.value||sourceLoading.value)return;const request=++sourceRequest,id=editing.value;sourceLoading.value=true;sourceOpen.value=true;try{const result=await api('/deployments/'+id+'/reveal','POST',{kind:'source'});if(request===sourceRequest&&dialog.value&&editing.value===id)sourceText.value=readableDeploymentSource(result.source||'')}catch(e){if(request===sourceRequest){ElMessage.error((e as Error).message);sourceOpen.value=false}}finally{if(request===sourceRequest)sourceLoading.value=false}}
async function reveal(kind:string){if(!dialog.value||!canEditRow(form)||!editing.value||revealing.value)return;const id=editing.value,request=detailRequest;revealing.value=kind;try{const data=await api('/deployments/'+id+'/reveal','POST',{kind});if(dialog.value&&editing.value===id&&request===detailRequest)revealed.value[kind]=data.password??data[kind+'_password']??''}catch(e){if(request===detailRequest)ElMessage.error((e as Error).message)}finally{revealing.value=''}}
watch(canEdit,allowed=>{
 if(allowed)return
 // 切换到只读角色时，丢弃还在返回的详情和先前显示过的凭据。
 detailRequest++
 dialog.value=false
 detailLoading.value=false
 editing.value=''
 clearSource()
 revealed.value={}
 Object.keys(form).forEach(key=>delete form[key])
},{flush:'sync'})
watch(sourceOpen,value=>{if(!value){sourceRequest++;sourceText.value='';sourceLoading.value=false}})
watch(()=>[store.projectId,store.customerId,props.customerId,props.projectId,props.projectCustomerId],()=>{
 page.value=1
 groupOpen.value=false
 selectedGroupId.value=''
 dialog.value=false
 load()
})
watch(dialog,value=>{if(!value){detailRequest++;detailLoading.value=false;clearSource();revealed.value={};form.server_password='';form.database_password=''}})
watch(()=>form.project_id,()=>{if(editing.value)return;if(!props.projectCustomerId&&!fixedPair.value)form.project_customer_id=null;if(!props.customerId&&!fixedPair.value&&!customers.value.some(customer=>customer.id===form.customer_id))form.customer_id=null})
onMounted(load)
</script>
<template>
 <div class="panel list-workspace deployments-workspace">
  <ListPageHeader>
   <template #actions>
    <el-input class="list-keyword-input" v-model="keyword" :placeholder="t('搜索项目、客户、服务器或目录')" :aria-label="t('搜索实施信息')" clearable/>
    <el-button v-if="canEdit&&managedProjects.length" type="primary" @click="open()">{{ t('新增实施配置') }}</el-button>
   </template>
   <QuickFilters v-model="quick" :options="quickOptions" :label="t('实施快捷筛选')"/>
  </ListPageHeader>
  <p v-if="!loading&&!filteredGroups.length" class="empty-group muted" role="status">{{keyword||quick!=='all'?t('没有匹配的实施档案'):t('暂无可见实施档案')}}</p>
  <el-table v-else :data="pagedRows" :default-sort="tableSort" @sort-change="onSortChange" v-loading="loading" height="100%">
 <el-table-column :label="t('项目 / 客户')" min-width="190"><template #default="{row}"><strong>{{nameOf(store.projects,row.project_id)}}</strong><div class="muted small">{{row.customer_id?nameOf(store.customers,row.customer_id):t('未关联客户')}}</div></template></el-table-column>
 <el-table-column prop="environment_label" :label="t('环境')" min-width="100" show-overflow-tooltip/>
 <el-table-column prop="status_label" :label="t('整体部署状态')" min-width="160" show-overflow-tooltip/>
 <el-table-column :label="t('实施负责人')" min-width="125"><template #default="{row}">{{row.implementation_owner_names.join('、')||t('未分配')}}</template></el-table-column>
 <el-table-column :label="t('部署人员')" min-width="125"><template #default="{row}">{{row.deployer_names.join('、')||t('未填写')}}</template></el-table-column>
 <el-table-column :label="t('组件 / 服务器')" width="120"><template #default="{row}">{{row.components.length}} / {{row.server_count}}</template></el-table-column>
 <el-table-column prop="updated_at" :label="t('最近维护')" sortable="custom" min-width="175"><template #default="{row}">{{fmtDate(row.updated_at)}}</template></el-table-column>
 <el-table-column :label="t('操作')" width="100"><template #default="{row}"><el-button text @click="openGroup(row)">{{ t('查看档案') }}</el-button></template></el-table-column></el-table>
 <el-pagination v-if="filteredGroups.length>10" v-model:current-page="page" v-model:page-size="pageSize" :total="filteredGroups.length" :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next, jumper"/></div>
 <el-dialog v-model="groupOpen" :title="activeGroup?nameOf(store.projects,activeGroup.project_id)+' / '+nameOf(store.customers,activeGroup.customer_id)+t(' · 实施档案'):t('实施档案')" width="min(1180px,96vw)" align-center append-to-body destroy-on-close>
 <template v-if="activeGroup"><div class="section-toolbar"><span class="muted">{{activeGroup.components.length}} {{ t('个配置组件 ·') }} {{activeGroup.server_count}} {{ t('台服务器 ·') }} {{activeGroup.status_label}}<template v-if="!groupHasEditableRows"> · {{ t('只读') }}</template></span><el-button v-if="canEdit&&managedProjects.some(p=>p.id===activeGroup?.project_id)" type="primary" @click="open(undefined,activeGroup)">{{ t('新增服务器 / 组件') }}</el-button></div>
 <el-table :data="activeGroup.components" max-height="min(58vh,560px)">
  <el-table-column :label="t('组件')" min-width="160"><template #default="{row}">{{componentName(row)}}</template></el-table-column>
  <el-table-column :label="t('环境 / 状态')" min-width="130"><template #default="{row}">{{environments[row.environment]||row.environment}} / {{states[row.status]||row.status}}</template></el-table-column>
  <el-table-column :label="groupHasEditableRows?t('服务器 / 账号'):t('服务器')" min-width="155">
   <template #default="{row}"><div>{{row.server_ip||'—'}}</div><span v-if="canEditRow(row)" class="muted">{{row.server_username||t('未填账号')}}</span></template>
  </el-table-column>
  <el-table-column v-if="groupHasEditableRows" :label="t('数据库 / 账号')" min-width="155">
   <template #default="{row}"><template v-if="canEditRow(row)"><div>{{row.database_address||'—'}}</div><span class="muted">{{row.database_username||t('未填账号')}}</span></template><span v-else>—</span></template>
  </el-table-column>
  <el-table-column prop="deploy_directory" :label="t('部署路径')" min-width="170" show-overflow-tooltip/>
  <el-table-column :label="t('最近部署')" min-width="170"><template #default="{row}">{{fmtDate(row.last_deployed_at)}}</template></el-table-column>
  <el-table-column v-if="groupHasEditableRows" :label="t('操作')" width="110">
   <template #default="{row}"><el-button v-if="canEditRow(row)" text @click="open(row)">{{ t('查看 / 编辑') }}</el-button><span v-else class="muted">{{ t('只读') }}</span></template>
  </el-table-column>
 </el-table></template>
 </el-dialog>
 <el-dialog v-if="canEdit" v-model="dialog" :title="editing?t('实施信息与维护'):t('新增实施信息')" width="min(1120px,96vw)" align-center class="implementation-editor compact-editor-dialog" :close-on-press-escape="!saving" :show-close="!saving" :close-on-click-modal="false" append-to-body destroy-on-close>
 <div v-if="editing&&form.has_source_document" class="implementation-source"><span class="muted">{{form.source_reference?.file_name||form.source_reference?.file||t('已归档原始部署说明')}}</span><el-button text :loading="sourceLoading" @click="viewSource">{{ t('查看原始部署说明') }}</el-button></div>
 <el-form label-position="top" :disabled="saving||form.can_edit===false" @submit.prevent="save" v-loading="detailLoading"><el-tabs v-model="detailTab">
 <el-tab-pane :label="t('项目与人员')" name="basic"><div class="implementation-grid">
 <el-form-item :label="t('项目 *')"><el-select filterable v-model="form.project_id" :disabled="!!editing||!!projectId||!!fixedPair"><el-option v-for="p in managedProjects" :key="p.id" :label="p.name" :value="p.id"/></el-select></el-form-item>
 <el-form-item :label="t('客户 *')"><el-select filterable v-model="form.customer_id" :disabled="!!fixedPair||!!customerId||assignmentsLocked"><el-option v-for="c in customers" :key="c.id" :label="c.name" :value="c.id"/></el-select></el-form-item>
 <el-form-item :label="t('实施名称 *')"><el-input v-model="form.name"/></el-form-item>
 <el-form-item :label="t('环境')"><el-select filterable v-model="form.environment"><el-option v-for="(label,key) in environments" :key="key" :label="label" :value="key"/></el-select></el-form-item>
 <el-form-item :label="t('部署状态')"><el-select filterable v-model="form.status"><el-option v-for="(label,key) in states" :key="key" :label="label" :value="key"/></el-select></el-form-item>
 <el-form-item :label="t('客户实施负责人')"><el-select v-model="form.implementation_owner_ids" multiple filterable :disabled="assignmentsLocked"><el-option v-for="u in projectMembers" :key="u.id" :label="store.assignmentLabel(u)" :value="u.id"/></el-select></el-form-item>
 <el-form-item :label="t('部署完成人员')"><el-select v-model="form.deployer_ids" multiple filterable :disabled="assignmentsLocked"><el-option v-for="u in projectMembers" :key="u.id" :label="store.assignmentLabel(u)" :value="u.id"/></el-select></el-form-item>
 </div></el-tab-pane>
 <el-tab-pane :label="t('服务器与数据库')" name="connection"><div class="implementation-grid">
 <el-form-item :label="t('服务器 IP')"><el-input v-model="form.server_ip"/></el-form-item>
 <el-form-item :label="t('服务器账号')"><el-input v-model="form.server_username" autocomplete="off"/></el-form-item>
 <el-form-item :label="t('服务器密码')"><el-input v-model="form.server_password" autocomplete="off"/><el-checkbox v-if="editing&&form.has_server_password" v-model="clearServer">{{ t('清除服务器密码') }}</el-checkbox></el-form-item>
 <el-form-item :label="t('数据库地址')"><el-input v-model="form.database_address"/></el-form-item>
 <el-form-item :label="t('数据库账号')"><el-input v-model="form.database_username" autocomplete="off"/></el-form-item>
 <el-form-item :label="t('数据库密码')"><el-input v-model="form.database_password" autocomplete="off"/><el-checkbox v-if="editing&&form.has_database_password" v-model="clearDatabase">{{ t('清除数据库密码') }}</el-checkbox></el-form-item>
 <el-form-item :label="t('数据库模式 / Schema')"><el-input v-model="form.database_schema"/></el-form-item>
 <el-form-item :label="t('部署位置')" class="implementation-wide"><el-input v-model="form.deploy_directory" type="textarea" :rows="2" resize="none"/></el-form-item>
 </div><p class="muted small">{{ t('账号、密码和路径直接供当前授权人员查看、复制；修改后保存即可，清除密码需勾选清除。') }}</p></el-tab-pane>
 <el-tab-pane :label="t('运维说明')" name="operations"><div class="implementation-notes"><el-form-item v-for="field in textFields" :key="field.key" :label="field.label"><el-input v-model="form[field.key]" type="textarea" :rows="3" resize="none"/></el-form-item></div></el-tab-pane>
 </el-tabs><div class="implementation-footer"><span v-if="form.updated_at" class="muted small">{{ t('最近保存') }} {{fmtDate(form.updated_at)}} · v{{form.version}} {{ t('· 最近部署') }} {{fmtDate(form.last_deployed_at)}}</span><div class="inline-controls"><el-button @click="dialog=false">{{ t('关闭') }}</el-button><el-button v-if="form.can_edit!==false" native-type="submit" type="primary" :loading="saving">{{ t('保存实施信息') }}</el-button></div></div></el-form></el-dialog>
 <el-dialog v-if="canEdit" v-model="sourceOpen" :title="t('原始部署说明（只读）')" width="min(960px,95vw)" :close-on-click-modal="false" append-to-body destroy-on-close @closed="clearSource"><el-alert :title="t('仅当前项目负责人和本条客户实施负责人可查看。附件内容不在文本中展开。')" type="info" :closable="false"/><pre v-loading="sourceLoading" class="file-preview preserve-text">{{sourceText||t('正在读取原始说明…')}}</pre></el-dialog>
</template>

<style scoped>
.empty-group{margin:52px auto;font-size:14px}
.implementation-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:0 18px}.implementation-grid .el-form-item,.implementation-notes .el-form-item{margin-bottom:14px}.implementation-grid .el-select{width:100%}.implementation-wide{grid-column:span 2}.implementation-notes{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 18px}.implementation-source{display:flex;justify-content:space-between;align-items:center;gap:12px;font-size:12px}.implementation-footer{display:flex;justify-content:space-between;align-items:center;gap:12px;border-top:1px solid #e6ebe4;padding-top:14px;margin-top:8px}.implementation-footer>.inline-controls{margin-left:auto}.implementation-editor :deep(.el-tabs__content){min-height:325px}.implementation-grid :deep(.el-checkbox){height:24px;font-size:12px}.implementation-notes :deep(.el-textarea__inner){line-height:1.6}
@media(max-width:850px){.implementation-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.implementation-wide{grid-column:span 2}.implementation-footer{flex-wrap:wrap}.implementation-editor :deep(.el-tabs__content){min-height:0}}
@media(max-width:560px){.implementation-grid,.implementation-notes{grid-template-columns:1fr}.implementation-wide{grid-column:auto}.implementation-footer>span{width:100%}}
</style>
