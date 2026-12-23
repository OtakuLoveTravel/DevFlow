<script setup lang="ts">
import {computed} from 'vue'
import crew from '../assets/office/crew.webp'
import front from '../assets/office/front.webp'
import side from '../assets/office/side.webp'
import rear from '../assets/office/rear.webp'
import {bodyPose} from '../officeBody'
import type {BodyFrame} from '../officeGait'
import OfficeArm from './OfficeArm.vue'

// 画面中始终只有一个角色。头、身体、鞋和手臂共用工位的 300 × 250 坐标系。
const props=defineProps<{look:number;pose:string;frame?:BodyFrame;receiving?:boolean;received?:boolean}>()
const dyes=['none','hue-rotate(166deg) brightness(1.23)','hue-rotate(-40deg) brightness(1.12)',
 'hue-rotate(73deg) brightness(1.22)','hue-rotate(199deg) brightness(1.56) saturate(1.4)',
 'hue-rotate(-75deg) saturate(.7)','hue-rotate(120deg) brightness(1.18)','hue-rotate(10deg) saturate(.7)']
const body=computed(()=>bodyPose(props.pose,props.frame))
const faces=[front,crew,side,rear]
const active=computed(()=>!!props.frame||props.pose!=='empty')
const rest=computed(()=>!props.frame&&!props.receiving&&!props.received)
</script>

<template>
 <g class="figure" :class="{walker:frame,typing:rest&&pose==='typing',
   reading:rest&&['review','waiting','blocked'].includes(pose),stretch:rest&&['idle','ready'].includes(pose),taking:receiving,signed:received}"
   :style="{'--dye':dyes[look]}">
  <g :transform="'translate('+(-17*(frame?.release??0))+' 0)'"><use href="#df-chair"/></g>
  <g v-if="frame&&frame.stand>.42" transform="translate(-17 0)"><use href="#df-armrest"/></g>
  <slot v-if="frame&&frame.stand>.88"/>
  <g v-if="active" :transform="body.transform">
   <ellipse v-if="frame" cx="86" cy="224" rx="68" ry="16" fill="url(#df-shadow)" :opacity="frame.stand"/>
   <ellipse v-else cx="143" cy="212" rx="46" ry="17" fill="url(#df-shadow)"/>
   <g v-for="(leg,i) in body.feet" :key="i" :class="i?'knee':'far-knee'">
    <g :transform="leg.thigh.transform">
     <rect x="-14" y="-13" width="28" :height="leg.thigh.length+26" rx="13" fill="url(#df-jeans)"/>
    </g>
    <g :transform="leg.calf.transform">
     <rect x="-12" y="-12" width="24" :height="leg.calf.length+16" rx="12" fill="url(#df-jeans)"/>
     <path :d="'M-10 '+(leg.calf.length-9)+'q10 3 20 0'" fill="none" stroke="#738397" stroke-width="2"/>
    </g>
    <g :transform="'translate('+leg.ankle.x+' '+leg.ankle.y+') rotate('+leg.sole+')'">
     <use v-if="body.front" href="#df-kit-7" x="-20" y="-18" width="40" height="36"/>
     <g v-else-if="body.back">
      <rect x="-12" y="-8" width="24" height="21" rx="7" fill="url(#df-ivory)"/>
      <path d="M-11 10Q0 14 11 10" stroke="#c58850" stroke-width="4" fill="none" stroke-linecap="round"/>
      <path d="M-6-5H6" stroke="#538782" stroke-width="4"/>
     </g>
     <use v-else href="#df-kit-6" x="-15" y="-21" width="44" height="44"/>
    </g>
   </g>
   <OfficeArm v-if="frame" :arm="body.arms[0]" :frame="frame" :pose="pose"/>
   <g :transform="body.upper">
    <g class="torso">
     <use class="cloth" :href="'#df-kit-'+body.kit" x="37" y="74" width="98" height="100"/>
     <ellipse cx="87" cy="107" rx="44" ry="26" fill="url(#df-shadow)" opacity=".74"/>
    </g>
   </g>
  </g>
  <slot v-if="!frame||frame.stand<=.88"/>
  <g v-if="active" :transform="body.transform">
   <OfficeArm v-if="!frame" :arm="body.arms[0]" :pose="pose"/>
   <OfficeArm :arm="body.arms[1]" :pose="pose" :frame="frame" :receiving="receiving" :received="received"/>
   <g :transform="body.upper">
    <g class="head">
     <svg x="25" y="-6" width="122" height="122" :viewBox="(look%4)*320+2+' '+(look<4?2:322)+' 316 316'" overflow="hidden">
      <image :href="faces[body.kit]" width="1280" height="640"/>
     </svg>
    </g>
   </g>
  </g>
  <g v-if="!frame||frame.stand<=.42" :transform="'translate('+(-17*(frame?.release??0))+' 0)'"><use href="#df-armrest"/></g>
 </g>
