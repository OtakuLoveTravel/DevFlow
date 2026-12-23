<template>
 <!-- 场景中所有工位共用一份模型。组件只绘制固定的几何形状，没有业务文字。 -->
 <svg aria-hidden="true" width="0" height="0" style="position:absolute">
  <defs>
   <radialGradient id="df-shadow">
    <stop stop-color="#493326" stop-opacity=".5"/><stop offset=".62" stop-color="#593728" stop-opacity=".22"/><stop offset="1" stop-color="#623c22" stop-opacity="0"/>
   </radialGradient>
   <radialGradient id="df-round" cx=".31" cy=".15" r=".86">
    <stop stop-color="white" stop-opacity=".48"/><stop offset=".46" stop-color="white" stop-opacity="0"/>
    <stop offset=".85" stop-color="#331a30" stop-opacity=".21"/><stop offset="1" stop-color="#30182c" stop-opacity=".42"/>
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
   <!-- 斜后方坐姿的椅垫在身后，椅背和右扶手在前景。 -->
   <g id="df-chair-back">
    <path d="M75 168L81 186L49 175L43 158" fill="none" stroke="#355065" stroke-width="8" stroke-linejoin="round"/>
    <g transform="matrix(1 .37 .1 1 4 84)">
     <rect x="5" y="-4" width="72" height="65" rx="11" fill="#829daa"/>
     <rect width="74" height="66" rx="11" fill="#304e61"/>
     <rect x="3" y="3" width="68" height="59" rx="9" fill="#506f82"/>
     <rect x="3" y="3" width="68" height="59" rx="9" fill="url(#df-round)" opacity=".45"/>
     <path d="M10 7H60Q67 7 67 14" fill="none" stroke="#bcd2da" stroke-width="2.4" stroke-linecap="round" opacity=".52"/>
    </g>
    <path d="M103 174V153" stroke="#355868" stroke-width="8"/>
    <path d="M87 162L116 147" stroke="#263f52" stroke-width="12" stroke-linecap="round"/>
    <path d="M87 159L116 144" stroke="#58788c" stroke-width="8" stroke-linecap="round"/>
   </g>
   <g id="df-chair">
    <ellipse cx="74" cy="218" rx="78" ry="23" fill="url(#df-shadow)"/>
    <path d="M41 207L74 211L114 214M31 222L74 211L89 229M74 211V172" fill="none" stroke="url(#df-steel)" stroke-width="9" stroke-linejoin="round" stroke-linecap="round"/>
    <g fill="#273349" stroke="#465266" stroke-width="2.5">
     <circle cx="41" cy="211" r="5"/><circle cx="114" cy="217" r="5"/><circle cx="31" cy="225" r="5"/><circle cx="89" cy="232" r="5"/>
    </g>
    <rect x="66" y="171" width="16" height="29" rx="6" fill="url(#df-steel)"/>
    <path d="M29 151Q17 159 32 172L81 190Q90 193 99 188L129 170Q140 160 128 154L68 135Z" fill="#253b50"/>
    <path d="M26 151Q21 157 36 163L80 180Q92 183 99 178L128 160Q140 151 123 145L69 127Z" fill="#638193"/>
    <path d="M26 151Q21 157 36 163L80 180Q92 183 99 178L128 160Q140 151 123 145L69 127Z" fill="url(#df-round)"/>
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
    <g id="df-drawer-front" transform="matrix(1 .37 0 1 180 169)">
     <rect y="0" width="37" height="20" rx="3" fill="#a89075"/>
     <rect y="-1" width="37" height="19" rx="3" fill="#fff2d5"/>
     <rect y="21" width="37" height="22" rx="3" fill="#baa486"/>
     <rect y="20" width="37" height="21" rx="3" fill="#ffefd0"/>
     <path d="M13 6h11M13 27h11" stroke="#b6814f" stroke-width="4" stroke-linecap="round"/>
    </g>
    <path d="M90 122Q91 116 99 114L152 91Q158 88 165 90L280 127Q287 129 287 135V142Q287 147 282 150L227 182Q220 187 211 184L95 139Q90 137 90 132Z" fill="url(#df-maple-edge)"/>
    <path d="M95 118L152 87Q157 84 164 86L282 129Q291 133 282 139L227 172Q220 177 211 174L95 130Q84 125 95 118" fill="url(#df-maple)" stroke="#ffe3ad" stroke-width="1.6"/>
   </g>
   <g id="df-mat" transform="matrix(1 .37 -1 .52 155 103)">
    <rect width="92" height="41" rx="5" fill="#607684"/>
   </g>
   <g id="df-keyboard" transform="matrix(1 .37 -1 .52 151 106.48)">
    <rect width="68" height="35" rx="3" x="2" y="2" fill="#273c4c"/>
    <rect width="68" height="35" rx="3" fill="#faf6ec"/>
    <path d="M3 5h62M3 11.5h62M3 18h62M3 24.5h62M3 30H15M53 30H65" stroke="#8fa1af" stroke-width="4.5" stroke-dasharray="4.4 1.6"/>
    <path d="M17 30H51" stroke="#bac4ce" stroke-width="4.5"/>
   </g>
   <g id="df-mouse" transform="rotate(-27)">
    <ellipse cx="-2" cy="2" rx="9" ry="5" fill="#283941" opacity=".6"/>
    <ellipse rx="9" ry="5.2" fill="url(#df-ivory)"/>
    <path d="M1 -5V5M1 0H9" fill="none" stroke="#c3b9a7" stroke-width=".8"/>
    <path d="M3 0H5.5" stroke="#748796" stroke-width="1.8" stroke-linecap="round"/>
   </g>
   <g id="df-monitor">
    <ellipse cx="204" cy="111" rx="35" ry="13" fill="url(#df-shadow)"/>
    <g id="df-monitor-base" transform="matrix(1 .37 -1 .52 193.5 98.62)">
     <rect x="2" y="2" width="36" height="16" rx="3" fill="#243947"/>
     <rect width="36" height="16" rx="3" fill="#859dae"/>
    </g>
    <path d="M207 83L204 109" stroke="url(#df-steel)" stroke-width="14" stroke-linecap="round"/>
    <g id="df-monitor-face" transform="matrix(1 .37 0 1 166 30)">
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
