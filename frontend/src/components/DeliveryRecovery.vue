<script setup lang="ts">
import {computed,ref} from 'vue'
import {useWorkspace} from '../stores/workspace'
import {tr} from '../personal'

const store=useWorkspace(),open=ref(false),notice=ref('')
const box=ref<HTMLTextAreaElement>()
const text=computed(()=>{
 const draft=store.recoveredText[0]
 return draft?[draft.summary,draft.test_evidence,draft.links_text].filter(s=>s.trim()).join('\n\n'):''
})
function clear(){
 store.recoveredText.shift()
 notice.value=''
 if(!store.recoveredText.length)open.value=false
}
async function copy(){
 const value=text.value
 if(!value)return
 try{
  await navigator.clipboard.writeText(value)
  if(text.value===value)notice.value=tr('已复制','Copied')
 }catch{
  if(value!==text.value)return
  box.value?.select()
  notice.value=tr('已选中文字，请用系统复制。','The text is selected. Use the system copy command.')
 }
}
</script>
<template>
 <aside v-if="text" class="delivery-recovery">
  <span role="status">{{tr('原任务有变化，刚才写的交付内容未提交。','The task changed. Your delivery was not submitted.')}}</span>
  <el-button link type="primary" @click="open=true">{{tr('取回文字','Recover text')}} ({{store.recoveredText.length}})</el-button>
  <el-dialog v-model="open" :title="tr('取回文字','Recover text')" append-to-body width="min(520px,94vw)" @close="notice=''">
   <p>{{tr('仅保留你填写的文字。刷新或退出会清除，附件需另行核对。','Only the text you entered is kept. Reloading or signing out clears it. Check any files separately.')}}</p>
   <textarea ref="box" readonly class="recovery-text" rows="6" :value="text" :aria-label="tr('未提交的文字','Unsubmitted text')"></textarea>
   <p role="status">{{notice}}</p>
   <div class="recovery-buttons">
    <el-button text @click="clear">{{tr('清除此条','Discard this text')}}</el-button>
    <el-button @click="open=false">{{tr('稍后再看','Later')}}</el-button>
    <el-button type="primary" @click="copy">{{tr('复制文字','Copy text')}}</el-button>
   </div>
  </el-dialog>
 </aside>
</template>
<style scoped>
.delivery-recovery,.recovery-buttons{display:flex;gap:4px 12px;align-items:center;flex-wrap:wrap;max-width:100%;line-height:1.6}
.delivery-recovery{padding:6px 12px;background:#fff8e9;border-left:3px solid #c18b35;color:#674717;font-size:13px}
.recovery-text{resize:vertical;box-sizing:border-box;width:100%;padding:10px;border-radius:5px;border:1px solid var(--line);font:inherit;color:var(--ink)}
.recovery-buttons{justify-content:flex-end}
.recovery-buttons .el-button{margin:0}
</style>
