<script setup lang="ts">
import {t} from '../i18n'
import {computed,ref} from 'vue'
import {ElMessage} from 'element-plus'
import {api} from '../api/client'
import type {Row} from '../domain'
import {agentScopes,agentScopeNames} from '../agentCredentialScopes'
import {useWorkspace} from '../stores/workspace'

const props=defineProps<{credential:Row}>()
const emit=defineEmits<{updated:[]}>()
const store=useWorkspace()
const visible=ref(false),saving=ref(false),selected=ref<string[]>([]),expected=ref<string[]>([])
const openedId=ref('')
const paired=computed(()=>props.credential.scopes?.includes('workbench:execute'))
const canDelegate=computed(()=>paired.value && props.credential.active &&
 props.credential.user_id===store.user?.id && props.credential.name==='DevFlow · codex' &&
 props.credential.id.startsWith('pair_'))
const optionalScopes=['tasks:create','tasks:dispatch','workspace:read','workbench:author','workbench:decide','workbench:claim']
const changed=computed(()=>optionalScopes.some(s=>selected.value.includes(s)!==expected.value.includes(s)))
function selectAll(){
 if(canDelegate.value)selected.value=[...new Set([...expected.value,...optionalScopes])]
}
function open(){
 openedId.value=props.credential.id
 selected.value=[...(props.credential.scopes||[])]
 expected.value=[...selected.value]
 visible.value=true
}
async function save(){
 if(saving.value||openedId.value!==props.credential.id)return
 if(paired.value){
  if(!canDelegate.value || !changed.value)return
  selected.value=[...expected.value.filter(s=>!optionalScopes.includes(s)),...optionalScopes.filter(s=>selected.value.includes(s))]
 }else if(selected.value.includes('workbench:execute')||expected.value.includes('workbench:execute'))return
 if(!selected.value.length){ElMessage.error(t('至少保留一项操作权限'));return}
 if(selected.value.includes('tasks:manage')&&!selected.value.includes('tasks:read')){ElMessage.error(t('任务管理需同时保留读取任务权限'));return}
 saving.value=true
 try{
  await api(`/agent-credentials/${props.credential.id}/scopes`,'PATCH',{scopes:selected.value,expected_scopes:expected.value})
  visible.value=false;emit('updated');ElMessage.success(t('权限已更新，密钥无需更换'))
 }catch(e){ElMessage.error((e as Error).message)}finally{saving.value=false}
}
</script>

<template>
 <el-button text type="primary" :disabled="!credential.active" @click="open">{{ t('权限') }}</el-button>
 <el-dialog v-model="visible" :title="t('{v0} · 操作权限',{v0:credential.name})" width="min(680px,94vw)" append-to-body>
  <template v-if="paired">
   <template v-if="canDelegate">
    <el-button type="primary" plain :disabled="saving" @click="selectAll">{{t('全选可委托权限')}}</el-button>
    <p>{{t('仅限此连接已获授权的项目。Codex 可按你的指令直接操作，无需逐项确认。送验后仍由验收人决定是否通过。')}}</p>
    <el-checkbox-group v-model="selected" :disabled="saving">
     <el-checkbox v-for="scope in optionalScopes" :key="scope" :value="scope">{{agentScopeNames[scope]}}</el-checkbox>
    </el-checkbox-group>
    <p class="muted small">{{t('关闭直接领取会立即结束对应租约。保存后请在 Codex 刷新工具列表。')}}</p>
   </template>
   <template v-else>
    <p>{{ credential.scopes.map((s:string)=>agentScopeNames[s]||s).join(' · ') }}</p>
    <p>{{ t('对话处理权限仅在插件配对时签发。此凭证不能修改权限或轮换密钥。如需调整，请吊销后重新配对。') }}</p>
   </template>
  </template>
  <template v-else>
  <p>{{ t('任务操作仍按代表成员当前的项目、任务及验收权限判断，勾选操作不会增加成员本身的权限，也不会自动确认AI执行。') }}</p>
  <el-checkbox-group v-model="selected">
   <el-checkbox v-for="scope in agentScopes" :key="scope" :value="scope">{{agentScopeNames[scope]}}</el-checkbox>
  </el-checkbox-group>
  <p class="muted small">{{ t('移除权限会使这把Key的当前执行租约失效；增加操作权限不更换密钥。') }}</p>
  </template>
  <template #footer><el-button :disabled="saving" @click="visible=false">{{ t('取消') }}</el-button><el-button v-if="!paired||canDelegate" type="primary" :loading="saving"
    :disabled="paired&&!changed" @click="save">{{ t('保存权限') }}</el-button></template>
 </el-dialog>
</template>
