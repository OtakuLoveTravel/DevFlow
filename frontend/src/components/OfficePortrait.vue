<script setup lang="ts">
import {computed} from 'vue'
import {appearance,type Portrait,type Theme} from '../officeRoster'
import type {DeskMood} from '../officeMood'
import {seatArt} from '../officeArt'
const props=defineProps<{uid:string;theme:Theme;name:string;portrait:Portrait;working:boolean;mood?:DeskMood;paused?:boolean;away?:boolean}>()
const seed=computed(()=>appearance(props.uid))
const art=computed(()=>seatArt[(seed.value>>>12)%seatArt.length])
const color=computed(()=>['#317f79','#b85b43','#546eae','#745d98','#396581','#996624'][(seed.value>>>5)%6])
</script>
<template>
 <div class="portrait" :class="[away?'away':mood,{paused}]" aria-hidden="true" :style="{'--shirt':color}">
  <svg v-if="portrait==='studio'" viewBox="-100 -108 200 175">
   <circle cx="0" cy="-23" r="82" :fill="color" opacity=".11"/>
   <g v-html="art.chair"/><g v-if="!away" class="person" v-html="art.sitting"/><g v-if="theme==='oak'" v-html="working&&!away?art.lit:art.table"/>
   <g v-else>
    <path d="M-78 53V18H78V53" fill="none" stroke="#536979" stroke-width="10"/>
    <path d="M-80 -9H80L94 21H-94Z" :fill="theme==='night'?'#496788':'#9ecfc1'"/>
    <rect x="-94" y="20" width="188" height="9" rx="4" :fill="theme==='night'?'#172945':'#548f85'"/>
    <rect x="-40" y="-23" width="80" height="37" rx="5" fill="#344761"/>
    <rect x="-46" y="12" width="92" height="5" rx="2" fill="#819ab3"/>
    <circle cy="-4" r="5" :fill="working&&!away?'#65fcd2':'#9aafbf'"/>
    <g v-if="seed%3===0">
     <path d="M-70 0q-17-4-12 7q2 5 13 3" fill="none" stroke="#fff7df" stroke-width="4"/>
     <rect x="-72" y="-9" width="21" height="23" rx="5" fill="#fff7df"/>
     <ellipse cx="-61.5" cy="-8" rx="9" ry="4" fill="#815339"/>
    </g>
    <g v-else-if="seed%3===1">
     <path d="M-68 0l-6-24m11 23 2-30m3 29 9-21" stroke="#405973" stroke-width="4"/>
     <path d="M-75-7h24l-3 21h-18z" fill="#eea449"/>
     <path d="M-73-2h20" stroke="#ffe4a7" stroke-width="3"/>
    </g>
    <g v-else transform="rotate(-9 -64 4)">
     <rect x="-79" y="-6" width="30" height="21" rx="2" fill="#ce7056"/>
     <path d="M-76 10h26" stroke="#fff7e7" stroke-width="4"/>
     <path d="M-72 0h14" stroke="#f5daa7" stroke-width="3"/>
    </g>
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
   <path fill="#30485a" d="M7 10h16v12H7z"/><g v-if="!away" class="person"><path :fill="color" d="M9 15h13v6H9z"/>
   <path :fill="seed%2?'#563935':'#202d49'" d="M10 5h2V3h8v2h2v10H9V6h1z"/>
   <path fill="#ffcc9f" d="M11 8h3V6h2v2h4v6h-2v2h-5v-2h-2z"/>
   <path fill="#29364a" d="M12 10h2v2h-2zm5 0h2v2h-2z"/>
   <path v-if="seed%3" :fill="color" d="M8 9h2v4H8zm13 0h2v4h-2zM10 3h11v1H10z"/>
   </g>
   <path  :fill="theme==='oak'?'#a36849':'#436875'" d="M2 21h28v3h-2v3h-2v-3H6v3H4v-3H2z"/>
   <path :fill="theme==='oak'?'#efbe86':theme==='night'?'#69cbd6':'#9dcfbc'" d="M2 20h28v2H2z"/><path fill="#344757" d="M15 13h13v8H15zM5 17h4v4H5z"/>
   <path :fill="working&&!away?'#60edbb':'#99b0c1'" d="M20 16h3v2h-3z"/>
  </svg>
  <b v-else>{{away?'':Array.from(name.trim())[0]}}</b>
  <svg v-if="!away&&mood&&mood!=='normal'" class="effect" viewBox="-100 -108 200 175">
   <g v-if="mood==='idle'" class="float">
    <path d="M38 -55Q22 -98 66 -98C108 -98 104 -52 66 -52H51L33 -43Z" fill="#fff9e9" stroke="#dbb479" stroke-width="3"/>
    <path d="M54 -74L42 -84V-64Z" fill="#e47429"/><ellipse cx="67" cy="-74" rx="16" ry="11" fill="#f49a36"/><circle cx="74" cy="-76" r="3" fill="#593320"/>
   </g>
   <g v-else-if="mood==='thinking'" fill="#386d88">
    <path d="M39 -65C24 -108 99 -108 94 -75Q93 -51 53 -57L34 -44Z" fill="#fff" stroke="#6094a5" stroke-width="3"/>
    <circle v-for="i in 3" :key="i" :cx="40+i*13" cy="-76" r="4.5" class="dot" :style="{animationDelay: i*.19+'s'}"/>
   </g>
   <g v-else-if="mood==='frustrated'" class="burst" stroke="#d8492e" stroke-width="7" stroke-linecap="round" stroke-linejoin="round" fill="none">
    <path d="M46 -95Q47 -82 36 -82M60 -95Q59 -82 71 -82M46 -66Q47 -77 36 -77M60 -66Q59 -77 71 -77"/>
    <path d="M-40 -62L-59 -70L-51 -79L-71 -88" stroke="#eb8b23"/>
   </g>
   <g v-else fill="#b3c2cc" stroke="#5b6f83" stroke-width="3">
    <path v-for="i in 3" :key="i" class="puff" :style="{animationDelay: -i*.6+'s'}" d="M48 -46C30 -51 33 -68 47 -67C54 -86 72 -76 72 -65C89 -59 75 -41 63 -45L50 -35Z"/>
    <path d="M-52 -77Q-37 -56 -54 -55Q-69 -56 -52 -77" fill="#64ceef" stroke="#388ea8"/>
   </g>
  </svg>
 </div>
