<script setup lang="ts">
import { t } from '../i18n'
import {computed,onMounted,ref} from 'vue'
import {ElMessage} from 'element-plus'
import {api,query,download} from '../api/client'
import {weekRangeLabel,weeklyReportData,type Row} from '../domain'
import WeeklyReportContent from './WeeklyReportContent.vue'

const props=defineProps<{teamId:string,week:string,userId:string,snapshotId?:string}>()
const emit=defineEmits<{close:[]}>()
const details=ref<Row|null>(null),error=ref(''),busy=ref(false),exporting=ref(false)
const path=props.userId?'/reports/personal':'/reports/weekly'
const params={week_start:props.week,team_id:props.teamId,user_id:props.userId||undefined}
const exportId=computed(()=>{
 const id=details.value?.snapshot_id
 return details.value?.snapshot&&id&&(!props.snapshotId||props.snapshotId===id)?id:''
})
async function load(){
 if(busy.value)return
 busy.value=true;error.value=''
 try{details.value=weeklyReportData(await api(path+query({...params,snapshot_id:props.snapshotId})))}
 catch(e){error.value=(e as Error).message}
 finally{busy.value=false}
}
async function exportDetails(format:string){
 if(exporting.value||!exportId.value)return
 exporting.value=true
 try{await download(path+'/export'+query({...params,snapshot_id:exportId.value,format}),t('周报明细.')+format)}
 catch(e){ElMessage.error((e as Error).message)}
 finally{exporting.value=false}
}
onMounted(load)
</script>
<template>
 <el-dialog :model-value="true" :title="t('周报明细')" width="min(1100px,96vw)" align-center @close="emit('close')">
  <div class="week-links">
   <span>{{weekRangeLabel(week)}}</span>
   <el-dropdown v-if="exportId" @command="exportDetails">
    <el-button :loading="exporting">{{t('导出完整周报明细')}}</el-button>
    <template #dropdown>
     <el-dropdown-menu>
      <el-dropdown-item command="docx">{{t('Word 明细')}}</el-dropdown-item>
      <el-dropdown-item command="xlsx">{{t('Excel 明细')}}</el-dropdown-item>
     </el-dropdown-menu>
    </template>
   </el-dropdown>
  </div>
  <el-skeleton v-if="busy" :rows="8" animated/>
  <p v-else-if="error" role="alert">{{error}} <el-button @click="load">{{t('重试')}}</el-button></p>
  <WeeklyReportContent v-else-if="details" :report="details" :personal="!!userId"/>
 </el-dialog>
</template>
<style scoped>
.week-links{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:13px}
</style>
