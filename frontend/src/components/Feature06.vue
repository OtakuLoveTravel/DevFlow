<script setup lang="ts">
import FeatureWorkspace from './FeatureWorkspace.vue'
import {onMounted,ref} from 'vue'
import {api} from '../api/client'
import {tr,useContent,type Context,type Item} from '../content06'
import MaterialDrafts from './MaterialDrafts.vue'
import KnowledgePanel from './KnowledgePanel.vue'
import FlowEditor from './FlowEditor.vue'
import OfficeTemplates from './OfficeTemplates.vue'

const projects=ref<Item[]>([]), project=ref(''), ctx=ref<Context>(), tab=ref(0)
const {run,busy,error,call}=useContent()
async function open(){
  ctx.value=undefined
  if(project.value) ctx.value={project_id:project.value,...await call('options',{project_id:project.value})}
}
function load(){
  run(async()=>{
    projects.value=await api('/feature-06')
    if(!projects.value.some(p=>p.id===project.value))project.value=projects.value[0]?.id||''
    await open()
  })
}
onMounted(load)
</script>
<template>
<FeatureWorkspace :page="6">

  <section class="content06">
    <div class="tool-strip">
    <nav>
      <button v-for="(text,i) in [tr('提取行动项','Action items'),tr('案例与审核','Cases and review'),tr('流程设计','Workflow designer'),tr('场景模板','Scenario templates')]"
        :key="i" :aria-pressed="tab===i" @click="tab=i">{{text}}</button>
    </nav>
    <header>
      <h2>{{ tr('材料与知识','Materials and knowledge') }}</h2>
      <label>{{ tr('项目','Project') }}
        <select v-model="project" :disabled="busy" @change="run(open)">
          <option v-for="p in projects" :key="p.id" :value="p.id">{{p.name}}</option>
        </select>
      </label>
      <button :disabled="busy" @click="load">{{tr('重新加载','Reload')}}</button>
    </header>
  </div>
    <p v-if="error" role="alert">{{error}}</p>
    <p v-else-if="!busy&&!projects.length">{{tr('暂无可用项目','No projects available')}}</p>
    <div v-if="ctx" :key="ctx.project_id">
      <MaterialDrafts v-if="tab===0" :ctx="ctx"/>
      <KnowledgePanel v-if="tab===1" :ctx="ctx"/>
      <FlowEditor v-if="tab===2" :ctx="ctx"/>
      <OfficeTemplates v-if="tab===3"/>
    </div>
  </section>
</FeatureWorkspace>
</template>
<style scoped>

header,nav,.content06 :deep(.row06){display:flex;align-items:center;flex-wrap:wrap;gap:10px;margin:10px 0}
h2{margin:0 auto 0 0}
nav{border-bottom:1px solid var(--el-border-color);padding-bottom:14px;margin-bottom:22px}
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
</style>
