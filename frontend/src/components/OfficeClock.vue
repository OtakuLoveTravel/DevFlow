<script setup lang="ts">
import {computed} from 'vue'
import {officeTime,useTime,type OfficeEnvironment} from '../officeEnvironment'
const props=defineProps<{environment:OfficeEnvironment}>()
const tick=useTime(1000,()=>props.environment.offset??0)
const clock=computed(()=>officeTime(tick.value,props.environment.timezone))
</script>

<template>
 <g class="office-clock" :aria-label="clock.text" role="timer">
  <title>{{clock.text}}</title>
  <defs>
   <radialGradient id="df-clock-dial" cx=".46" cy=".52" r=".54">
    <stop stop-color="#fffef3"/><stop offset=".8" stop-color="#ffefcb"/><stop offset="1" stop-color="#daa768"/>
   </radialGradient>
   <g id="df-clock">
    <circle r="41.5" fill="url(#df-clock-dial)"/>
    <path v-for="n in 12" :key="n" :d="n%3?'M0-35V-33':'M0-35V-29'" :transform="'rotate('+n*30+')'"
     :stroke="n%3?'#bf9557':'#a95c21'" :stroke-width="n%3?2.6:4" stroke-linecap="round"/>
    <path d="M0 3V-20" stroke="#245856" stroke-width="6" stroke-linecap="round" :transform="'rotate('+clock.hour+')'"/>
    <path d="M0 3V-29" stroke="#237c72" stroke-width="4" stroke-linecap="round" :transform="'rotate('+clock.minute+')'"/>
    <path class="seconds" d="M0 8V-33" stroke="#d44927" stroke-width="1.9" :transform="'rotate('+clock.second+')'"/>
    <circle r="4.6" fill="#c26428"/><circle r="2.5" fill="#ffe483"/>
   </g>
  </defs>
  <use href="#df-clock" transform="translate(1735 61.5)"/>
  <use href="#df-clock" transform="translate(185.8 96) scale(.546)"/>
 </g>
</template>
<style scoped>
@media(prefers-reduced-motion:reduce){.seconds{display:none}}
</style>
