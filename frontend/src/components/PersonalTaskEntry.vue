<script setup lang="ts">
import {computed,onBeforeUnmount,reactive,ref,watch} from 'vue'
import {ElMessage} from 'element-plus'
import {api,ApiError} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {today,types,type Row} from '../domain'
import {t} from '../i18n'
import {completionIntent,projectMatch,shiftDay,todoDateSuggestion} from '../personal'
import {useWorkspace} from '../stores/workspace'
import {calendarDay} from '../workCalendar'
import {syncDesktopDraft} from '../desktop'

const props=defineProps<{day?:string,disabled?:boolean,hiddenTrigger?:boolean,todo?:boolean,inline?:boolean,embedded?:boolean,compactLabel?:boolean}>()
const emit=defineEmits<{saved:[row:Row],open:[id:string],cancel:[],record:[]}>()
const store=useWorkspace()
const visible=ref(false),busy=ref(false),error=ref(''),duplicate=ref<Row>()
const titleInput=ref<{focus:()=>void}>()
function empty(){
 return {title:'',project_id:'',owner_team_id:'',customer_id:'',completed_on:'',due_date:'',type:'development',summary:''}
}
const form=reactive(empty())
const projects=computed(()=>store.projectOptions.filter(p=>!p.status||p.status==='active'))
const allowed=computed(()=>!!store.user&&!store.user.agent_id&&!store.user.delegated_by&&
 store.user.role!=='viewer'&&projects.value.length>0)
const project=computed(()=>projects.value.find(p=>p.id===form.project_id))
const teams=computed(()=>store.teams.filter(team=>project.value?.team_ids?.includes(team.id)))
const missingTeam=computed(()=>!!project.value&&!project.value.team_ids?.length)
const dirty=computed(()=>!!(form.title.trim()||form.summary.trim()||form.due_date))
const draftKey=Symbol('personal-entry')
watch(dirty,enabled=>syncDesktopDraft(draftKey,enabled),{flush:'sync'})
onBeforeUnmount(()=>syncDesktopDraft(draftKey,false))
const converted=ref(false)
const isTodo=computed(()=>!!props.todo&&!converted.value)
const canConvert=computed(()=>isTodo.value&&
 !!(completionIntent(form.title)??completionIntent('补录 '+form.title)))
const caption=computed(()=>isTodo.value?t('添加待办'):t('补录已完成'))
const details=ref(false)
const dueHint=computed(()=>isTodo.value&&!form.due_date?todoDateSuggestion(form.title,today()):undefined)
const previousDate=ref<{raw:string,title:string,day:string}>()
const applied=computed(()=>previousDate.value&&form.due_date===previousDate.value.day&&form.title===previousDate.value.title)
function applyDue(){
 const hint=dueHint.value
 if(!hint)return
 previousDate.value={...hint,raw:form.title}
 form.title=hint.title
 form.due_date=hint.day
}
function undoDue(){
 if(!previousDate.value||!applied.value)return
 form.title=previousDate.value.raw
 form.due_date=''
 previousDate.value=undefined
}
const customers=computed(()=>store.customerOptions.filter(c=>store.projectCustomers.some(link=>
 link.project_id===form.project_id&&link.customer_id===c.id)))
let attempt={key:'',id:''}
let generation=0

type RecordContext={projectId?:string,teamId?:string,customerId?:string|null,summary?:string,type?:string}
function forRecord(){
 // 只有点击「补录已完成」才沿用标题、项目和说明。计划截止时间不能作为实际完成时间。
 return {title:form.title,context:{projectId:form.project_id,teamId:form.owner_team_id,customerId:form.customer_id,
   summary:form.summary,type:form.type}}
}
function chooseProject(id:string,context?:RecordContext){
 form.project_id=id
 const ids:string[]=project.value?.team_ids||[]
 const team=context?.teamId??store.teamId
 const client=context?context.customerId:store.customerId
 form.owner_team_id=team&&ids.includes(team)?team:ids.length===1?ids[0]!:''
 form.customer_id=client&&customers.value.some(c=>c.id===client)?client:''
}
let titlePending=false,bulkInput=false
const parsedTitle=ref<{raw:string,previousDay:string,title:string,day:string}>()
const canRestoreTitle=computed(()=>!!parsedTitle.value&&!isTodo.value&&
 form.title===parsedTitle.value.title&&form.completed_on===parsedTitle.value.day)
