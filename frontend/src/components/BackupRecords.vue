<script setup lang="ts">
import {t} from '../i18n'
import {computed} from 'vue'
import {usePagination} from '../composables/usePagination'
import {fmtDate,type Row} from '../domain'
import {backupSize} from '../backup'

const props=defineProps<{rows:Row[];history?:boolean}>()
const modes:Record<string,string>={get manual(){return t('手动清理')},get automatic(){return t('定期清理')},get rotation(){return t('备份替换')}}
const records=computed(()=>props.history?props.rows.slice(0,100):props.rows)
const {page,pageSize,pagedRows,tableSort,onSortChange}=usePagination(records)
pageSize.value=10
onSortChange({prop:'created_at',order:'descending'})
const descending=computed(()=>tableSort.value?.order==='descending')
const timeLabel=computed(()=>props.history?t('清理时间'):t('上传时间'))
function toggleTime(){
 onSortChange({prop:'created_at',order:descending.value?'ascending':'descending'})
}
</script>

<template>
 <div class="records">
  <table>
   <thead><tr>
    <th scope="col" :aria-sort="tableSort?.order">
     <button type="button" @click="toggleTime" :aria-label="timeLabel+(descending?t('降序，切换升序'):t('升序，切换降序'))">
      {{timeLabel}}{{ t('（北京时间）') }}{{descending?'↓':'↑'}}
     </button>
    </th>
    <template v-if="history">
     <th>{{ t('方式') }}</th><th>{{ t('操作人') }}</th><th>{{ t('系统操作日志') }}</th><th>{{ t('附件') }}</th><th>{{ t('旧备份') }}</th><th>{{ t('清理空间') }}</th>
    </template>
    <template v-else><th>{{ t('附件名称') }}</th><th>{{ t('关联任务') }}</th><th>{{ t('大小') }}</th></template>
   </tr></thead>
   <tbody>
    <tr v-for="(r,index) in pagedRows" :key="r.id||index">
     <td>{{fmtDate(r.created_at)}}</td>
     <template v-if="history">
      <td :data-label="t('方式')">{{modes[r.mode]||'—'}}</td>
      <td :data-label="t('操作人')">{{r.actor||t('系统')}}</td>
      <td :data-label="t('系统操作日志')">{{r.audits??'—'}} {{ t('条') }}</td>
      <td :data-label="t('附件')">{{r.files??'—'}} {{ t('份') }}</td>
      <td :data-label="t('旧备份')">{{r.backups??'—'}} {{ t('份') }}</td>
      <td :data-label="t('清理空间')">{{backupSize(r.bytes)}}</td>
     </template>
     <template v-else>
      <td :data-label="t('附件名称')">{{r.filename||t('未命名附件')}}</td>
      <td :data-label="t('关联任务')">{{r.tasks?.join('、')||t('未关联任务')}}</td>
      <td :data-label="t('大小')">{{backupSize(r.size)}}</td>
     </template>
    </tr>
   </tbody>
  </table>
  <p v-if="!records.length" role="status">{{history?t('暂无清理记录'):t('本次备份未包含附件')}}</p>
  <el-pagination v-if="records.length>pageSize" v-model:current-page="page" :total="records.length"
   :page-size="pageSize" :pager-count="5" layout="prev, pager, next" size="small"/>
 </div>
</template>

<style scoped>
.records{font-size:13px;color:#294a3d}
table{width:100%;table-layout:fixed;border-collapse:collapse}
th,td{padding:10px 7px;border-bottom:1px solid #e5ede9;text-align:left;overflow-wrap:anywhere}
th{font-size:12px;background:#f2f7f5;color:#4b665a}
th:first-child{width:172px}
td:first-child{font-variant-numeric:tabular-nums}
button{color:#136c55;font:inherit;cursor:pointer;background:none;border:0;padding:4px 0}
p{text-align:center;color:#536c61}
.el-pagination{justify-content:center;margin-top:12px;flex-wrap:wrap}
@media(max-width:800px){
 table,tbody,thead,tr,th,td{display:block}
 th:first-child{width:auto}
 th:not(:first-child){display:none}
 tr{border-bottom:1px solid #dce7e3;padding:7px 0}
 td{border:none;padding:4px 6px}
 td:first-child{font-weight:600}
 td[data-label]{display:grid;grid-template-columns:68px minmax(0,1fr)}
 td[data-label]::before{content:attr(data-label);color:#63796e}
}
</style>
