<script setup lang="ts">
import {ref} from 'vue'
import {useRouter} from 'vue-router'
import {Connection,ArrowRight} from '@element-plus/icons-vue'
import {desktopConfirmation} from '../desktop'
import {t} from '../i18n'
import CodexRelayPanel from './CodexRelayPanel.vue'

const router=useRouter()
const raw=ref(''),invalid=ref(false),open=ref(false)
function inspect(){
 const path=desktopConfirmation(raw.value,location.origin)
 invalid.value=!path
 raw.value=''
 if(path)void router.push(path)
}
function toggle(){
 open.value=!open.value
 invalid.value=false
 raw.value=''
}
</script>
<template>
 <section class="desktop-relay">
  <div class="intro">
   <p>{{t('查看 Codex 会话的执行、交接和验收结果。')}}</p>
   <button class="primary" type="button" :aria-expanded="open" aria-controls="relay-link" @click="toggle">
    <el-icon><Connection/></el-icon>{{open?t('收起'):t('核对授权链接')}}
   </button>
  </div>
  <form v-if="open" id="relay-link" @submit.prevent="inspect">
   <label for="relay-input">{{t('粘贴 Codex 提供的授权或配对链接。下一步只展示请求，核对后由你确认。')}}</label>
   <div class="input">
    <input id="relay-input" v-model="raw" type="text" autocomplete="off" spellcheck="false" inputmode="url" maxlength="512"
      :placeholder="t('粘贴本服务的确认链接')" @input="invalid=false">
    <button type="submit" :disabled="!raw.trim()">{{t('查看请求')}} <el-icon><ArrowRight/></el-icon></button>
   </div>
   <p v-if="invalid" role="alert">{{t('链接不完整或服务地址不一致，请从当前设备的 Codex 重新复制。')}}</p>
  </form>
  <CodexRelayPanel standalone/>
  <details>
   <summary>{{t('如何开始一次接力？')}}</summary>
   <ol>
    <li>{{t('在个人工作台选一张待办，复制接力提示词，粘贴到对应项目的 Codex 对话。')}}</li>
    <li>{{t('点「核对授权链接」，粘贴对话里的链接，确认任务、设备、有效期和交接次数。')}}</li>
    <li>{{t('保留 Codex 运行。接手会话会继续执行并送验，验收人再核对交付。')}}</li>
   </ol>
  </details>
  <footer>
   <RouterLink to="/feature-01">{{t('连接插件')}}</RouterLink>
   <RouterLink to="/feature-05">{{t('执行与交接')}}</RouterLink>
   <RouterLink to="/automation">{{t('智能订阅')}}</RouterLink>
  </footer>
 </section>
</template>
<style scoped>
.desktop-relay{width:100%;color:#1d302c;font-size:14px;line-height:1.55;overflow-wrap:anywhere}
.intro,.input,footer{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.intro{justify-content:space-between;padding:0 0 16px}
.intro p{color:#5d716a;margin:0}
button,input{font:inherit;min-height:34px;background:white;color:#1d4b3e;border:1px solid #cddbd4;border-radius:6px;padding:5px 12px}
button{display:inline-flex;align-items:center;gap:6px;cursor:pointer}
button.primary{color:white;border-color:#166553;background:#166553}
button.primary:hover{background:#115445}
button:disabled{opacity:.6;cursor:default}
form{border-top:1px solid #dfe7e4;padding:16px 0}
input{flex:1 1 260px;min-width:0;color:#1d302c}
.input{margin-top:8px;max-width:760px}
[role=alert]{color:#9a3d25;margin:8px 0 0}
details,footer{font-size:13px;padding:16px 0;color:#61716d}
summary{cursor:pointer;color:#32574d;width:fit-content}
li{margin:6px 0}
footer{padding-top:0;gap:20px}
a{color:#166553}
a:hover{text-decoration:underline}
</style>