</template>

<style scoped>
.cloth{filter:var(--dye)}
.head,.torso{transform-origin:86px 116px}
.near-arm{transform-origin:90px 144px}
.far-arm{transform-origin:111px 117px}
.typing .head{animation:focus var(--pace) ease-in-out var(--phase) infinite}
.typing .torso{animation:breathe var(--pace) ease-in-out var(--phase) infinite}
.typing .near-arm{animation:typing var(--pace) ease-in-out var(--phase) infinite}
.typing .far-arm{animation:tap 1.6s ease-in-out calc(var(--phase) - .15s) infinite reverse}
.knee{transform-origin:85px 156px}
.stretch .knee,.reading .knee{animation:swing 4.9s ease-in-out var(--phase) infinite}
.reading .head{animation:read 5.3s ease-in-out var(--phase) infinite}
.reading .near-arm{animation:reach 5.3s ease-in-out var(--phase) infinite}
.stretch .head{animation:rest 7.2s ease-in-out var(--phase) infinite}
.stretch .near-arm{transform:rotate(4deg) translateX(-5px)}
.taking .near-arm{animation:take .58s ease-in-out forwards}
.signed .near-arm{animation:take .56s ease-in-out reverse}
.signed .head{animation:nod .68s ease-in-out}
@keyframes take{to{transform:translate(7px,-4px) rotate(-4deg)}}
@keyframes nod{55%{transform:rotate(8deg) translateY(3px)}}
@keyframes swing{0%,50%,95%,100%{transform:rotate(0)}62%,80%{transform:rotate(-6deg)}71%{transform:rotate(-3deg)}}
@keyframes typing{
 0%,6%,12%,18%,24%,39%,45%,51%,57%,92%,100%{transform:rotate(1deg)}
 3%,15%,36%,48%,54%,96%{transform:rotate(-2deg)}
 9%,21%,42%,60%,88%{transform:translateX(2px) rotate(-3deg)}
 66%,83%{transform:translateX(5px) rotate(2deg)}
 70%,79%{transform:translateX(7px) rotate(0)}
}
@keyframes tap{0%,18%,34%,51%,72%,100%{transform:rotate(2deg)}9%,43%,62%{transform:rotate(-4deg)}26%,83%,92%{transform:rotate(-2deg)}}
@keyframes focus{0%,40%,100%{transform:rotate(1deg)}12%,27%{transform:translate(2px,3px) rotate(6deg)}
 20%,33%{transform:translate(2px,1px) rotate(4deg)}60%,76%{transform:translate(-2px,-2px) rotate(-5deg)}}
@keyframes breathe{50%{transform:rotate(-2deg) translateY(-1px)}}
@keyframes read{0%,45%,100%{transform:rotate(-4deg)}56%,80%{transform:translate(2px,2px) rotate(7deg)}68%{transform:rotate(4deg)}}
@keyframes reach{0%,42%,100%{transform:rotate(-3deg)}60%,78%{transform:translate(2px,2px) rotate(3deg)}}
@keyframes rest{0%,35%,100%{transform:rotate(-4deg)}55%,71%{transform:translate(-3px,-1px) rotate(-9deg)}}
@media(prefers-reduced-motion:reduce){.figure *{animation:none!important}}
</style>
