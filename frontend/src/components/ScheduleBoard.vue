<script setup lang="ts">
import {dayMark} from '../workCalendar'
import {useWorkCalendar} from '../composables/useWorkCalendar'
import {locale} from '../i18n'
import {fmtDate} from '../domain'
import {computed,onUnmounted,ref,watch} from 'vue'
import {useWorkspace} from '../stores/workspace'
import {ApiError,query} from '../api/client'
import {label as l,messageTerm,request,useAction,mergeEvents,shiftDays,shiftedDate,type Signal} from '../feature03'
import {statusLabel,today,type Row} from '../domain'

const emit=defineEmits<{select:[id:string]}>()
const props=defineProps<{initial:string;start?:string;end?:string}>()
const store=useWorkspace(), {busy,error,run}=useAction()
const project=ref(props.initial||store.projects[0]?.id||''), dates=ref(false), auto=ref(true)
const rows=ref<Row[]>([]), conflicts=ref<Row[]>([]), history=ref<Signal[]>([])
const selection=ref<string[]>([]), days=ref(1), reason=ref(''), at=ref(''), warning=ref('')
const start=ref(props.start||''),end=ref(props.end||'')
const month=ref((props.start||today()).slice(0,7))
const taskNames=computed(()=>new Map(rows.value.map(t=>[t.id,t.title])))
const dragging=ref<{id:string;version:number}>()
const preview=computed(()=>rows.value.filter(t=>selection.value.includes(t.id)).map(t=>({
 number:t.number, before:t.due_date, after:shiftedDate(t.due_date,days.value)
})))
function drop(day:string){
 const source=dragging.value
 dragging.value=undefined
 if(!source||busy.value)return
 const task=rows.value.find(t=>t.id===source.id&&t.version===source.version&&t.editable)
 if(!task)return
 const delta=shiftDays(task.due_date,day)
 if(!delta)return
 if(!selection.value.includes(task.id))selection.value=[task.id]
 days.value=delta
 reason.value=''
}
const {describe}=useWorkCalendar(project)
const calendar=computed(()=>{
 const [year,m]=month.value.split('-').map(Number)
 if(!year||!m)return []
 const offset=(new Date(Date.UTC(year,m-1,1)).getUTCDay()+6)%7
 return Array.from({length:new Date(Date.UTC(year,m,0)).getUTCDate()},(_,i)=>{
  const day=month.value+'-'+String(i+1).padStart(2,'0')
  return {day,...describe(day),offset:i===0?offset+1:undefined,tasks:rows.value.filter(t=>t.due_date===day)}
 })
})
const groups=computed(()=>{
 const grouped=new Map<string,Row[]>()
 for(const task of rows.value){
  const key=statusLabel(task.status)
  if(!grouped.has(key))grouped.set(key,[])
  grouped.get(key)!.push(task)
 }
 return [...grouped].sort(([a],[b])=>a.localeCompare(b))
})
let cursor='', epoch=0, timer:ReturnType<typeof setTimeout>
function clear(){
 dragging.value=undefined;reason.value='';cursor='';history.value=[];rows.value=[];conflicts.value=[];selection.value=[];at.value=''
}
async function load(reset=false){
 clearTimeout(timer)
 const id=++epoch, key=project.value
 if(reset)clear()
 if(!key)return
 let delay=document.hidden?60000:5000
 try{
  const page=await request('/events'+query({run_id:key,cursor}))
  if(id!==epoch)return
  const data=await request('/schedule'+query({project_id:key,start:start.value,end:end.value}))
  if(id!==epoch)return
  history.value=mergeEvents(history.value,page)
  const visible=new Set(data.tasks.map((t:Row)=>t.id))
  selection.value=selection.value.filter(i=>visible.has(i)&&rows.value.find(t=>t.id===i)?.version===data.tasks.find((t:Row)=>t.id===i)?.version)
  rows.value=data.tasks;conflicts.value=data.conflict_details
  at.value=page.as_of;cursor=page.next_cursor;warning.value=''
  if(page.has_more)delay=100
 }catch(e){
  if(id!==epoch)return
  warning.value=(e as Error).message
  if(e instanceof ApiError&&e.status>0&&e.status<500){
   clear()
   if(e.code==='CURSOR_EXPIRED')delay=100
   else return
  }
 }
 if(auto.value&&id===epoch)timer=setTimeout(()=>load(),delay)
}
function move(){
 const versions=Object.fromEntries(rows.value.filter(t=>selection.value.includes(t.id)).map(t=>[t.id,t.version]))
 if(!confirm(l('确认平移所选任务的所有计划日期？','Shift all planned dates for selected tasks?')))return
 run(async()=>{
  try{await request('/schedule','POST',{project_id:project.value,versions,days:days.value,reason:reason.value})}
  finally{selection.value=[];await load()}
 })
}
watch(project,()=>{emit('select',project.value);load(true)},{immediate:true})
watch([start,end],()=>{if(start.value)month.value=start.value.slice(0,7);load(true)})
watch(auto,()=>{if(auto.value)load();else clearTimeout(timer)})
onUnmounted(()=>{epoch++;clearTimeout(timer)})
</script>
<template>
 <div class="module03">
  <div class="controls">
   <label>{{l('项目','Project')}}<select v-model="project" :disabled="busy">
    <option v-for="p in store.projects" :key="p.id" :value="p.id">{{p.name}}</option>
   </select></label>
   <label>{{l('从','From')}}<el-date-picker v-model="start" value-format="YYYY-MM-DD" :disabled="busy" style="width:156px"/></label>
   <label>{{l('到','Through')}}<el-date-picker v-model="end" value-format="YYYY-MM-DD" :disabled="busy" style="width:156px"/></label>
   <button v-if="start||end" :disabled="busy" @click="start=end=''">{{l('清除日期','Clear dates')}}</button>
   <button @click="dates=!dates">{{dates?l('切换看板','Board'):l('截止日历','Due calendar')}}</button>
   <label><input v-model="auto" type="checkbox">{{l('自动刷新','Auto refresh')}}</label>
   <button @click="load()">{{l('刷新','Refresh')}}</button>
   <small v-if="at">{{l('数据截至','As of')}} {{fmtDate(at)}}</small>
  </div>
  <p v-if="warning||error" role="alert">{{warning||error}}</p>
  <details>
   <summary>{{l('增量动态（只读）','Activity since opening (read only)')}} · {{history.length}}</summary>
   <p v-for="event in history" :key="event.id">{{fmtDate(event.at)}} · {{event.current.number}} · {{messageTerm(event.action)}}</p>
  </details>
  <details v-if="conflicts.length" open>
   <summary>{{l('同一执行人排期重叠','Overlapping assignments')}} · {{conflicts.length}}</summary>
   <p v-for="pair in conflicts" :key="pair.numbers.join('/')">
    <b>{{pair.assignee_name}}</b> · {{pair.start}} → {{pair.end}} · <RouterLink v-for="id in pair.task_ids" :key="id" :to="'/tasks/'+id">{{taskNames.get(id)}} </RouterLink>
   </p>
  </details>
  <form v-if="selection.length" class="controls" @submit.prevent="move">
   <label>{{l('平移天数','Shift days')}}<input v-model.number="days" type="number" required min="-365" max="365"></label>
   <label>{{l('原因','Reason')}}<input v-model.trim="reason" required maxlength="500"></label>
   <details open>
    <summary>{{l('截止日预览','Due date preview')}}</summary>
    <p v-for="t in preview" :key="t.number">{{t.number}} · {{t.before}} → {{t.after||'—'}}</p>
   </details>
   <button type="button" :disabled="busy" @click="selection=[];reason=''">{{l('取消选择','Clear')}}</button>
   <button class="primary" :disabled="busy||!days||selection.length>100||preview.some(t=>!t.after)">{{l('批量排期','Reschedule')}} ({{selection.length}})</button>
  </form>
  <template v-if="dates">
   <label>{{l('月份','Month')}}<input v-model="month" type="month"></label>
   <p>{{l('拖动任务至目标日期预览变更。拖动已选任务将一起平移所有所选任务。','Drop a task on a date to preview. Dragging a selected task shifts the whole selection.')}}</p>
   <div class="calendar">
    <b v-for="day in l('一 二 三 四 五 六 日','Mon Tue Wed Thu Fri Sat Sun').split(' ')" :key="day">{{day}}</b>
    <section v-for="cell in calendar" :key="cell.day" @dragover.prevent @drop.prevent="drop(cell.day)" :style="{gridColumnStart:cell.offset}">
     <small :class="cell.kind" :title="cell.title">{{cell.day.slice(-2)}}<sup v-if="cell.kind!=='work'">{{dayMark(cell.kind,locale==='en-US')}}</sup> {{cell.caption}}</small>
     <p v-for="task in cell.tasks" :key="task.id" :draggable="task.editable&&!busy"
        @dragstart="dragging={id:task.id,version:task.version}" @dragend="dragging=undefined">
      <input v-if="task.editable" v-model="selection" type="checkbox" :value="task.id" :aria-label="task.number">
      <RouterLink :to="'/tasks/'+task.id" :draggable="false" :title="task.title">{{task.number}} {{task.title}}</RouterLink>
     </p>
    </section>
   </div>
  </template>
  <div v-else class="board">
   <section v-for="[key,tasks] in groups" :key="key">
    <b>{{key}} · {{tasks.length}}</b>
    <article v-for="task in tasks" :key="task.id">
     <input v-if="task.editable&&task.due_date" v-model="selection" type="checkbox" :value="task.id" :aria-label="task.number">
     <RouterLink :to="'/tasks/'+task.id">{{task.number}} {{task.title}}</RouterLink>
     <p><small>{{task.assignee_name||'—'}} · {{task.start_date||'—'}} → {{task.due_date||'—'}} · {{statusLabel(task.status)}}</small></p>
    </article>
   </section>
  </div>
 </div>
</template>
<style scoped>
.calendar{display:grid;grid-template-columns:repeat(7,minmax(86px,1fr));gap:4px;overflow:auto;margin-top:12px}
.calendar section{padding:6px;background:#f4f8fb;min-height:74px}
.calendar small:is(.rest,.holiday){color:#a44536}
.calendar small.makeup{color:#146957;font-weight:600}
.calendar a{color:#145c78;font-size:13px}
.board{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,230px),1fr));gap:14px}
.board section{background:#f4f8fb;border-radius:10px;padding:14px}
.board b{display:block;margin-bottom:12px}
.board a{color:#145c78}

.board section,.calendar section{min-width:0;overflow-wrap:anywhere}
@container (max-width:650px){
 .calendar{display:block;overflow:visible}
 .calendar>b{display:none}
 .calendar section{min-height:0;display:grid;grid-template-columns:32px minmax(0,1fr);gap:4px;margin-bottom:3px}
 .calendar section p{grid-column:2;margin:0}
 .calendar section small{grid-column:1;grid-row:1}
}
</style>
