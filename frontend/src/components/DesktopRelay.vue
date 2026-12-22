<script setup lang="ts">
import {locale,t} from '../i18n'
import {useRoute} from 'vue-router'
import {desktop} from '../desktop'
import CodexRelayPanel from './CodexRelayPanel.vue'
const route=useRoute()
</script>

<template>
 <section class="desktop-relay">
  <header>
   <p>{{t('在 Codex 里说「用 DevFlow 自动接力处理任务」并附上任务号，回到这里核对并确认。')}}</p>
   <details :open="route.query.relay==='1'&&route.query.guide==='1'">
    <summary>{{t('首次使用')}}</summary>
    <ol>
     <li><RouterLink to="/feature-01">{{t('连接插件')}}</RouterLink> · {{locale==='en-US'?'Pair Codex and open the project in Codex.':'配对 Codex，在 Codex 里打开任务所在的项目。'}}</li>
     <li v-if="desktop"><RouterLink to="/">{{t('个人工作台')}}</RouterLink> · {{locale==='en-US'?'Choose a task under Assigned to me, copy its handoff prompt and paste it into the project chat.':'在「我执行」中选一项任务，点「复制接力提示词」，粘贴到项目对话。'}}</li>
     <li v-else><RouterLink to="/automation">{{locale==='en-US'?'Task subscriptions':'任务订阅'}}</RouterLink> · {{locale==='en-US'?'Find the task number under Assigned to me and send it in your Codex project chat.':'在「我执行」中找到任务编号，发给对应项目的 Codex 会话。'}}</li>
     <li>{{locale==='en-US'?'Check the plugin’s project and task permissions, your assignment and any blocked dependencies.':'核对插件的项目范围和对话处理权限，确认任务由你执行、前置任务已完成且没有其他会话占用。'}}</li>
     <li>{{t('核对项目、任务、设备、授权时长和接力次数。')}}</li>
     <li>{{t('点「查看并确认」后，保持 Codex 运行。换会话时无需再次确认，交付后由验收人审核。')}}</li>
    </ol>
   </details>
  </header>
  <CodexRelayPanel/>
 </section>
</template>
<style scoped>
.desktop-relay{width:100%;min-width:0;color:#1d302c;font-size:14px;line-height:1.6;overflow-wrap:anywhere}
header{display:flex;gap:8px 20px;align-items:baseline;flex-wrap:wrap;margin-bottom:16px}
header p{color:#5d716a;margin:0}
details{font-size:13px;color:#52635d}
details[open]{flex-basis:100%;border-bottom:1px solid #e1e8e5;padding-bottom:10px}
summary{cursor:pointer;width:fit-content;max-width:100%}
li{margin:5px 0}
a,summary{color:#166553}
a:hover{text-decoration:underline}
</style>
