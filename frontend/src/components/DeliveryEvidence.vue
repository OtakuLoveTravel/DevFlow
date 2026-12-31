<script setup lang="ts">
import { t as tr } from '../i18n'

import DeliveryReview from './DeliveryReview.vue'
import {computed} from 'vue'
import {deliveryFiles,fmtDate,nameOf,type Row} from '../domain'
import {useWorkspace} from '../stores/workspace'

const props=defineProps<{delivery:Row;files:Row[];previous?:Row}>()
const emit=defineEmits<{preview:[file:Row];download:[file:Row]}>()
const store=useWorkspace()
const outputs=computed(()=>deliveryFiles(props.delivery,props.files))
const links=computed<string[]>(()=>(props.delivery.links||[]).map((item:string|Row)=>typeof item==='string'?item:item?.url)
 .filter((url:unknown)=>typeof url==='string'&&/^https?:\/\//i.test(url)))
const changes=computed(()=>{
 if(!props.previous)return ''
 const fields={summary:tr('说明'),test_evidence:tr('验证证据'),delivery_review:tr('交付审校'),file_ids:tr('产出文件'),links:tr('参考链接')}
 return Object.entries(fields).filter(([key])=>JSON.stringify(props.delivery[key])!==JSON.stringify(props.previous![key])).map(([,label])=>label).join('、')
})
</script>
<template>
 <article class="delivery-evidence">
  <header><strong>{{ tr('交付版本 v') }}{{delivery.version}}</strong><span>{{nameOf(store.users,delivery.created_by)}} · {{fmtDate(delivery.created_at)}}</span></header>
  <div v-if="delivery.attribution?.mode==='proxy'">
   <b>{{tr('实际完成人')}} · {{nameOf(store.users,delivery.attribution.worker_id)}}</b>
   <p>{{nameOf(store.users,delivery.created_by)}} · {{delivery.attribution.participated?tr('代录并参与'):tr('仅代录')}}</p>
   <p>{{tr('材料出处')}} · {{delivery.attribution.source}}</p>
   <p>{{tr('代录原因')}} · {{delivery.attribution.reason}}</p>
  </div>
  <p v-if="previous" class="comparison">{{ tr('对比 v') }}{{previous.version}} · {{changes?tr('已更新')+changes:tr('说明、证据、文件和链接均未变化')}}</p>
  <details v-if="previous && changes" class="comparison">
   <summary>{{ tr('对照上一版') }}</summary>
   <div class="versions">
    <div v-for="item in [previous, delivery]" :key="item.id">
     <b>v{{item.version}}</b>
     <p>{{item.summary||tr('暂无交付说明')}}</p>
     <p>{{tr('验证证据')}}　{{ item.test_evidence || tr('未填写') }}</p>
     <p>{{tr('交付审校')}}　{{ item.delivery_review || tr('未记录') }}</p>
     <p>{{tr('产出文件')}}　{{deliveryFiles(item,files).map(file=>file.filename).join(' · ') || '—'}}</p>
    </div>
   </div>
  </details>
  <p>{{delivery.summary||tr('暂无交付说明')}}</p>
  <p v-if="!delivery.test_evidence?.trim()||delivery.test_evidence.trim()!==delivery.summary?.trim()"><b>{{ tr('验证证据') }}</b>　{{delivery.test_evidence||tr('未填写')}}</p>
  <DeliveryReview v-if="delivery.delivery_review?.trim()||delivery.delivery_review_hints?.length" :delivery="delivery"/>
  <a v-for="(url,index) in links" :key="index" :href="url" target="_blank" rel="noopener noreferrer">{{url}}</a>
  <div v-for="file in outputs" :key="file.id" class="version-file">
   <button type="button" @click="emit('preview',file)">{{file.filename}}</button>
   <button type="button" @click="emit('download',file)">{{ tr('下载') }}</button>
  </div>
  <p v-if="delivery.file_ids?.length>outputs.length" class="muted">{{ tr('本版有文件不可见或未加载，请核实后再验收。') }}</p>
  <div v-for="review in delivery.reviews" :key="review.id" class="review" :class="{returned:['reject','return_accepted'].includes(review.result)}">
   <b>{{review.result==='reject'?tr('退回修改'):review.result==='return_accepted'?tr('验收后退回'):review.result==='accept'?tr('验收通过'):review.result}}</b> · {{nameOf(store.users,review.reviewer_id)}} · {{fmtDate(review.created_at)}}
   <p v-if="review.reason">{{review.reason}}</p>
  </div>
 </article>
</template>
<style scoped>
.delivery-evidence{border-top:1px solid #dce9e4;padding:10px 0;font-size:13px;line-height:1.6;overflow-wrap:anywhere;color:#334d43;margin:8px 0}
header,.version-file{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
header span,.comparison{font-size:12px;color:#536f66}
p{margin:6px 0;white-space:pre-wrap}
a,button{display:block;color:#176955;text-decoration:underline;background:none;border:0;padding:3px 0;font:inherit;cursor:pointer;text-align:left;overflow-wrap:anywhere}
.versions{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(205px,100%),1fr));gap:10px}.versions>div{padding:8px 0;border-bottom:1px solid #dce9e4}.comparison summary{cursor:pointer;color:#176955}
.review{border-top:1px solid #dce9e4;margin-top:8px;padding-top:8px;color:#176955}
.returned{color:#995326}
</style>
