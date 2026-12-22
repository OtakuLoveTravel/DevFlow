<script setup lang="ts">
import {useAssignmentLabel} from '../composables/useAssignmentLabel'
const assignmentLabel=useAssignmentLabel()
import {computed,onMounted,ref,watch} from 'vue'
import {api} from '../api/client'
import {types,priorities,statuses} from '../domain'
import FlowPreview06 from './FlowPreview06.vue'
import {tr,useContent,type Context} from '../content06'

const props=defineProps<{ctx:Context,initialTask?:string}>()
const project_id=props.ctx.project_id
const {busy,error,call,run}=useContent()
const flows=ref<any[]>([]), tasks=ref<any[]>([]), root=ref(''), current=ref(''), name=ref('')
const nodes=ref<any[]>([]), enabled=ref(true), plan=ref<any>()
const signature=computed(()=>JSON.stringify([name.value,enabled.value,nodes.value]))
const baseline=ref(signature.value)
const dirty=computed(()=>signature.value!==baseline.value)
const unsaved=computed(()=>dirty.value||!current.value)
const linkedStatus=ref('')
const linkedTask=computed(()=>props.initialTask&&tasks.value.find(t=>t.id===props.initialTask))
const unavailable=computed(()=>!!props.initialTask&&!root.value&&!linkedTask.value&&!busy.value&&!error.value)
defineExpose({busy,dirty,refreshTasks})
function canReplace(){
  return !busy.value&&(!dirty.value||window.confirm(tr('替换当前流程会丢弃未保存的步骤和分工。继续？','Replace this workflow and discard unsaved steps and assignments?')))
}
function choose(event:Event){
  const select=event.target as HTMLSelectElement
  const id=select.value
  select.value=current.value
  if(!canReplace())return
  current.value=id
  open()
}
const modes=computed(()=>({human:tr('真人','Human'),ai:'AI',hybrid:tr('人机协作','Hybrid')}))
const conditionFields=computed<Record<string,string>>(()=>({
  type:tr('任务类型','Task type'),priority:tr('优先级','Priority'),status:tr('状态','Status')
}))
const conditionOptions:Record<string,Record<string,string>>={type:types,priority:priorities,status:statuses}
const examples=computed(()=>[tr('研发交付','Software delivery'),tr('工单处理','Support ticket'),tr('文档制作','Documentation'),tr('空白','Blank')])
const gaps=computed<Record<string,string>>(()=>({
  owner:tr('责任人缺失、不可用或技能不匹配','Missing or ineligible owner'),
  self_review:tr('禁止自验','Self-review forbidden'),reviewer:tr('需匹配根任务人工验收人','Match the root reviewer'),
  workspace:tr('缺工作区','Workspace required'),workspace_conflict:tr('并行工作区冲突','Parallel workspace conflict'),
  manual_condition:tr('条件不满足，转人工判断','Condition unresolved. Manual review needed.'),
  retry_limit:tr('请设置重试上限','Set a retry limit'),inactive_version:tr('版本停用或已更新','Inactive version'),
  inactive_task:tr('任务未就绪或项目暂停','Task or project unavailable'),permission:tr('缺少运行管理权','Management rights required')
}))
function node(mode='human',title='',after:string[]=[],review=false){
  let suffix=1
  while(nodes.value.some(n=>n.id==='n'+suffix))suffix++
  const id='n'+suffix
  nodes.value.push({id,title,role:title,after,review,mode,owner_id:'',queue:'',fallback_id:'',skills:[],inputs:'',
    output:review?tr('验收结论','Decision'):title,workspace:review?'':id,join:'all',unselected:null,condition:null,
    timeout_minutes:120,concurrency:1,on_failure:'manual',retry_limit:0})
}
function example(i:number){
  current.value=''
  enabled.value=true
  nodes.value=[]
  name.value=i===3?'':examples.value[i]
  if(i===3){baseline.value=signature.value;return}
  if(i===0){
    node('hybrid',tr('前端','Frontend'))
    node('hybrid',tr('后端','Backend'))
    node('human',tr('回归','Regression'),['n1','n2'])
  }else{
    node('human',i===1?tr('响应工单','Respond'):tr('整理素材','Gather sources'))
    node('hybrid',i===1?tr('核对解决方案','Check solution'):tr('撰写文档','Write document'),['n1'])
  }
  node('human',tr('人工验收','Final review'),[nodes.value.at(-1).id],true)
  baseline.value=signature.value
}
function remove(id:string){
  nodes.value=nodes.value.filter(n=>n.id!==id)
  for(const n of nodes.value){
    n.after=n.after.filter((k:string)=>k!==id)
    if(n.after.length<2){n.join='all';n.unselected=null}
  }
}
watch([signature,current],()=>{plan.value=null},{flush:'sync'})
watch(root,()=>{plan.value=null})
function open(){
  const f=flows.value.find(x=>x.id===current.value)
  if(!f){example(3);return}
  name.value=f.name
  enabled.value=f.enabled
  nodes.value=JSON.parse(JSON.stringify(f.nodes))
  baseline.value=signature.value
}
async function load(){
  flows.value=(await call('list_flows',{project_id})).items
  if(!current.value) current.value=flows.value[0]?.id||''
  if(current.value) open()
  else if(props.ctx.manager) example(0)
}
async function readTasks(initial=false){
  plan.value=null
  const previous=root.value
  tasks.value=[]
  root.value=''
  const rows=(await api('/execution')).items.filter((t:any)=>t.project_id===project_id)
  tasks.value=rows.filter((t:any)=>['todo','in_progress'].includes(t.status))
  linkedStatus.value=rows.find((t:any)=>t.id===props.initialTask)?.status??''
  const id=previous||props.initialTask||(initial?tasks.value[0]?.id:'')
  if(tasks.value.some((t:any)=>t.id===id))root.value=id
}
function refreshTasks(){return run(()=>readTasks())}
onMounted(()=>run(async()=>{
  await load()
  await readTasks(true)
}))
function save(){
  if(!props.ctx.manager)return
  return run(async()=>{
    const result=await call('save_flow',{project_id,name:name.value,previous:current.value||null,
      enabled:enabled.value,nodes:nodes.value},true)
    current.value=result.id
    baseline.value=signature.value
    await load()
  })
}
const executionLink=computed(()=>{
  const row=plan.value
  if(!props.ctx.manager||!row?.ready||unsaved.value||row.task_id!==root.value||row.template_version!==current.value||
     row.project_id!==project_id||!Number.isInteger(row.task_version))return ''
  return '/feature-05?'+new URLSearchParams({task:row.task_id,template_version:row.template_version,task_version:String(row.task_version)})
})
function preview(){
  if(!root.value||!tasks.value.some(t=>t.id===root.value)||(!props.ctx.manager&&unsaved.value))return
  run(async()=>{
    plan.value=null
    plan.value=unsaved.value?await call('simulate_flow',{project_id,nodes:nodes.value,task_id:root.value}):await call('preview_flow',{project_id,template_version:current.value,task_id:root.value})
  })
}
function drop(e:DragEvent){
  const mode=e.dataTransfer?.getData('text/plain')
  if(mode&&Object.hasOwn(modes.value,mode)&&props.ctx.manager&&!busy.value)node(mode)
}
function who(id:string){return props.ctx.members.find(m=>m.id===id)?.name||'—'}
function destination(id:string){
  const node=plan.value.nodes.find((n:any)=>n.id===id)
  if(!node)return id
  const recipient=node.owner_id?who(node.owner_id):[node.queue,who(node.fallback_id)].filter(Boolean).join(' / ')
  return node.title+' · '+recipient
}
function title(id:string){return nodes.value.find(n=>n.id===id)?.title||id}
function skills(n:any,e:Event){n.skills=(e.target as HTMLInputElement).value.split(/[,，]/).map(x=>x.trim()).filter(Boolean)}
</script>
<template>
  <p v-if="unavailable" role="alert">
    {{linkedStatus==='accepted'?tr('此任务已验收，无法试排。请另选待开始或进行中的任务。','This task was accepted. Choose a task that is ready or in progress.'):tr('原任务不可见或不符合试排条件，请核对项目或另选任务。','This task is unavailable or ineligible. Check the project or select another task.')}}
  </p>
  <p v-else-if="linkedTask&&root===initialTask">{{tr('试排任务','Preview task')}} · {{linkedTask.number}} · {{linkedTask.title}}</p>
  <small v-if="!ctx.manager&&current">{{tr('只读查看，可预览已保存的流程。','Read-only. You can preview saved workflows.')}}</small>
  <div class="row06">
    <label>{{tr('选择已有流程','Saved workflow')}}
      <select :value="current" :disabled="busy" @change="choose"><option value="">—</option>
        <option v-for="f in flows" :key="f.id" :value="f.id">{{f.name}} v{{f.version}} {{f.enabled?'':tr('已停用','Inactive')}}</option>
      </select>
    </label>
    <template v-if="ctx.manager"><button v-for="(label,i) in examples" :key="i" :disabled="busy" @click="canReplace()&&example(i)">+ {{label}}</button></template>
  </div>
  <p v-if="!ctx.manager&&!current">{{tr('尚无已保存模板，请联系项目经理。','Ask a project manager to save a template.')}}</p>
  <fieldset v-else :disabled="busy||!ctx.manager" @dragover.prevent @drop.prevent="drop">
    <legend>{{tr('谁负责哪一步','Steps and owners')}}</legend>
    <div class="row06">
      <input v-model="name" :placeholder="tr('模板名称','Template name')">
      <label><input v-model="enabled" type="checkbox">{{tr('允许在新任务中使用','Available for new tasks')}}</label>
      <button v-for="(label,m) in modes" :key="m" draggable="true" @dragstart="$event.dataTransfer?.setData('text/plain',m)" @click="node(m)">+ {{label}}</button>
    </div>
    <p>{{tr('展开步骤设置负责人和交付内容。最后一步须由一位同事验收。保存流程不会派单。','Expand a step to set its owner and output. End with one human review. Saving does not assign tasks.')}}</p>
    <details v-for="(n,index) in nodes" :key="n.id">
      <summary>{{index+1}}. <b>{{n.title||tr('新步骤','New step')}}</b> · {{who(n.owner_id||n.fallback_id)==='—'?tr('未选负责人','No owner'):who(n.owner_id||n.fallback_id)}}
        <small v-if="n.after.length"> · {{tr('先完成','After')}} {{n.after.map(title).join(n.join==='all'?' + ':' / ')}}</small>
      </summary>
      <div class="grid06">
        <label>{{tr('步骤','Step')}}<input v-model="n.title"></label>
        <label v-if="n.mode!=='human'">{{tr('虚拟员工显示名','Virtual employee name')}}<input v-model="n.display_name" maxlength="48" :placeholder="n.role"></label>
        <label>{{tr('岗位职责','Role')}}<input v-model="n.role"></label>
        <label>{{tr('执行方式','Mode')}}<select v-model="n.mode"><option v-for="(label,m) in modes" :key="m" :value="m">{{label}}</option></select></label>
        <label v-for="(label,k) in {owner_id:tr('责任人','Owner'),fallback_id:tr('兜底人','Fallback')}" :key="k">{{label}}
          <select v-model="n[k]" :aria-label="label"><option value="">—</option><option v-for="u in ctx.members" :key="u.id" :value="u.id">{{assignmentLabel(u)}}</option></select>
        </label>
        <label>{{tr('接单队列','Queue')}}<input v-model="n.queue"></label>
        <label>{{tr('技能，逗号分隔','Skills, comma separated')}}<input :value="n.skills.join(', ')" @change="skills(n,$event)"></label>
        <label>{{tr('输入','Inputs')}}<input v-model="n.inputs"></label>
        <label>{{tr('产物','Output')}}<input v-model="n.output"></label>
        <label>{{tr('工作区标识','Workspace key')}}<input v-model="n.workspace"></label>
        <label>{{tr('超时分钟','Timeout (min)')}}<input type="number" v-model.number="n.timeout_minutes" min="1"></label>
        <label>{{tr('并发上限','Concurrency')}}<input type="number" v-model.number="n.concurrency" min="1" max="32"></label>
        <label>{{tr('失败路径','Failure')}}<select v-model="n.on_failure"><option value="manual">{{tr('人工协调','Manual')}}</option><option value="retry">{{tr('重试','Retry')}}</option><option value="return">{{tr('退回','Return')}}</option></select></label>
        <label>{{tr('重试上限','Retry limit')}}<input type="number" v-model.number="n.retry_limit" min="0" max="5"></label>
      </div>
      <div class="row06">{{tr('依赖','Requires')}}
        <label v-for="d in nodes.filter(x=>x.id!==n.id)" :key="d.id"><input v-model="n.after" type="checkbox" :value="d.id">{{d.id}} · {{d.title}}</label>
        <select v-model="n.join" @change="n.unselected=n.join==='any'?'manual':null"><option value="all">{{tr('全部满足','All')}}</option><option value="any">{{tr('任一，其他转人工','Any, others to manual review')}}</option></select>
      </div>
      <div class="row06">
        <label><input type="checkbox" v-model="n.review">{{tr('验收节点','Review step')}}</label>
        <button @click="n.condition=n.condition?null:{field:'priority',value:''}">{{n.condition?tr('移除条件','Remove condition'):tr('添加条件','Add condition')}}</button>
        <template v-if="n.condition">
          <select v-model="n.condition.field" :aria-label="tr('判断字段','Condition field')" @change="n.condition.value=''">
            <option v-for="(label,key) in conditionFields" :key="key" :value="key">{{label}}</option>
          </select>
          = <select v-model="n.condition.value" :aria-label="tr('判断值','Condition value')">
            <option value="">—</option>
            <option v-if="n.condition.value&&!Object.hasOwn(conditionOptions[n.condition.field],n.condition.value)" :value="n.condition.value">{{n.condition.value}}</option>
            <option v-for="(label,key) in conditionOptions[n.condition.field]" :key="key" :value="key">{{label}}</option>
          </select>
        </template>
        <button @click="remove(n.id)">{{tr('删除节点','Remove step')}}</button>
      </div>
    </details>
    <button v-if="ctx.manager" class="primary06" :disabled="!unsaved||!nodes.length||!name" @click="save">{{tr('保存新版本','Save revision')}}</button>
  </fieldset>
  <div class="row06">
    <span>{{tr('选择任务试排','Preview with')}}</span>
    <select v-model="root" :disabled="busy" :aria-label="tr('用哪项任务试排','Example task')"><option value="">—</option><option v-for="t in tasks" :key="t.id" :value="t.id">{{t.number}} · {{t.title}}</option></select>
    <button :disabled="busy||!nodes.length||!root" @click="preview">{{tr('预览分工','Preview assignments')}}</button>
    <small v-if="!root&&!initialTask&&!tasks.length&&!busy&&!error">{{tr('先发布一项任务，才能用它试排流程。','Publish a task before previewing this workflow.')}}</small>
  </div>
  <p v-if="error" role="alert">{{error}}</p>
  <article v-if="plan" aria-live="polite">
    <strong>{{plan.ready&&unsaved?tr('未保存，可保存新版本','Unsaved. Save a revision.'):plan.ready?tr('可提交运行确认','Ready for confirmation'):tr('以下步骤需要调整','Check these steps')}}</strong>
    <p v-for="g in plan.gaps" :key="g">{{g.includes(':')?title(g.split(':')[0])+' · ':''}}{{gaps[g.split(':').at(-1)]||g}}</p>
          <p v-for="n in plan.skipped" :key="'skip-'+n.id">{{tr('条件分支未选中，不创建任务','Unselected branch, no task created')}} · {{n.title}} <span v-if="n.condition">({{conditionFields[n.condition.field]}} = {{conditionOptions[n.condition.field][n.condition.value]||n.condition.value}})</span></p>
    <FlowPreview06 :plan="plan"/>
    <ol><li v-for="(stage,i) in plan.stages" :key="i">{{stage.map(title).join(' + ')}}</li></ol>
    <p v-for="n in plan.nodes" :key="n.id">{{destination(n.id)}} · {{tr('候选','Candidates')}} {{plan.candidates[n.id].map(who).join(', ')||'—'}} · {{n.output}} → {{plan.next[n.id].map(destination).join(', ')||tr('结束','End')}}</p>
    <p v-if="!unsaved">{{tr('版本标识','Version ID')}} {{plan.template_version}}</p>
    <a v-if="executionLink" :href="executionLink">{{tr('到「执行进度」核对并确认','Review and confirm in Execution')}}</a>
  </article>
</template>
<style scoped>
details{border-top:1px solid #dfe7e4;padding:4px 0}
details:last-of-type{margin-bottom:8px;border-bottom:1px solid #dfe7e4}
summary{cursor:pointer;padding:6px 0}
</style>
