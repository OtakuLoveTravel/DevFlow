<script setup lang="ts">
import {fmtDate} from '../domain'
import {computed,onMounted,ref} from 'vue'
import {tr,useContent,type Context} from '../content06'

const props=defineProps<{ctx:Context}>()
const {busy,error,call,run}=useContent()
const customer=ref<string|null>(null), query=ref(''), applies=ref(''), inbox=ref(false)
const tasks=ref<any[]>([]), entries=ref<any[]>([]), draft=ref<any>(), message=ref('')
const edits=ref<Record<string,{note:string,days:number}>>({})
const initialDraft=ref('')
const picker=ref({entry:'',query:'',task_id:'',choices:[] as any[]})
const suspended=ref(false),changed=ref(false)
function clearPicker(){picker.value={entry:'',query:'',task_id:'',choices:[]}}
function eligible(task:any,source:string){
  return task.id!==source&&!['draft','cancelled'].includes(task.status)
}
async function lookup(row:any){
  const result=await call('search_similar_tasks',{project_id,customer_id:customer.value,query:picker.value.query.trim()})
  return result.items.filter((task:any)=>eligible(task,row.source_id))
}
function findTargets(row:any){
  return run(async()=>{
    picker.value.task_id=''
    picker.value.choices=[]
    picker.value.choices=await lookup(row)
  })
}
function toggleCitation(row:any){
  if(picker.value.task_id&&!window.confirm(tr('放弃已选择的引用任务？','Discard the selected task?')))return
  const opening=picker.value.entry!==row.id
  clearPicker()
  if(opening){
    picker.value.entry=row.id
    return findTargets(row)
  }
}
function cite(row:any){
  const id=picker.value.task_id
  if(picker.value.entry!==row.id||id&&!picker.value.choices.some(task=>task.id===id))return
  return write('knowledge_feedback',{entry_id:row.id,action:'cite',note:edits.value[row.id].note,...(id?{task_id:id}:{})})
}
const draftDirty=computed(()=>!!draft.value&&JSON.stringify(draft.value)!==initialDraft.value)
const hasNotes=computed(()=>Object.values(edits.value).some(item=>item.note.trim()||item.days!==90))
const dirty=computed(()=>draftDirty.value||hasNotes.value||!!picker.value.task_id)
defineExpose({busy,dirty,refresh:reload})
function setDraft(value?:any){
  draft.value=value
  initialDraft.value=value?JSON.stringify(value):''
}
function canReplace(){
  return !draftDirty.value||window.confirm(tr('丢弃未保存的解决办法？','Discard the unsaved solution?'))
}
function canReview(row:any){
  return props.ctx.manager&&props.ctx.actor_id!==row.author&&['draft','published','expired'].includes(row.state)
}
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
let filters=params()
async function refresh(target=inbox.value,criteria=filters,reset=false){
  const [cases,similar]=await Promise.all([call(target?'knowledge_inbox':'search_knowledge',criteria),
                                         call('search_similar_tasks',criteria)]).catch(error=>{
    if([401,403,404].includes(error?.status)){
      tasks.value=[]
      entries.value=[]
      edits.value={}
      setDraft()
      clearPicker()
    }
    throw error
  })
  const previous=edits.value
  edits.value=Object.fromEntries(cases.items.map((row:any)=>[row.id,
    !reset&&Object.hasOwn(previous,row.id)?previous[row.id]:{note:'',days:90}]))
  if(reset){setDraft();clearPicker();changed.value=false}
  else if(Object.entries(previous).some(([id,item])=>!Object.hasOwn(edits.value,id)&&(item.note.trim()||item.days!==90)))changed.value=true
  if(picker.value.entry&&!Object.hasOwn(edits.value,picker.value.entry)){
    if(picker.value.task_id)changed.value=true
    clearPicker()
  }
  filters=criteria
  customer.value=criteria.customer_id
  inbox.value=target
  entries.value=cases.items
  tasks.value=similar.items
  suspended.value=false
}
// 同项目刷新只重取授权结果。同一修订的人工修改继续使用，旧的查询结果不能继续展示。
function reload(){
  return run(async()=>{
    changed.value=false
    message.value=''
    suspended.value=true
    entries.value=[]
    tasks.value=[]
    picker.value.choices=[]
    if(draft.value){
      const {source_id,source_version}=draft.value
      try{
        await call('prepare_knowledge',{project_id,source_id,source_version})
      }catch(error){
        if(![401,403,404,409].includes((error as any)?.status))throw error
        setDraft()
        changed.value=true
      }
    }
    await refresh()
    const row=entries.value.find(item=>item.id===picker.value.entry)
    if(row){
      const targets=await lookup(row)
      picker.value.choices=targets
      if(picker.value.task_id&&!targets.some((t:any)=>t.id===picker.value.task_id)){
        picker.value.task_id=''
        changed.value=true
      }
    }
  })
}
function search(target=inbox.value,customerId=customer.value){
  if(dirty.value&&!window.confirm(tr('重新查找会丢弃未保存的方案和意见。继续？','Search again and discard unsaved solutions and notes?')))return
  message.value=''
  return run(()=>refresh(target,{...params(),customer_id:customerId},true))
}
function changeCustomer(event:Event){
  const select=event.target as HTMLSelectElement
  const id=select.value||null
  select.value=customer.value||''
  return search(inbox.value,id)
}
onMounted(()=>search())
function edit(row:any){
  if(!canReplace())return
  if(row.source_id){
    setDraft({project_id,source_id:row.source_id,source_version:row.source_version,previous:row.id,
      ...Object.fromEntries(Object.keys(labels.value).map(k=>[k,row[k]||'']))})
    return
  }
  return run(async()=>{
    const source={project_id,source_id:row.id,source_version:row.version}
    setDraft({...source,...await call('prepare_knowledge',source)})
  })
}
function write(name:string,data:any){
  return run(async()=>{
    message.value=''
    const result=await call(name,{project_id,...data},true)
    message.value=String(result.version)
    if(name==='save_knowledge_draft')setDraft()
    else edits.value[data.entry_id]={note:'',days:90}
    if(data.action==='cite')clearPicker()
    await refresh(inbox.value||name==='save_knowledge_draft'&&!hasNotes.value)
  })
}
function review(entry_id:string,decision:string){
  return write('review_knowledge',{entry_id,decision,...edits.value[entry_id]})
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
    <legend>{{tr('以前遇到过什么问题？','What problem are you trying to solve?')}}</legend>
    <div class="row06">
      <select :value="customer||''" :aria-label="tr('客户','Customer')" @change="changeCustomer">
        <option value="">{{tr('无客户','Unassigned')}}</option>
        <option v-for="c in ctx.customers" :key="c.id" :value="c.id">{{c.name}}</option>
      </select>
      <input v-model="query" :placeholder="tr('例如：Excel 导出乱码','Example: Garbled Excel export')" @keyup.enter="search()">
      <input v-model="applies" :placeholder="tr('版本（可选）','Version (optional)')" @keyup.enter="search()">
      <button class="primary06" @click="search()">{{tr('查找','Search')}}</button>
      <button @click="search(!inbox)">{{inbox?tr('返回已发布','Published cases'):tr('我的草稿与复核','Drafts and review')}}</button>
      <button v-if="!inbox" @click="download">{{tr('导出已发布结果','Export published results')}}</button>
    </div>
    <small v-if="!customer">{{tr('未选客户时，只查没有关联客户的记录。','Without a selected customer, only unassigned records are shown.')}}</small>
    <details v-if="tasks.length">
      <summary>{{tr('相关任务','Related tasks')}} ({{tasks.length}})</summary>
      <p v-for="t in tasks" :key="t.id">
        <a :href="'/tasks/'+encodeURIComponent(t.id)">{{t.number}} · {{t.title}}</a>
        <button v-if="t.status==='accepted'" @click="edit(t)">{{tr('整理解决办法','Draft a solution')}}</button>
      </p>
    </details>
    <p v-if="changed" role="alert">{{tr('部分来源或任务已变化，相关编辑已清除。请重新查找。','Some sources or tasks have changed. Related edits were cleared. Search again.')}}</p>
    <form v-if="draft&&!suspended" @submit.prevent="write('save_knowledge_draft',draft)">
      <p>{{tr('仅填写已脱敏内容。新版本提交后须重新审核。','Remove sensitive information. A new revision requires fresh approval.')}}</p>
      <div class="grid06">
        <label v-for="(label,k) in labels" :key="k">{{label}}<textarea v-model="draft[k]" required maxlength="2000" rows="3"/></label>
      </div>
      <button class="primary06">{{tr('保存送审','Submit for review')}}</button>
      <button type="button" @click="canReplace()&&setDraft()">{{tr('取消','Cancel')}}</button>
    </form>
    <p v-if="message" role="status">{{tr('已记录','Saved')}} · v{{message}}</p>
    <h3>{{inbox?tr('草稿与复核','Drafts and review'):tr('已发布案例','Published cases')}} ({{entries.length}})</h3>
    <p v-if="!busy&&!entries.length">{{inbox?tr('暂无待审核或修订的方案。','Nothing to review.'):tr('没有找到已发布的解决办法。可从相关任务中整理已验收的成果。','No published solution found. Use an accepted task to draft one.')}}</p>
    <article v-for="r in entries" :key="r.id">
      <strong>{{r.title}}</strong> · {{r.applies}} · {{states[r.state]}}
      <p v-if="!inbox">{{r.solution}}</p>
      <details :open="inbox">
       <summary>{{tr('查看原因、验证和来源','Cause, verification and source')}} · v{{r.version}}</summary>
      <p>{{tr('来源','Source')}} <a :href="'/tasks/'+encodeURIComponent(r.source_id)">{{r.number}}</a> v{{r.source_version}}
        <span v-if="r.delivery_id"> · {{tr('交付','Delivery')}} v{{r.delivery_version}}</span> · {{r.method==='manual'?tr('人工录入','Manual'):r.method==='plugin'?tr('插件','Plugin'):r.method}} · {{fmtDate(r.updated_at)}}</p>
      <p v-for="(label,k) in labels" :key="k"><b>{{label}}</b> · {{r[k]}}</p>
      <small v-if="r.reviewer">{{tr('审核人','Reviewer')}} {{ctx.members.find(u=>u.id===r.reviewer)?.name||r.reviewer}} · {{tr('到期','Expires')}} {{fmtDate(r.expires_at)}} · {{r.note}}</small>
      <p v-for="(f,i) in r.feedback" :key="i">{{feedbackLabel(f.action)}} <a v-if="f.task_id" :href="'/tasks/'+encodeURIComponent(f.task_id)">{{f.task_number}} · {{f.task_title}}</a> {{f.note}}</p>
      </details>
      <div v-if="!inbox||canReview(r)" class="row06">
        <label>{{inbox?tr('审核意见','Review note'):tr('反馈意见','Feedback')}}
          <input v-model="edits[r.id].note" maxlength="500" :aria-label="r.title+' · '+tr('意见','Note')">
        </label>
        <label v-if="inbox">{{tr('有效天数','Days valid')}} <input v-model.number="edits[r.id].days" type="number" min="1" max="365"></label>
      </div>
      <div v-if="inbox" class="row06">
        <button @click="edit(r)">{{tr('修订','Revise')}}</button>
        <template v-if="canReview(r)">
          <button class="primary06" @click="review(r.id,'publish')">{{tr('通过并发布','Approve and publish')}}</button>
          <button v-if="r.state==='draft'" @click="review(r.id,'reject')">{{tr('退回','Reject')}}</button>
          <button @click="review(r.id,'retire')">{{tr('停用','Retire')}}</button>
        </template>
      </div>
      <div v-else class="row06">
        <button :aria-expanded="picker.entry===r.id" @click="toggleCitation(r)">{{picker.entry===r.id?tr('取消引用','Cancel citation'):tr('登记引用','Record citation')}}</button>
        <button v-for="(label,k) in {helpful:tr('有帮助','Helpful'),outdated:tr('需更新','Needs update')}" :key="k"
          @click="write('knowledge_feedback',{entry_id:r.id,action:k,note:edits[r.id].note})">{{label}}</button>
      </div>
      <div v-if="!inbox&&picker.entry===r.id" class="row06">
        <input v-model="picker.query" :placeholder="tr('输入任务号或标题','Task number or title')" @keyup.enter="findTargets(r)">
        <button @click="findTargets(r)">{{tr('查找任务','Find tasks')}}</button>
        <label>{{tr('用到这个方案的任务','Task using this solution')}}
          <select v-model="picker.task_id">
            <option value="">{{tr('不关联任务，仅登记引用','Record without linking a task')}}</option>
            <option v-for="task in picker.choices" :key="task.id" :value="task.id">{{task.number}} · {{task.title}}</option>
          </select>
        </label>
        <button class="primary06" @click="cite(r)">{{picker.task_id?tr('保存任务引用','Save task citation'):tr('仅登记引用','Record without task')}}</button>
      </div>
    </article>
  </fieldset>
  <p v-if="error" role="alert">{{error}}</p>
</template>

<style scoped>
article{border-top:1px solid #dfe7e4;padding:12px 0}
summary{color:#166553;cursor:pointer;padding:6px 0;width:fit-content}
p{overflow-wrap:anywhere;white-space:pre-wrap}
</style>
