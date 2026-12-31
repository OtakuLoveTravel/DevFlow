<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {api,ApiError} from '../api/client'
import {newRequestId} from '../browserCrypto'
import {tr} from '../personal'
import {useWorkspace} from '../stores/workspace'

const emit=defineEmits<{ready:[]}>()
const store=useWorkspace(),account=store.user?.id
const name=ref(''),team=ref(store.teams.length===1?store.teams[0]!.id:'')
const busy=ref(false),refreshOnly=ref(false),error=ref('')
const eligible=computed(()=>account&&store.user&&store.user.id===account&&store.user.role==='admin'&&
 !store.user.agent_id&&!store.user.delegated_by&&!store.projects.length)
// 工作区刷新会立即卸载首次设置页。在组件仍挂载时交给上层切换页面。
watch(()=>store.projects.length,count=>{
 if(count&&refreshOnly.value&&store.user?.id===account)emit('ready')
},{flush:'sync'})
let last={key:'',id:''}
async function create(){
 if(!eligible.value||busy.value)return
 error.value=''
 busy.value=true
 try{
  if(!refreshOnly.value){
   const title=name.value.trim()
   if(!title){error.value=tr('请填写项目名称','Enter a project name.');return}
   if(store.teams.length&&!store.teams.some(t=>t.id===team.value)){
    error.value=tr('请选择项目所属团队','Choose a team for the project.')
    return
   }
   const payload={name:title,...(store.teams.length?{team_id:team.value}:{create_team:true})}
   const key=JSON.stringify(payload)
   if(last.key!==key)last={key,id:newRequestId()}
   await api('/projects/first','POST',{...payload,request_id:last.id})
   refreshOnly.value=true
  }
  if(store.user?.id!==account)return
  await store.refresh()
  if(store.user?.id!==account)return
  if(!store.projects.length)refreshOnly.value=false
 }catch(e){
  if(e instanceof ApiError&&e.code==='WORKSPACE_CHANGED')refreshOnly.value=true
  error.value=(e as Error).message
 }finally{busy.value=false}
}
</script>
<template>
 <section v-if="eligible" class="first-project">
  <h2>{{tr('创建第一个项目','Create your first project')}}</h2>
  <a v-if="store.user?.opc_available" class="text-link" href="/opc">{{tr('一个人经营？创建我的工作空间','Working solo? Create my workspace')}}</a>
  <p>{{tr('项目用来归集待办和完成记录。一个人也可以开始，之后再邀请同事。','A project keeps tasks and completed work together. Start on your own and invite teammates later.')}}</p>
  <el-form label-position="top" @submit.prevent="create" :disabled="busy">
   <el-form-item :label="tr('项目名称','Project name')" required>
    <el-input v-model="name" :disabled="refreshOnly" :placeholder="tr('例如，客户支持','For example, Customer support')" maxlength="120" size="large"/>
   </el-form-item>
   <el-form-item v-if="store.teams.length" :label="tr('所属团队','Team')" required>
    <el-select v-model="team" :disabled="refreshOnly" filterable :placeholder="tr('选择团队','Select team')">
     <el-option v-for="t in store.teams" :key="t.id" :label="t.name" :value="t.id"/>
    </el-select>
   </el-form-item>
   <p>{{store.teams.length?tr('你将成为项目负责人。其他人需要单独加入项目。','You will lead the project. Other members must be added separately.'):
     tr('会同时创建同名团队，由你负责团队和项目。','A team with the same name will be created. You will lead both.')}}</p>
   <p v-if="error" role="alert">{{error}}</p>
   <div class="project-actions">
    <el-button native-type="submit" type="primary" :loading="busy">{{refreshOnly?tr('重新读取项目','Reload projects'):tr('创建并进入今日计划','Create and open Today')}}</el-button>
    <RouterLink to="/feature-02?note=1">{{tr('先写私人速记','Write a private note first')}}</RouterLink>
   </div>
  </el-form>
 </section>
</template>
<style scoped>
.first-project{width:min(100%,520px);margin:clamp(26px,10vh,110px) auto 28px;overflow-wrap:anywhere}
.first-project h2{font-size:21px;margin:0 0 10px}
.first-project p{font-size:14px;line-height:1.7;color:#576a64;margin:8px 0}
.first-project [role=alert]{color:#a3452c}
.first-project .el-form{margin-top:24px}
.project-actions{display:flex;gap:12px 22px;flex-wrap:wrap;align-items:center;margin-top:22px}
.project-actions a{color:var(--accent);font-size:14px}
.project-actions .el-button{max-width:100%;white-space:normal;min-height:38px;height:auto;line-height:1.4}
</style>
