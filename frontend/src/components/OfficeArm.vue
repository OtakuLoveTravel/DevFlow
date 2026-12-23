<script setup lang="ts">
import {computed} from 'vue'
import {sleeve,type bodyPose} from '../officeBody'
import type {BodyFrame} from '../officeGait'

const props=defineProps<{arm:ReturnType<typeof bodyPose>['arms'][number];frame?:BodyFrame;pose:string;receiving?:boolean;received?:boolean}>()
const upper=computed(()=>sleeve(props.arm.shoulder,props.arm.elbow))
const lower=computed(()=>sleeve(props.arm.elbow,props.arm.wrist,true))
const hand=computed(()=>'translate('+props.arm.wrist.x+' '+props.arm.wrist.y+')')
</script>

<template>
 <g :class="arm.near?'near-arm':'far-arm'">
  <g class="cloth">
   <g :transform="upper.transform">
    <use href="#df-kit-4" x="-28" y="-17" width="56" :height="upper.length"/>
   </g>
   <g :transform="lower.transform">
    <use href="#df-kit-5" x="-26" y="-12" width="52" :height="lower.length"/>
   </g>
  </g>
  <g :transform="hand">
   <use v-if="arm.near&&frame?.carrying" href="#df-folder" class="folder" :opacity="frame.grip" :transform="Math.cos(frame.angle)<-.66?'translate(3 4) rotate(72) scale(.52 .78)':'translate(2 2) rotate(-7)'"/>
   <g v-else-if="arm.near&&!frame&&pose==='review'" class="checklist" transform="translate(-4 -47) rotate(10 20 40)">
    <rect width="40" height="55" rx="5" fill="#317374"/>
    <rect width="37" height="52" rx="3" y="1" fill="url(#df-ivory)"/>
    <rect width="18" height="8" x="10" y="-3" rx="3" fill="#e7a045"/>
    <path d="M14 14H31M14 23H28M14 32H31M14 41H26" stroke="#7491a1" stroke-width="2.8" stroke-linecap="round"/>
    <path d="M5 13L7 16L11 11M5 22L7 25L11 20" fill="none" stroke="#19977d" stroke-width="2.4"/>
   </g>
   <g v-if="frame||receiving||arm.near&&(pose==='blocked'||pose==='review')">
    <ellipse rx="11" ry="10" cy="3" fill="url(#df-hand)"/>
    <ellipse cx="6" rx="5" ry="5.5" fill="url(#df-hand)"/>
   </g>
   <g v-else class="palm">
    <path d="M-4 0Q-3-10 7-9Q16-8 23-3Q29 3 21 6L9 7Q-4 8-4 0" fill="url(#df-hand)"/>
    <path d="M17 2L21 4M13 4L16 6" stroke="#c47856" stroke-width="1.1" opacity=".55" stroke-linecap="round"/>
    <ellipse cx="5" cy="5" rx="6" ry="4.5" fill="url(#df-hand)"/>
   </g>
  </g>
 </g>
</template>
<style scoped>
.cloth{filter:var(--dye)}
</style>
