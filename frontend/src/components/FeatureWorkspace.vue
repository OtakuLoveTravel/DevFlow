<script setup lang="ts">
import {computed, ref, watch} from 'vue'
import {locale, t} from '../i18n'
import {copyInstallText} from '../pluginInstall'

const props = withDefaults(defineProps<{page: 1 | 2 | 3 | 4 | 5 | 6; showGuide?:boolean}>(),{showGuide:true})
const guides = {
  1: {
    purpose: '连接客户端，管理设备和项目订阅。',
    first: '选下方的客户端，按提示安装并配对。首次只开读取权限，回来刷新设备状态。',
    example: '例如，换电脑后在这里核对新设备是否已连接。',
    prompt: '请通过 DevFlow 读取我的工作台，列出我能看到的待办。如果未连接，告诉我怎样配对。'
  },
  2: {
    purpose: '记录私人事项，为今天选出最多三项重点。',
    first: '在「私人速记」写下一件事，保存后点「加入重点」。需要团队协作时再转成草稿。',
    example: '例如，把“上午核对报价”放在第一位，不改变团队优先级。',
    prompt: '请查看我的 DevFlow 今日计划，按截止时间和阻塞情况建议三件优先事项，先不要修改计划。'
  },
  3: {
    purpose: '处理待办、设置提醒，查看项目排期。',
    first: '在「收件箱」选“待验收”，打开任务核对交付。需要定期提醒时，在「消息规则」先试算再启用。',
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
    purpose: '从材料提取任务，管理案例和流程模板。',
    first: '选项目，在「提取行动项」里粘贴纪要，每行一件事。点「提取候选」，核对负责人后再存草稿。',
    example: '例如，粘贴“周五前修复导出乱码”。解决后可在「案例与审核」整理经验，在「流程设计」编排复用步骤。',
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
    <p v-if="showGuide!==false" class="purpose">{{t(guide.purpose)}}</p>
    <details v-if="showGuide!==false" class="feature-intro">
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
.purpose{margin:0;padding:6px 0 10px;color:var(--muted);font-size:13px}
.feature-intro{position:relative;border-bottom:1px solid var(--line);margin-bottom:14px}
.feature-intro summary{width:fit-content;color:var(--accent);cursor:pointer;font-size:13px;padding:6px 0}
.guide-columns{display:grid;grid-template-columns:1fr 1fr;gap:22px;padding:6px 0 16px}
.codex-guide{border-left:1px solid var(--line);padding-left:20px}
.guide-actions{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap}
.guide-columns strong{line-height:28px}
.guide-columns p{margin:4px 0;user-select:text}
.guide-columns small{font-size:13px;color:var(--muted)}
.guide-actions button{font:inherit;font-size:13px;cursor:pointer;padding:3px 9px;background:white;color:var(--accent);border:1px solid var(--line);border-radius:6px}
.guide-actions button:hover{border-color:var(--accent)}
@container (min-width:600px){
 .purpose{padding-right:175px}
 .feature-intro summary{position:absolute;right:0;bottom:100%;margin-bottom:4px}
}
@container (max-width:599px){
 .purpose{padding-bottom:0}
 .guide-columns{grid-template-columns:1fr;gap:12px}
 .codex-guide{border:0;padding:0}
}

</style>
<style src="../feature-workspace.css"></style>
