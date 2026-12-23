<script setup lang="ts">
import type {environmentAt} from '../officeEnvironment'
defineProps<{light:ReturnType<typeof environmentAt>}>()
// 两组错开的循环分别表现近处、远处的降水。遮罩在窗框、绿植和吊灯之后。
const windows=[
 [153,135],[182,156],[349,130],[379,136],[419,123],[402,139],
 [631,156],[648,156],[665,156],[674,182],[704,157],[739,184],[799,178],
 [966,193],[1041,151],[1060,151],[1041,175],[1120,164],[1133,164],[1174,125],
 [1193,125],[1174,145],[1193,145],[1193,166],[1340,164],[1355,164],[1396,181],[1512,148]
]
</script>
<template>
 <g class="weather" :data-sky="light.sky" :data-phase="light.phase">
  <defs>
   <clipPath id="df-panes">
    <path d="M15 47Q15 14 45 14H244Q275 14 275 45V147L249 164L229 120L211 112Q229 45 158 67L148 92L138 78L75 34L43 45Z"/>
    <path d="M305 154V45Q305 14 335 14H521Q551 14 551 45V96Q535 96 533 81Q486 37 444 99L433 161Q364 136 305 154Z"/>
    <path d="M580 121V45Q580 14 612 14H862Q892 14 892 45V185Q847 164 813 208H609Q594 208 589 197Q618 153 580 121Z"/>
    <path d="M918 44Q918 14 949 14H1201Q1232 14 1232 44V141Q1191 136 1220 205L1207 208H945Q918 208 918 181Z"/>
    <path d="M1261 150V45Q1261 14 1290 14H1408V62A30 30 0 1 0 1417 62V14H1485V31A34 34 0 1 0 1494 31V14H1518Q1549 14 1549 45V144L1510 151L1496 135L1488 121H1432L1420 129V200H1393L1384 208H1294Q1313 170 1261 150Z"/>
   </clipPath>
   <linearGradient id="df-blue" x2="0" y2="1">
    <stop stop-color="#101d49"/><stop offset=".5" stop-color="#193361" stop-opacity=".94"/>
    <stop offset="1" stop-color="#12315e" stop-opacity=".66"/>
   </linearGradient>
   <linearGradient id="df-orange" x2="0" y2="1">
    <stop stop-color="#9481bc"/><stop offset=".38" stop-color="#ffaea2"/><stop offset=".69" stop-color="#ffc367"/>
    <stop offset="1" stop-color="#e78350" stop-opacity=".36"/>
   </linearGradient>
   <linearGradient id="df-cloud" x2="0" y2="1">
    <stop stop-color="#57788c"/><stop offset=".8" stop-color="#a2bdcc" stop-opacity=".76"/><stop offset="1" stop-color="#bdd1d9" stop-opacity=".34"/>
   </linearGradient>
   <pattern id="df-rain" patternUnits="userSpaceOnUse" width="128" height="110">
    <path d="M25 2L21 19M108 40L104 59M43 80L38 102M84 5L81 20M8 44L7 51M65 63L61 78M95 84L92 96"
     stroke="white" opacity=".84" stroke-width="2.1" stroke-linecap="round"/>
   </pattern>
   <pattern id="df-flakes" patternUnits="userSpaceOnUse" width="150" height="110" fill="#fff">
    <circle cx="14" cy="9" r="4"/><circle cx="82" cy="32" r="3.3"/><circle cx="40" cy="95" r="2.7"/>
    <circle cx="126" cy="88" r="4"/><circle cx="35" cy="55" r="2.5"/><circle cx="130" cy="23" r="2.4"/>
   </pattern>
   <pattern id="df-stars" patternUnits="userSpaceOnUse" width="224" height="105" fill="#ffefbf">
    <circle cx="53" cy="29" r="2.3"/><circle cx="121" cy="50" r="1.7"/><circle cx="84" cy="80" r="2.2"/>
    <path d="M194 13L196 21L201 23L196 25L194 32L192 25L186 23L192 21Z"/>
   </pattern>
  </defs>
  <g clip-path="url(#df-panes)">
   <rect width="1555" height="215" fill="url(#df-cloud)" :opacity="light.cloudy*.74"/>
   <rect width="1555" height="215" fill="url(#df-orange)" :opacity="light.sunset*.81"/>
   <rect width="1555" height="215" fill="url(#df-blue)" :opacity="light.night"/>
   <g v-if="light.night>0">
    <g :opacity="light.night*(1-light.cloudy)">
     <rect width="1555" height="103" fill="url(#df-stars)"/>
     <path d="M1126 35A24 24 0 1 0 1154 65Q1120 70 1126 35" fill="#fff4c4"/>
    </g>
    <g :opacity="light.night*.84" fill="#ffdd8f">
     <rect v-for="([x,y],i) of windows" :key="i" :x="x-4" :y="y-6" rx="3.2" width="8" height="12"/>
    </g>
   </g>
   <rect v-if="light.sky==='fog'" width="1555" height="215" fill="#e7ecee" :opacity=".61-light.night*.23"/>
   <g v-if="light.sky==='rain'||light.sky==='storm'" fill="url(#df-rain)">
    <rect class="rain" x="-10" y="-130" width="1710" height="370"/>
    <rect class="rain far" x="-62" y="-113" width="1710" height="370"/>
   </g>
   <g v-else-if="light.sky==='snow'" fill="url(#df-flakes)">
    <rect class="snow" x="-118" y="-119" width="1760" height="360"/>
    <rect class="snow far" x="-45" y="-156" width="1760" height="380"/>
   </g>
   <g v-else-if="light.night<.2&&light.cloudy<.7" class="airship">
    <g class="drift">
     <rect x="43" y="26" width="27" height="16" rx="8" fill="#d98849"/>
     <rect x="46" y="28" width="21" height="10" rx="5" fill="#e8fbff"/>
     <path d="M27 20Q8 2 9 10L12 21V32Q11 36 30 27" fill="#eb7852"/>
     <ellipse cx="55" cy="21" rx="39" ry="15.5" fill="#fff5de"/>
     <path d="M29 10Q15 21 29 32Q2 20 29 10M46 6Q34 21 46 36L38 35Q26 21 38 7ZM77 8Q89 21 77 34Q111 20 77 8" fill="#ff885c"/>
     <ellipse cx="55" cy="21" rx="39" ry="15.5" fill="url(#df-round)" opacity=".7"/>
    </g>
   </g>
  </g>
 </g>
</template>

<style scoped>
.rain{animation:fall .74s linear infinite;opacity:.78}
[data-sky=storm] .rain{animation-duration:.45s}
.snow{animation:snow 4s linear infinite}
.far{opacity:.4;animation-duration:1.3s}
.snow.far{animation-duration:6s}
.airship{animation:float-by 43s linear -12s infinite;opacity:.9}
.drift{animation:drift 6.5s ease-in-out infinite}
@keyframes float-by{from{transform:translate(451px,23px)}72%,100%{transform:translate(1270px,23px)}}
@keyframes drift{50%{transform:translateY(7px)}}
@keyframes fall{to{transform:translateY(110px)}}
@keyframes snow{25%{transform:translate(12px,27.5px)}75%{transform:translate(-6px,82.5px)}100%{transform:translate(0,110px)}}
@media(prefers-reduced-motion:reduce){.weather *{animation:none!important}.airship{display:none}}
</style>
