<script setup lang="ts">
import {t} from '../i18n'
import {computed,onMounted,ref,watch} from 'vue'
import {api} from '../api/client'

type Sender={id:string;owner_name:string;email:string;team_ids:string[]}
const props=defineProps<{modelValue?:string|null;teamIds:string[];project:boolean;creatingTeam?:boolean}>()
const emit=defineEmits<{'update:modelValue':[id:string|null];invalid:[value:boolean]}>()
const originalId=props.modelValue
const senders=ref<Sender[]>([]),loading=ref(false),failed=ref(false)
const fallback=computed(()=>props.project?t('使用团队默认发件人'):t('暂不指定团队发件人'))
const available=computed(()=>senders.value.filter(sender=>props.teamIds.every(id=>sender.team_ids.includes(id))))
const unavailable=computed(()=>!!props.modelValue&&!available.value.some(sender=>sender.id===props.modelValue))
const invalid=computed(()=>unavailable.value&&props.modelValue!==originalId)
watch(invalid,value=>emit('invalid',value),{flush:'sync'})
async function load(){
 if(loading.value||props.creatingTeam)return
 loading.value=true
 failed.value=false
 try{senders.value=await api('/organization/mail-senders')}
 catch{failed.value=true}
 finally{loading.value=false}
}
onMounted(load)
</script>

<template>
 <div class="sender-picker">
  <template v-if="creatingTeam">
   <p>{{ t('创建后为团队授权邮箱，再到「编辑团队」选择发件人。') }}</p>
  </template>
  <template v-else>
   <el-select :model-value="modelValue||undefined" :loading="loading" filterable clearable
    :aria-label="project?t('项目发件人'):t('团队默认发件人')" :placeholder="fallback"
    :no-data-text="t('暂无获授权的发件人')" @update:model-value="(value?:string)=>emit('update:modelValue',value||null)">
    <el-option v-if="unavailable" :value="modelValue!" disabled
     :label="loading?t('正在核对原发件人'):invalid?t('请重新选择发件人'):t('保留原发件人')"/>
    <el-option v-for="s in available" :key="s.id" :value="s.id" :label="s.owner_name+' · '+s.email"/>
   </el-select>
   <div v-if="failed" role="alert">{{ t('发件人加载失败，原配置不变。') }}<el-button link type="primary" @click="load">{{ t('重新加载') }}</el-button></div>
   <p v-else-if="invalid" role="alert">{{ t('发件人未获全部关联团队授权，请重新选择或使用默认发件人。') }}</p>
   <p v-else-if="unavailable&&!loading">{{ t('原发件人当前不可选，未修改时保留原配置。') }}</p>
   <p v-else-if="!loading&&!available.length">{{ t('暂无可选发件人，请先为关联团队授权邮箱。') }}</p>
   <el-button v-if="modelValue" link type="primary" @click="emit('update:modelValue',null)">{{fallback}}</el-button>
  </template>
 </div>
</template>

<style scoped>
.sender-picker{min-width:0;width:100%;font-size:12px;color:#556d62;line-height:1.6}
.sender-picker p{margin:4px 0 0}
.sender-picker .el-button.is-link{height:auto;min-height:26px;padding:2px}
</style>
