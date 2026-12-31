<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {api} from '../api/client'
import {tr} from '../personal'
import {useWorkspace} from '../stores/workspace'
import {broadcastChange} from '../workspaceBoundary'

const store=useWorkspace()
const members=computed(()=>store.users.filter(u=>u.role!=='viewer'&&u.active!==false))
const selected=ref(''),progress=ref(false),error=ref(''),notice=ref('')
const pilot=ref<{user_id:string;enabled:boolean;version:number;server_enabled:boolean}|null>(null)
let revision=0
function endpoint(id:string){return '/opc/pilots/'+encodeURIComponent(id)}
async function read(id:string){
 const ticket=++revision
 pilot.value=null;error.value='';notice.value=''
 if(!id)return
 progress.value=true
 try{
  const result=await api(endpoint(id))
  if(ticket===revision&&result.user_id===selected.value)pilot.value=result
 }catch(e){if(ticket===revision)error.value=(e as Error).message}
 finally{if(ticket===revision)progress.value=false}
}
watch(selected,read)
async function change(){
 const item=pilot.value
 if(!item?.server_enabled||item.user_id!==selected.value||progress.value)return
 progress.value=true;error.value='';notice.value=''
 try{
  const result=await api(endpoint(item.user_id),'PUT',{enabled:!item.enabled,expected_version:item.version})
  if(result.user_id!==selected.value)return
  pilot.value={...item,...result}
  if(store.user?.id===result.user_id)store.user!.opc_available=result.enabled
  notice.value=result.enabled?tr('已开放入口','Access enabled'):tr('已关闭入口','Access disabled')
  broadcastChange('access')
 }catch(e){
  await read(item.user_id)
  error.value=(e as Error).message
 }finally{progress.value=false}
}
</script>
<template>
 <details class="opc-access" @toggle="($event.target as HTMLDetailsElement).open&&!selected&&(selected=store.user?.id||'')">
  <summary>{{tr('一人公司试点','Solo workspace pilot')}}</summary>
  <p>{{tr('按成员开放入口。管理员无法查看其他人的空间内容。','Choose who can open a workspace. Admins cannot view another person’s workspace.')}}</p>
  <div class="access-row">
   <label>{{tr('试点成员','Pilot member')}}
    <select v-model="selected" :disabled="progress">
     <option v-for="user in members" :key="user.id" :value="user.id">{{user.name}}{{user.id===store.user?.id?tr('（本人）',' (you)'):''}}</option>
    </select>
   </label>
   <el-button v-if="pilot?.server_enabled" :disabled="progress" :type="pilot.enabled?'default':'primary'" @click="change">
    {{pilot.enabled?tr('关闭入口','Disable access'):tr('开放入口','Enable access')}}
   </el-button>
   <span v-else-if="pilot">{{tr('实例未开放试点','Pilot disabled on this server')}}</span>
   <span role="status">{{notice}}</span>
  </div>
  <p v-if="error" role="alert">{{error}}</p>
 </details>
</template>
<style scoped>
.opc-access p{line-height:1.6;font-size:14px;color:#51635d}
.access-row,.access-row label{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.access-row select{max-width:100%;border:1px solid #bccfc8;background:#fff;min-height:35px;border-radius:5px;padding:0 12px;font:inherit;color:inherit}
.opc-access [role=alert]{color:#ae422a}
</style>