function restoreTitle(){
 const parsed=parsedTitle.value
 if(!parsed||!canRestoreTitle.value)return
 titlePending=bulkInput=false
 parsedTitle.value=undefined
 form.title=parsed.raw
 form.completed_on=parsed.previousDay
 titleInput.value?.focus()
}
function captureInput(event:Event){
 const input=event as InputEvent
 bulkInput=!input.isComposing&&(input.inputType==='insertFromPaste'||
   (input.inputType==='insertText'&&!form.title&&(input.data?.length||0)>1))
}
function readTitle(value:string,committed=!form.title&&value.length>1){
 parsedTitle.value=undefined
 titlePending=!isTodo.value&&!committed
 if(isTodo.value||titlePending){form.title=value;return}
 readCompleted(value)
}
function inputTitle(value:string){
 readTitle(value,bulkInput)
 bulkInput=false
}
function finishTitle(){
 if(titlePending)readTitle(form.title,true)
}
function readCompleted(raw:string){
 // 在补录表单里，用户已明确选择完成记录。整句粘贴直接预览，输入法分段上屏时等编辑结束。
 const previousDay=form.completed_on
 const value=completionIntent(raw)??completionIntent('补录 '+raw)??raw
 // “昨天的账单”描述内容。只有日期时等待填写工作名称，不生成名为“昨天”的任务。
 const match=/^(今天|昨天|前天|\d{4}-\d{2}-\d{2})(?:[，,：:\s]+|(?=[\u4e00-\u9fff])(?!的)|$)(.*)$/u.exec(value.trim())
 if(match){
  const date=match[1]!
  form.completed_on=date==='今天'?today():date==='昨天'?shiftDay(today(),-1):date==='前天'?shiftDay(today(),-2):date
  form.title=match[2]!.trim()
 }else form.title=value
 parsedTitle.value=form.title&&form.title!==raw?{raw,previousDay,title:form.title,day:form.completed_on}:undefined
}
let original:undefined|{title:string,parsed:string}
function convertCompleted(){
 if(busy.value||props.disabled||!canConvert.value)return
 // 首页仍使用可取消的补录预览。任务中心同步顶部选项。其余情况在当前弹窗内切换。
 if(props.inline||props.embedded){emit('record');return}
 converted.value=true
 changeKind(false)
}
function returnToTodo(){
 if(busy.value||!converted.value)return
 converted.value=false
 changeKind(true)
}
function changeKind(todo:boolean){
 titlePending=bulkInput=false
 parsedTitle.value=undefined
 error.value=''
 duplicate.value=undefined
 if(todo){
  if(original?.parsed===form.title)form.title=original.title
  original=undefined
 }else{
  const title=form.title
  if(!form.completed_on)form.completed_on=props.day&&props.day<=today()?props.day:today()
  readCompleted(title)
  original={title,parsed:form.title}
 }
}
watch(()=>props.todo,todo=>{if(props.embedded)changeKind(!!todo)})
function copyTitle(title:string){
 if(!form.title&&title)readTitle(title,true)
}
function reset(){
 converted.value=false
 original=undefined
 parsedTitle.value=undefined
 titlePending=bulkInput=false
 generation++
 visible.value=busy.value=false
 details.value=false
 previousDate.value=undefined
 error.value=''
 duplicate.value=undefined
 attempt={key:'',id:''}
 Object.assign(form,empty())
}
function openForm(text='',context?:RecordContext){
 if(!allowed.value||props.disabled||busy.value)return
 reset()
 const preferred=context?.projectId??store.projectId
 const selected=projects.value.some(p=>p.id===preferred)?preferred:''
 const only=projects.value.length===1?projects.value[0]!.id:''
 chooseProject(selected||(isTodo.value?only:projectMatch(projects.value,text,only)),context)
 if(context?.summary)form.summary=context.summary
 if(context?.type)form.type=context.type
 if(!isTodo.value)form.completed_on=props.day&&props.day<=today()?props.day:today()
 readTitle(text,true)
 details.value=!!form.summary||form.type!=='development'
 visible.value=true
}
function openExisting(){
 const id=duplicate.value?.task_id
 if(!id)return
 if(!props.inline)reset()
 emit('open',id)
}
function future(day:Date){return calendarDay(day)>today()}
async function save(){
 if(!visible.value||!allowed.value||props.disabled||busy.value)return
 finishTitle()
 const adding=isTodo.value
 if(!form.title.trim()){error.value=adding?t('请先写下要做的事'):t('请填写完成的工作');titleInput.value?.focus();return}
 if(!project.value){error.value=t('请选择项目');return}
 if(missingTeam.value)return
 if(!teams.value.some(team=>team.id===form.owner_team_id)){error.value=t('请选择主责团队');return}
 if(!adding&&(!form.completed_on||form.completed_on>today()||!Number.isFinite(Date.parse(form.completed_on))||
    new Date(form.completed_on).toISOString().slice(0,10)!==form.completed_on)){
  error.value=t('请填写今天或更早的完成日期')
  return
 }
 const body={
  project_id:form.project_id,owner_team_id:form.owner_team_id,title:form.title.trim(),type:form.type,
  ...(adding?{due_date:form.due_date||undefined}:{completed_on:form.completed_on}),
  customer_id:form.customer_id||undefined,summary:form.summary.trim()||undefined
 }
 const key=JSON.stringify(body)
 const current=generation
 busy.value=true
 error.value=''
 duplicate.value=undefined
 try{
  if(attempt.key!==key)attempt={key,id:newRequestId()}
  const result=await api(adding?'/tasks/add-todo':'/tasks/record-completed','POST',{...body,request_id:attempt.id})
  if(current!==generation)return
  store.rememberTask(result)
  reset()
  if(props.inline)openForm()
  ElMessage.success(adding?t('已添加到我的待办'):t('已补录到 {day}',{day:result.completed_at}))
  emit('saved',result)
 }catch(e){
  if(current!==generation)return
  error.value=(e as Error).message
  if(e instanceof ApiError&&e.code==='EXISTING_WORK')duplicate.value=e.details as Row
 }finally{if(current===generation)busy.value=false}
}
watch([()=>store.user?.id,()=>store.user?.role,()=>store.projectId,()=>store.customerId,()=>store.teamId],()=>{
 reset()
 if(props.inline||props.embedded)openForm()
},{flush:'sync',immediate:true})
watch(()=>props.disabled,disabled=>{if(props.inline&&!disabled&&!visible.value)openForm()})
watch(form,()=>{error.value='';duplicate.value=undefined},{flush:'sync'})
const panel=computed(()=>props.embedded?{}:props.inline?{class:'entry-inline'}:{
 modelValue:true,appendToBody:true,width:'min(500px,94vw)',title:caption.value,alignCenter:true,
 closeOnClickModal:false,closeOnPressEscape:!busy.value,showClose:!busy.value,
 onOpened:()=>titleInput.value?.focus(),onClose:reset
})
defineExpose({openForm,forRecord,dirty,busy,copyTitle,title:computed(()=>form.title)})
</script>
<template>
 <el-button v-if="allowed&&!hiddenTrigger&&!inline&&!embedded" :disabled="disabled" :aria-label="caption" @click="openForm()">{{compactLabel&&!isTodo?'Log work':caption}}</el-button>
 <component :is="inline||embedded?'section':'el-dialog'" v-if="visible" v-bind="panel">
  <el-form label-position="top" class="personal-entry" :disabled="busy" @submit.prevent="save">
   <h2 v-if="inline">{{t('今天打算做什么？')}}</h2>
   <el-form-item :label="inline?'':isTodo?t('要做什么'):t('做完了什么')" :required="!inline" @input.capture="captureInput">
    <el-input ref="titleInput" :model-value="form.title" maxlength="300" :size="inline?'large':'default'"
      :aria-label="isTodo?t('要做什么'):t('做完了什么')" :placeholder="isTodo?t('例如，核对本月账单，明天截止'):t('例如，昨天 修复名单导出')"
      @update:model-value="inputTitle" @change="finishTitle">
     <template #suffix>
      <el-button v-if="canRestoreTitle" link type="primary" @click="restoreTitle">{{t('恢复原文')}}</el-button>
     </template>
    </el-input>
   </el-form-item>
   <div v-if="canConvert||converted" class="date-choice" role="status">
    <template v-if="canConvert">
     <span>{{t('这件事已做完？')}}</span>
     <el-button type="primary" link @click="convertCompleted">{{t('改为补录')}}</el-button>
    </template>
    <el-button v-else type="primary" link @click="returnToTodo">{{t('改回待办')}}</el-button>
   </div>
   <div v-if="isTodo&&(dueHint||form.due_date&&!details)" class="date-choice" role="status">
    <el-button v-if="dueHint" type="primary" link @click="applyDue">{{t('将截止日期设为 {day}',{day:dueHint.day})}}</el-button>
    <template v-else>
     <span>{{t('截止日期')}}　{{form.due_date}}</span>
     <el-button v-if="applied" type="primary" link @click="undoDue">{{t('撤销')}}</el-button>
     <el-button v-else type="primary" link @click="details=true">{{t('修改')}}</el-button>
    </template>
   </div>
   <div class="entry-fields">
    <el-form-item v-if="!isTodo||projects.length!==1||!project" :label="t('所属项目')" required>
     <el-select :model-value="form.project_id" filterable :placeholder="t('选择项目')" @change="chooseProject">
      <el-option v-for="p in projects" :key="p.id" :label="p.name" :value="p.id"/>
     </el-select>
    </el-form-item>
    <el-form-item v-if="!isTodo" :label="t('实际完成日期')" required>
     <el-date-picker v-model="form.completed_on" type="date" value-format="YYYY-MM-DD" :clearable="false" :disabled-date="future" style="width:100%"/>
    </el-form-item>
    <el-form-item v-if="project&&!missingTeam&&project.team_ids.length>1" :label="t('主责团队')" required>
     <el-select v-model="form.owner_team_id" filterable :placeholder="t('请选择主责团队')">
      <el-option v-for="team in teams" :key="team.id" :label="team.name" :value="team.id"/>
     </el-select>
    </el-form-item>
    <el-form-item v-if="customers.length" :label="t('客户（可选）')">
     <el-select v-model="form.customer_id" clearable filterable :placeholder="t('选择客户')">
      <el-option v-for="c in customers" :key="c.id" :label="c.name" :value="c.id"/>
     </el-select>
    </el-form-item>
   </div>
   <p v-if="missingTeam" class="record-error" role="alert">{{t('请先联系项目负责人关联团队')}}</p>
   <p v-else-if="isTodo" class="entry-context">{{project?t('将发布到「{name}」，由你执行和验收。',{name:project.name}):t('将发布到所选项目，由你执行和验收。')}}<span>{{t('有权限的成员可以查看。')}}</span></p>
   <div v-if="details" class="entry-options">
    <div class="entry-fields">
     <el-form-item :label="t('任务类型')">
      <el-select v-model="form.type">
       <el-option v-for="(label,key) in types" :key="key" :value="key" :label="label"/>
      </el-select>
     </el-form-item>
     <el-form-item v-if="isTodo" :label="t('截止日期（可选）')">
      <el-date-picker v-model="form.due_date" type="date" value-format="YYYY-MM-DD" :placeholder="t('不设截止日期')" style="width:100%"/>
     </el-form-item>
    </div>
    <el-form-item :label="isTodo?t('任务说明（可选）'):t('成果说明（可选）')">
     <el-input v-model="form.summary" type="textarea" :rows="2" maxlength="10000"/>
    </el-form-item>
   </div>
   <p v-if="!isTodo" class="entry-context">{{t('仅登记本人完成的工作，不产生验收记录。已有任务请在原单提交。')}}</p>
   <p v-if="error" role="alert" class="record-error">{{error}}
    <el-button v-if="duplicate" text type="primary" @click="openExisting">{{t('打开原任务')}} {{duplicate.number}}</el-button>
   </p>
   <div class="record-actions">
    <el-button link class="entry-expand" :aria-expanded="details" @click="details=!details">
     {{details?t('收起选填项'):isTodo?t('类型、截止日期和说明'):t('类型和成果说明')}}
     <span aria-hidden="true" class="entry-chevron" :class="{expanded:details}"></span>
    </el-button>
    <el-button v-if="!inline" :disabled="busy" @click="embedded?emit('cancel'):reset()">{{t('取消')}}</el-button>
    <el-button native-type="submit" type="primary" :loading="busy" :disabled="disabled||!!duplicate||missingTeam">
     {{isTodo?t('加入我的待办'):t('保存完成记录')}}
    </el-button>
   </div>
  </el-form>
 </component>
