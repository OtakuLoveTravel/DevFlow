<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {tr} from '../personal'
import type {CheckAnalysis} from './plan'

const props=defineProps<{fragments:Record<string,string>;lines?:Record<string,number>;analysis?:CheckAnalysis}>()
const pendingOnly=ref(false)
watch(()=>props.analysis,()=>{pendingOnly.value=false})
const rows=computed(()=>Object.entries(props.fragments).map(([code,text])=>{
 const a=props.analysis
 const pending=a?.review.includes(code)
 const evidence=a?.evidence||[]
 const titles=new Set(evidence.filter(v=>v.topic_ref===code).map(v=>v.id))
 const labels=Array.from(titles,id=>id+' · '+tr('业务名称','Business name'))
 labels.push(...evidence.filter(v=>v.ref===code).map(v=>v.id+' · '+v.kind))
 if(pending)labels.push(tr('待本人判断','Needs your review'))
 if(a?.excluded.includes(code))labels.push(tr('已排除','Excluded'))
 if(!titles.size&&a?.background.includes(code))labels.push(tr('背景说明','Context'))
 return {code,text,line:props.lines?.[code],pending,labels}
}).filter(row=>!pendingOnly.value||row.pending))
</script>
<template>
 <div v-if="analysis?.review.length" class="filter">
  <span>{{tr('待本人判断','Needs your review')}} {{analysis.review.length}} / {{Object.keys(fragments).length}}</span>
  <button class="link" type="button" :aria-pressed="pendingOnly" @click="pendingOnly=!pendingOnly">
   {{pendingOnly?tr('显示全部片段','Show all passages'):tr('只看待判断','Show unresolved only')}}
  </button>
 </div>
 <div class="passages" tabindex="0" :aria-label="tr('分析片段','Passages')">
  <article v-for="item in rows" :key="item.code">
   <div class="location">
    <strong>{{item.code}}</strong>
    <small v-if="item.line">{{tr('第'+item.line+'行','Line '+item.line)}}</small>
    <small v-for="label in item.labels" :key="label" :class="item.pending?'pending':'kind'">{{label}}</small>
   </div>
   <p>{{item.text}}</p>
  </article>
 </div>
</template>
<style scoped>
.passages{max-height:300px;overflow:auto;padding:0 12px;background:var(--paper,#fff);border:1px solid var(--rule);overflow-wrap:anywhere}
.filter,.location{display:flex;align-items:baseline;gap:4px 10px;flex-wrap:wrap}
.filter{margin:10px 0 5px;font-size:13px}
article{padding:9px 0}
article+article{border-top:1px solid var(--rule)}
.passages p{margin:4px 0 0;line-height:1.6}
strong,.kind{color:var(--green);font-variant-numeric:tabular-nums;font-size:13px}
.pending,.filter span{color:#934319;font-weight:600}
</style>
