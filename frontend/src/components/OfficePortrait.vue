<script setup lang="ts">
import {computed} from 'vue'
import {appearance,type Portrait,type Theme} from '../officeRoster'
import {seatArt} from '../officeArt'
const props=defineProps<{uid:string;theme:Theme;name:string;portrait:Portrait;working:boolean}>()
const seed=computed(()=>appearance(props.uid))
const art=computed(()=>seatArt[(seed.value>>>12)%seatArt.length])
const color=computed(()=>['#317f79','#b85b43','#546eae','#745d98','#396581','#996624'][(seed.value>>>5)%6])
</script>
<template>
 <div class="portrait" aria-hidden="true" :style="{'--shirt':color}">
  <svg v-if="portrait==='studio'" viewBox="-100 -108 200 175">
   <circle cx="0" cy="-23" r="82" :fill="color" opacity=".11"/>
   <g v-html="art.chair"/><g v-html="art.sitting"/><g v-if="theme==='oak'" v-html="working?art.lit:art.table"/>
   <g v-else>
    <path d="M-78 53V18H78V53" fill="none" stroke="#536979" stroke-width="10"/>
    <path d="M-80 -9H80L94 21H-94Z" :fill="theme==='night'?'#496788':'#9ecfc1'"/>
    <rect x="-94" y="20" width="188" height="9" rx="4" :fill="theme==='night'?'#172945':'#548f85'"/>
    <rect x="-40" y="-23" width="80" height="37" rx="5" fill="#344761"/>
    <rect x="-46" y="12" width="92" height="5" rx="2" fill="#819ab3"/>
    <circle cy="-4" r="5" :fill="working?'#65fcd2':'#9aafbf'"/>
    <g v-if="theme==='night'">
     <path d="M-83 25H83" stroke="#64e5fd" stroke-width="3"/>
     <rect x="44" y="-37" width="46" height="31" fill="#20304b" rx="4"/>
     <path d="M50 -29H78M50 -22H65M50 -15H73" stroke="#79e4d5" stroke-width="3"/>
     <path d="M67 -6V6M54 6H80" stroke="#273852" stroke-width="6"/>
    </g>
    <g v-else>
     <path d="M65 0Q38 -15 48 -29Q64 -24 65 0Q67 -32 82 -33Q87 -15 65 0" fill="#317c57"/>
     <path d="M51 -5H79L75 12H55Z" fill="#fff9df"/>
    </g>
   </g>
  </svg>
  <svg v-else-if="portrait==='pixel'" viewBox="0 0 32 28" shape-rendering="crispEdges">
   <path fill="#30485a" d="M7 10h16v12H7z"/><path :fill="color" d="M9 15h13v6H9z"/>
   <path :fill="seed%2?'#563935':'#202d49'" d="M10 5h2V3h8v2h2v10H9V6h1z"/>
   <path fill="#ffcc9f" d="M11 8h3V6h2v2h4v6h-2v2h-5v-2h-2z"/>
   <path fill="#29364a" d="M12 10h2v2h-2zm5 0h2v2h-2z"/>
   <path v-if="seed%3" :fill="color" d="M8 9h2v4H8zm13 0h2v4h-2zM10 3h11v1H10z"/>
   <path  :fill="theme==='oak'?'#a36849':'#436875'" d="M2 21h28v3h-2v3h-2v-3H6v3H4v-3H2z"/>
   <path :fill="theme==='oak'?'#efbe86':theme==='night'?'#69cbd6':'#9dcfbc'" d="M2 20h28v2H2z"/><path fill="#344757" d="M15 13h13v8H15zM5 17h4v4H5z"/>
   <path :fill="working?'#60edbb':'#99b0c1'" d="M20 16h3v2h-3z"/>
  </svg>
  <b v-else>{{Array.from(name.trim())[0]}}</b>
 </div>
</template>
<style scoped>
.portrait{display:grid;place-items:center;width:100%;aspect-ratio:1.18}
svg{width:100%;display:block}
b{display:grid;place-items:center;border-radius:50%;background:var(--shirt);color:white;width:76%;aspect-ratio:1;font-size:1.15em}
</style>
