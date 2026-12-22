<script setup lang="ts">
import {computed,onBeforeUnmount,ref,toRef} from 'vue'
import {ElDatePicker as Picker} from 'element-plus/es/components/date-picker/index.mjs'
import {locale} from '../i18n'
import {dayMark} from '../workCalendar'
import {refreshCalendarZone,useWorkCalendar} from '../composables/useWorkCalendar'

defineOptions({inheritAttrs:false})
const props=defineProps<{calendarProject?:string}>()
const {kind,describe}=useWorkCalendar(toRef(props,'calendarProject'))
const smallScreen=typeof window!=='undefined'&&window.matchMedia?.('(max-width:680px)')
const single=ref(!!smallScreen&&smallScreen.matches)
function change(event:MediaQueryListEvent){single.value=event.matches}
if(smallScreen){
 smallScreen.addEventListener('change',change)
 onBeforeUnmount(()=>smallScreen.removeEventListener('change',change))
}
const english=computed(()=>locale.value==='en-US')
</script>

<template>
 <Picker :single-panel="single" v-bind="$attrs" :cell-class-name="kind" @visible-change="refreshCalendarZone" v-slot="cell">
  <template v-if="cell.customClass&&cell.dayjs&&!cell.renderText&&cell.text<=31">
  <div v-for="info in [describe(cell.dayjs.format('YYYY-MM-DD'))]" :key="cell.dayjs.valueOf()"
    class="el-date-table-cell work-day" :class="{'has-event':info.event}"
    :data-date="cell.dayjs.format('YYYY-MM-DD')"
    :title="info.title"
    :aria-label="cell.dayjs.format('YYYY-MM-DD')+' '+info.title">
   <span class="el-date-table-cell__text">{{cell.text}}</span>
   <span class="day-mark" aria-hidden="true">{{dayMark(cell.customClass,english)}}</span>
   <span v-if="info.caption" class="day-caption" :class="{multiple:info.more}">{{info.caption}}</span>
  </div>
  </template>
  <div v-else class="el-date-table-cell"><span class="el-date-table-cell__text">{{cell.renderText??cell.text}}</span></div>
 </Picker>
</template>

<style>
.el-date-table td:has(.work-day){height:43px;padding:1px 0}
.el-date-table td .el-date-table-cell.work-day{position:relative;height:42px;padding:0}
.el-date-table td .work-day .el-date-table-cell__text{top:1px;line-height:24px}
.el-date-table .work-day .day-caption{position:absolute;display:block;bottom:1px;left:1px;right:1px;font-size:10px;line-height:14px;color:var(--el-color-primary);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.el-date-table .work-day.has-event:before{color:var(--el-color-primary)}
.el-date-table .has-event:before{content:"";position:absolute;left:1px;top:7px;width:4px;height:4px;border-radius:50%;background:currentColor}
.el-date-table :is(.disabled,.prev-month,.next-month) .day-caption{opacity:.55}
.el-date-table .holiday:not(.disabled) .day-caption{color:#a44536}
.el-date-table .work-day :is(.day-caption,.day-mark){pointer-events:none}
.el-date-table .day-mark{position:absolute;right:0;top:1px;line-height:1;color:#13705c;font-size:10px;font-weight:600;pointer-events:none}
.el-date-table :is(.holiday,.rest) .day-mark{color:#b44836}
.el-date-table .work:not(.current,.start-date,.end-date,:hover,:focus) .day-mark{visibility:hidden}
.el-date-table :is(.prev-month,.next-month,.disabled) .day-mark{opacity:.48}
.el-date-table :is(.rest,.holiday):not(.prev-month,.next-month,.current,.start-date,.end-date,.disabled,.today,:hover) .el-date-table-cell__text{color:#a44536}
</style>
