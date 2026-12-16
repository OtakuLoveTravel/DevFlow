<script setup lang="ts">
import {fmtDate} from '../domain'
import {computed,onMounted,ref} from 'vue'
import {tr,useContent,type Context} from '../content06'

const props=defineProps<{ctx:Context}>()
const {busy,error,call,run}=useContent()
const customer=ref<string|null>(null), query=ref(''), applies=ref(''), inbox=ref(false)
const tasks=ref<any[]>([]), entries=ref<any[]>([]), draft=ref<any>(), note=ref(''), days=ref(90), message=ref('')
function feedbackLabel(code:string){
  const map:Record<string,string>={helpful:tr('有帮助','Helpful'),cite:tr('已引用','Cited'),outdated:tr('需更新','Needs update')}
  return map[code]||code
}
const labels=computed(()=>({symptom:tr('现象','Symptom'),cause:tr('原因','Cause'),solution:tr('方案','Solution'),
  verification:tr('验证','Verification'),caution:tr('注意事项','Cautions'),applies:tr('适用版本','Applies to')}))
const states=computed<Record<string,string>>(()=>({draft:tr('待审','Pending'),published:tr('已发布','Published'),
  rejected:tr('已退回','Rejected'),expired:tr('待复核','Expired'),retired:tr('已停用','Retired')}))
const project_id=props.ctx.project_id
const params=()=>({project_id,query:query.value,customer_id:customer.value,applies:applies.value})
async function refresh(){
  entries.value=[]
  tasks.value=[]
  draft.value=null
  note.value=''
  const [cases,similar]=await Promise.all([call(inbox.value?'knowledge_inbox':'search_knowledge',params()),
                                         call('search_similar_tasks',params())])
  entries.value=cases.items
  tasks.value=similar.items
}
function search(){message.value='';run(refresh)}
onMounted(search)
function edit(row:any){
  if(row.source_id){
    draft.value={project_id,source_id:row.source_id,source_version:row.source_version,previous:row.id,
      ...Object.fromEntries(Object.keys(labels.value).map(k=>[k,row[k]||'']))}
    return
  }
  run(async()=>{
    draft.value=null
    const source={project_id,source_id:row.id,source_version:row.version}
    draft.value={...source,...await call('prepare_knowledge',source)}
  })
}
function write(name:string,data:any){
  run(async()=>{
    message.value=''
    const result=await call(name,{project_id,...data},true)
    message.value=String(result.version)
    if(name==='save_knowledge_draft')inbox.value=true
    await refresh()
  })
}
function review(entry_id:string,decision:string){
  write('review_knowledge',{entry_id,decision,note:note.value,days:days.value})
}
function download(){
  run(async()=>{
    const data=await call('export_knowledge',params())
    const link=document.createElement('a')
    link.href=URL.createObjectURL(new Blob([JSON.stringify(data.items,null,2)],{type:'application/json'}))
    link.download='knowledge.json'
    link.click()
    URL.revokeObjectURL(link.href)
  })
}
</script>
<template>
  <fieldset :disabled="busy">
    <legend>{{tr('按客户检索，未选客户仅匹配无客户记录','Search by customer. Unassigned matches unassigned records only.')}}</legend>
    <div class="row06">
      <select v-model="customer" :aria-label="tr('客户','Customer')" @change="search">
        <option :value="null">{{tr('无客户','Unassigned')}}</option>
        <option v-for="c in ctx.customers" :key="c.id" :value="c.id">{{c.name}}</option>
      </select>
      <input v-model="query" :placeholder="tr('标题或案例关键词','Title or case keyword')" @keyup.enter="search">
      <input v-model="applies" :placeholder="tr('案例适用版本','Case version filter')" @keyup.enter="search">
      <button class="primary06" @click="search">{{tr('检索','Search')}}</button>
      <button @click="inbox=!inbox;search()">{{inbox?tr('返回已发布','Published cases'):tr('我的草稿与复核','Drafts and review')}}</button>
      <button v-if="!inbox" @click="download">{{tr('导出已发布结果','Export published results')}}</button>
    </div>
    <details>
      <summary>{{tr('相似任务与已验收来源','Similar tasks and accepted sources')}} ({{tasks.length}})</summary>
      <p v-for="t in tasks" :key="t.id">
        {{t.number}} · {{t.title}}
        <button v-if="t.status==='accepted'" @click="edit(t)">{{tr('提炼案例','Draft case')}}</button>
      </p>
    </details>
    <form v-if="draft" @submit.prevent="write('save_knowledge_draft',draft)">
      <p>{{tr('仅填写已脱敏内容。新版本提交后须重新审核。','Remove sensitive information. A new revision requires fresh approval.')}}</p>
      <div class="grid06">
        <label v-for="(label,k) in labels" :key="k">{{label}}<textarea v-model="draft[k]" required maxlength="2000" rows="3"/></label>
      </div>
      <button class="primary06">{{tr('保存送审','Submit for review')}}</button>
      <button type="button" @click="draft=null">{{tr('取消','Cancel')}}</button>
    </form>
    <p v-if="message" role="status">{{tr('已记录','Saved')}} · v{{message}}</p>
    <h3>{{inbox?tr('草稿与复核','Drafts and review'):tr('已发布案例','Published cases')}} ({{entries.length}})</h3>
    <div v-if="entries.length" class="row06">
      <input v-model="note" maxlength="500" :placeholder="tr('审核或反馈意见','Review or feedback note')">
      <label v-if="inbox&&ctx.manager">{{tr('有效天数','Days valid')}} <input v-model.number="days" type="number" min="1" max="365"></label>
    </div>
    <article v-for="r in entries" :key="r.id">
      <strong>{{r.title}} · v{{r.version}} · {{states[r.state]}}</strong>
      <p>{{tr('来源','Source')}} <a :href="'/tasks/'+encodeURIComponent(r.source_id)">{{r.number}}</a> v{{r.source_version}}
        <span v-if="r.delivery_id"> · {{tr('交付','Delivery')}} v{{r.delivery_version}}</span> · {{r.method==='manual'?tr('人工录入','Manual'):r.method==='plugin'?tr('插件','Plugin'):r.method}} · {{fmtDate(r.updated_at)}}</p>
      <p v-for="(label,k) in labels" :key="k"><b>{{label}}</b> · {{r[k]}}</p>
      <small v-if="r.reviewer">{{tr('审核人','Reviewer')}} {{r.reviewer}} · {{tr('到期','Expires')}} {{fmtDate(r.expires_at)}} · {{r.note}}</small>
      <p v-for="(f,i) in r.feedback" :key="i">{{feedbackLabel(f.action)}} · {{f.note}}</p>
      <div v-if="inbox" class="row06">
        <button @click="edit(r)">{{tr('修订','Revise')}}</button>
        <template v-if="ctx.manager&&ctx.actor_id!==r.author&&['draft','published','expired'].includes(r.state)">
          <button class="primary06" @click="review(r.id,'publish')">{{tr('通过并发布','Approve and publish')}}</button>
          <button v-if="r.state==='draft'" @click="review(r.id,'reject')">{{tr('退回','Reject')}}</button>
          <button @click="review(r.id,'retire')">{{tr('停用','Retire')}}</button>
        </template>
      </div>
      <div v-else class="row06">
        <button v-for="(label,k) in {cite:tr('登记引用','Record citation'),helpful:tr('有帮助','Helpful'),outdated:tr('需更新','Needs update')}" :key="k"
          @click="write('knowledge_feedback',{entry_id:r.id,action:k,note})">{{label}}</button>
      </div>
    </article>
  </fieldset>
  <p v-if="error" role="alert">{{error}}</p>
</template>
