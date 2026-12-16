<script setup lang="ts">
import {fmtDate} from '../domain'
import {computed,onMounted,ref,watch} from 'vue'
import {useWorkspace} from '../stores/workspace'
import {label as l,messageTerm,request,useAction} from '../feature03'
import {query} from '../api/client'
import {priorities,statusLabel,type Row} from '../domain'

const store=useWorkspace(), {busy,error,run}=useAction()
const defaults=()=>({title:'',project_id:store.projectId||store.projects[0]?.id||'',team_id:'',action:'remind',
 lead_days:0,priority:'',mine:false,trigger:'daily',hour:9,weekday:0,status:'todo',timezone:'Asia/Shanghai',channel:'inbox'})
const form=ref(defaults()), editing=ref<Row>(), plan=ref<Row>(), rules=ref<Row[]>([]), channels=ref<string[]>([])
const teams=computed(()=>{
 const ids=store.projects.find(p=>p.id===form.value.project_id)?.team_ids
 return store.teams.filter(t=>!Array.isArray(ids)||ids.includes(t.id))
})
const spec=computed(()=>{
 const value=form.value
 const draft=value.action==='draft'
 return {title:value.title,project_id:value.project_id,action:value.action,trigger:value.trigger,
   timezone:value.timezone,hour:value.hour,...(draft?{team_id:value.team_id}:{priority:value.priority,channel:value.channel,mine:value.mine}),
   ...(value.trigger==='weekly'?{weekday:value.weekday}:{}),
   ...(value.trigger==='status'?{status:value.status}:{}),
   ...(value.trigger==='due'?{lead_days:value.lead_days}:{})}
})
function scheduled(at:string,zone:string){
 // The server resolves the selected rule's local date and UTC offset.
 return at.slice(0,16).replace('T',' ')+' · '+zone+' (UTC'+at.slice(-6)+')'
}
watch(form,()=>{plan.value=undefined},{deep:true,flush:'sync'})
function edit(rule?:Row){
 editing.value=rule
 form.value=rule?{...defaults(),...rule.spec}:defaults()
}
async function load(){
 rules.value=[]
 const data=await request('/rules')
 rules.value=data.items;channels.value=data.channels
}
function preview(){
 run(async()=>{
  const submitted=spec.value
  plan.value=undefined
  const next=await request('/preview','POST',submitted)
  if(spec.value===submitted)plan.value=next
 })
}
function save(){
 if(!plan.value||plan.value.paused)return
 run(async()=>{
  await request('/rules'+query({ident:editing.value?.id,version:editing.value?.version}), 'POST',spec.value)
  edit();await load()
 })
}
function change(path:string){
 run(async()=>{await request(path,'POST');edit();await load()})
}
onMounted(()=>run(load))
</script>
<template>
 <div class="module03">
  <h3>{{editing?l('编辑规则','Edit rule'):l('新建规则','Create rule')}} · {{store.user?.name}}</h3>
  <form @submit.prevent="preview">
   <fieldset class="controls" :disabled="busy">
    <label>{{l('标题','Title')}}<input v-model.trim="form.title" required maxlength="120"></label>
    <label>{{l('项目','Project')}}<select v-model="form.project_id" @change="form.team_id=''" :disabled="!!editing" required>
     <option v-for="p in store.projects" :key="p.id" :value="p.id">{{p.name}}</option>
    </select></label>
    <label>{{l('动作','Action')}}<select v-model="form.action" @change="form.trigger='daily';form.channel='inbox';form.mine=false;form.priority='';form.lead_days=0">
     <option value="remind">{{l('发送提醒','Remind')}}</option><option value="draft">{{l('生成普通草稿','Create draft')}}</option>
    </select></label>
    <label v-if="form.action==='draft'">{{l('主责团队','Team')}}<select v-model="form.team_id" required>
     <option v-for="t in teams" :key="t.id" :value="t.id">{{t.name}}</option>
    </select></label>
    <label>{{l('触发','Trigger')}}<select v-model="form.trigger" @change="form.lead_days=0">
     <option value="daily">{{l('每天','Daily')}}</option><option value="weekly">{{l('每周','Weekly')}}</option>
     <template v-if="form.action==='remind'">
      <option value="due">{{l('每天检查到期','Daily due check')}}</option>
      <option value="status">{{l('进入指定状态','Status entry')}}</option>
     </template>
    </select></label>
    <label v-if="form.trigger==='due'">{{l('提前天数（0 为当天）','Days ahead (0 for due date)')}}<input v-model.number="form.lead_days" type="number" min="0" max="30" required></label>
    <label v-if="form.action==='remind'">{{l('优先级','Priority')}}<select v-model="form.priority">
      <option value="">{{l('不限','Any')}}</option>
      <option v-for="(name,id) in priorities" :key="id" :value="id">{{name}}</option>
    </select></label>
    <label v-if="form.action==='remind'">{{l('提醒范围','Scope')}}<select v-model="form.mine">
      <option :value="false">{{l('全部可见任务','All visible tasks')}}</option>
      <option :value="true">{{l('仅我执行或协作','Assigned to me or shared with me')}}</option>
    </select></label>
    <label v-if="form.trigger==='weekly'">{{l('星期','Weekday')}}<select v-model.number="form.weekday"><option v-for="(name,i) in l('周一 周二 周三 周四 周五 周六 周日','Monday Tuesday Wednesday Thursday Friday Saturday Sunday').split(' ')" :key="i" :value="i">{{name}}</option></select></label>
    <label v-if="form.trigger==='status'">{{l('状态','Status')}}<select v-model="form.status">
     <option v-for="s in ['todo','in_progress','pending_review']" :key="s" :value="s">{{statusLabel(s)}}</option>
    </select></label>
    <label>{{l('整点','Hour')}}<input v-model.number="form.hour" type="number" min="0" max="23" required></label>
    <label>{{l('时区','Time zone')}}<input v-model.trim="form.timezone" required></label>
    <label v-if="form.action==='remind'">{{l('渠道','Channel')}}<select v-model="form.channel">
     <option value="inbox">{{l('仅收件箱','Inbox only')}}</option>
     <option v-for="c in channels" :key="c" :value="c">{{messageTerm(c)}}</option>
    </select></label>
    <button>{{l('试算','Preview')}}</button>
    <button v-if="editing" type="button" @click="edit()">{{l('取消编辑','Cancel')}}</button>
   </fieldset>
  </form>
  <p v-if="error" role="alert">{{error}}</p>
  <article v-if="plan">
   <b>{{scheduled(plan.scheduled,form.timezone)}} · {{plan.paused?l('项目暂停','Project paused'):plan.draft?l('生成一份草稿','One draft'):l('命中','Matches')+' '+plan.matches.length}}</b>
   <p v-if="plan.due">{{l('今日触发时间已到，启用后可能立即运行。','May run immediately once enabled.')}}</p>
   <p v-if="form.channel!=='inbox'">{{l('企业群仅发送数量摘要，需在收件箱开启推送。','Enable digests in Inbox to share counts only.')}}</p>
   <p v-for="t in plan.matches" :key="t.id">{{t.number}} {{t.title}}</p>
   <button class="primary" :disabled="busy||plan.paused" @click="save">{{l('确认保存','Confirm save')}}</button>
  </article>
  <h3>{{l('我的规则与运行记录','My rules and runs')}}</h3>
  <button :disabled="busy" @click="run(load)">{{l('刷新','Refresh')}}</button>
  <article v-for="rule in rules" :key="rule.id">
   <div class="controls">
    <b>{{rule.spec.title}}</b> {{messageTerm(rule.spec.channel)}} · {{rule.spec.hour}}:00 {{rule.spec.timezone}}
    <button :disabled="busy" @click="edit(rule)">{{l('编辑','Edit')}}</button>
    <button :disabled="busy" @click="change('/rules/'+rule.id+'?version='+rule.version+'&enabled='+!rule.enabled)">
     {{rule.enabled?l('停用','Disable'):l('启用','Enable')}}
    </button>
   </div>
   <details><summary>{{l('最近运行','Recent runs')}} ({{rule.runs.length}})</summary>
    <div v-for="r in rule.runs" :key="r.id" class="controls">
     {{fmtDate(r.at)}} UTC+8 · {{messageTerm(r.status)}} · {{r.count}}
     <template v-if="['unknown','sending'].includes(r.status)">
      <button :disabled="busy" @click="change('/runs/'+r.id+'?received=true')">{{l('已核实收到','Verified received')}}</button>
      <button :disabled="busy" @click="change('/runs/'+r.id+'?received=false')">{{l('已核实未收到','Verified missing')}}</button>
     </template>
    </div>
   </details>
  </article>
 </div>
</template>
<style scoped>fieldset{border:0;padding:0;min-width:0}</style>
