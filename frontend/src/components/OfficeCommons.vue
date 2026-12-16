<script setup lang="ts">
import {locale} from '../i18n'
import OfficeFurniture from './OfficeFurniture.vue'
defineProps<{kind:'reception'|'meeting'|'lounge'|'waiting'}>()
</script>
<template>
 <aside>
  <strong>{{(locale==='en-US'?{waiting:'Visitor seating',reception:'Reception',lounge:'Break area',meeting:'Meeting room'}:{waiting:'访客等候区',reception:'前台',lounge:'茶歇区',meeting:'会议室'})[kind]}}</strong>
  <div v-if="kind==='reception'" class="reception">
   <OfficeFurniture kind="reception"/>
   <OfficeFurniture kind="sofa"/>
   <span>{{locale==='en-US'?'Visitor seating':'访客等候区'}}</span>
  </div>
  <OfficeFurniture v-else-if="kind==='waiting'" kind="sofa"/>
  <svg v-else viewBox="0 0 200 182" aria-hidden="true">
   <g v-if="kind==='meeting'">
    <rect x="29" y="4" width="142" height="9" rx="3" fill="#425768"/>
    <rect x="42" y="14" width="116" height="3" fill="#8dbfbb"/>
    <g v-for="y in [46,95,144]" :key="y">
     <rect x="17" :y="y-16" width="40" height="32" rx="9" fill="#679990"/>
     <rect x="15" :y="y-16" width="8" height="32" rx="4" fill="#416767"/>
     <rect x="143" :y="y-16" width="40" height="32" rx="9" fill="#679990"/>
     <rect x="177" :y="y-16" width="8" height="32" rx="4" fill="#416767"/>
    </g>
    <rect x="51" y="31" width="98" height="138" rx="22" fill="#ae794f"/>
    <rect x="51" y="25" width="98" height="138" rx="22" fill="#e7be8b"/>
    <rect x="61" y="39" width="24" height="31" rx="2" fill="#fffdf4" transform="rotate(-8 73 54)"/>
    <path d="M66 47h13m-13 6h11m-10 6h13" stroke="#91b1b4" stroke-width="2"/>
    <circle cx="100" cy="94" r="10" fill="#394e5b"/><circle cx="100" cy="94" r="6" fill="none" stroke="#9bc7c7" stroke-width="2"/>
    <rect x="113" y="119" width="24" height="31" rx="2" fill="#f9fcf8" transform="rotate(8 125 135)"/>
   </g>
   <g v-else>
    <rect x="14" y="5" width="172" height="41" rx="6" fill="#b59376"/>
    <rect x="14" y="4" width="172" height="35" rx="5" fill="#ebc79c"/>
    <rect x="23" y="7" width="47" height="29" rx="5" fill="#475762"/>
    <path d="M31 16h31" stroke="#adc7d0" stroke-width="5"/>
    <circle v-for="x in [91,114,137]" :key="x" :cx="x" cy="23" r="8" stroke="#fff" stroke-width="4" fill="#835744"/>
    <rect x="12" y="62" width="176" height="107" rx="26" fill="#b6cbc7" opacity=".45"/>
    <rect x="17" y="65" width="52" height="103" rx="12" fill="#c2794e"/>
    <rect v-for="y in [73,117]" :key="y" x="27" :y="y" width="40" height="42" rx="7" fill="#efa978"/>
    <circle cx="109" cy="117" r="32" fill="#b48b62"/><circle cx="109" cy="113" r="31" fill="#f8dba6"/>
    <path d="M98 110l16 -5 5 17-16 5z" fill="#fff"/>
    <rect x="150" y="91" width="38" height="54" rx="12" fill="#5a9889"/>
   </g>
  </svg>
  <div v-if="kind==='lounge'" class="water"><OfficeFurniture kind="water"/>{{locale==='en-US'?'Water':'饮水机'}}</div>
 </aside>
</template>
<style scoped>
aside{position:relative;display:flex;align-items:center;flex-direction:column;justify-content:center;gap:14px;background:var(--tile);border:5px solid var(--muted);border-radius:5px;min-height:0}
aside:after{content:'';position:absolute;right:-6px;top:45%;width:8px;height:56px;background:var(--desk)}
strong{font-size:18px;color:var(--accent)}
.reception{display:grid;grid-template-columns:1fr 1fr;align-items:center;width:94%;gap:6px}
.reception span{grid-column:2;text-align:center;color:var(--muted);font-size:14px}
aside>svg{width:84%;max-height:67%}
.water{position:absolute;right:7px;top:2px;display:grid;justify-items:center;font-size:11px;color:var(--muted)}
.water svg{width:64px}
aside:has(.water)>svg{max-height:57%}
</style>