</template>
<style scoped>
.portrait{display:grid;place-items:center;width:100%;aspect-ratio:1.18}
svg{width:100%;display:block}
b{display:grid;place-items:center;border-radius:50%;background:var(--shirt);color:white;width:76%;aspect-ratio:1;font-size:1.15em}
.portrait{position:relative}
.effect{position:absolute;inset:0;pointer-events:none}
.person{transform-origin:50% 52%;transform-box:fill-box}
.idle .person,.float{animation:bob 2.8s ease-in-out infinite}
.thinking .person{animation:ponder 3.4s ease-in-out infinite}
.dot{animation:beat 1.55s ease-in-out infinite}
.frustrated .person,.burst{animation:shake 2.1s ease-in-out infinite}
.smoking .person{animation:bob .66s ease-in-out infinite}
.puff{transform-box:fill-box;transform-origin:center;animation:steam 1.8s ease-out infinite}
.away b{background:#cadbd8}
.paused *{animation-play-state:paused!important}
@keyframes bob{50%{transform:translateY(4%)}}
@keyframes ponder{40%,65%{transform:rotate(-11deg)}}
@keyframes shake{8%,24%{transform:rotate(-6deg)}16%,32%{transform:rotate(6deg)}40%{transform:none}}
@keyframes beat{0%,55%,100%{opacity:.35}28%{opacity:1;transform:translateY(-3px)}}
@keyframes steam{0%{transform:translate(-15px,17px) scale(.4);opacity:0}24%{opacity:1}100%{transform:translate(11px,-23px) scale(1.2);opacity:0}}
@media(prefers-reduced-motion:reduce){.portrait *{animation:none!important}}
</style>
