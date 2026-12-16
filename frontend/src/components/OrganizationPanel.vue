<script setup lang="ts">
import {t} from '../i18n'
import Offboarding from './Offboarding.vue'
import Dashboard from './Dashboard.vue'
import OrganizationMemberDialog from './OrganizationMemberDialog.vue'
import OrganizationMailSender from './OrganizationMailSender.vue'

import CustomersPanel from './CustomersPanel.vue'
import QuickFilters from './QuickFilters.vue'
import {useQuickFilter} from '../composables/useQuickFilters'
import {computed,onMounted,reactive,ref,watch} from 'vue';import {ElMessage,ElMessageBox} from 'element-plus';import {Plus} from '@element-plus/icons-vue';import {api} from '../api/client';import {useWorkspace} from '../stores/workspace';import {type Row,fmtDate,nameOf,parseSkills,types,today} from '../domain'
import {usePagination} from '../composables/usePagination'
import {matchesKeyword} from '../composables/useKeywordFilter'
import {sortedTableRows} from '../composables/tableSort'
const store=useWorkspace(),tab=ref('users'),dialog=ref(''),saving=ref(false),form=reactive<Row>({}),editing=ref(''),availability=ref<Row[]>([]),relation=ref(''),related=ref<Row|null>(null)
const readOnly=computed(()=>!store.user||store.user.role==='viewer')
const admin=computed(()=>store.user?.role==='admin')
const sections=computed(()=>[
 ['overview',t('协作概览')],['users',t('成员档案')],...(admin.value?[['offboarding',t('权限与离职')]]:[]),
 ['teams',t('团队')],['projects',t('项目与授权')],['templates',t('字段模板')],['milestones',t('里程碑')],['availability',t('可用性')]
])
watch(admin,allowed=>{if(!allowed&&tab.value==='offboarding')tab.value='users'})
const originalEntity=ref<Row|null>(null)
const senderInvalid=ref(false)
const statusBusy=ref('')
const people=computed(()=>new Map(store.users.map(u=>[u.id,u])))
const soleProjectManagers=computed(()=>{
 const result=new Set<string>()
 for(const p of store.projects){
  const ids=(p.manager_ids||[]).filter((id:string)=>people.value.get(id)?.role!=='viewer')
  if(ids.length===1)result.add(ids[0])
 }
 return result
})
function loginHelp(id:string){
 if(id===store.user?.id)return t('不能停用当前账号。')
 if(soleProjectManagers.value.has(id))return t('该成员是项目唯一负责人。停用只限制登录，负责人身份和已有分工不变。可另设一位能登录的负责人。')
 return t('停用只限制登录，不改变成员的任务分配、项目授权和可用性。')
}
function leaderLabel(id:string){
 const user=people.value.get(id)
 return user?userLabel(user):t('未提供姓名')
}
const roleLabels:Record<string,string>={get admin(){return t('管理员')},get manager(){return t('主管')},get member(){return t('成员')},get viewer(){return t('只读成员')}}
function mayManage(row:Row,project:boolean){
 const id=store.user?.id
 if(!id||readOnly.value)return false
 if(admin.value)return true
 if(project&&row.manager_ids?.includes(id))return true
 return !!row.members?.some((m:Row)=>m.user_id===id&&m.role==='manager')
}
const managedProjects=computed(()=>store.projectOptions.filter(p=>mayManage(p,true)))
const managedTeams=computed(()=>store.teams.filter(t=>mayManage(t,false)))
const editableUsers=computed(()=>{
 const ids=new Set([store.user?.id])
 for(const row of [...managedProjects.value,...managedTeams.value]){
  for(const m of row.members||[])ids.add(m.user_id)
 }
 return store.users.filter(u=>admin.value||ids.has(u.id))
})
function canCreate(kind:string){
 if(readOnly.value)return false
 if(kind==='users'||kind==='teams')return admin.value
 if(kind==='templates')return admin.value||store.user?.role==='manager'
 if(kind==='projects')return admin.value||store.user?.role==='manager'||managedProjects.value.length>0
 if(kind==='milestones')return managedProjects.value.length>0
 return kind==='availability'
}
const teamManagers=computed(()=>store.users.filter(u=>['admin','manager'].includes(u.role)||u.id===originalEntity.value?.manager_id))
const projectManagers=computed(()=>store.users.filter(u=>u.role!=='viewer'||originalEntity.value?.manager_ids?.includes(u.id)))
function userLabel(u:Row){return u.name+(u.active===false?t('（登录已停用）'):'')}
async function toggleProjectStatus(row:Row){
 if(statusBusy.value||!mayManage(row,true)||saving.value)return
 const current=store.projects.find(p=>p.id===row.id)
 if(!current||!mayManage(current,true))return
 const status=current.status==='paused'?'active':'paused',actor=store.user?.id
 statusBusy.value=row.id
 try{
  const saved=await api('/projects/'+row.id,'PATCH',{status})
  if(actor!==store.user?.id)return
  const target=store.projects.find(p=>p.id===row.id)
  if(target)target.status=saved?.status||status
  ElMessage.success(status==='paused'?t('项目已暂停'):t('项目已恢复进行'))
 }catch(e){ElMessage.error((e as Error).message)}
 finally{statusBusy.value=''}
}
// 仅调整项目卡片，保留共享项目选择器和建单默认项目的次序。
const projectGrid=ref<HTMLElement>()
const projectNewestFirst=ref(true)
const hasLegacyProjects=computed(()=>store.projects.some(p=>!p.created_at))
const projectCards=computed(()=>{
 // 旧项目创建日期为空，后端按入库顺序提供。先反转副本，作为缺失或相同时间的次序。
 const rows=projectNewestFirst.value?[...store.projects].reverse():store.projects
 return sortedTableRows(rows,{prop:'created_at',order:projectNewestFirst.value?'descending':'ascending'})
})
function toggleProjectSort(){
 projectNewestFirst.value=!projectNewestFirst.value
 page.value=1
}
const activeRows=computed(()=>tab.value==='users'?store.users:tab.value==='projects'?projectCards.value:tab.value==='teams'?store.teams:tab.value==='templates'?store.templates:tab.value==='milestones'?store.milestones:availability.value)
const keyword=ref('')
const visibleProjects=computed(()=>store.projects.filter(project=>(!store.projectId||project.id===store.projectId)&&(!store.customerId||store.projectCustomers.some(link=>link.project_id===project.id&&link.customer_id===store.customerId))))
function scopeMatches(row:Row){
 if(!store.projectId&&!store.customerId)return true
 const scopedProjects=visibleProjects.value
 if(!scopedProjects.length&&tab.value!=='templates')return false
 if(tab.value==='projects')return scopedProjects.some(project=>project.id===row.id)
 if(tab.value==='milestones')return scopedProjects.some(project=>project.id===row.project_id)
 if(tab.value==='teams'){const known=scopedProjects.filter(project=>Array.isArray(project.team_ids));return !known.length||known.some(project=>project.team_ids.includes(row.id))}
 if(['users','availability'].includes(tab.value)){const known=scopedProjects.filter(project=>Array.isArray(project.members));return !known.length||known.some(project=>project.members.some((member:Row)=>member.user_id===(tab.value==='users'?row.id:row.user_id)))}
 return true
}
function searchFields(row:Row){
 if(tab.value==='users')return [row.name,row.username,row.email,row.responsibilities,row.skills,row.role,roleLabels[row.role]]
 if(tab.value==='projects')return [row.name,row.git_url,row.description,row.status==='paused'?t('已暂停'):t('进行中'),(row.manager_ids||[]).map((id:string)=>nameOf(store.users,id))]
 if(tab.value==='teams')return [row.name,nameOf(store.users,row.manager_id),(row.members||[]).map((member:Row)=>member.name||nameOf(store.users,member.user_id))]
 if(tab.value==='templates')return [row.name,types[row.type],JSON.stringify(row.fields||[])]
 if(tab.value==='milestones')return [row.name,nameOf(store.projects,row.project_id),row.due_date]
 return [nameOf(store.users,row.user_id),row.start_date,row.end_date,row.reason]
}
const keywordRows=computed(()=>activeRows.value.filter(row=>scopeMatches(row)&&matchesKeyword(keyword.value,...searchFields(row))))
const {quick,quickOptions,filteredRows}=useQuickFilter(keywordRows,()=>{
 if(tab.value==='users')return [{value:'enabled',get label(){return t('登录已启用')},matches:(row:Row)=>row.active!==false},{value:'available',get label(){return t('可接任务')},matches:(row:Row)=>row.available!==false},{value:'disabled',get label(){return t('登录已停用')},matches:(row:Row)=>row.active===false},{value:'mine',get label(){return t('本人')},matches:(row:Row)=>row.id===store.user?.id}]
 if(tab.value==='projects')return [{value:'mine',get label(){return t('我负责')},matches:(row:Row)=>(row.manager_ids||[]).includes(store.user?.id)||(row.members||[]).some((member:Row)=>member.user_id===store.user?.id&&member.role==='manager')},{value:'active',get label(){return t('进行中')},matches:(row:Row)=>row.status!=='paused'},{value:'paused',get label(){return t('已暂停')},matches:(row:Row)=>row.status==='paused'},{value:'missing_git',get label(){return t('缺少Git地址')},matches:(row:Row)=>!String(row.git_url||'').trim()}]
 if(tab.value==='teams')return [{value:'managed',get label(){return t('我负责')},matches:(row:Row)=>row.manager_id===store.user?.id},{value:'joined',get label(){return t('我加入')},matches:(row:Row)=>row.manager_id===store.user?.id||(row.members||[]).some((member:Row)=>member.user_id===store.user?.id)}]
 if(tab.value==='templates')return [{value:'development',get label(){return t('开发任务')},matches:(row:Row)=>row.type==='development'},{value:'document',get label(){return t('文件任务')},matches:(row:Row)=>['document','file'].includes(row.type)}]
 if(tab.value==='milestones')return [{value:'overdue',get label(){return t('日期已过')},matches:(row:Row)=>!!row.due_date&&row.due_date<today()},{value:'upcoming',get label(){return t('未到期')},matches:(row:Row)=>!!row.due_date&&row.due_date>=today()}]
 return [{value:'mine',get label(){return t('本人')},matches:(row:Row)=>row.user_id===store.user?.id},{value:'current',get label(){return t('当前生效')},matches:(row:Row)=>row.start_date<=today()&&row.end_date>=today()}]
})
const {page,pageSize,pagedRows,tableSort,onSortChange,resetSort}=usePagination(filteredRows)
watch(tab,()=>{keyword.value='';projectNewestFirst.value=true;resetSort()})
watch([page,pageSize,quick,keyword,projectNewestFirst],()=>{
 if(projectGrid.value)projectGrid.value.scrollTop=0
},{flush:'post'})
watch(keyword,()=>page.value=1);watch(quick,()=>page.value=1);watch(()=>[store.projectId,store.customerId],()=>page.value=1)
const updatingUser=ref('')
async function updateUserFlag(row:Row,key:'active'|'available',value:boolean){
 if(!admin.value||updatingUser.value||(key==='active'&&row.id===store.user?.id&&!value))return
 updatingUser.value=row.id
 try{await api('/users/'+row.id,'PATCH',{[key]:value});await store.refresh();ElMessage.success(key==='active'&&!value?t('登录已停用，负责人身份和现有分工不变'):t('成员状态已更新'))}catch(e){ElMessage.error((e as Error).message)}finally{updatingUser.value=''}
}
const resetSecret=ref(''),resetName=ref('')
async function resetPassword(row:Row){if(!admin.value||saving.value)return;try{await ElMessageBox.confirm(t('重置后该成员须使用新临时密码登录并修改密码。'),t('重置密码'),{confirmButtonText:t('确认重置'),cancelButtonText:t('取消')});saving.value=true;const result=await api('/users/'+row.id+'/reset-password','POST');resetSecret.value=result.temp_password;resetName.value=row.name;await refresh()}catch(e){if(e!=='cancel'&&e!=='close')ElMessage.error((e as Error).message)}finally{saving.value=false}}
const titles:Record<string,string>={get customers(){return t('客户与分支')},get users(){return t('成员档案')},get teams(){return t('团队')},get projects(){return t('项目')},get templates(){return t('字段模板')},get milestones(){return t('里程碑')},get availability(){return t('请假与不可用时段')}}
function open(kind:string,row?:Row){
 if(readOnly.value||saving.value||(!row&&!canCreate(kind)))return
 if(row&&['teams','projects'].includes(kind)&&!mayManage(row,kind==='projects'))return
 if(kind==='projects'&&statusBusy.value)return
 senderInvalid.value=false
 originalEntity.value=row?JSON.parse(JSON.stringify(row)):null
 dialog.value=kind;editing.value=row?.id||'';Object.keys(form).forEach(k=>delete form[k]);Object.assign(form,{status:'active',name:'',username:'',git_url:'',email:'',password:'',role:'member',active:true,email_verified:false,skills:[],skills_text:'',weekly_capacity:40,available:true,responsibilities:'',manager_id:store.user?.id,description:'',team_ids:[],manager_ids:[],type:'development',fields_text:'[]',version:1,project_id:managedProjects.value[0]?.id||'',user_id:editableUsers.value[0]?.id||'',start_date:'',end_date:'',due_date:'',reason:''},row?JSON.parse(JSON.stringify(row)):{});if(row?.weekly_capacity!==undefined)form.weekly_capacity=row.weekly_capacity/60;form.skills_text=(form.skills||[]).join(', ');form.fields_text=JSON.stringify(form.fields||[],null,2)}
