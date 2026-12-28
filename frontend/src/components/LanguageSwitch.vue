<script setup lang="ts">
import {ElMessage} from 'element-plus'
import {locale,t} from '../i18n'
import {useWorkspace} from '../stores/workspace'

const store=useWorkspace()
async function switchLanguage(){
 try{await store.changeLocale(locale.value==='en-US'?'zh-CN':'en-US')}
 catch{ElMessage.error(t('语言偏好保存失败'))}
}
</script>
<template>
 <button type="button" class="language-switch" :disabled="store.languageSaving" :aria-busy="store.languageSaving" :title="t('语言')" :aria-label="locale==='zh-CN'?'English':'简体中文'" @click="switchLanguage">
  <span class="abbreviation" aria-hidden="true">{{locale==='zh-CN'?'EN':'中'}}</span>
  <span class="full-language" :lang="locale==='zh-CN'?'en-US':'zh-CN'">{{locale==='zh-CN'?'English':'简体中文'}}</span>
 </button>
</template>
<style scoped>
.language-switch{background:transparent;border:1px solid transparent;border-radius:4px;color:#445650;font:inherit;font-size:13px;font-weight:400;padding:7px 5px;white-space:nowrap;cursor:pointer}
.abbreviation{display:none}
@media(max-width:420px){
 .abbreviation{display:inline}
 .full-language{display:none}
 .language-switch{min-width:34px;min-height:36px}
}
.language-switch:hover{background:#edf7f2}
.language-switch:disabled{opacity:.6;cursor:wait}

</style>
