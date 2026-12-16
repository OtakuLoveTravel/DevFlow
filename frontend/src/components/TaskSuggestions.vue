<script setup lang="ts">
import {ref,watch} from 'vue'
import {tr,useContent} from '../content06'

const props=defineProps<{project:string,customer:string,title:string}>()
type Match={id:string,title:string,number:string}
type Case=Match & {source_id:string,solution:string,applies:string,caution:string,verification:string}
const {call}=useContent()
const query=ref(''), applies=ref('')
const tasks=ref<Match[]>([]), cases=ref<Case[]>([])
const state=ref<'idle'|'busy'|'error'|'ready'>('idle')
let version=0
function reset(){
  version++
  tasks.value=[]
  cases.value=[]
  state.value='idle'
}
watch(()=>[props.project,props.customer,props.title],()=>{
  query.value=''
  applies.value=''
  reset()
})
watch([query,applies],reset,{flush:'sync'})
async function search(){
  reset()
  const current=version
  const body={project_id:props.project,customer_id:props.customer,
    query:query.value.trim()||props.title.trim(),applies:applies.value.trim()}
  if(!body.project_id||!body.customer_id||!body.query)return
  state.value='busy'
  try{
    const [similar,knowledge]=await Promise.all([
      call('search_similar_tasks',body),call('search_knowledge',body)
    ])
    if(current!==version)return
    tasks.value=similar.items
    cases.value=knowledge.items
    state.value='ready'
  }catch{
    if(current===version)state.value='error'
  }
}
</script>
<template>
  <details v-if="project&&customer" class="suggestions" @toggle="!($event.target as HTMLDetailsElement).open&&reset()">
    <summary>{{tr('查找同一客户的相似任务和已发布方案','Find related tasks and published solutions for this customer')}}</summary>
    <div class="search">
      <input v-model="query" maxlength="200" :placeholder="title||tr('关键词，默认使用标题','Keywords or task title')" :aria-label="tr('关键词','Keywords')" @keydown.enter.stop.prevent="search">
      <input v-model="applies" maxlength="200" :placeholder="tr('适用版本（选填）','Version (optional)')" :aria-label="tr('适用版本','Version')" @keydown.enter.stop.prevent="search">
      <button type="button" :disabled="state==='busy'||!(query.trim()||title.trim())" @click="search">{{tr('查询','Search')}}</button>
    </div>
    <div aria-live="polite">
      <p v-if="state==='error'">{{tr('查询失败，请重试。可继续建单。','Search failed. Retry or continue creating the task.')}}</p>
      <p v-if="state==='busy'">{{tr('查询中…','Searching…')}}</p>
      <p v-if="state==='ready'&&!tasks.length&&!cases.length">{{tr('没有匹配的可见记录','No visible matches')}}</p>
      <article v-for="k in cases" :key="k.id">
        <a :href="'/tasks/'+encodeURIComponent(k.source_id)" target="_blank" rel="noopener">{{k.number}} · {{k.title}} · {{k.applies}}</a>
        <p>{{tr('方案','Solution')}} · {{k.solution}}</p>
        <p>{{tr('验证','Verification')}} · {{k.verification}}</p>
        <p>{{tr('注意','Caution')}} · {{k.caution}}</p>
      </article>
      <p v-for="t in tasks" :key="t.id"><a :href="'/tasks/'+encodeURIComponent(t.id)" target="_blank" rel="noopener">{{t.number}} · {{t.title}}</a></p>
    </div>
  </details>
</template>
<style scoped>
.suggestions{margin-bottom:12px;overflow-wrap:anywhere}
summary{cursor:pointer;color:var(--el-color-primary)}
.search{display:flex;gap:8px;flex-wrap:wrap;margin:8px 0}
.search input{min-width:0;flex:1 1 140px;padding:6px;border:1px solid var(--el-border-color);border-radius:5px}
article{border-left:3px solid var(--el-color-success);padding:6px 10px}
.suggestions p{margin:4px 0}
.suggestions>div:last-child{max-height:240px;overflow:auto}
</style>
