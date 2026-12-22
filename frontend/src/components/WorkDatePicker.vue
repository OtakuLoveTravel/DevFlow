<script setup lang="ts">
import {computed} from 'vue'
import {ElDatePicker as Picker} from 'element-plus/es/components/date-picker/index.mjs'
import {locale} from '../i18n'
import {dayType,dayLabel,dayMark} from '../workCalendar'

defineOptions({inheritAttrs:false})
const english=computed(()=>locale.value==='en-US')
</script>

<template>
 <Picker v-bind="$attrs" :cell-class-name="dayType" v-slot="cell">
  <div v-if="cell.customClass" class="el-date-table-cell work-day"
    :data-date="cell.dayjs.format('YYYY-MM-DD')"
    :title="dayLabel(cell.customClass,english)"
    :aria-label="cell.dayjs.format('YYYY-MM-DD')+' '+dayLabel(cell.customClass,english)">
   <span class="el-date-table-cell__text">{{cell.text}}</span>
   <span class="day-mark" aria-hidden="true">{{dayMark(cell.customClass,english)}}</span>
  </div>
  <div v-else class="el-date-table-cell"><span class="el-date-table-cell__text">{{cell.renderText??cell.text}}</span></div>
 </Picker>
</template>

<style>
.el-date-table .work-day{position:relative}
.el-date-table .day-mark{position:absolute;right:0;top:-2px;line-height:1;color:#13705c;font-size:10px;font-weight:600;pointer-events:none}
.el-date-table :is(.holiday,.rest) .day-mark{color:#b44836}
.el-date-table .work:not(.current,.start-date,.end-date,:hover,:focus) .day-mark{visibility:hidden}
.el-date-table :is(.prev-month,.next-month,.disabled) .day-mark{opacity:.48}
.el-date-table :is(.rest,.holiday):not(.prev-month,.next-month,.current,.start-date,.end-date,.disabled,.today,:hover) .el-date-table-cell__text{color:#a44536}
</style>
