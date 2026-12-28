<script setup lang="ts">
import { t as tr } from '../i18n'

import {ref,watch} from 'vue'
import {fmtDate,reportStatusLabel,type Row} from '../domain'
import {usePagination} from '../composables/usePagination'
import {useKeywordFilter} from '../composables/useKeywordFilter'
const visible=ref(false),title=ref(''),definition=ref(''),rows=ref<Row[]>([])
const {keyword,filteredRows}=useKeywordFilter(rows,row=>[row.number,row.title,row.assignee_name,row.description,row.status,row.due_date])
const {page,pageSize,pagedRows,tableSort,onSortChange,resetSort}=usePagination(filteredRows,{
 accepted_at:row=>row.accepted_at||row.completed_at
})
watch(keyword,()=>page.value=1,{flush:'sync'})
function open(label:string,items:Row[],rule:string){
 keyword.value=''
 resetSort()
 title.value=label
 rows.value=items
 definition.value=rule
 visible.value=true
}
defineExpose({open})
</script>
<template>
 <el-dialog v-model="visible" :title="title+tr(' · 明细')" width="min(960px,95vw)" destroy-on-close>
  <p v-if="definition" class="muted small">{{definition}}</p>
  <div class="list-toolbar" v-if="rows.length">
   <el-input v-model="keyword" clearable :placeholder="tr('搜索任务、成员或工作说明')" :aria-label="tr('搜索统计明细')" class="list-keyword"/>
   <span class="muted small">{{tr('共')}} {{filteredRows.length}} {{tr('条授权明细')}}</span>
  </div>
  <el-table v-if="filteredRows.length" :default-sort="tableSort" @sort-change="onSortChange" :data="pagedRows" max-height="480">
   <el-table-column :label="tr('任务')" min-width="220">
    <template #default="{row}">
     <RouterLink v-if="row.id&&row.can_open!==false" :to="'/tasks/'+row.id" class="text-link">{{row.number}} {{row.title||row.id}}</RouterLink>
     <span v-else>{{row.number}} {{row.title}}</span>
    </template>
   </el-table-column>
   <el-table-column :label="tr('状态')" width="112">
    <template #default="{row}">{{reportStatusLabel(row)}}</template>
   </el-table-column>
   <el-table-column :label="tr('截止日期')" prop="due_date" sortable="custom" width="142"/>
   <el-table-column :label="tr('完成日期')" prop="accepted_at" sortable="custom" min-width="171">
    <template #default="{row}">{{fmtDate(row.accepted_at||row.completed_at)}}</template>
   </el-table-column>
  </el-table>
  <el-empty v-else :description="tr('该口径下没有授权明细')" :image-size="70"/>
  <el-pagination v-if="filteredRows.length>10" v-model:current-page="page" v-model:page-size="pageSize" :total="filteredRows.length" :page-sizes="[10,20,50,100]" layout="total, sizes, prev, pager, next, jumper"/>
 </el-dialog>
</template>