async function save(){
 if(saving.value||readOnly.value||!dialog.value)return
 if(senderInvalid.value){ElMessage.warning(t('请重新选择发件人或使用默认发件人'));return}
 if(!editing.value&&!canCreate(dialog.value))return
 if(editing.value&&['teams','projects'].includes(dialog.value)){
  const project=dialog.value==='projects'
  const current=(project?store.projects:store.teams).find(item=>item.id===editing.value)
  if(!current||!mayManage(current,project)){ElMessage.warning(t('当前已没有管理权限，请刷新后重试'));return}
 }
 if(['users','teams','projects','templates','milestones'].includes(dialog.value)&&!String(form.name||'').trim()){ElMessage.warning(t('请填写名称'));return}if(dialog.value==='projects'&&!form.manager_ids?.some((id:string)=>people.value.get(id)?.role!=='viewer')){ElMessage.warning(t('请选择至少一位项目负责人'));return}if(dialog.value==='availability'&&(!form.user_id||!form.start_date||!form.end_date||form.end_date<form.start_date)){ElMessage.warning(t('请选择成员并填写有效起止日期'));return}if(dialog.value==='milestones'&&!form.project_id){ElMessage.warning(t('请选择所属项目'));return}saving.value=true;try{let data:Row
 if(dialog.value==='users'){
  const profileKeys=['skills','weekly_capacity','available','responsibilities']
  const keys=store.user?.role==='admin'?['name','username','role','active',...profileKeys]:profileKeys
  data=Object.fromEntries(keys.map(key=>[key,form[key]]))
  data.skills=parseSkills(form.skills_text);data.weekly_capacity=Math.round(Number(form.weekly_capacity)*60)
  if(store.user?.role==='admin')data.username=form.username||(!editing.value?form.name:null)
  if(editing.value){const original=originalEntity.value||{};data=Object.fromEntries(Object.entries(data).filter(([key,value])=>JSON.stringify(value??null)!==JSON.stringify(original[key]??null)))}
  else if(store.user?.role==='admin')data.email=form.email||null
  if(store.user?.role==='admin'&&form.password&&(editing.value||form.password!=='123456'))data.password=form.password
  if(editing.value&&!Object.keys(data).length){dialog.value='';ElMessage.info(t('没有需要保存的修改'));return}
 }else if(dialog.value==='teams'||dialog.value==='projects'){
  const project=dialog.value==='projects'
  const fields=project?['name','status','manager_ids','description','git_url']:['name']
  const senderKey=project?'mail_account_id':'default_mail_account_id'
  if(!editing.value)fields.push(project?'team_ids':'manager_id')
  data=Object.fromEntries(fields.map(key=>[key,form[key]]))
  // 未选择新发件人时，不回写旧的授权关系。显式清空则提交 null。
  if((form[senderKey]||null)!==(originalEntity.value?.[senderKey]||null))data[senderKey]=form[senderKey]||null
  if(editing.value){
   data=Object.fromEntries(Object.entries(data).filter(([key,value])=>
    JSON.stringify(value??null)!==JSON.stringify(originalEntity.value?.[key]??null)))
   if(!Object.keys(data).length){dialog.value='';ElMessage.info(t('没有需要保存的修改'));return}
  }
 }else{
  data={...form};delete data.skills_text;delete data.fields_text;delete data.id;delete data.created_at
  if(dialog.value==='templates'){try{data.fields=JSON.parse(form.fields_text)}catch{ElMessage.warning(t('字段定义必须是合法 JSON'));return}}
 }
 const createdProject=dialog.value==='projects'&&!editing.value
 await api('/'+dialog.value+(editing.value?'/'+editing.value:''),editing.value?'PATCH':'POST',data)
 ElMessage.success(t('已保存'))
 dialog.value=''
 await refresh()
 if(createdProject&&tab.value==='projects'){
  projectNewestFirst.value=true
  page.value=1
  if(projectGrid.value)projectGrid.value.scrollTop=0
 }
 }catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}}

