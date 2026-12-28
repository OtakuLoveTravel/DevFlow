<script setup lang="ts">
import type {BriefSection,BriefItem} from '../planBrief'
import {tr} from '../personal'
defineProps<{groups:BriefSection[],selected:string,otherDay:boolean}>()
defineEmits<{pick:[item:BriefItem],close:[]}>()
</script>

<template>
 <section class="plan-brief" :aria-label="tr('个人简报','Personal briefing')">
  <header>
    <span>{{tr('每项只计一次','Each item counts once')}}</span>
    <button class="bare" @click="$emit('close')">{{tr('收起','Close')}}</button>
  </header>
  <p v-if="otherDay">{{tr('已完成按所选日期统计，其余显示当前任务和该日计划。','Completed items use the selected date. Other groups show current work and plans for that date.')}}</p>
  <div class="brief-groups">
   <div class="brief-group" v-for="g in groups" :key="g.key">
    <h3>{{g.label}} <span>{{g.total}}</span></h3>
    <button class="bare" v-for="item in g.items" :key="item.key" :aria-pressed="item.key===selected" @click="$emit('pick',item)">
     <span>{{item.label}}</span>
     <i aria-hidden="true"><i :style="{width:(item.rows.length/g.total*100)+'%'}"></i></i>
     <b>{{item.rows.length}}</b>
    </button>
   </div>
  </div>
 </section>
</template>

<style scoped>
.plan-brief{border-block:1px solid var(--line);margin-bottom:8px;padding:6px 0 14px;font-size:13px}
header{display:flex;align-items:center;justify-content:flex-end;gap:14px}
header span,.plan-brief p{color:var(--muted);line-height:1.5}
header button{flex:none}
.brief-groups{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,206px),1fr));gap:14px 26px}
h3{font-size:14px;margin:6px 0;line-height:1.7}
h3 span{margin-inline-start:4px;color:var(--muted);font-variant-numeric:tabular-nums}
.brief-group{min-width:0}
.plan-brief .brief-group button.bare[aria-pressed]{
 width:100%;display:grid;grid-template-columns:minmax(0,1fr) 23% minmax(20px,max-content);gap:8px;
 padding:7px 4px;text-align:start;align-items:center;line-height:1.5;font-size:13px;white-space:normal;
 color:var(--ink);min-height:34px;background:transparent;border:0
}
.brief-group button[aria-pressed=true],.brief-group button:hover,.brief-group button:focus-visible{background:#edf5f1!important}
.brief-group button:focus-visible{outline:2px solid #176955;outline-offset:1px}
.brief-group b{text-align:end;font-variant-numeric:tabular-nums;font-weight:600}
.brief-group i{display:block;height:4px;background:var(--line);border-radius:2px}
.brief-group i i{background:#34826d}
@container (max-width:580px){
 .brief-groups{gap:8px}
 .brief-group h3{padding:2px 0;border-bottom:1px solid var(--line)}
 .plan-brief .brief-group button.bare[aria-pressed]{min-height:40px;font-size:14px;grid-template-columns:minmax(0,1fr) 30% minmax(24px,max-content)}
}
</style>
