<script setup lang="ts">
defineProps<{kind:'reception'|'water'|'suite'|'sofa'|'shelf'}>()
</script>
<template>
 <svg viewBox="0 0 240 150" aria-hidden="true">
  <g v-if="kind==='sofa'">
   <rect x="8" y="10" width="224" height="130" rx="18" fill="#c6b99b" opacity=".24"/>
   <g v-for="(x,i) in [14,162]" :key="x">
    <rect :x="x" y="20" width="64" height="110" rx="16" fill="#568078"/>
    <rect v-for="y in [28,77]" :key="y" :x="x+(i?3:11)" :y="y" width="50" height="46" rx="9" fill="#93b6a7"/>
   </g>
   <rect x="90" y="32" width="60" height="90" rx="17" fill="#a67550"/>
   <rect x="90" y="27" width="60" height="90" rx="17" fill="#e2b88b"/>
   <circle cx="124" cy="60" r="10" fill="#83573c" stroke="white" stroke-width="4"/>
   <rect x="99" y="81" width="22" height="29" rx="2" fill="#fff" transform="rotate(-9 99 81)"/>
  </g>
  <g v-else-if="kind==='shelf'">
   <rect width="236" height="150" rx="8" fill="#9a7555"/>
   <g v-for="y in [9,79]" :key="y">
    <rect x="9" :y="y" width="218" height="61" fill="#664e3d"/>
    <rect v-for="n in 12" :key="n" :x="n*17" :y="y+6+n%3*4" width="14" :height="55-n%3*4" :fill="['#eee2c4','#c87d5a','#8aa79a','#6490a2'][n%4]"/>
   </g>
  </g>
  <g v-else-if="kind==='water'">
   <rect x="89" y="51" width="62" height="93" rx="7" fill="#8fa8af"/>
   <rect x="89" y="47" width="62" height="90" rx="7" fill="#dde8e9"/>
   <rect x="98" y="5" width="44" height="46" rx="12" fill="#91cdeb"/>
   <path d="M103 15h34m-34 22h34" stroke="#d7f4fe" stroke-width="4"/>
   <rect x="99" y="66" width="42" height="42" rx="3" fill="#4e7485"/>
   <path d="M109 61v15" stroke="#ef8168" stroke-width="8"/><path d="M130 61v15" stroke="#44aaed" stroke-width="8"/>
   <path d="M122 87h15l-3 17h-9z" fill="white"/>
  </g>
  <g v-else>
   <rect x="18" y="17" width="204" height="118" rx="14" fill="#98a793" opacity=".16"/>
   <rect x="90" y="8" width="60" height="65" rx="15" fill="#395061"/>
   <rect x="96" y="15" width="48" height="46" rx="9" fill="#557587"/>
   <rect x="26" y="52" width="188" height="65" rx="8" fill="#975e40"/>
   <rect x="26" y="45" width="188" height="60" rx="7" fill="#e2b880"/>
   <rect x="86" y="47" width="68" height="41" rx="5" fill="#334c58"/>
   <path d="M117 65h8v6h-8z" fill="#92abb1"/>
   <rect x="47" y="57" width="25" height="35" rx="2" fill="#fffdf2" transform="rotate(-8 60 70)"/>
   <circle cx="180" cy="66" r="9" stroke="white" stroke-width="4" fill="#855236"/>
   <g v-if="kind==='reception'">
    <path d="M10 75H36V96H204V75H230V143H10Z" fill="#3d756f"/>
    <path d="M10 75H36V96H204V75H230" fill="none" stroke="#9cc9b9" stroke-width="7"/>
    <text x="120" y="128" font-weight="700" font-size="19" text-anchor="middle" fill="white">DevFlow</text>
   </g>
   <g v-else fill="#7c9b98">
    <rect x="45" y="122" width="43" height="24" rx="8"/>
    <rect x="152" y="122" width="43" height="24" rx="8"/>
   </g>
  </g>
 </svg>
</template>