async function refresh(){await store.refresh();try{availability.value=await api('/availability')}catch{availability.value=[]}}
const relationRow=computed(()=>{
 const rows=relation.value==='team_member'?store.teams:store.projects
 return rows.find(r=>r.id===related.value?.id)
})
function openRelation(kind:string,row:Row){
 if(saving.value||!['team_member','project_member','project_team'].includes(kind))return
 if(kind==='project_team'&&!mayManage(row,true))return
 relation.value=kind
 related.value=row
 form.team_id=store.teams[0]?.id||''
}
async function inviteTeam(){
 const row=relationRow.value
 if(saving.value||relation.value!=='project_team'||!row||!mayManage(row,true))return
 if(!form.team_id){ElMessage.warning(t('请选择协作团队'));return}
 saving.value=true
 try{
  await api('/projects/'+row.id+'/teams','POST',{team_id:form.team_id})
  relation.value=''
  ElMessage.success(t('团队已邀请'))
  await refresh()
 }catch(e){ElMessage.error((e as Error).message)}
 finally{saving.value=false}
}
onMounted(refresh)
</script>
<template><div class="panel list-workspace organization-panel">
 <el-tabs class="org-tabs" v-model="tab">
  <el-tab-pane v-for="[key,label] in sections" :key="key" :label="label" :name="key"/>
 </el-tabs>
 <select class="org-sections" v-model="tab" :aria-label="t('团队与项目')">
  <option v-for="[key,label] in sections" :key="key" :value="key">{{label}}</option>
 </select>
 <div v-if="tab==='overview'" style="min-height:0;overflow:auto;flex:1"><Dashboard organization/></div><Offboarding v-else-if="tab==='offboarding'&&admin" :key="store.user?.id"/><template v-else><div v-if="tab!=='customers'" class="section-toolbar" :class="{'project-toolbar':tab==='projects'}"><div><h3>{{titles[tab]}}
 <button v-if="tab==='projects'" class="creation-sort" type="button" @click="toggleProjectSort"
  :aria-label="projectNewestFirst?t('创建时间降序，切换为升序'):t('创建时间升序，切换为降序')">
  {{ t('创建时间') }} <span aria-hidden="true">{{projectNewestFirst?'↓':'↑'}}</span>
 </button>
