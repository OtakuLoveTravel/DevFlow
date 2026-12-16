<script setup lang="ts">
import FeatureWorkspace from './FeatureWorkspace.vue'
import {computed,inject,onBeforeUnmount,onMounted,ref,watch} from 'vue'
import {routerKey,type LocationQuery} from 'vue-router'
import {syncDesktopDraft} from '../desktop'
import {api} from '../api/client'
import {tr,useContent,type Context,type Item,type MaterialPolicy} from '../content06'
import MaterialDrafts from './MaterialDrafts.vue'
import KnowledgePanel from './KnowledgePanel.vue'
import FlowEditor from './FlowEditor.vue'
import OfficeTemplates from './OfficeTemplates.vue'

const material=ref<InstanceType<typeof MaterialDrafts>>()
const knowledge=ref<InstanceType<typeof KnowledgePanel>>()
const workflow=ref<InstanceType<typeof FlowEditor>>()
function applySteps(id:string){
  if(material.value?.appendTemplate(id))tab.value=0
}
const projects=ref<Item[]>([]), project=ref(''), ctx=ref<Context>(), tab=ref(0)
const {run,busy,error,call}=useContent()
const locked=computed(()=>busy.value||!!material.value?.busy||!!knowledge.value?.busy||!!workflow.value?.busy)
const dirty=computed(()=>!!material.value?.dirty||!!knowledge.value?.dirty||!!workflow.value?.dirty)
const draftKey=Symbol('materials')
const router=inject(routerKey,null)
function workflowTarget(query:LocationQuery={}){
  if(!('task' in query||'project' in query||'tab' in query))return
  const valid=(id:unknown):id is string=>typeof id==='string'&&!!id.trim()&&id===id.trim()
  const {project,task,tab}=query
  if(valid(project)&&!('task' in query||'tab' in query))return {project,task:''}
  if(tab==='workflow'&&valid(project)&&valid(task))return {project,task}
  return null
}
const target=computed(()=>workflowTarget(router?.currentRoute?.value.query))
const routeKey=computed(()=>JSON.stringify(target.value))
let generation=0
function confirmDiscard(switching=false){
  if(!dirty.value)return true
  return window.confirm(switching
    ? tr('切换项目会丢弃未保存的修改。确定切换？','Switch projects and discard unsaved changes?')
    : tr('离开会丢弃未保存的修改。确定离开？','Leave and discard unsaved changes?'))
}
function warnBeforeUnload(event:BeforeUnloadEvent){
  if(!dirty.value)return
  event.preventDefault()
  event.returnValue=true
}
// App renders the component directly, outside RouterView.
const removeGuard=router?.beforeEach((to,from)=>{
  if(to.path!==from.path)return confirmDiscard()
  return JSON.stringify(workflowTarget(to.query))===JSON.stringify(workflowTarget(from.query))||confirmDiscard(true)
})
watch(dirty,enabled=>{
  syncDesktopDraft(draftKey,enabled)
  if(typeof window==='undefined')return
  if(enabled)window.addEventListener('beforeunload',warnBeforeUnload)
  else window.removeEventListener('beforeunload',warnBeforeUnload)
},{flush:'sync'})
onBeforeUnmount(()=>{
  generation++
  syncDesktopDraft(draftKey,false)
  removeGuard?.()
  if(typeof window!=='undefined')window.removeEventListener('beforeunload',warnBeforeUnload)
})
async function open(id:string,seq=generation){
  const options=await call('options',{project_id:id})
  if(seq!==generation)return
  if(options.project_id&&options.project_id!==id)throw Error(tr('项目已变化，请重新加载。','Project changed. Reload to continue.'))
  // Update the options in place. A new material editor is needed only for a different project or account.
  if(ctx.value?.project_id===id&&ctx.value.actor_id===options.actor_id){
    const sameAccess=ctx.value.manager===options.manager
    Object.assign(ctx.value,options)
    if(sameAccess)await Promise.all([knowledge.value?.refresh(),workflow.value?.refreshTasks()])
  }else ctx.value={...options,project_id:id}
  if(seq===generation)project.value=id
}
function switchProject(event:Event){
  const select=event.target as HTMLSelectElement
  const id=select.value
  select.value=project.value
  if(locked.value||id===project.value||!projects.value.some(p=>p.id===id))return
  if(router&&target.value!==undefined){
    const query:LocationQuery={...router.currentRoute.value.query,project:id}
    delete query.task
    delete query.tab
    return router.replace({path:'/feature-06',query})
  }
  if(confirmDiscard(true))return run(()=>open(id))
}
function policyUpdated(value:MaterialPolicy){
  if(!ctx.value)return
  ctx.value.material_policy=value
  return run(()=>open(project.value))
}
async function load(navigation=false){
  if(!navigation&&locked.value)return
  const seq=++generation, link=target.value
  material.value?.removeHistory()
  busy.value=true
  error.value=''
  try{
    const available:Item[]=await api('/feature-06')
    if(seq!==generation)return
    projects.value=available
    if(link===null||link&&!available.some(p=>p.id===link.project)){
      ctx.value=undefined
      project.value=''
      error.value=tr('流程链接无效或项目不可见，请核对链接或手动选择项目。','Invalid workflow link or unavailable project. Check the link or select a project.')
      return
    }
    if(project.value&&!available.some(p=>p.id===project.value)){
      ctx.value=undefined
      project.value=''
    }
    const id=link?.project||project.value||available[0]?.id
    if(id)await open(id,seq)
  }catch(e){
    if(seq===generation)error.value=(e as Error).message
  }finally{
    if(seq===generation)busy.value=false
  }
}
function navigate(){
  // Same-page links can change project and task while the previous read is pending.
  ctx.value=undefined
  projects.value=[]
  project.value=''
  tab.value=target.value?.task||target.value===null?2:0
  void load(true)
}
watch(routeKey,()=>{if(router?.currentRoute.value.path==='/feature-06')navigate()})
onMounted(navigate)
</script>
<template>
<FeatureWorkspace :page="6">

  <section class="content06">
    <div class="tool-strip">
    <nav>
      <button v-for="(text,i) in [tr('从材料建任务','From notes'),tr('查解决办法','Find solutions'),tr('安排流程','Plan workflows'),tr('分工示例','Work examples')]"
        :key="i" :aria-pressed="tab===i" @click="tab=i">{{text}}</button>
    </nav>
    <header>
      <label>{{ tr('项目','Project') }}
        <select :value="project" :disabled="locked" @change="switchProject">
          <option v-if="!project" disabled value="">{{tr('请选择项目','Select a project')}}</option>
          <option v-for="p in projects"  :key="p.id" :value="p.id">{{p.name}}</option>
        </select>
      </label>
      <button :disabled="locked" @click="load()">{{tr('重新加载','Reload')}}</button>
    </header>
  </div>
    <p v-if="error" role="alert">{{error}}</p>
    <p v-else-if="!busy&&!projects.length">{{tr('暂无可用项目','No projects available')}}</p>
    <div v-if="ctx" :key="ctx.actor_id+':'+ctx.project_id" :inert="busy">
      <div :hidden="tab!==0"><MaterialDrafts ref="material" :ctx="ctx" :locked="busy" @policy-updated="policyUpdated"/></div>
      <div v-if="tab===1||knowledge?.dirty||knowledge?.busy" :hidden="tab!==1">
        <KnowledgePanel ref="knowledge" :key="String(ctx.manager)" :ctx="ctx"/>
      </div>
      <div v-if="tab===2||workflow?.dirty||workflow?.busy" :hidden="tab!==2">
        <FlowEditor ref="workflow" :key="JSON.stringify([ctx.manager,target?.task])" :ctx="ctx" :initial-task="target?.task"/>
      </div>
      <OfficeTemplates v-if="tab===3" :members="ctx.members" can-apply @apply="applySteps"/>
    </div>
  </section>
