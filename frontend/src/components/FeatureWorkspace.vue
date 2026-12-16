<script setup lang="ts">
import {computed, ref, watch} from 'vue'
import {locale, t} from '../i18n'
import {copyInstallText} from '../pluginInstall'

const props = withDefaults(defineProps<{page: 1 | 2 | 3 | 4 | 5 | 6; showGuide?: boolean}>(),{showGuide:true})
const guides = {
  1: {
    purpose: '连接客户端，管理设备和项目订阅。',
    first: '选下方的客户端，按提示安装并配对。首次只开读取权限，回来刷新设备状态。',
    example: '例如，换电脑后在这里核对新设备是否已连接。',
    prompt: '请通过 DevFlow 读取我的工作台，列出我能看到的待办。如果未连接，告诉我怎样配对。'
  },
  2: {
    purpose: '点星标，把今天最重要的三件事排在前面。',
    first: '点「记一件事」保存私人速记。点星标加入重点，行末的「…」可以设提醒、延期或将速记转成草稿。',
    example: '例如，把“上午核对报价”放在第一位，不改变团队优先级。',
    prompt: '请查看我的 DevFlow 今日计划，按截止时间和阻塞情况建议三件优先事项，先不要修改计划。'
  },
  3: {
    purpose: '查看新分配的任务、退回的修改和等你验收的交付。',
    first: '在「待处理消息」打开需要你处理的任务。要定期收到提醒，点「提醒规则」，先看哪些任务会触发提醒。',
    example: '例如，先处理退回修改的任务，其他消息可稍后再看。',
    prompt: '请读我的 DevFlow 收件箱，按任务列出待验收和退回修改的事项，附上任务链接。'
  },
  4: {
    purpose: '按项目核对任务和代码提交，查看风险或导出交付证据。',
    first: '选择项目，核对任务和提交的关联。日报、周报和月报请在「个人报告」或「团队报告」查看。',
    example: '例如，周会前核对哪些任务已验收，哪些只有提交记录。',
    prompt: '请用 DevFlow 生成我的本周周报，注明每项工作的证据，单独列出缺少交付记录的任务。'
  },
  5: {
    purpose: '查看任务在哪台设备上执行、做到哪一步。换设备继续时，先保存分支、提交和测试记录，确认原设备已停止，再在新设备接手。',
    first: '按任务号或标题找到任务，查看执行设备和最近一步。换设备前先确认原设备已停止。',
    example: '例如，电脑离线后先查最后一次上报，再决定是否交接。',
    prompt: '请通过 DevFlow 查询我正在执行的任务，列出最近上报的步骤和交接状态。信息不足时标注未知，不要启动或停止任务。'
  },
  6: {
    purpose: '粘贴会议纪要或聊天记录，选出要跟进的事，核对后再存草稿。',
    first: '选项目，粘贴会议纪要或聊天记录，每行一件事。点「整理待办」，勾选要保留的条目，核对后保存草稿。',
    example: '例如，粘贴“周五前修复导出乱码”。先到「查解决办法」找以前的处理记录。多人配合时，可参考「分工示例」。',
    prompt: '请在 DevFlow 已授权的项目里查找“导出乱码”的知识案例，列出解决步骤和来源。若有多个项目，先问我查哪个。'
  }
}
const guide = computed(() => guides[props.page])
const copied = ref<boolean>()
const copying = ref(false)
watch([locale, guide], () => { copied.value = undefined })
async function copy(){
  const text = t(guide.value.prompt)
  copying.value = true
  try {
    const success = await copyInstallText(text)
    if (text === t(guide.value.prompt)) copied.value = success
  } finally {
    copying.value = false
  }
}
</script>

<template>
  <div class="feature-workspace">
    <header v-if="showGuide!==false" class="page-guide">
    <p class="purpose">{{t(guide.purpose)}}</p>
    <details class="feature-intro">
      <summary>{{t('使用帮助与示例')}}</summary>
      <div class="guide-columns">
        <div class="web-guide">
          <strong>{{t('使用步骤')}}</strong>
          <p>{{t(guide.first)}}</p>
          <small>{{t(guide.example)}}</small>
        </div>
        <div class="codex-guide">
          <div class="guide-actions">
            <strong>{{t('Codex 对话示例')}}</strong>
            <button type="button" :disabled="copying" @click="copy">{{t('复制对话示例')}}</button>
          </div>
          <p>{{t(guide.prompt)}}</p>
          <small role="status">{{copied===true?t('已复制，请粘贴到 Codex 对话中'):copied===false?t('请手动选中上面的示例复制'):t('仅查询授权范围内的信息，复制不会执行操作。')}}</small>
        </div>
      </div>
    </details>
    </header>
    <slot/>
  </div>
</template>

<style scoped>
.feature-workspace{
  --accent:#166553;--ink:#1d302c;--muted:#667772;--line:#dfe7e4;
  --el-color-primary:var(--accent);--el-text-color-primary:var(--ink);--el-border-color:var(--line);
  width:100%;min-width:0;margin:0;align-self:stretch;overflow-wrap:anywhere;box-sizing:border-box;
  color:var(--ink);font-size:14px;line-height:1.5;
  padding:0 0 12px;container-type:inline-size
}
.page-guide{display:flex;align-items:baseline;flex-wrap:wrap;gap:0 16px;padding:0 0 6px;border-bottom:1px solid var(--line);margin:0 0 14px}
.purpose{flex:1 1 330px;min-width:0;margin:0;padding:6px 0;color:var(--muted);font-size:13px}
.feature-intro{max-width:100%;min-width:0}
.feature-intro[open]{flex-basis:100%}
.feature-intro summary{width:fit-content;color:var(--accent);cursor:pointer;font-size:13px;padding:6px 0}
.guide-columns{display:grid;grid-template-columns:1fr 1fr;gap:22px;padding:6px 0 16px}
.codex-guide{border-left:1px solid var(--line);padding-left:20px}
.guide-actions{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap}
.guide-columns strong{line-height:28px}
.guide-columns p{margin:4px 0;user-select:text}
.guide-columns small{font-size:13px;color:var(--muted)}
.guide-actions button{font:inherit;font-size:13px;cursor:pointer;padding:3px 9px;background:white;color:var(--accent);border:1px solid var(--line);border-radius:6px}
.guide-actions button:hover{border-color:var(--accent)}
@container (max-width:599px){
 .purpose{padding-bottom:0}
 .guide-columns{grid-template-columns:1fr;gap:12px}
 .codex-guide{border:0;padding:0}
}

</style>
<style src="../feature-workspace.css"></style>