</h3><p class="muted small">{{{users:admin?t('停用只限制登录，仍可分配任务，也会保留项目负责人身份。'):t('查看成员的职责、技能和可用时间。'),teams:t('团队决定主责归属，项目权限决定协作边界。'),projects:hasLegacyProjects?t('旧项目未记录创建时间，排在新项目之后，按入库')+(projectNewestFirst?t('倒序'):t('正序'))+t('排列。'):t('一个项目可邀请多个团队和成员，授权后方可参与。'),templates:t('按任务类型维护结构化填报字段。'),milestones:t('用关键日期汇总项目目标。'),availability:t('不可用时段将影响成员推荐。')}[tab as string]}}</p></div><div class="inline-controls"><el-input class="list-keyword-input" v-model="keyword" :placeholder="t('搜索{section}关键词',{section:titles[tab]||t('列表')})" :aria-label="t('搜索组织列表')" clearable/><el-button v-if="canCreate(tab)" type="primary" :icon="Plus" @click="open(tab)">{{ t('新增{section}',{section:titles[tab]}) }}</el-button></div></div><QuickFilters v-model="quick" :options="quickOptions" :label="t('组织快捷筛选')"/><CustomersPanel v-if="tab==='customers'"/><el-table v-else-if="tab==='users'" key="users" :data="pagedRows" :default-sort="tableSort" @sort-change="onSortChange" height="100%"><el-table-column :label="t('成员')" min-width="180"><template #default="{row}"><div class="person-cell"><span class="person-dot">{{row.name.slice(0,1)}}</span><div><b>{{row.name}}</b><div class="muted small">{{row.username||t('未设置用户名')}} · {{row.email||t('未绑定邮箱')}}</div></div></div></template></el-table-column><el-table-column :label="t('角色')" width="105"><template #default="{row}">{{roleLabels[row.role]||row.role}}</template></el-table-column><el-table-column prop="responsibilities" :label="t('职责')" min-width="150" show-overflow-tooltip/><el-table-column :label="t('技能')" min-width="180"><template #default="{row}"><el-tag v-for="s in row.skills||[]" :key="s" class="tag-gap" size="small" effect="plain">{{s}}</el-tag></template></el-table-column><el-table-column prop="weekly_capacity" :label="t('容量')" sortable="custom" width="110"><template #default="{row}">{{row.weekly_capacity/60}} {{ t('h/周') }}</template></el-table-column><el-table-column :label="t('登录 / 可用性')" width="148">
<template #default="{row}">
 <el-tag v-if="row.active===false" type="info" size="small">{{ t('登录已停用') }}</el-tag>
 <el-tag :type="row.available!==false?'success':'warning'" size="small">{{row.available!==false?t('可接任务'):t('暂不可用')}}</el-tag>
