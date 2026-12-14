<script setup lang="ts">
import { t as tr } from '../i18n'

import {computed} from 'vue'
const props=defineProps<{text:string}>(),emit=defineEmits<{drill:[context:string]}>()
const parts=computed(()=>{const result:{text:string;numeric:boolean;context:string}[]=[];const pattern=/\d+(?:\.\d+)?(?=\s*(?:项|分钟|%))/g;let start=0,match:RegExpExecArray|null;while((match=pattern.exec(props.text))){if(match.index>start)result.push({text:props.text.slice(start,match.index),numeric:false,context:''});result.push({text:match[0],numeric:true,context:props.text.slice(0,match.index)});start=match.index+match[0].length}if(start<props.text.length)result.push({text:props.text.slice(start),numeric:false,context:''});return result})
</script>
<template><p><template v-for="(part,index) in parts" :key="index"><button v-if="part.numeric" class="metric-link" :aria-label="part.text+tr('，查看数据明细')" @click="emit('drill',part.context)">{{part.text}}</button><template v-else>{{part.text}}</template></template></p></template>
