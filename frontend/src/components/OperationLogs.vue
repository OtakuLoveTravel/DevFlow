<script setup lang="ts">
import {onBeforeUnmount,onMounted,reactive,ref} from 'vue'
import {api,query} from '../api/client'
import {fmtDate} from '../domain'
import {t} from '../i18n'
import {actionLabel} from '../operationLogs'

type Entry={id:string;operator:string;agent:boolean;created_at:string;action:string;tasks:string[];targets:string[]}
const empty={operator:'',task:'',action:'',start:'',end:''}
const filters=reactive({...empty})
let applied={...empty}
const entries=ref<Entry[]>([]),actions=ref<string[]>([])
const page=ref(1),size=ref(20),total=ref(0),ascending=ref(false)
const loading=ref(false),error=ref(''),list=ref<HTMLElement>()
let controller:AbortController|undefined

async function load(next=1){
 controller?.abort()
 const request=new AbortController()
 controller=request
 loading.value=true
 error.value=''
 try{
  const result=await api('/operations/logs'+query({...applied,order:ascending.value?'asc':'desc',page:next,size:size.value}),'GET',undefined,{signal:request.signal})
  if(request.signal.aborted)return
  if(next>1&&!result.items.length)return void load(1)
  entries.value=result.items
  actions.value=result.actions
  total.value=result.total
  page.value=next
  if(list.value)list.value.scrollTop=0
 }catch(e){
  if(request.signal.aborted)return
  entries.value=[]
  total.value=0
  error.value=(e as Error).message
 }finally{if(!request.signal.aborted)loading.value=false}
}
function search(){
 applied={...filters}
 load()
}
function reset(){
 Object.assign(filters,empty)
 ascending.value=false
 search()
}
onMounted(()=>load())
onBeforeUnmount(()=>controller?.abort())
</script>

<template>
 <section class="activity">
  <header>
   <h3>{{t('系统操作日志')}}</h3>
   <span>{{t('共 {count} 条日志',{count:total})}}</span>
  </header>
  <p>{{t('查看系统记录的关键操作。清理日志不会删除任务或任务时间线。')}}</p>
  <form @submit.prevent="search">
   <label>{{t('操作人')}}<input v-model.trim="filters.operator" type="search" :placeholder="t('姓名、账号或代理')"/></label>
   <label>{{t('操作类型')}}<select v-model="filters.action">
    <option value="">{{t('全部操作类型')}}</option>
    <option v-for="code in actions" :value="code" :key="code">{{actionLabel(code)}}</option>
   </select></label>
   <label>{{t('关联任务')}}<input v-model.trim="filters.task" type="search" :placeholder="t('任务编号或标题')"/></label>
   <label>{{t('开始日期')}}<el-date-picker v-model="filters.start" type="date" value-format="YYYY-MM-DD" :placeholder="t('开始日期')" style="width:100%"/></label>
   <label>{{t('结束日期')}}<el-date-picker v-model="filters.end" type="date" value-format="YYYY-MM-DD" :placeholder="t('结束日期')" style="width:100%"/></label>
   <div>
    <el-button native-type="submit" type="primary">{{t('查询')}}</el-button>
    <el-button @click="reset">{{t('重置')}}</el-button>
   </div>
  </form>
  <div ref="list" class="log-list" v-loading="loading">
   <table>
    <thead><tr>
     <th :aria-sort="ascending?'ascending':'descending'"><button type="button" @click="ascending=!ascending;load()">{{t('操作时间（北京时间）')}} {{ascending?'↑':'↓'}}</button></th>
     <th>{{t('操作人')}}</th><th>{{t('操作类型')}}</th><th>{{t('操作对象')}}</th><th>{{t('关联任务')}}</th>
    </tr></thead>
    <tbody>
     <tr v-for="entry in entries" :key="entry.id">
      <td>{{fmtDate(entry.created_at)}}</td>
      <td :data-label="t('操作人')">{{entry.agent?'Agent · ':''}}{{entry.operator||t('系统')}}</td>
      <td :data-label="t('操作类型')"><strong>{{actionLabel(entry.action)}}</strong></td>
      <td :class="{blank:!entry.targets.length}" :data-label="t('操作对象')">{{entry.targets.join(' · ')||'—'}}</td>
      <td :data-label="t('关联任务')">
       <details v-if="entry.tasks.length>1"><summary>{{entry.tasks[0]}} (+{{entry.tasks.length-1}})</summary>
        <div v-for="task in entry.tasks.slice(1)" :key="task">{{task}}</div>
       </details>
       <template v-else>{{entry.tasks[0]||'—'}}</template>
      </td>
     </tr>
    </tbody>
   </table>
   <p v-if="error" role="alert">{{error}}</p>
   <p v-else-if="!loading&&!entries.length">{{t('暂无符合条件的操作日志')}}</p>
  </div>
  <el-pagination v-if="total" :current-page="page" :page-size="size" :total="total" :page-sizes="[20,50,100]"
   layout="sizes,prev,pager,next" :pager-count="5" @current-change="load" @size-change="size=$event;load()"/>
 </section>
</template>

<style scoped>
.activity{display:flex;flex-direction:column;min-height:0;flex:1;gap:12px;padding:6px 0;font-size:13px}
header{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
h3,p{margin:0}
p,header span{color:var(--el-text-color-secondary);line-height:1.6}
form{display:flex;gap:10px;align-items:end;flex-wrap:wrap}
label{display:grid;gap:6px;flex:1 1 150px;min-width:0}
input,select{box-sizing:border-box;width:100%;min-width:0;height:32px;border:1px solid var(--el-border-color);background:white;border-radius:6px;padding:0 8px;color:inherit;font:inherit}
input:focus,select:focus{outline:2px solid var(--el-color-primary)}
.log-list{min-height:160px;overflow:auto;flex:1;border-block:1px solid var(--el-border-color-lighter)}
table{border-spacing:0;width:100%;table-layout:fixed;text-align:left}
th,td{padding:11px 9px;overflow-wrap:anywhere;line-height:1.55}
th{position:sticky;top:0;background:#f4f8f6;color:#496358;font-size:12px}
th:first-child{width:158px}
th:last-child{width:32%}
button:not(.el-button){background:none;color:inherit;font:inherit;border:none;padding:0;cursor:pointer}
td{border-bottom:1px solid var(--el-border-color-lighter)}
tbody tr:hover{background:#f7faf8}
strong{color:var(--el-color-primary);font-weight:600}
summary{cursor:pointer}
.log-list p{text-align:center;padding:30px 0}
p[role=alert]{color:var(--el-color-danger)}
.el-pagination{flex-wrap:wrap;gap:6px}
@media(max-width:950px){
 .activity{min-height:520px}
 table,thead,tbody,tr,td,th:first-child{display:block;width:auto}
 th:not(:first-child){display:none}
 thead{position:sticky;top:0}
 tr{border-bottom:1px solid var(--el-border-color)}
 td{padding:4px 8px;border:none}
 td.blank{display:none}
 td:first-child{padding-top:12px;color:var(--el-text-color-secondary)}
 td:last-child{padding-bottom:12px}
 td[data-label]{display:grid;grid-template-columns:96px minmax(0,1fr)}
 td[data-label]::before{content:attr(data-label);color:var(--el-text-color-secondary)}
}
</style>
