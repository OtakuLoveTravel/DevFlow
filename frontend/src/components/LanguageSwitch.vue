<script setup lang="ts">
import {ref} from 'vue'
import {ElMessage} from 'element-plus'
import {locale,setLocale,t} from '../i18n'
import {api} from '../api/client'
import {useWorkspace} from '../stores/workspace'

const store=useWorkspace()
const saving=ref(false)
async function switchLanguage(){
 if(saving.value)return
 const next=locale.value==='en-US'?'zh-CN':'en-US'
 const user=store.user
 if(user&&!user.must_change_password){
  saving.value=true
  try{
   await api('/auth/locale','POST',{locale:next})
   if(!store.user||store.user.id!==user.id)return
   store.user.locale=next
  }catch{
   ElMessage.error(t('语言偏好保存失败'))
   return
  }finally{saving.value=false}
 }
 setLocale(next)
}
</script>
<template>
 <button type="button" class="language-switch" :disabled="saving" :title="t('语言')" @click="switchLanguage">
  <span :lang="locale==='zh-CN'?'en-US':'zh-CN'">{{locale==='zh-CN'?'English':'简体中文'}}</span>
 </button>
</template>
<style scoped>
.language-switch{background:transparent;border:1px solid #ceddd9;border-radius:8px;color:#175344;font:inherit;font-size:13px;font-weight:600;padding:7px 10px;white-space:nowrap;cursor:pointer}
.language-switch:hover{background:#edf7f2}
.language-switch:disabled{opacity:.6;cursor:wait}
.login-form .language-switch{float:right}
</style>
