<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,watch} from 'vue'
import {ElMessage,ElMessageBox} from 'element-plus'
import {Plus,Refresh} from '@element-plus/icons-vue'
import {api} from '../api/client'
import {t} from '../i18n'
import {useWorkspace} from '../stores/workspace'
import {usePagination} from '../composables/usePagination'
import {matchesKeyword} from '../composables/useKeywordFilter'
import {leaveLabel,leaveRange,overlapsLeave} from '../leave'
import {calendarDay} from '../workCalendar'
import type {Row} from '../domain'

const store=useWorkspace(),records=ref<Row[]>([]),members=ref<Row[]>([])
const period=ref('current'),keyword=ref(''),team=ref(''),today=ref(calendarDay(new Date()))
const busy=ref(false),loading=ref(false),failure=ref(''),form=ref<Row|null>(null)
const readOnly=computed(()=>store.user?.role==='viewer')
const teams=computed(()=>store.teams.filter(team=>team.members?.length))
const active=(row:Row)=>overlapsLeave(row,today.value,today.value)
const filteredRows=computed(()=>{
 const ids=teams.value.find(row=>row.id===team.value)?.members.map((m:Row)=>m.user_id)
 return records.value.filter(row=>(!ids||ids.includes(row.user_id))&&
  (period.value==='all'||(period.value==='today'?active(row):period.value==='mine'?row.user_id===store.user?.id:
   period.value==='past'?row.end_date<today.value:row.end_date>=today.value))&&
  matchesKeyword(keyword.value,row.user_name,leaveLabel(row.kind),row.start_date,row.end_date,row.reason))
})
const {pagedRows,page,pageSize,onSortChange,tableSort}=usePagination(filteredRows)
watch([keyword,team,period],()=>page.value=1)
let request=0
async function load(){
 const current=++request,account=store.user?.id
 loading.value=true
 failure.value=''
 try{
  const rows=await api('/availability')
  if(current!==request||account!==store.user?.id)return
  records.value=rows
  today.value=calendarDay(new Date())
  // 选人、日历和工位只用排期，维护备注留在本页。
  store.leavePeriods=records.value.filter(r=>r.end_date>=today.value).map(
   ({id,user_id,user_name,kind,start_date,end_date})=>({id,user_id,user_name,kind,start_date,end_date}))
  const choices=readOnly.value?[]:await api('/availability/members')
  if(current===request&&account===store.user?.id)members.value=choices
 }catch(e){
  if(current===request)failure.value=(e as Error).message
 }finally{if(current===request)loading.value=false}
}
onMounted(load)
onUnmounted(()=>{request++})
function edit(row?:Row){
 if(readOnly.value||busy.value||(row&&!row.can_manage))return
 form.value=row?{...row}:{user_id:store.user?.id,kind:'leave',start_date:today.value,end_date:today.value,reason:''}
}
function startChanged(start:string){
 if(form.value&&start&&(!form.value.end_date||form.value.end_date<start))form.value.end_date=start
}
async function save(){
 const data=form.value
 if(!data||busy.value||readOnly.value)return
 const {id,user_id,kind,start_date,end_date,reason,version}=data
 if(!start_date||!end_date||start_date>end_date){ElMessage.warning(t('请填写有效的起止日期'));return}
 busy.value=true
 try{
  await api('/availability'+(id?'/'+id:''),id?'PATCH':'POST',{
    ...(id?{expected_version:version}:{user_id}),kind,start_date,end_date,reason
  })
  form.value=null
  if(!id){period.value=end_date<today.value?'past':'current';team.value='';keyword.value=''}
  await load()
  ElMessage.success(t('假期记录已更新'))
 }catch(e){ElMessage.error((e as Error).message)}
 finally{busy.value=false}
}
async function remove(row:Row){
 if(!row.can_manage||readOnly.value||busy.value)return
 try{
  await ElMessageBox.confirm(t('撤销 {name} 的假期记录？',{name:row.user_name})+' '+leaveRange(row),
   t('撤销假期'),{confirmButtonText:t('撤销'),cancelButtonText:t('取消'),type:'warning'})
 }catch{return}
 busy.value=true
 try{
  await api('/availability/'+row.id+'?expected_version='+row.version,'DELETE')
  await load()
  ElMessage.success(t('假期记录已撤销'))
 }catch(e){ElMessage.error((e as Error).message)}
 finally{busy.value=false}
}
</script>
<template>
 <section class="panel list-workspace leave-panel">
  <header class="leave-tools">
   <el-radio-group v-model="period" :aria-label="t('团队休假')">
    <el-radio-button value="current">{{t('当前及以后')}}</el-radio-button>
    <el-radio-button value="today">{{t('今天')}}</el-radio-button>
    <el-radio-button value="mine">{{t('本人')}}</el-radio-button>
    <el-radio-button value="past">{{t('已结束')}}</el-radio-button>
    <el-radio-button value="all">{{t('全部')}}</el-radio-button>
   </el-radio-group>
   <el-select v-if="teams.length>1" v-model="team" filterable clearable :placeholder="t('团队')" style="width:150px">
    <el-option v-for="item in teams" :key="item.id" :label="item.name" :value="item.id"/>
   </el-select>
   <el-input v-model="keyword" clearable :placeholder="t('搜索成员或假别')" style="width:190px"/>
   <el-button :icon="Refresh" :loading="loading" :aria-label="t('刷新')" @click="load"/>
   <el-button v-if="!readOnly" type="primary" :icon="Plus" :disabled="!members.length||busy" @click="edit()">{{t('登记假期')}}</el-button>
  </header>
  <el-alert v-if="failure" :title="failure" type="error" :closable="false"/>
  <el-table v-loading="loading" :data="pagedRows" height="100%" class="leave-table" :empty-text="t('暂无假期记录')"
   :default-sort="tableSort" @sort-change="onSortChange">
   <el-table-column prop="user_name" :label="t('成员')" sortable="custom" min-width="130"/>
   <el-table-column prop="kind" :label="t('假别')" width="135">
    <template #default="{row}">{{leaveLabel(row.kind)}} <el-tag v-if="active(row)" size="small" type="warning">{{t('今天')}}</el-tag></template>
   </el-table-column>
   <el-table-column prop="start_date" :label="t('开始')" sortable="custom" min-width="145"/>
   <el-table-column prop="end_date" :label="t('结束')" sortable="custom" min-width="145"/>
   <el-table-column v-if="pagedRows.some(r=>r.reason)" prop="reason" :label="t('备注')" min-width="160" show-overflow-tooltip/>
   <el-table-column v-if="!readOnly" width="155" align="right">
    <template #default="{row}"><template v-if="row.can_manage">
     <el-button text type="primary" :disabled="busy" @click="edit(row)">{{t('编辑')}}</el-button>
     <el-button text type="danger" :disabled="busy" @click="remove(row)">{{t('撤销')}}</el-button>
    </template></template>
   </el-table-column>
  </el-table>
  <div class="leave-cards" v-loading="loading">
   <p v-if="!loading&&!pagedRows.length" class="muted">{{t('暂无假期记录')}}</p>
   <article v-for="row in pagedRows" :key="row.id">
    <div><strong>{{row.user_name}}</strong> · {{leaveLabel(row.kind)}} <el-tag v-if="active(row)" size="small" type="warning">{{t('今天')}}</el-tag>
     <div>{{leaveRange(row,today)}}</div><small v-if="row.reason" class="muted">{{row.reason}}</small>
    </div>
    <div v-if="row.can_manage&&!readOnly">
     <el-button link type="primary" :disabled="busy" @click="edit(row)">{{t('编辑')}}</el-button>
     <el-button link type="danger" :disabled="busy" @click="remove(row)">{{t('撤销')}}</el-button>
    </div>
   </article>
  </div>
  <el-pagination v-if="filteredRows.length>pageSize" v-model:current-page="page" :page-size="pageSize" :total="filteredRows.length" layout="prev, pager, next"/>
 </section>
 <el-dialog v-if="form" :model-value="true" width="min(460px,95vw)" :title="form.id?t('修改假期'):t('登记假期')"
  :close-on-click-modal="false" :show-close="!busy" :close-on-press-escape="!busy" @close="form=null">
  <el-form label-position="top" :disabled="busy" @submit.prevent="save">
   <el-form-item v-if="members.length>1" :label="t('成员')">
    <el-select v-model="form.user_id" filterable :disabled="!!form.id"><el-option v-for="p in members" :key="p.id" :label="p.name" :value="p.id"/></el-select>
   </el-form-item>
   <el-form-item :label="t('假别')"><el-radio-group v-model="form.kind">
    <el-radio-button value="leave">{{t('请假')}}</el-radio-button><el-radio-button value="vacation">{{t('休假')}}</el-radio-button>
   </el-radio-group></el-form-item>
   <div class="leave-dates">
    <el-form-item :label="t('开始日期')"><el-date-picker v-model="form.start_date" :clearable="false" value-format="YYYY-MM-DD" @change="startChanged"/></el-form-item>
    <el-form-item :label="t('结束日期')"><el-date-picker v-model="form.end_date" :clearable="false" value-format="YYYY-MM-DD" :disabled-date="(date:Date)=>calendarDay(date)<form!.start_date"/></el-form-item>
   </div>
   <el-form-item :label="t('备注')"><el-input v-model="form.reason" type="textarea" maxlength="1000" :placeholder="t('假期备注仅本人及有维护权限的人可见')"/></el-form-item>
  </el-form>
  <template #footer><el-button :disabled="busy" @click="form=null">{{t('取消')}}</el-button>
   <el-button type="primary" :loading="busy" @click="save">{{t('保存')}}</el-button></template>
 </el-dialog>
</template>
<style scoped>
.leave-panel.panel{padding:14px}
.leave-tools,.leave-cards article{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.leave-tools{margin-bottom:12px}
.leave-tools .el-button+.el-button{margin-left:auto}
.leave-dates{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.leave-dates :deep(.el-date-editor.el-input){width:100%}
.leave-cards{display:none;overflow:auto}
.leave-cards article{justify-content:space-between;padding:12px 0;line-height:1.8;border-bottom:1px solid var(--el-border-color-lighter);overflow-wrap:anywhere}
@media(max-width:760px){
 .leave-panel.panel{padding:10px}
 .leave-tools{gap:8px}
 .leave-tools :is(.el-input,.el-select){flex:1;min-width:112px}
 .leave-tools :deep(.el-select){max-width:120px}
 .leave-panel .leave-table{display:none}
 .leave-cards{display:block}
 .leave-tools :deep(.el-radio-button__inner){padding:8px 9px}
 .leave-tools .el-radio-group{width:100%}
}
</style>