</FeatureWorkspace>
</template>
<style scoped>

.content06 :deep(.row06){display:flex;align-items:center;flex-wrap:wrap;gap:10px;margin:10px 0}
.content06 :deep(:is(select,input:not([type=checkbox]),textarea,button)){max-width:100%;min-width:0;border:1px solid var(--el-border-color,#bbc9d8);border-radius:6px;padding:7px 10px;color:inherit;background:var(--el-bg-color,white);font:inherit;box-sizing:border-box}
.content06 :deep(button){cursor:pointer}
.content06 :deep(button:disabled){opacity:.55;cursor:default}
.content06 :deep(button:is([aria-pressed=true],.primary06)){color:white;background:var(--accent);border-color:var(--accent)}
.content06 :deep(button:hover:not(:disabled)){border-color:var(--accent)}

.content06 :deep(textarea){width:100%;resize:vertical}
.content06 :deep([role=alert]){color:#b64024}
.content06 :deep(.grid06){display:grid;grid-template-columns:repeat(auto-fit,minmax(min(210px,100%),1fr));gap:12px}
.content06 :deep(.grid06 label){display:grid;gap:4px;min-width:0}
.content06 :deep(small){font-size:13px}

.content06 :deep(:is(.row06,.grid06,.tool-strip,nav)>*){min-width:0;max-width:100%;box-sizing:border-box}
.content06 :deep(:is(button,summary,a,legend)){white-space:normal;overflow-wrap:anywhere;max-width:100%}
.content06 :deep(.grid06 label){grid-template-columns:minmax(0,1fr)}
.content06 :deep(.grid06 label>:is(input:not([type=checkbox]),select,textarea)){width:100%}
.content06 :deep(legend){box-sizing:border-box}
@container (max-width:760px){
 .content06 .tool-strip>header{width:100%}
 .content06 .tool-strip>header label{flex:1 1 200px;flex-wrap:wrap}
 .content06 .tool-strip>header select{flex:1 1 120px;max-width:100%}
}
@container (max-width:480px){
 .content06 :deep(.row06>label:has(select)),.content06 :deep(.row06>label:has(input:not([type=checkbox],[type=file]))){display:grid;grid-template-columns:minmax(0,1fr);width:100%}
 .content06 :deep(.row06>:is(select,input:not([type=checkbox]))){width:100%}
 .content06 :deep(.row06 label select){width:100%}
}
</style>
