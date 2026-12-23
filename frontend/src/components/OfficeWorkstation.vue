<script setup lang="ts">
import {computed} from 'vue'
import {useJourney} from '../officeMapTrips'
import type {Journey} from '../officeGait'
import OfficeFigure from './OfficeFigure.vue'

const props=defineProps<{look:number;pose:string;mirror:boolean;variant:number;still?:boolean;partner?:{take:number};received?:boolean;journey?:Journey}>()
const emit=defineEmits<(event:'offer'|'arrived'|'done',id:string,take?:number)=>void>()
const frame=useJourney(props,emit)
const accessory=computed(()=>props.variant%3)
const awake=computed(()=>!['empty','unknown','idle'].includes(props.pose))
const reading=computed(()=>['review','waiting','blocked'].includes(props.pose))
</script>

<template>
 <svg aria-hidden="true" viewBox="0 0 300 250" class="workstation" :class="{travelling:!!journey}"
  :style="{'--phase':-(variant%53)*.23+'s','--pace':4.6+(variant%13)*.21+'s'}">
  <g :transform="mirror?'translate(300 0) scale(-1 1)':undefined">
  <ellipse cx="145" cy="210" rx="150" ry="40" fill="url(#df-shadow)" opacity=".64"/>
  <use href="#df-base"/>
  <OfficeFigure :look="look" :variant="variant" :still="still" :pose="pose" :frame="frame" :take="partner?.take" :received="received">
   <use href="#df-desk"/>
   <!-- 整个工位翻转时，鼠标仍放在使用者的右手侧。 -->
   <use href="#df-mat" :transform="mirror?'translate(-16 -5.92)':undefined"/>
   <use href="#df-keyboard"/>
   <use href="#df-mouse" :x="mirror?135:205" :y="mirror?105.5:148"/>
   <use href="#df-monitor"/>
   <g v-if="awake||received" class="monitor-light" transform="matrix(1 .37 0 1 166 34)">
    <rect width="82" height="51" rx="3" fill="url(#df-glass)"/>
    <path d="M0 8H82M17 8V51" stroke="#6893ac" opacity=".4"/>
    <circle cx="5" cy="4" r="1.5" fill="#ff8972"/><circle cx="10" cy="4" r="1.5" fill="#ffca74"/><circle cx="15" cy="4" r="1.5" fill="#85efc4"/>
    <path d="M5 14H13M5 20H11M5 26H13M5 32H10" stroke="#85b4ca" stroke-width="2.3"/>
    <g v-if="pose==='typing'&&variant%5===3">
     <g class="bars" stroke-width="6" stroke-linecap="round">
      <path d="M27 42V33M47 42V27M67 42V22" stroke="#73d9d3"/>
      <path d="M37 42V23M57 42V35" stroke="#fbac6e"/>
     </g>
     <path d="M24 28L37 16L48 20L60 16H74" fill="none" stroke="#bcdbfb" stroke-width="2.6"/>
    </g>
    <g v-else-if="pose==='typing'&&variant%5===2" stroke-width="3">
     <rect x="24" y="14" width="20" height="28" rx="3" fill="#5588b9"/>
     <path d="M27 21H40M27 26H37M27 31H34M50 38H71" stroke="#a3cefe"/>
     <path d="M51 17H61M51 23H70M51 29H65" stroke="#ffbc78"/>
     <path class="activity" d="M50 38H72" stroke="#57edb6" stroke-width="4"/>
    </g>
    <svg v-else-if="pose==='typing'" x="21" y="11" width="60" height="38" overflow="hidden">
     <g class="editor" stroke-width="3" stroke-linecap="round" fill="none">
      <g v-for="y in [0,38]" :key="y" :transform="'translate(0 '+y+')'">
       <path d="M3 4H14M10 22H21M22 10H36M25 28H46" stroke="#8edccc"/>
       <path d="M18 4H33M5 16H17M4 34H9M33 22H51" stroke="#ffbd73"/>
       <path d="M10 10H17M21 16H38M4 28H19M25 22H28" stroke="#8abfff"/>
      </g>
     </g>
     <rect class="cursor" x="14" y="31" width="2.6" height="6" fill="#fff"/>
    </svg>
    <g v-else-if="reading">
     <rect x="25" y="13" width="45" height="32" rx="3" fill="#ebf6f2"/>
     <path d="M31 19H55M31 25H60M31 31H47M31 37H44" stroke="#7395a5" stroke-width="2.7"/>
     <circle cx="64" cy="37" r="10" :fill="pose==='blocked'?'#df5c45':'#ffb43f'"/>
     <path v-if="pose==='blocked'" d="M64 32V37M64 40V42" stroke="white" stroke-width="3"/>
     <path v-else d="M60 33H68L60 41H68Z" stroke="white" stroke-width="2" fill="none"/>
    </g>
    <path v-else d="M26 34L36 24L43 29L54 20L69 28" fill="none" stroke="#7bd5c9" stroke-width="4"/>
    <path d="M0 0H39L10 51H0Z" fill="white" opacity=".05"/>
   </g>
   <g v-if="received" transform="translate(176 16)">
    <g class="receipt">
     <circle r="14" fill="#21b18e" stroke="#f5fffb" stroke-width="2"/>
     <path d="M-7 -1L-2 5L7 -6" stroke="white" stroke-width="4" fill="none" stroke-linejoin="round" stroke-linecap="round"/>
    </g>
   </g>
   <use v-if="accessory===0" href="#df-plant" transform="translate(260 137) scale(.52)"/>
   <g v-if="accessory===1" transform="translate(100 31)" fill="none" stroke-linecap="round">
    <ellipse cx="164" cy="104" rx="15" ry="6" fill="#4f7c83"/>
    <path d="M164 102L163 72L174 60" stroke="#425066" stroke-width="5"/>
    <circle cx="163" cy="72" r="4" fill="#ef9136"/>
    <path d="M163 63Q180 43 186 63L189 73Z" fill="#ffaf38"/>
    <ellipse cx="176" cy="68" rx="14" ry="5" transform="rotate(20 176 68)" fill="#fff0a6"/>
    <path v-if="awake" d="M165 66L144 103L182 112L186 72Z" fill="#fff2a7" opacity=".3"/>
   </g>
   <g v-if="accessory===2" transform="translate(260 137)">
    <ellipse rx="17" ry="5" fill="url(#df-shadow)"/>
    <path d="M-5-10L-10-30M-2-8L1-37M3-10L10-31" stroke="#52697d" stroke-width="4" stroke-linecap="round"/>
    <path d="M-11-20H11L9-2Q0 4-9-2" fill="#f5a23f"/>
    <path d="M-11-20H11L9-2Q0 4-9-2" fill="url(#df-round)"/>
   </g>
   <g v-if="accessory===2">
    <use href="#df-plant" transform="translate(231 156) scale(.45)"/>
   </g>
   <g v-else transform="translate(231 155) scale(.9)">
    <ellipse rx="19" ry="6" fill="url(#df-shadow)"/>
    <circle cx="10" cy="-11" r="6.5" fill="none" stroke="#fff0d2" stroke-width="4"/>
    <path d="M-11-20H11V-3Q10 3-9 0Q-11-1-11-5" :fill="accessory===0?'#fff7e3':'#4ec3b0'"/>
    <path d="M-11-20H11V-3Q10 3-9 0Q-11-1-11-5" fill="url(#df-round)"/>
    <ellipse cy="-20" rx="11" ry="4.6" fill="#fff9e3"/>
    <ellipse cy="-19.5" rx="8.5" ry="3" fill="#81482c"/>
    <g v-if="awake" class="steam" fill="none" stroke="#fff8ea" stroke-linecap="round" stroke-width="2.5">
     <path d="M-3-26Q-9-32-4-38T-4-47"/><path d="M3-27Q7-34 3-38"/>
    </g>
   </g>
  </OfficeFigure>
  </g>
 </svg>
