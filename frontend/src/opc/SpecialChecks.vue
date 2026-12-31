<script setup lang="ts">
import {computed} from 'vue'
import {tr} from '../personal'
import type {Evidence} from './desk'
import type {CheckAnalysis,SpecialCheck,SpecialReview} from './plan'

const props=defineProps<{
 items?:SpecialCheck[];materials?:Evidence[];reviews?:SpecialReview[];sha?:string;write?:boolean;analysis?:CheckAnalysis
}>()
const rows=computed(()=>(props.items||[]).map((item,index)=>{
 const matches=props.reviews?.filter(v=>v.id===item.id)
 const evidence=matches?.length===1 && props.sha && matches[0]?.sha256===props.sha ? matches[0] : undefined
 const basis=props.analysis?.evidence.filter(v=>v.id===item.id)
 return {item,evidence,basis,rule:index<(props.analysis?.rule_count||0)}
}))
const passed=computed(()=>rows.value.filter(r=>r.evidence?.passed).length)
function position(ref:string){
 const n=props.analysis?.lines?.[ref]
 return n?ref+tr(' 第'+n+'行',' line '+n):ref
}
const lines=computed(()=>rows.value.map(r=>'□    '+r.item.line).join('\n'))
const sources=computed(()=>props.materials?.map((m,index)=>({label:'M'+(index+1),m}))
 .filter(({label})=>rows.value.some(({item})=>item.sources.includes(label))))
function selectLines(event:FocusEvent){
 (event.target as HTMLTextAreaElement).select()
}
</script>
<template>
 <section v-if="rows.length||analysis" class="special-checks" :aria-label="tr('客户专项核查','Customer checks')">
  <div class="line">
   <strong>{{tr('客户专项核查','Customer checks')}}</strong>
   <span v-if="reviews" :class="['score',{attention:passed<rows.length}]">
    {{tr('通过','Passed')}} {{passed}} / {{rows.length}}
   </span>
   <span v-else-if="analysis" class="score">{{tr('本地规则','Local rules')}} {{analysis.rule_count}} · {{tr('语义补充','Model additions')}} {{rows.length-analysis.rule_count}}</span>
   <span v-else class="score">{{rows.length}} {{tr('项','items')}}</span>
  </div>
  <small v-if="reviews">{{tr('检查表摘要','Checklist digest')}} · {{sha?.slice(0,12)||'—'}}</small>
  <small v-else-if="!write">{{tr('总经理从授权资料提取。文档员逐项写入检查表，复核员按正文核对。','The GM uses approved sources. The writer adds each item and the reviewer checks the document.')}}</small>
  <template v-if="write">
   <p>{{tr('选中下方全文，复制到检查表。每项独占一个 Word 正文段落，保留编号、要求和依据。','Copy these lines to the checklist, one Word paragraph per item. Keep the IDs, actions and sources.')}}</p>
   <textarea readonly :rows="Math.min(rows.length*3,10)" :value="lines" :aria-label="tr('专项核查原文','Checklist text')" @focus="selectLines"/>
  </template>
  <ol v-else>
   <li v-for="{item,evidence,basis,rule} in rows" :key="item.id" :data-check="item.id">
    <div class="line">
     <b><span class="code">{{item.id}}</span>{{item.subject}}</b>
     <small v-if="analysis" class="origin">{{rule?tr('本地规则','Local rule'):tr('语义补充','Model addition')}}</small>
     <strong v-if="reviews" :class="evidence?.passed?'ok':'attention'">
      {{!evidence?tr('待核对','Pending'):evidence.passed?tr('已通过','Verified'):tr('未通过','Failed')}}
     </strong>
    </div>
    <p>{{item.action}}</p>
    <small v-for="v in basis" :key="v.ref+v.kind+v.topic">
     <template v-if="v.topic_ref">{{tr('名称 ','Name ')+position(v.topic_ref)}} · {{tr('问题 ','Issue ')+position(v.ref)}}</template>
     <template v-else>{{position(v.ref)}}</template>
     · {{v.topic}} → {{v.kind}}
    </small>
    <small>{{tr('依据','Sources')}} {{item.sources.join(' · ')}}<span v-if="evidence">　{{evidence.location}}</span></small>
   </li>
  </ol>
  <div v-if="analysis" class="interpretation">
   <small v-if="analysis.context_refs?.length">{{tr('仅作专项补充，不证明版本','Additional context only, no version evidence')}}　{{analysis.context_refs.join(' · ')}}</small>
   <p v-if="!rows.length" class="attention">{{tr('本次未形成专项，请逐段检查原始资料。','No checks were added. Review each source before proceeding.')}}</p>
   <p v-if="analysis.review.length" class="attention">{{tr('待本人判断','Needs your review')}}　{{analysis.review.map(position).join(' · ')}}</p>
   <small v-if="analysis.excluded.length">{{tr('已排除','Excluded')}}　{{analysis.excluded.map(position).join(' · ')}}</small>
   <small v-if="analysis.background.length">{{tr('背景说明','Context')}}　{{analysis.background.map(position).join(' · ')}}</small>
   <small v-if="analysis.withheld" class="attention">{{tr('未传入模型 '+analysis.withheld+' 段，请查看原始资料。',analysis.withheld+' passages withheld. Review the original sources.')}}</small>
  </div>
  <div v-if="sources?.length" class="source-list">
   <small v-for="{label,m} in sources" :key="label">{{label}}　{{m.name}} v{{m.version}} · {{m.location}}</small>
  </div>
 </section>
</template>
<style scoped>
.special-checks{margin:14px 0;padding:14px 16px;background:#f6f9f8;color:#173e35;border-left:3px solid #4d8777;overflow-wrap:anywhere;min-width:0;font-size:14px;line-height:1.6}
.special-checks .line{gap:5px 12px}
.special-checks .line>*{min-width:0}
.special-checks .score,.special-checks .code{font-variant-numeric:tabular-nums}
.score,.ok,.code{color:#125848;font-size:13px;font-weight:600}
.attention{color:#984612;font-size:13px}
.code{margin-right:10px}
.special-checks ol{list-style:none;padding:0;margin:4px 0}
.special-checks li,.source-list{padding:10px 0 4px;border-top:1px solid var(--rule);margin-top:8px}
.special-checks li p{color:#314b45;margin:4px 0}
.special-checks small{display:block}
.special-checks .origin{color:#315e53}
.interpretation p{margin:6px 0}
.interpretation small{line-height:1.8}
.special-checks textarea{margin:8px 0;white-space:pre-wrap}
@media(max-width:560px){.special-checks{padding:11px 12px}.special-checks .code{margin-right:6px}}
</style>