</template>
</el-table-column><el-table-column v-if="store.user?.role==='admin'" :label="t('登录 / 可接任务')" width="150"><template #default="{row}"><el-switch :model-value="row.active!==false" :loading="updatingUser===row.id" :disabled="!!updatingUser||row.id===store.user?.id" :title="loginHelp(row.id)" inline-prompt :active-text="t('启用')" :inactive-text="t('停用')" :aria-label="row.name+t('的登录权限')" @change="updateUserFlag(row,'active',$event===true)"/><el-switch :model-value="row.available!==false" :disabled="!!updatingUser" :aria-label="row.name+t('的可接任务状态')" inline-prompt :active-text="t('可接')" :inactive-text="t('暂停')" @change="updateUserFlag(row,'available',$event===true)"/></template></el-table-column><el-table-column v-if="!readOnly" :label="t('操作')" width="190"><template #default="{row}"><el-button v-if="editableUsers.some(u=>u.id===row.id)" text type="primary" @click="open('users',row)">{{ t('编辑') }}</el-button><el-button v-if="store.user?.role==='admin'" text :disabled="saving" @click="resetPassword(row)">{{ t('重置临时密码') }}</el-button></template></el-table-column></el-table><div v-else-if="tab==='teams'" class="entity-grid list-cards"><article v-for="team in pagedRows" :key="team.id" class="entity-card"><div class="project-monogram">{{team.name.slice(0,1)}}</div><h3>{{team.name}}</h3><p>{{ t('团队主管：') }}{{leaderLabel(team.manager_id)}}</p><p class="muted small">{{(team.members||[]).map((m:Row)=>m.name||nameOf(store.users,m.user_id)).join('、')||t('成员关系由授权配置维护')}}</p><div class="entity-actions">
 <el-button v-if="mayManage(team,false)" @click="open('teams',team)">{{ t('编辑团队') }}</el-button>
 <el-button type="primary" plain @click="openRelation('team_member',team)">{{mayManage(team,false)?t('添加成员'):t('查看成员')}}</el-button>