</template>

<style scoped>
.workstation{width:100%;display:block;overflow:visible;pointer-events:none}
.travelling{position:relative;z-index:2}
.receipt{animation:receive .42s ease-out}
@keyframes receive{from{transform:scale(.42)}65%{transform:scale(1.16)}}
.bars{transform-origin:50px 42px;animation:report var(--pace) ease-in-out var(--phase) infinite}
.activity{stroke-dasharray:22;animation:progress var(--pace) linear var(--phase) infinite}
@keyframes report{0%,18%,100%{transform:scaleY(.6)}32%,67%{transform:scaleY(1)}79%{transform:scaleY(.72)}}
@keyframes progress{0%{stroke-dashoffset:22}74%,100%{stroke-dashoffset:0}}
.editor{animation:scroll-code var(--pace) steps(6) infinite var(--phase)}
.cursor{animation:caret 1.1s steps(1) infinite var(--phase)}
.steam{animation:steam 3s ease-out infinite var(--phase)}
@keyframes scroll-code{0%,14%{transform:translateY(0)}84%,100%{transform:translateY(-38px)}}
@keyframes caret{50%{opacity:0}}
@keyframes steam{0%,100%{opacity:0}25%{opacity:.67}90%,100%{transform:translate(-4px,-13px)}}
@media(prefers-reduced-motion:reduce){.workstation *{animation:none!important}.steam{display:none}}
</style>
