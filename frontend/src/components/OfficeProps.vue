<script setup lang="ts">
import kit from '../assets/office/kit.webp'
</script>
<template>
 <!-- 场景中所有工位共用一份模型。组件只绘制固定的几何形状，没有业务文字。 -->
 <svg aria-hidden="true" width="0" height="0" style="position:absolute">
  <defs>
   <symbol v-for="i in 8" :id="'df-kit-'+(i-1)" :key="i" :viewBox="((i-1)%4)*320+' '+(i>4?320:0)+' 320 320'"
    overflow="hidden" preserveAspectRatio="none">
    <image :href="kit" width="1280" height="640"/>
   </symbol>
   <linearGradient id="df-jeans">
    <stop stop-color="#1e2c42"/><stop offset=".32" stop-color="#536982"/><stop offset=".71" stop-color="#344963"/><stop offset="1" stop-color="#202e42"/>
   </linearGradient>
   <g id="df-folder">
    <rect x="-14" y="-37" width="58" height="46" rx="5" fill="#c57a21"/>
    <path d="M-10-35H12L17-29H41V4H-10Z" fill="#f9b530"/>
    <rect x="-10" y="-32" width="49" height="34" rx="2.5" fill="#fffdf1"/>
    <path d="M-5-26H21M-5-20H31" stroke="#7794a1" stroke-width="2.4" stroke-linecap="round"/>
    <path d="M-14-14H44L42 6Q42 10 38 10H-11Q-15 10-15 6Z" fill="#ffb630"/>
    <path d="M-14-14H44L42 6Q42 10 38 10H-11Q-15 10-15 6Z" fill="url(#df-edge)"/>
    <path d="M-14-14H44" stroke="#ffdb79" stroke-width="2.6"/>
   </g>
   <radialGradient id="df-shadow">
    <stop stop-color="#493326" stop-opacity=".5"/><stop offset=".62" stop-color="#593728" stop-opacity=".22"/><stop offset="1" stop-color="#623c22" stop-opacity="0"/>
   </radialGradient>
   <radialGradient id="df-round" cx=".31" cy=".15" r=".86">
    <stop stop-color="white" stop-opacity=".48"/><stop offset=".46" stop-color="white" stop-opacity="0"/>
    <stop offset=".85" stop-color="#331a30" stop-opacity=".21"/><stop offset="1" stop-color="#30182c" stop-opacity=".42"/>
   </radialGradient>
   <linearGradient id="df-edge" x2="0" y2="1">
    <stop stop-color="#fff" stop-opacity=".44"/><stop offset=".25" stop-color="#fff" stop-opacity=".09"/>
    <stop offset=".6" stop-color="#3a1629" stop-opacity=".06"/><stop offset="1" stop-color="#2f1024" stop-opacity=".4"/>
   </linearGradient>
   <radialGradient id="df-hand" cx=".38" cy=".24" r=".8">
    <stop stop-color="#ffddb0"/><stop offset=".55" stop-color="#ffba86"/><stop offset="1" stop-color="#ce764e"/>
   </radialGradient>
   <linearGradient id="df-steel">
    <stop stop-color="#32445b"/><stop offset=".32" stop-color="#7d94a4"/><stop offset=".64" stop-color="#3b5268"/><stop offset="1" stop-color="#283345"/>
   </linearGradient>
   <linearGradient id="df-ivory" x1="0" y1=".2" x2=".9" y2="1">
    <stop stop-color="#fffdeb"/><stop offset=".46" stop-color="#f6eeda"/><stop offset="1" stop-color="#cbb99e"/>
   </linearGradient>
   <linearGradient id="df-maple" x1=".1" y1=".2" x2=".9" y2=".9">
    <stop stop-color="#ffedc2"/><stop offset=".57" stop-color="#ffdda2"/><stop offset="1" stop-color="#efb772"/>
   </linearGradient>
   <linearGradient id="df-maple-edge">
    <stop stop-color="#d18e4c"/><stop offset=".04" stop-color="#f5bc78"/><stop offset=".59" stop-color="#e6a462"/>
    <stop offset=".64" stop-color="#f6bf78"/><stop offset=".69" stop-color="#c48449"/><stop offset=".97" stop-color="#b67b48"/><stop offset="1" stop-color="#e4ad6c"/>
   </linearGradient>
   <linearGradient id="df-glass" x2=".85" y2="1">
    <stop stop-color="#234f70"/><stop offset=".54" stop-color="#20364f"/><stop offset="1" stop-color="#14233b"/>
   </linearGradient>
   <linearGradient id="df-leaf" x1=".1" y1="0" x2=".75" y2="1">
    <stop stop-color="#cced62"/><stop offset=".42" stop-color="#7ac137"/><stop offset=".86" stop-color="#329049"/><stop offset="1" stop-color="#146640"/>
   </linearGradient>
   <g id="df-leaf-pair">
    <path fill="#248844" d="M0 0C-28-7-34-29-25-30Q-6-34 0 0"/>
    <path fill="url(#df-leaf)" d="M0 0C-3-34 21-43 24-31Q27-10 0 0"/>
    <path fill="url(#df-leaf)" d="M0 0C-2-26-31-36-29-23Q-25-4 0 0"/>
   </g>
   <g id="df-plant">
    <ellipse rx="31" ry="9" fill="url(#df-shadow)"/>
    <path d="M-19-27Q-19 2-13 1Q0 7 13 1Q19-1 19-27" fill="url(#df-ivory)"/>
    <path d="M-19-27Q-19 2-13 1Q0 7 13 1Q19-1 19-27" fill="url(#df-round)"/>
    <ellipse cy="-27" rx="19" ry="7" fill="#fff5d7"/>
    <ellipse cy="-26" rx="16" ry="5" fill="#8b5b39"/>
    <use href="#df-leaf-pair" transform="translate(0 -24) rotate(17) scale(.9 1.28)"/>
    <use href="#df-leaf-pair" transform="translate(-2 -24) rotate(-20) scale(1 .95)"/>
    <use href="#df-leaf-pair" transform="translate(1 -22) scale(.8 .59)"/>
   </g>
   <g id="df-armrest">
    <path d="M53 172V154" stroke="#355868" stroke-width="9"/>
    <path d="M35 158L63 145" stroke="#263f52" stroke-width="13" stroke-linecap="round"/>
    <path d="M34 155L62 142" stroke="#58788c" stroke-width="9" stroke-linecap="round"/>
   </g>
   <g id="df-chair">
    <ellipse cx="74" cy="218" rx="78" ry="23" fill="url(#df-shadow)"/>
    <path d="M41 207L74 211L112 202M31 222L74 211L98 229M74 211V172" fill="none" stroke="url(#df-steel)" stroke-width="9" stroke-linejoin="round" stroke-linecap="round"/>
    <g fill="#273349" stroke="#465266" stroke-width="2.5">
     <circle cx="41" cy="211" r="5"/><circle cx="112" cy="205" r="5"/><circle cx="31" cy="225" r="5"/><circle cx="98" cy="232" r="5"/>
    </g>
    <rect x="66" y="171" width="16" height="29" rx="6" fill="url(#df-steel)"/>
    <path d="M29 151Q17 159 32 172L81 190Q90 193 99 188L129 170Q140 160 128 154L68 135Z" fill="#253b50"/>
    <path d="M26 151Q21 157 36 163L80 180Q92 183 99 178L128 160Q140 151 123 145L69 127Z" fill="#638193"/>
    <path d="M26 151Q21 157 36 163L80 180Q92 183 99 178L128 160Q140 151 123 145L69 127Z" fill="url(#df-round)"/>
    <path d="M14 100Q10 76 29 79L64 89Q85 94 83 110L82 151Q80 169 62 165L33 155Q22 154 19 139Z" fill="#2d4757"/>
    <path d="M14 100Q10 76 29 79L64 89Q85 94 83 110L82 151Q80 169 62 165L33 155Q22 154 19 139Z" fill="url(#df-round)"/>
    <path d="M25 96Q23 83 36 86L66 95Q77 99 77 111L75 143Q74 159 60 155L39 148Q31 145 30 134Z" fill="#496a7d"/>
    <path d="M18 97Q16 85 26 84L51 91" fill="none" stroke="#9db7c6" stroke-opacity=".57" stroke-width="3" stroke-linecap="round"/>
   </g>
   <g id="df-base">
    <ellipse cx="196" cy="208" rx="101" ry="38" fill="url(#df-shadow)"/>
    <ellipse cx="113" cy="191" rx="24" ry="7" fill="url(#df-shadow)"/>
    <ellipse cx="236" cy="223" rx="47" ry="17" fill="url(#df-shadow)"/>
    <path d="M111 130V189M178 103V163M275 143V199" stroke="#b3a187" stroke-width="13" stroke-linecap="round"/>
    <path d="M109 131V188M176 107V162M273 145V198" stroke="url(#df-ivory)" stroke-width="9" stroke-linecap="round"/>
   </g>
   <g id="df-desk">
    <path d="M178 159L220 174L266 144V203Q266 207 261 211L227 231Q221 235 215 233L180 219Q177 218 177 213Z" fill="#bca98d"/>
    <path d="M177 158L220 171V230Q220 234 215 232L181 219Q177 218 177 212Z" fill="url(#df-ivory)"/>
    <path d="M220 173L264 144V202Q264 207 259 209L224 229Q220 232 220 226Z" fill="#d9c7a8"/>
    <g transform="matrix(1 .37 0 1 180 169)">
     <rect y="0" width="37" height="20" rx="3" fill="#a89075"/>
     <rect y="-1" width="37" height="19" rx="3" fill="#fff2d5"/>
     <rect y="21" width="37" height="22" rx="3" fill="#baa486"/>
     <rect y="20" width="37" height="21" rx="3" fill="#ffefd0"/>
     <path d="M13 6h11M13 27h11" stroke="#b6814f" stroke-width="4" stroke-linecap="round"/>
    </g>
    <path d="M102 126Q103 120 111 118L164 95Q170 92 177 94L280 127Q287 129 287 135V142Q287 147 282 150L227 182Q220 187 211 184L107 143Q102 141 102 136Z" fill="url(#df-maple-edge)"/>
    <path d="M107 122L164 91Q169 88 176 90L282 129Q291 133 282 139L227 172Q220 177 211 174L107 134Q96 129 107 122" fill="url(#df-maple)" stroke="#ffe3ad" stroke-width="1.6"/>
    <path fill="#c58c4930" d="M119 128L163 104L245 135L205 161Z"/>
    <path fill="#607684" d="M121 127L162 104Q165 102 169 104L240 131Q244 133 240 135L202 157Q199 159 196 158L121 130Q118 129 121 127"/>
    <g transform="matrix(1 .38 -.95 .52 146 115)">
     <rect width="60" height="22" rx="3" y="3" fill="#273c4c"/>
     <rect width="60" height="22" rx="3" fill="#faf6ec"/>
     <path d="M4 5h52M4 10h52M4 15h10m32 0h10" stroke="#8fa1af" stroke-width="3.2" stroke-dasharray="4 1.5"/>
     <path d="M17 15H42" stroke="#bac4ce" stroke-width="3.2"/>
    </g>
    <ellipse cx="199" cy="150" rx="9" ry="4" fill="#283941" opacity=".6"/>
    <ellipse cx="200" cy="147" rx="9" ry="5" transform="rotate(-24 200 147)" fill="url(#df-ivory)"/>
   </g>
   <g id="df-monitor">
    <ellipse cx="225" cy="127" rx="39" ry="16" fill="url(#df-shadow)"/>
    <path d="M201 122L215 114L248 127L235 137Z" fill="#243947" stroke="#243947" stroke-linejoin="round" stroke-width="4"/>
    <path d="M201 120L215 112L248 125L235 134Z" fill="#859dae" stroke="#8297a2" stroke-linejoin="round" stroke-width="3"/>
    <path d="M226 92L221 121" stroke="url(#df-steel)" stroke-width="14" stroke-linecap="round"/>
    <g transform="matrix(1 .36 -.07 1 184 44)">
     <rect x="-1" y="-2" width="90" height="61" rx="7" fill="#859bac"/>
     <rect x="-4" width="90" height="61" rx="6" fill="#263747"/>
     <rect x="-3" y="1" width="88" height="58" rx="5" fill="#34445a"/>
     <rect width="82" height="51" y="4" rx="3" fill="#10192c"/>
     <circle cx="76" cy="57" r="1.1" fill="#bbc2ca"/>
    </g>
   </g>
  </defs>
 </svg>
</template>
