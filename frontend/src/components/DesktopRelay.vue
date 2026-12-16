<script setup lang="ts">
import {t} from '../i18n'
import CodexRelayPanel from './CodexRelayPanel.vue'
</script>

<template>
 <section class="desktop-relay">
  <header>
   <p>{{t('在 Codex 里说「用 DevFlow 自动接力处理任务」并附上任务号，回到这里核对并确认。')}}</p>
   <details>
    <summary>{{t('首次使用')}}</summary>
    <ol>
     <li>{{t('确认插件已连接，在 Codex 里打开任务所在的项目。')}}</li>
     <li>{{t('核对项目、任务、设备、授权时长和接力次数。')}}</li>
     <li>{{t('点「查看并确认」后，保持 Codex 运行。换会话时无需再次确认，交付后由验收人审核。')}}</li>
    </ol>
    <RouterLink to="/feature-01">{{t('连接插件')}}</RouterLink>
   </details>
  </header>
  <CodexRelayPanel standalone/>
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
