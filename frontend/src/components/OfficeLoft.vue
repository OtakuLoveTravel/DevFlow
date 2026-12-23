<script setup lang="ts">
import type {OfficeEnvironment,environmentAt} from '../officeEnvironment'
import OfficeClock from './OfficeClock.vue'
import OfficeWeather from './OfficeWeather.vue'
defineProps<{environment:OfficeEnvironment;light:ReturnType<typeof environmentAt>;extended:boolean}>()
</script>
<template>
 <div class="loft" :class="{extended}">
  <div class="wall" aria-hidden="true"></div>
  <svg class="glass" viewBox="0 0 1817 368" preserveAspectRatio="none">
   <defs>
    <radialGradient id="df-bulb">
     <stop stop-color="#fff8b6"/><stop offset=".23" stop-color="#ffcd61" stop-opacity=".72"/>
     <stop offset="1" stop-color="#ffd96c" stop-opacity="0"/>
    </radialGradient>
   </defs>
   <OfficeWeather :light="light"/>
   <g :opacity="light.lamps">
    <circle cx="1412" cy="108" r="124" fill="url(#df-bulb)"/>
    <circle cx="1490" cy="80" r="116" fill="url(#df-bulb)"/>
    <path d="M1394 109Q1412 125 1431 109M1468 85Q1489 99 1512 85" fill="#fffada"/>
   </g>
   <OfficeClock :environment="environment"/>
  </svg>
 </div>
</template>
<style scoped>
.loft{position:absolute;inset:0;pointer-events:none}
.wall,.glass{position:absolute;inset:0 0 auto auto;width:max(100%,765px);height:calc(var(--sky)*1.335)}
.wall,.loft:before{background-image:url(../assets/office/loft.webp);background-repeat:no-repeat;filter:brightness(var(--exposure)) saturate(calc(1 - .4*var(--cloud)))}
.wall{background-size:100% 235.294%}
.loft:before{content:"";position:absolute;top:calc(var(--sky)*1.335 - 1px);bottom:0;right:0;left:0;background-size:max(100%,765px) 173.92%;background-position:right bottom}
.loft:after{content:"";position:absolute;inset:0;background:
 radial-gradient(ellipse 26% 66% at 80% 29%,rgba(255,192,79,calc(var(--lamps)*.4)),transparent),
 linear-gradient(rgba(255,145,57,calc(var(--sunset)*.18)),rgba(243,142,45,calc(var(--sunset)*.25))),
 linear-gradient(rgba(19,30,70,calc(var(--night)*.16)),rgba(21,34,78,calc(var(--night)*.45)))}
.extended{height:calc(var(--sky)*4);mask-image:linear-gradient(black 65%,transparent)}
.glass{z-index:1}
</style>