</div></article></div><div v-else-if="tab==='projects'" ref="projectGrid" class="entity-grid list-cards project-cards"><article v-for="p in pagedRows" :key="p.id" class="entity-card"><header class="project-heading">
 <div class="project-monogram">{{p.name.slice(0,1)}}</div>
 <time v-if="p.created_at" :datetime="p.created_at" :title="t('创建时间 ')+fmtDate(p.created_at)+t('（北京时间）')">
  {{ t('创建于') }} {{fmtDate(p.created_at).slice(0,16)}}
 </time>
</header><h3>{{p.name}} <el-tag size="small" :type="p.status==='paused'?'warning':'success'">{{p.status==='paused'?t('已暂停'):t('进行中')}}</el-tag></h3><p>{{ t('项目负责人：') }}{{(p.manager_ids||[]).map(leaderLabel).join("、")||t('待设置')}}</p><p class="muted small preserve-text">Git：{{p.git_url||t('待配置')}}</p><p class="preserve-text">{{p.description||t('暂无项目说明')}}</p><div class="entity-actions">
 <el-button v-if="mayManage(p,true)" :disabled="!!statusBusy" @click="open('projects',p)">{{ t('编辑') }}</el-button>
 <el-button @click="openRelation('project_member',p)">{{mayManage(p,true)?t('授权成员'):t('查看成员')}}</el-button>
 <template v-if="mayManage(p,true)">
  <el-button type="primary" plain @click="openRelation('project_team',p)">{{ t('邀请团队') }}</el-button>
  <el-button :type="p.status==='paused'?'primary':'warning'" plain
   :loading="statusBusy===p.id" :disabled="!!statusBusy||saving" @click="toggleProjectStatus(p)">
   {{p.status==='paused'?t('恢复进行'):t('暂停项目')}}
  </el-button>
 </template>
</div></article></div><el-table v-else-if="tab==='templates'" :data="pagedRows" height="100%"><el-table-column prop="name" :label="t('模板名称')"/><el-table-column :label="t('类型')"><template #default="{row}">{{types[row.type]||row.type}}</template></el-table-column><el-table-column prop="version" :label="t('版本')"/><el-table-column :label="t('字段')"><template #default="{row}">{{JSON.stringify(row.fields)}}</template></el-table-column><el-table-column v-if="canCreate('templates')" :label="t('操作')" width="90"><template #default="{row}"><el-button text type="primary" @click="open('templates',row)">{{ t('编辑') }}</el-button></template></el-table-column></el-table><el-table v-else-if="tab==='milestones'" key="milestones" :data="pagedRows" :default-sort="tableSort" @sort-change="onSortChange" height="100%"><el-table-column prop="name" :label="t('里程碑')"/><el-table-column :label="t('项目')"><template #default="{row}">{{nameOf(store.projects,row.project_id)}}</template></el-table-column><el-table-column prop="due_date" :label="t('目标日期')" sortable="custom" min-width="128"/></el-table><el-table v-else key="availability" :data="pagedRows" :default-sort="tableSort" @sort-change="onSortChange" height="100%"><el-table-column :label="t('成员')"><template #default="{row}">{{nameOf(store.users,row.user_id)}}</template></el-table-column><el-table-column prop="start_date" :label="t('开始')" sortable="custom" min-width="120"/><el-table-column prop="end_date" :label="t('结束')" sortable="custom" min-width="120"/><el-table-column prop="reason" :label="t('原因')"/></el-table><el-pagination v-model:current-page="page" v-model:page-size="pageSize" :total="filteredRows.length" :page-sizes="[10,20,50,100]" :pager-count="5" layout="total, sizes, prev, pager, next, jumper"/></template></div>
<el-dialog :model-value="!!dialog&&!readOnly" :title="t(editing?'编辑{section}':'新增{section}',{section:titles[dialog]})" width="min(940px,96vw)" class="compact-editor-dialog organization-editor" align-center :close-on-press-escape="!saving" :show-close="!saving" @close="!saving&&(dialog='')" :close-on-click-modal="false"><el-form label-position="top" :disabled="saving" @submit.prevent="save"><template v-if="dialog==='users'"><div class="form-grid"><el-form-item :label="t('姓名 *')"><el-input v-model="form.name" :disabled="store.user?.role!=='admin'"/></el-form-item><el-form-item :label="t('用户名')"><el-input v-model="form.username" :disabled="store.user?.role!=='admin'"/></el-form-item><el-form-item :label="t('邮箱（可空，由本人绑定）')"><el-input v-model="form.email" type="email" :disabled="!!editing||store.user?.role!=='admin'"/></el-form-item><el-form-item v-if="store.user?.role==='admin'" :label="editing?t('新密码（留空保持）'):t('初始密码（默认123456）')"><el-input v-model="form.password" type="password" show-password autocomplete="new-password"/></el-form-item><el-form-item v-if="store.user?.role==='admin'" :label="t('系统角色')"><el-select filterable v-model="form.role"><el-option :label="t('成员')" value="member"/>
<el-option :label="t('只读成员')" value="viewer"/><el-option :label="t('主管')" value="manager"/><el-option :label="t('组织管理员')" value="admin"/></el-select>
<p v-if="form.role==='viewer'" class="muted small">{{ t('可查看全组织业务数据，只能新建和维护自己创建的任务。') }}</p></el-form-item></div><el-form-item :label="t('职责说明')"><el-input v-model="form.responsibilities" type="textarea" :rows="2"/></el-form-item><el-form-item :label="t('技能标签（逗号分隔）')"><el-input v-model="form.skills_text" :placeholder="t('Python, Vue, 数据治理')"/></el-form-item><el-form-item :label="t('每周可用工时（小时）')"><el-input-number v-model="form.weekly_capacity" :min="0" :max="168"/></el-form-item>
<div class="user-controls">
 <el-checkbox v-if="admin" v-model="form.active" :disabled="editing===store.user?.id">{{ t('允许登录') }}</el-checkbox>
 <el-checkbox v-model="form.available">{{ t('可接任务') }}</el-checkbox>
 <p v-if="admin">{{loginHelp(editing)}}</p>
