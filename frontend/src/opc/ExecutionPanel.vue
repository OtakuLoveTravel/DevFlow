<script setup lang="ts">
import SpecialChecks from './SpecialChecks.vue'
import {computed,reactive,ref} from 'vue'
import {tr} from '../personal'
import {useDesk,type Goal} from './desk'
import {artifact} from './plan'
import {phase,useOperation,type Step} from './work'
import SourceChange from './SourceChange.vue'
const props=defineProps<{goal:Goal;locked:boolean}>()
const emit=defineEmits<{changed:[]}>()
const {write,getFile,writing,problem}=useOperation(props,()=>emit('changed'))
const desk=useDesk()
const checklistSha=computed(()=>props.goal.execution?.steps.find(s=>s.id==='S3'&&s.state==='passed')
 ?.attempt?.files.find(f=>f.kind==='checklist')?.sha256)
const work=computed(()=>props.goal.execution!)
const allowed=(key:string)=>props.goal.allowed_actions.includes(key)
const active=computed(()=>work.value.steps.find(s=>['running','reported'].includes(s.state)))
const titles=(s:Step)=>props.goal.plan!.nodes.find(n=>n.id===s.id)!.outputs.map(artifact).join(' + ')
const confirmed=ref(false),passed=reactive<Record<string,boolean>>({})
const name=(s:Step,field:string)=>[props.goal.id,s.id,s.attempt?.id,field].join('/')
const input=(s:Step,field:string)=>desk.notes[name(s,field)]?.trim()||''
const base=(s:Step)=>({attempt_id:s.attempt?.id,input_digest:s.attempt?.input_digest})
const path=(s:Step,action:string)=>'steps/'+s.id+'/'+action
function publish(){if(confirmed.value)void write('publish',{})}
async function upload(s:Step,kind:string,event:Event){
 const control=event.target as HTMLInputElement,file=control.files?.[0]
 if(!file)return
 await write(path(s,'files'),{attempt_id:s.attempt?.id,customer_id:props.goal.customer.id,kind},file)
 control.value=''
}
function report(s:Step){
 const fields:Record<string,unknown>={...base(s),summary:input(s,'summary')}
 if(s.id==='S1')Object.assign(fields,{version_from:input(s,'from'),version_to:input(s,'to')})
 if(s.id==='S5')fields.verdicts=Object.fromEntries(Object.keys(props.goal.criteria_map).map(key=>[key,{
  passed:!!passed[name(s,key)],evidence:input(s,key)
 }]))
 void write(path(s,'report'),fields)
}
function verify(s:Step,decision:string){
 void write(path(s,'verify'),{...base(s),decision,opinion:input(s,'opinion')})
}
</script>

