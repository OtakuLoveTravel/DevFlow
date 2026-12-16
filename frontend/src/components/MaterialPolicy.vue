<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {tr,useContent,type MaterialPolicy} from '../content06'

const props=defineProps<{project:string;policy:MaterialPolicy;manager:boolean}>()
const emit=defineEmits<{saved:[policy:MaterialPolicy]}>()
const {busy,error,run,call}=useContent()
const enabled=ref(false), share=ref(false), days=ref<number|string>(90), saved=ref(false)
const dirty=computed(()=>props.manager&&(share.value!==props.policy.allow_sharing||
  (enabled.value?days.value:null)!==props.policy.retention_days))
const valid=computed(()=>!enabled.value||typeof days.value==='number'&&Number.isInteger(days.value)&&days.value>=1&&days.value<=36500)
function reset(){
  share.value=props.policy.allow_sharing
  enabled.value=props.policy.retention_days!==null
  days.value=props.policy.retention_days??90
  error.value=''
}
watch(()=>[props.project,props.policy.revision,props.manager],reset,{immediate:true})
function save(){
  if(!dirty.value||!valid.value||busy.value)return
  const duration=enabled.value?tr(days.value+' 天',days.value+' days'):tr('不限期','no expiry')
  const sharing=share.value?tr('作者可逐批分享','authors can share individual batches'):tr('不允许分享','private only')
  if(!window.confirm(tr('更改本项目的摘录规则？新摘录保留期为「'+duration+'」，'+sharing+'。旧分享一律停止，已有保留期限不变。',
    'Change excerpt settings for this project? New excerpts: '+duration+', '+sharing+'. Existing shares stop. Existing retention periods stay unchanged.')))return
  return run(async()=>{
    const result=await call('save_material_policy',{project_id:props.project,expected_revision:props.policy.revision,
      allow_sharing:share.value,retention_days:enabled.value?days.value:null},true)
    saved.value=true
    emit('saved',result)
  })
}
defineExpose({busy,dirty,reset})
</script>
<template>
 <details class="material-policy">
  <summary>{{tr('原文摘录默认仅自己可见','Excerpts are private by default')}} · {{policy.retention_days?
    tr('新摘录保留 '+policy.retention_days+' 天','New excerpts kept for '+policy.retention_days+' days'):
    tr('新摘录不限期','No expiry for new excerpts')}}</summary>
  <p>{{tr('只保留已选行的原文摘录。任务标题和分工按项目权限显示。取消整理不会删除已上传的附件。','Only selected source lines are saved as excerpts. Task titles and assignments follow project access. Canceling keeps uploaded files.')}}</p>
  <p v-if="policy.allow_sharing">{{tr('粘贴的文字保存为草稿后，作者可以逐批分享给能查看整批任务的项目成员。含附件的批次不能分享。','After saving a draft, authors may share pasted excerpts with project members who can see every linked task. Batches with files stay private.')}}</p>
  <p v-else>{{tr('本项目不允许分享摘录。','This project does not allow excerpt sharing.')}}</p>
  <fieldset v-if="manager" :disabled="busy">
   <legend>{{tr('项目摘录规则','Project excerpt settings')}}</legend>
   <label><input type="checkbox" v-model="share"> {{tr('允许作者逐批分享粘贴的摘录','Allow authors to share pasted excerpts one batch at a time')}}</label>
   <div class="row06">
    <label><input type="checkbox" v-model="enabled"> {{tr('到期清除新摘录及原件引用','Expire new excerpts and their source references')}}</label>
    <label v-if="enabled">{{tr('保留天数','Days to keep')}} <input v-model.number="days" type="number" min="1" max="36500" step="1"></label>
   </div>
   <small>{{tr('更改规则会停止已有分享。保留期从保存草稿算起，只影响新批次。到期后不能再查看，下次维护清除摘录。草稿仍保留，原始附件按系统文件规则另行处理。','A change stops existing shares. Retention runs from draft creation for new batches only. Expired excerpts are hidden and cleared during maintenance. Drafts stay. Original attachments follow separate file rules.')}}</small>
   <p v-if="!valid" role="alert">{{tr('请输入 1 到 36500 的整数。','Enter a whole number from 1 to 36500.')}}</p>
   <div v-if="dirty" class="row06">
    <button type="button" :disabled="!valid" @click="save">{{tr('保存摘录规则','Save excerpt settings')}}</button>
    <button type="button" @click="reset">{{tr('取消修改','Cancel changes')}}</button>
   </div>
   <p v-if="error" role="alert">{{error}}</p>
   <small v-if="saved&&!dirty" role="status">{{tr('本项目的摘录规则已保存。','Project excerpt settings saved.')}}</small>
  </fieldset>
 </details>
</template>
<style scoped>
.material-policy{margin-top:10px;font-size:13px;line-height:1.6;overflow-wrap:anywhere;color:var(--muted);max-width:900px}
summary{cursor:pointer;color:var(--accent);width:fit-content;max-width:100%}
p{margin:6px 0}
fieldset{min-width:0;padding:8px 0;border:0;margin:10px 0}
legend{font-size:14px;font-weight:600;color:#243933}
input[type=number]{width:110px}
</style>
