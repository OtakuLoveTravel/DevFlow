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
const filters=computed(():Record<string,string>=>props.view==='review'?
  {review:t('待验收'),completed:t('已验收')}:{all:t('全部'),...statuses})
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
        <span>{{statuses[task.status]}}</span>
      </header>
      <p>{{task.number}} · {{task.project}}{{task.customer?' / '+task.customer:''}} · {{types[task.type]}} · {{task.due_date?t('{date} 截止',{date:task.due_date}):t('未设期限')}}</p>
      <p v-if="task.return_reason" class="warn">{{t('退回原因')}}　{{task.return_reason}}</p>
      <details v-if="task.delivery">
        <summary>{{ t('交付版本 v') }}{{task.delivery.version}} · {{task.delivery.summary}}</summary>
        <p>{{t('验证证据')}}　{{task.delivery.test_evidence||t('未填写')}}</p>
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
.workbench-rows{min-height:0;display:flex;flex-direction:column;background:white;padding:12px 16px}
form,header,footer{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
form{margin-bottom:9px}
button,input{font:inherit;padding:5px 10px;border-radius:3px;background:white;border:1px solid #dce6e1;color:#176955;cursor:pointer}
input{cursor:text;max-width:100%}
button:hover,button[aria-pressed=true]{background:#e3f2ec}
button:disabled{opacity:.5;cursor:default}
button.title{font-size:14px;font-weight:600;text-align:left;border:none;padding:0;color:#213c32}
button.warn{color:#92471a}
header{justify-content:space-between}
p,small{color:#587167;margin:5px 0;font-size:12px}
article{padding:12px 0;border-top:1px solid #e3ece8}
footer{margin-top:8px;gap:16px}article footer button{border:0;padding:0;background:none}article footer button:hover{background:none;text-decoration:underline}
summary{cursor:pointer;color:#176955;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rows{overflow:auto;min-height:0}
</style>