</div>
</template>
<template v-else-if="dialog==='teams'">
 <el-form-item :label="t('团队名称')" required><el-input v-model="form.name"/></el-form-item>
 <el-form-item :label="t('主管')">
  <el-select v-model="form.manager_id" filterable :disabled="!!editing">
   <el-option v-for="u in teamManagers" :key="u.id" :label="userLabel(u)" :value="u.id"/>
  </el-select>
 </el-form-item>
 <el-form-item :label="t('默认发件人')">
  <OrganizationMailSender :key="editing" v-model="form.default_mail_account_id" :project="false"
   :team-ids="editing?[editing]:[]" :creating-team="!editing"/>
 </el-form-item>
</template>
<template v-else-if="dialog==='projects'">
 <el-form-item :label="t('项目名称')" required><el-input v-model="form.name"/></el-form-item>
 <el-form-item :label="t('项目负责人（可多选）')" required>
  <el-select v-model="form.manager_ids" :placeholder="t('请选择至少一位负责人')" multiple filterable>
   <el-option v-for="u in projectManagers" :key="u.id" :label="userLabel(u)" :value="u.id"/>
  </el-select>
 </el-form-item>
 <el-form-item :label="t('项目状态')">
  <el-select filterable v-model="form.status">
   <el-option :label="t('进行中')" value="active"/><el-option :label="t('已暂停')" value="paused"/>
  </el-select>
  <p class="muted small">{{ t('暂停项目不参与业务统计，任务原始状态保留。') }}</p>
 </el-form-item>
 <el-form-item class="project-repository" :label="t('Git 仓库地址')"><el-input v-model="form.git_url" :placeholder="t('https://... 或 git@host:group/repo.git')"/></el-form-item>
 <el-form-item v-if="!editing" :label="t('授权主责团队')">
  <el-select filterable v-model="form.team_ids" multiple>
   <el-option v-for="t in managedTeams" :key="t.id" :label="t.name" :value="t.id"/>
  </el-select>
 </el-form-item>
 <el-form-item :label="t('项目发件人')">
  <OrganizationMailSender :key="editing" v-model="form.mail_account_id" project :team-ids="form.team_ids||[]"
   @invalid="senderInvalid=$event"/>
 </el-form-item>
 <el-form-item :label="t('项目说明')" class="project-description">
  <el-input v-model="form.description" type="textarea" :rows="4"/>
 </el-form-item>
</template>
<template v-else-if="dialog==='templates'"><el-form-item :label="t('模板名称')"><el-input v-model="form.name"/></el-form-item><el-form-item :label="t('任务类型')"><el-select filterable v-model="form.type"><el-option v-for="(label,value) in types" :key="value" :label="label" :value="value"/></el-select></el-form-item><el-form-item :label="t('字段定义（JSON 数组）')"><el-input v-model="form.fields_text" type="textarea" :rows="8" :placeholder="t('[{&quot;key&quot;:&quot;scope&quot;,&quot;label&quot;:&quot;工作范围&quot;,&quot;required&quot;:true}]')"/></el-form-item></template><template v-else-if="dialog==='milestones'"><el-form-item :label="t('里程碑名称')"><el-input v-model="form.name"/></el-form-item><el-form-item :label="t('所属项目')"><el-select filterable v-model="form.project_id"><el-option v-for="p in managedProjects" :key="p.id" :label="p.name" :value="p.id"/></el-select></el-form-item><el-form-item :label="t('目标日期')"><el-date-picker v-model="form.due_date" value-format="YYYY-MM-DD"/></el-form-item></template><template v-else-if="dialog==='availability'"><el-form-item :label="t('成员')"><el-select filterable v-model="form.user_id"><el-option v-for="u in editableUsers" :key="u.id" :label="userLabel(u)" :value="u.id"/></el-select></el-form-item><div class="form-grid"><el-form-item :label="t('开始日期')"><el-date-picker v-model="form.start_date" value-format="YYYY-MM-DD"/></el-form-item><el-form-item :label="t('结束日期')"><el-date-picker v-model="form.end_date" value-format="YYYY-MM-DD"/></el-form-item></div><el-form-item :label="t('说明')"><el-input v-model="form.reason"/></el-form-item></template><div class="dialog-actions"><el-button :disabled="saving" @click="dialog=''">{{ t('取消') }}</el-button><el-button native-type="submit" type="primary" :loading="saving">{{ t('保存') }}</el-button></div></el-form></el-dialog>