<template>
 <section class="execution">
  <div class="line">
   <h3>{{tr('分步办理','Step execution')}}</h3>
   <small>{{tr('计划','Plan')}} v{{goal.plan!.version}} · {{phase(work.state)}}</small>
  </div>
  <div v-if="problem" role="alert" class="warn">{{problem}}</div>
  <div v-if="allowed('publish')" class="inset line">
   <div>
    <p>{{tr('发布后等待本人开工，不会授权 AI。','Once published, work waits for you to start. No AI access is granted.')}}</p>
    <label><input v-model="confirmed" type="checkbox">{{tr('我已核对客户、材料与计划','I checked the customer, sources and plan')}}</label>
   </div>
   <button class="button primary" :disabled="locked||writing||!confirmed" @click="publish">{{tr('发布主单','Publish task')}}</button>
  </div>
  <SourceChange v-if="allowed('sources')" :goal="goal" :locked="locked||writing" @changed="emit('changed')"/>
  <template v-if="goal.task.status!=='draft'">
   <div v-if="work.manifest" class="inset manifest">
    <b>{{tr('S6 交付清单','S6 Delivery manifest')}}</b>
    <p><span v-if="work.manifest.versions.version_from">{{work.manifest.versions.version_from}} → {{work.manifest.versions.version_to}} · </span>{{tr('共','Total')}} {{work.manifest.files.length}} {{tr('份文件','files')}}</p>
    <SpecialChecks v-if="allowed('submit')" :items="work.manifest.special_checks" :reviews="work.manifest.special_review"
     :materials="work.manifest.materials" :sha="work.manifest.files.find(f=>f.kind==='checklist')?.sha256"/>
    <button v-for="file in work.manifest.files" :key="file.id" class="row" @click="getFile(file)">{{artifact(file.kind)}} · {{file.filename}} <small>{{file.sha256.slice(0,12)}}</small></button>
   </div>
   <div v-for="s in work.steps" :key="s.id" class="step" :data-step="s.id">
    <div class="line">
     <strong>{{s.id}}　{{titles(s)}}</strong>
     <span class="tag">{{phase(s.state)}}</span>
    </div>
    <p v-if="!s.enabled">{{tr('岗位已停用，请核对配置。','Role disabled. Check settings.')}}</p>
    <p v-else-if="s.missing_inputs">{{tr('请先补充版本依据','Add version evidence first')}}</p>
    <p v-else-if="s.waiting_for.length">{{tr('等待','Waiting for')}} {{s.waiting_for.join(' + ')}}</p>
    <button v-if="s.actions.includes('start')" class="button" :disabled="locked||writing" @click="write(path(s,'start'),{})">
     {{s.id==='S6'?tr('生成交付清单','Generate manifest'):tr('本人办理 ','Start ')+s.id}}
    </button>
    <template v-if="s.attempt">
     <small>{{tr('尝试','Attempt')}} {{s.attempt.generation}} · {{tr('输入指纹','Input digest')}} {{s.attempt.input_digest.slice(0,12)}}</small>
     <p v-if="s.attempt.result.summary" class="summary">{{s.attempt.result.summary}}</p>
     <p v-if="s.attempt.result.version_from">{{s.attempt.result.version_from}} → {{s.attempt.result.version_to}}</p>
     <p v-for="(answer,k) in s.attempt.result.verdicts" :key="k">{{k}} · {{answer.passed?tr('通过','Pass'):tr('未通过','Fail')}} · {{answer.evidence}}</p>
     <SpecialChecks v-if="s.id==='S5'&&!work.manifest&&s.attempt.plan_id===goal.plan?.id&&
       (s.state==='running'||s.state==='reported'||s.state==='passed')" :items="goal.plan?.special_checks"
       :reviews="s.attempt.result.special_review" :materials="goal.plan?.materials" :sha="checklistSha"/>
     <p v-if="s.attempt.opinion">{{s.attempt.opinion}}</p>
     <button v-for="file in s.attempt.files" :key="file.id" class="row" @click="getFile(file)">{{artifact(file.kind)}} · {{file.filename}} <small>{{file.sha256.slice(0,12)}}</small></button>
     <fieldset v-if="s.actions.includes('report')" :disabled="locked||writing">
      <div v-if="s.id==='S1'" class="pair">
       <label>{{tr('起始版本','From version')}}<input v-model="desk.notes[name(s,'from')]" maxlength="64"></label>
       <label>{{tr('目标版本','To version')}}<input v-model="desk.notes[name(s,'to')]" maxlength="64"></label>
      </div>
      <p v-if="s.id==='S2'">{{tr('仅填写通用骨架，暂不写客户版本。','Keep customer versions out of this outline.')}}</p>
      <p v-if="s.id==='S3'">{{tr('两份 DOCX 正文都需注明起始和目标版本。','Both DOCX files must name the starting and target versions.')}}</p>
      <SpecialChecks v-if="s.id==='S3'" :items="goal.plan?.special_checks" :materials="goal.plan?.materials" write/>
      <p v-if="s.id==='S4'">{{tr('DOCX 正文须标明“草稿”和“尚未实施”。','Include “draft” and “not implemented” in the DOCX.')}}</p>
      <template v-if="s.actions.includes('upload')">
       <div v-for="kind in s.required_files" :key="kind">
        <template v-if="!s.attempt.files.some(f=>f.kind===kind)">
         <label :for="kind">{{tr('上传','Upload')}}{{artifact(kind)}}</label>
         <input :id="kind" type="file" accept=".docx" @change="upload(s,kind,$event)">
        </template>
       </div>
      </template>
      <template v-if="s.id==='S5'">
       <div v-for="(text,k) in goal.criteria_map" :key="k">
        <label><input v-model="passed[name(s,k)]" type="checkbox">{{k}} · {{text}} · {{tr('通过','Pass')}}</label>
        <input v-model="desk.notes[name(s,k)]" :aria-label="tr('复核依据 ','Evidence ')+k" maxlength="1200" :placeholder="tr('文件、位置和差异','File, location and differences')">
       </div>
      </template>
      <label :for="'summary-'+s.id">{{tr('步骤结果','Step result')}}</label>
      <textarea :id="'summary-'+s.id" v-model="desk.notes[name(s,'summary')]" rows="3" maxlength="8000"/>
      <button class="button primary" :disabled="!input(s,'summary')||s.attempt.files.length<s.required_files.length" @click="report(s)">{{tr('保存步骤结果','Save step result')}}</button>
     </fieldset>
     <details v-if="s.actions.includes('return')" :open="s.state==='reported'">
      <summary>{{s.state==='reported'?tr('核验此结果','Verify result'):tr('退回此步骤','Return this step')}}</summary>
      <label :for="'opinion-'+s.id">{{tr('核验意见或退回原因','Verification note or reason')}}</label>
      <textarea :id="'opinion-'+s.id" v-model="desk.notes[name(s,'opinion')]" rows="2" maxlength="2000"/>
      <div class="tools">
       <button v-if="s.actions.includes('verify')" class="button primary" :disabled="locked||writing||!input(s,'opinion')" @click="verify(s,'pass')">{{tr('核验通过','Verify')}}</button>
       <button class="link" :disabled="locked||writing||!input(s,'opinion')" @click="verify(s,'return')">{{tr('退回修改','Return for changes')}}</button>
      </div>
     </details>
    </template>
    <details v-if="s.history.length">
     <summary>{{tr('历史尝试','Previous attempts')}} · {{s.history.length}}</summary>
     <div v-for="old in s.history" :key="old.id">
      <p>#{{old.generation}} · {{phase(old.state)}} · {{old.opinion}} · {{old.result.summary}}</p>
      <button v-for="file in old.files" :key="file.id" class="row" @click="getFile(file)">{{file.filename}} · {{file.sha256.slice(0,12)}}</button>
     </div>
    </details>
   </div>
   <small v-if="active">{{tr('先完成或退回当前步骤，再开始下一步。','Finish or return this step before starting another.')}}</small>
  </template>
 </section>
</template>
<style scoped>
.execution{margin-top:16px;padding-top:16px;border-top:1px solid var(--rule)}
.step{padding:16px 0;border-top:1px solid var(--rule)}
.step>small{display:block;margin:8px 0}
.step>.button{margin-top:10px}
.step .summary{white-space:pre-wrap;max-height:240px;overflow:auto}
.step .pair label{display:block}
.step .pair input{margin-top:8px}
</style>
