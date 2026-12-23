<script setup lang="ts">
import {computed,watch} from 'vue'
import blue from '../assets/office/character-0.webp'
import orange from '../assets/office/character-1.webp'
import headset from '../assets/office/character-2.webp'
import pink from '../assets/office/character-3.webp'
import yellow from '../assets/office/character-4.webp'
import green from '../assets/office/character-5.webp'
import coral from '../assets/office/character-6.webp'
import gold from '../assets/office/character-7.webp'
import seatA from '../assets/office/seat-0.webp'
import seatB from '../assets/office/seat-1.webp'
import gesturesA from '../assets/office/gesture-0.webp'
import gesturesB from '../assets/office/gesture-1.webp'
import frontA from '../assets/office/walk-0.webp'
import frontB from '../assets/office/walk-1.webp'
import backA from '../assets/office/walk-2.webp'
import backB from '../assets/office/walk-3.webp'
import {bodyPose,gestureSheet,useKeystrokes} from '../officeBody'
import type {BodyFrame} from '../officeGait'

const props=defineProps<{look:number;variant?:number;pose:string;frame?:BodyFrame;take?:number;received?:boolean;still?:boolean}>()
const sheets=[blue,orange,headset,pink,yellow,green,coral,gold]
const seats=[seatA,seatB]
const gestures=[gesturesA,gesturesB]
const aisle=[frontA,frontB,backA,backB]
const key=useKeystrokes(props.variant??0,()=>!props.still&&!props.frame&&!props.take&&props.pose==='typing')
const active=computed(()=>props.pose!=='empty'||!!props.frame)
const body=computed(()=>bodyPose(props.pose,props.frame,props.take,props.received,key.value,props.look))
const seated=computed(()=>body.value.seated)
const rest=computed(()=>!props.frame&&!props.take)
const chair=computed(()=>{
 const stand=props.frame?.stand??0
 return 'translate('+(16-36*stand)+' '+(8-5*stand)+')'
})
const source=computed(()=>{
 const tile=body.value.tile
 if(tile.seat!==undefined)return {href:seats[tile.seat],width:1254,height:1254}
 if(tile.aisle!==undefined)return {href:aisle[tile.aisle],width:1536,height:1024}
 const href=tile.gestures===undefined?sheets[props.look]:gestures[tile.gestures]
 return {href,width:1254,height:1254}
})
// 只在起身时预解码该角色要用的动作，避免第一次转身或松手时才下载。
watch(()=>props.frame!==undefined,walking=>{
 if(!walking)return
 const group=gestureSheet(props.look)
 for(const src of [sheets[props.look],aisle[group],aisle[group+2],gestures[group]]){
  const image=new Image()
  image.src=src
  void image.decode?.().catch(()=>{})
 }
})
</script>

<template>
 <g class="figure" :class="{walker:frame,typing:rest&&pose==='typing',
   reading:rest&&['review','waiting','blocked'].includes(pose),stretch:rest&&['idle','ready'].includes(pose),taking:take,signed:received}">
  <g :transform="chair">
   <use href="#df-chair"/>
   <use v-if="!seated" href="#df-chair-back"/>
  </g>
  <ellipse v-if="active&&seated" cx="131" cy="202" rx="52" ry="13" fill="url(#df-shadow)"/>
  <slot/>
  <template v-if="active">
   <ellipse v-if="frame&&!seated" :cx="86+frame.dx" :cy="224+frame.dy" rx="68" ry="14" fill="url(#df-shadow)"/>
   <g class="actor" :data-look="look" :data-cell="body.cell" :data-view="body.view" :class="{folder:body.folder}" :transform="body.transform">
    <svg class="portrait" x="-50" y="-54" width="300" height="300" viewBox="-50 -54 300 300">
     <svg v-bind="body.tile.bounds" overflow="hidden">
      <image v-bind="source"/>
     </svg>
    </svg>
   </g>
  </template>
  <g v-if="seated" :transform="chair"><use href="#df-chair-back"/></g>
 </g>
</template>

<style scoped>
.portrait{transform-origin:118px 194px}
.reading .portrait{animation:read 5.8s ease-in-out var(--phase) infinite}
.stretch .portrait{animation:idle var(--pace) ease-in-out var(--phase) infinite}
.signed .portrait{animation:nod .58s ease-in-out}
@keyframes read{0%,35%,100%{transform:rotate(-.25deg)}62%,79%{transform:rotate(.85deg)}}
@keyframes idle{50%{transform:rotate(-.6deg)}}
@keyframes nod{55%{transform:rotate(1.1deg)}}
@media(prefers-reduced-motion:reduce){.portrait{animation:none!important}}
</style>