<OrganizationMemberDialog v-if="relation&&relation!=='project_team'&&relationRow"
 :key="relation+relationRow.id" :row="relationRow" :project="relation==='project_member'"
 :editable="mayManage(relationRow,relation==='project_member')" @close="relation=''"/>
<el-dialog :model-value="relation==='project_team'&&!!relationRow&&mayManage(relationRow,true)" :title="related?.name+t(' · 邀请团队')"
 width="min(460px,96vw)" :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @close="!saving&&(relation='')">
 <el-form label-position="top" :disabled="saving" @submit.prevent="inviteTeam">
  <el-form-item :label="t('协作团队')">
   <el-select filterable v-model="form.team_id"><el-option v-for="t in store.teams" :key="t.id" :label="t.name" :value="t.id"/></el-select>
  </el-form-item>
  <div class="dialog-actions">
   <el-button @click="relation=''">{{ t('取消') }}</el-button>
   <el-button native-type="submit" type="primary" :loading="saving">{{ t('确认授权') }}</el-button>
  </div>
 </el-form>
</el-dialog>
<el-dialog :model-value="!!resetSecret" :title="resetName+t(' · 临时密码')" width="540px" :close-on-click-modal="false" @close="resetSecret=''"><el-alert :title="t('临时密码仅在此显示一次，请妥善交付本人。首次登录必须修改。')" type="warning" :closable="false"/><el-input :model-value="resetSecret" readonly class="spaced-input"/></el-dialog></template>

<style scoped>
.org-sections{display:none}
@media(max-width:760px){
 .organization-panel>.org-tabs{display:none}
 .org-sections{display:block;flex:none;margin:10px 0;padding:7px 10px;border:1px solid var(--el-border-color);border-radius:4px;background:#fff;color:inherit;font:inherit;max-width:100%}
}
.organization-panel>.section-toolbar{padding-inline:0;margin-bottom:6px}
.organization-panel>.el-pagination{padding-inline:0;flex-wrap:wrap;row-gap:6px}
@media(min-width:901px){.project-repository{grid-column:span 2}}
.project-toolbar h3,.project-heading{display:flex;align-items:center;gap:12px}
.project-heading{justify-content:space-between;flex-wrap:wrap}
.project-heading time{color:#64766e;font-size:12px;font-variant-numeric:tabular-nums}
.creation-sort{display:inline-flex;align-items:center;gap:4px;padding:3px 8px;background:#edf5f1;border:1px solid #d3e7df;border-radius:5px;color:#206653;font:inherit;font-weight:500;font-size:12px;line-height:18px;cursor:pointer}
.creation-sort:hover{background:#dcf0e8}
.creation-sort span{font-size:15px;line-height:1}
.organization-panel>.section-toolbar .inline-controls{display:flex;flex-wrap:nowrap;max-width:100%;min-width:0}
.organization-panel>.section-toolbar .list-keyword-input{min-width:0;width:260px;max-width:100%}
.user-controls{grid-column:1/-1;display:flex;align-items:center;flex-wrap:wrap;gap:4px 18px}
.user-controls .el-checkbox{margin:0}
.user-controls p{margin:0;color:#556d62;font-size:12px;line-height:1.6}
.project-cards .entity-card{min-width:0;overflow-wrap:anywhere}
.project-cards .entity-card p{color:#586d62}
.project-description{grid-column:1/-1}
.project-cards .entity-card{display:flex;flex-direction:column}
.project-cards .entity-actions{margin-top:auto;padding-top:14px;gap:6px}
.project-cards .entity-actions .el-button{margin:0;font-size:12px;padding:6px 9px}
.project-cards .entity-actions .el-button--warning{color:#8a5416}
.project-cards .entity-actions .el-button--warning:hover{color:#fff;background:#955610;border-color:#955610}
@media(max-width:640px){
 .organization-panel>.section-toolbar .inline-controls{width:100%}
 .organization-panel>.section-toolbar .list-keyword-input{flex:1;width:0}
 .project-cards .entity-card{padding:16px}
 .organization-panel>.el-pagination{justify-content:space-between}
 .organization-panel>.el-pagination :deep(.el-pagination__sizes),
 .organization-panel>.el-pagination :deep(.el-pagination__jump){display:none}
 .organization-panel>.el-pagination :deep(.el-pager li),
 .organization-panel>.el-pagination :deep(button){min-width:24px;margin:0}
}
@media(max-width:370px){
 .organization-panel>.el-pagination :deep(.el-pagination__total){display:none}
}
</style>