</template>
<style scoped>
.personal-entry{min-width:0}
.date-choice{display:flex;align-items:center;gap:12px;font-size:13px;margin:-2px 0 12px}
.entry-chevron{box-sizing:border-box;margin:-3px 3px 0 8px;width:7px;height:7px;border:solid currentColor;border-width:0 1px 1px 0;transform:rotate(45deg)}
.entry-chevron.expanded{transform:rotate(225deg);margin-top:3px}
.entry-context span{display:inline-block}
.entry-fields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 16px}
.entry-fields :only-child{grid-column:1/-1}
.entry-context{font-size:13px;color:#566c65;line-height:1.6;margin:0;overflow-wrap:anywhere}
.entry-options{margin-top:10px}
.record-actions{display:flex;justify-content:flex-end;align-items:center;gap:8px;flex-wrap:wrap;margin-top:16px}
.record-actions .el-button{margin-left:0}
.entry-expand{margin-right:auto;color:var(--accent)}
.record-error{color:#993d26;margin:8px 0 0;overflow-wrap:anywhere}
.entry-inline h2{font-size:21px;font-weight:600;margin:0 0 18px;line-height:1.4}
.entry-inline .el-form-item{margin-bottom:12px}
.entry-inline .record-actions{margin-top:14px}
@media(max-width:550px){
 .entry-fields{grid-template-columns:1fr}
 .personal-entry .el-form-item{margin-bottom:12px}
 .record-actions .el-button{min-height:40px}
 .record-actions .entry-expand{flex:1 0 100%;justify-content:flex-start;min-height:32px}
 .record-actions{row-gap:6px;margin-top:10px}
 .entry-inline h2{font-size:19px}
}
</style>
