<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {t} from '../i18n'
import {query} from '../api/client'
import {statuses,types,fmtDate,type Row} from '../domain'
import {useAutomationData} from '../automation'
import {useWorkspace} from '../stores/workspace'
import StageFilter from './StageFilter.vue'
import DeliveryReview from './DeliveryReview.vue'

const props=defineProps<{view:'created'|'review'}>()
const emit=defineEmits<{open:[id:string,action:string]}>()
const store=useWorkspace()
const phase=ref(props.view==='review'?'review':'')
const term=ref(''),keyword=ref('')
const cursors=ref<string[]>([])
const scope=computed(()=>query({project_id:store.projectId,customer_id:store.customerId,team_id:store.teamId,
  view:props.view,phase:phase.value,q:keyword.value}))
watch(scope,()=>{cursors.value=[]},{flush:'sync'})
const path=computed(()=>'/workbench'+scope.value+(cursors.value.length?'&cursor='+encodeURIComponent(cursors.value.at(-1)!):''))
const {value:page,loading,error,refresh}=useAutomationData<{
  items:Row[];counts:Record<string,number>;as_of:string;next_cursor?:string
}>(()=>path.value,()=>store.user?.id)
const taskStatus=computed<Record<string,string>>(()=>({...statuses,accepted:props.view==='review'?t('已验收'):t('已完成')}))
function acceptance(task:Row){
  const review=task.delivery?.reviews?.at(-1)
  if(task.status!=='accepted'||review?.result!=='accept')return ''
  const reviewer=store.users.find(row=>row.id===review.reviewer_id)?.name
  return [t('验收通过'),reviewer,fmtDate(review.created_at)].filter(Boolean).join(' · ')
}
const filters=computed(():Record<string,string>=>props.view==='review'?
  {review:t('待验收'),coordination:t('待协调'),completed:t('已验收')}:{all:t('全部'),...taskStatus.value})
const groups=computed(()=>Object.entries(filters.value).map(([key,label])=>({
  key:key==='all'?'':key,label,count:page.value?.counts[key]||0
})))
const labels=computed<Record<string,string>>(()=>({edit:t('编辑任务'),publish:t('确认发布'),
  accept:t('验收通过'),reject:t('退回修改'),return_accepted:t('验收后退回')}))
function search(){
  keyword.value=term.value.trim()
  cursors.value=[]
}
defineExpose({refresh})
</script>
<template>
<section class="workbench-rows">
  <form @submit.prevent="search">
    <input v-model="term" type="search" :aria-label="t('搜索编号或标题')" :placeholder="t('搜索编号或标题')" maxlength="160">
    <button type="submit">{{t('搜索')}}</button>
    <button v-if="keyword" type="button" @click="term='';search()">{{t('清空')}}</button>
    <small v-if="page">{{t('数据时间')}} · {{fmtDate(page.as_of)}}</small>
  </form>
  <StageFilter v-if="page" :filters="groups" v-model="phase"/>
  <p v-if="loading" role="status">{{t('正在核对本人授权和执行记录…')}}</p>
  <p v-else-if="error" role="alert">{{error}} <button type="button" @click="refresh">{{t('重试')}}</button></p>
  <div v-else-if="page" class="rows">
    <p v-if="!page.items.length">{{t('当前阶段没有任务。')}}</p>
    <article v-for="task in page.items" :key="task.id">
      <header>
        <button class="title" type="button" @click="emit('open',task.id,'detail')">{{task.title}}</button>
        <span>{{task.recorded_by_self?t('本人补录'):taskStatus[task.status]}}</span>
      </header>
      <p>{{task.number}} · {{task.project}}{{task.customer?' / '+task.customer:''}} · {{types[task.type]}} · {{task.due_date?t('{date} 截止',{date:task.due_date}):t('未设期限')}}</p>
      <p v-if="task.return_reason" class="warn">{{['pending_review','accepted'].includes(task.status)?t('上次退回原因'):t('退回原因')}}　{{task.return_reason}}</p>
      <p v-if="acceptance(task)">{{acceptance(task)}}</p>
      <p v-if="task.recorded_by_self">{{t('实际完成日期')}} {{task.completed_at}}</p>
      <p v-else-if="!task.delivery&&['pending_review','accepted'].includes(task.status)">{{t('这里没有交付记录，请打开任务核对详情。')}}</p>
      <p v-if="task.delivery?.summary" class="preview">{{task.delivery.summary}}</p>
      <details v-if="task.delivery" :key="task.delivery.version">
        <summary>{{ t('交付版本 v') }}{{task.delivery.version}} · {{fmtDate(task.delivery.created_at)}} · {{t('查看说明和验证证据')}}</summary>
        <p class="evidence">{{task.delivery.summary||t('暂无交付说明')}}</p>
        <p class="evidence">{{t('验证证据')}}　{{task.delivery.test_evidence||t('未填写')}}</p>
        <DeliveryReview :delivery="task.delivery"/>
      </details>
      <footer>
        <button v-if="task.delivery" type="button" @click="emit('open',task.id,'deliveries')">{{t('查看完整交付')}}</button>
        <template v-for="(name,key) in labels" :key="key">
          <button v-if="task.allowed_actions?.includes(key)" type="button" :class="{warn:['reject','return_accepted'].includes(String(key))}"
            @click="emit('open',task.id,String(key))">{{name}}</button>
        </template>
      </footer>
    </article>
  </div>
  <footer v-if="page && (page.next_cursor || cursors.length)">
    <button type="button" :disabled="!cursors.length" @click="cursors.pop()">{{t('上一页')}}</button>
    <span>{{cursors.length+1}}</span>
    <button type="button" :disabled="!page.next_cursor" @click="page.next_cursor && cursors.push(page.next_cursor)">{{t('下一页')}}</button>
  </footer>
</section>
</template>
<style scoped>
.workbench-rows{min-height:0;min-width:0;overflow-wrap:anywhere;display:flex;flex-direction:column;background:white;padding:12px 16px}
form,header,footer{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
form{margin-bottom:9px}
button,input{font:inherit;padding:5px 10px;border-radius:6px;background:white;border:1px solid #dce6e1;color:#166553;cursor:pointer}
input{cursor:text;max-width:100%}
button:hover,button[aria-pressed=true]{background:#e3f2ec}
button:disabled{opacity:.5;cursor:default}
button.title{overflow-wrap:anywhere;min-width:0;flex:1 1 170px;font-size:14px;font-weight:600;text-align:left;border:none;padding:0;color:#213c32}
.preview{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;color:#1d302c}article:has(details[open]) .preview{display:none}
.evidence{white-space:pre-wrap;color:#1d302c}.warn{color:#92471a}
header{justify-content:space-between}
p,small{color:#667772;margin:5px 0;font-size:13px}
article{padding:12px 0;border-top:1px solid #e3ece8}
footer{margin-top:8px;gap:16px}article footer button{border:0;min-height:30px;padding:0;background:none}article footer button:hover{background:none;text-decoration:underline}
summary{cursor:pointer;color:#166553;overflow-wrap:anywhere}
.rows{overflow:auto;min-height:0}
</style>
