<script setup lang="ts">
import {ref,onMounted,onUnmounted} from 'vue'
import {seatArt} from '../officeArt'
import {appearance} from '../officeRoster'
import {walkFrame} from '../officeWalk'
const props=defineProps<{path:{x:number;y:number}[];uid:string;direction:number}>()
const emit=defineEmits<{arrived:[];done:[]}>()
const art=seatArt[(appearance(props.uid)>>>12)%seatArt.length]
const duration=Math.min(5500,Math.max(1050,props.path.slice(1).reduce((n,p,i)=>n+Math.hypot(p.x-props.path[i].x,p.y-props.path[i].y),0)*2.7))
const frame=ref(walkFrame(props.path,0,duration))
let token=0
onMounted(()=>{
 const start=performance.now()
 function animate(now:number){
  const f=walkFrame(props.path,Math.max(0,now-start),duration)
  if(f.hand===1&&frame.value.hand<1)emit('arrived')
  frame.value=f
  if(f.done)emit('done')
  else token=requestAnimationFrame(animate)
 }
 token=requestAnimationFrame(animate)
})
onUnmounted(()=>cancelAnimationFrame(token))
</script>
<template>
 <svg class="walker" aria-hidden="true" viewBox="-50 -100 100 112"
  :style="{transform:'translate('+(frame.x-32)+'px,'+(frame.y-64)+'px)'}">
  <ellipse rx="26" ry="6" fill="#583518" opacity=".22"/>
  <g :class="{stride:frame.walking}" v-html="art.standing"/>
  <g v-if="frame.hand<1" :transform="'translate('+direction*(20+frame.hand*46)+' '+(-25-frame.hand*12)+')'">
   <rect x="-17" y="-10" width="34" height="24" rx="3" fill="#b36a23"/>
   <rect x="-14" y="-16" width="28" height="21" rx="2" fill="#fffdf1"/>
   <path d="M-10 -10H9M-10 -5H4" stroke="#608580" stroke-width="3"/>
   <rect x="-18" width="36" height="15" rx="3" fill="#ffca52"/>
  </g>
 </svg>
</template>
<style scoped>
.walker{position:absolute;top:0;left:0;pointer-events:none;width:64px;height:72px;overflow:visible;z-index:3}
.stride{animation:bob .19s ease-in-out infinite alternate}
.stride :deep(.foot0),.stride :deep(.foot1){animation:step .19s ease-in-out infinite alternate}
.stride :deep(.foot1){animation-delay:-.19s}
@keyframes step{to{transform:translate(5px,-8px)}}
@keyframes bob{to{transform:translateY(-4px)}}
</style>
