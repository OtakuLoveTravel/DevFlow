<script setup lang="ts">
import { computed,onUnmounted,ref,watch } from 'vue'
import { api } from '../api/client'
import { t as tr } from '../i18n'
import { normalizeGitHubReference,type GitHubKind,type GitHubReference } from '../githubReference'

const props=defineProps<{kind:GitHubKind;project:string;task?:string;initial?:string;disabled?:boolean}>()
const emit=defineEmits<{(e:'apply',value:GitHubReference):void}>()
const input=ref(props.initial||''), result=ref<GitHubReference>(), error=ref(''), busy=ref(false)
const url=computed(()=>normalizeGitHubReference(input.value,props.kind))
let controller:AbortController|undefined
let generation=0
function clear(){
 generation++;controller?.abort();controller=undefined;result.value=undefined;error.value='';busy.value=false
}
onUnmounted(clear)
watch(()=>props.initial,value=>{input.value=value||''})
watch([input,()=>props.project,()=>props.task],clear,{flush:'sync'})
async function load(){
 if(!url.value||!props.project||props.disabled||busy.value)return
 clear()
 const ticket=generation,address=url.value
 controller=new AbortController()
 busy.value=true
 try{
  const preview=await api('/github-references/preview','POST',
    {url:address,project_id:props.project,...(props.task?{task_id:props.task}:{})},{signal:controller.signal})
  if(ticket!==generation)return
  if(preview?.kind!==props.kind||normalizeGitHubReference(preview.url,props.kind)!==address)throw Error(tr('GitHub 返回的预览不匹配'))
  result.value=preview
 }catch(e){
  if(ticket===generation)error.value=(e as Error).message
 }finally{if(ticket===generation)busy.value=false}
}
function attach(importInfo:boolean){
 if(!url.value||!props.project||props.disabled||busy.value)return
 emit('apply',importInfo&&result.value?result.value:{kind:props.kind,url:url.value})
}
</script>

<template>
 <details class="gh-reference">
  <summary>{{ kind==='issue'?tr('引用 GitHub Issue（可选）'):tr('关联 GitHub PR（可选）') }}</summary>
  <p class="muted">{{ kind==='issue'?tr('只填空白字段，生成草稿后仍需本人确认发布。'):tr('将该 PR 和已核对的提交加入本次交付，不代表测试通过。') }}</p>
  <div class="gh-actions">
   <el-input v-model="input" :aria-label="tr('GitHub 链接')" :placeholder="kind==='issue'?'https://github.com/owner/repo/issues/123':'https://github.com/owner/repo/pull/123'" :disabled="disabled" maxlength="1000" @keydown.enter.prevent="load"/>
   <el-button native-type="button" :disabled="!url||!project||disabled" :loading="busy" @click="load">{{ tr('读取公开信息') }}</el-button>
   <el-button native-type="button" :disabled="!url||!project||disabled||busy" @click="attach(false)">{{ tr('只关联链接') }}</el-button>
  </div>
  <p v-if="error" class="gh-error" role="status">{{ error }}</p>
  <p v-if="input&&!url&&!error" class="muted">{{ tr('请粘贴 github.com 的 HTTPS 链接。') }}</p>
  <section v-if="result" class="gh-preview" aria-live="polite">
   <strong>{{ result.title }}</strong>
   <p v-if="result.criteria">{{ tr('Issue 原有验收条件') }}：</p>
   <pre v-if="result.criteria">{{ result.criteria }}</pre>
   <pre v-else-if="result.description">{{ result.description.slice(0,600) }}</pre>
   <p v-if="result.commit_url" class="muted">{{ tr('PR 当前提交') }}：<code>{{ result.commit_url.split('/').at(-1) }}</code></p>
   <el-button native-type="button" type="primary" plain :disabled="disabled" @click="attach(true)">{{ kind==='issue'?tr('填入草稿'):tr('加入本次交付') }}</el-button>
  </section>
 </details>
</template>

<style scoped>
.gh-reference{margin:0 0 12px;padding:8px 10px;border:1px solid var(--el-border-color-light);border-radius:8px}
.gh-reference summary{font-weight:600;cursor:pointer}
.gh-reference p{margin:6px 0}
.gh-reference .muted{font-size:12px;color:var(--el-text-color-secondary)}
.gh-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.gh-actions .el-input{flex:1;min-width:min(220px,100%)}
.gh-preview{margin-top:9px;padding-top:8px;border-top:1px solid var(--el-border-color-light)}
.gh-preview pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:120px;overflow:auto}
.gh-error{color:var(--el-color-danger);font-size:12px}
</style>
