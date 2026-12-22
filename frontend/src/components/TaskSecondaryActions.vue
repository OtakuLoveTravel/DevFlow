<script setup lang="ts">
import {computed} from 'vue'
import {t} from '../i18n'

const props=defineProps<{
 actions:string[]
 label:(name:string)=>string
 tone:(name:string)=>'danger'|'warning'|'primary'
 directCount:number
 expanded:boolean
}>()
const emit=defineEmits<{select:[name:string]}>()
const direct=computed(()=>props.expanded?props.actions:props.actions.filter(action=>
 action!=='set_ai_execution'&&(props.actions.length+props.directCount<=3||['submit','publish','reject','return_accepted'].includes(action))
))
const more=computed(()=>props.actions.filter(a=>!direct.value.includes(a)))
</script>

<template>
 <el-button v-for="name in direct" :key="name" text :type="tone(name)" @click.stop="emit('select',name)">{{label(name)}}</el-button>
 <details v-if="more.length" class="row-disclosure" @click.stop>
  <summary>{{ t('更多操作') }}</summary>
  <div>
   <el-button v-for="name in more" :key="name" text :type="tone(name)" @click.stop="emit('select',name)">{{label(name)}}</el-button>
  </div>
 </details>
</template>

<style scoped>
.row-disclosure{font-size:12px;color:#46635a;white-space:normal;min-width:0}
summary{padding:4px 2px;cursor:pointer;color:#43665b;white-space:nowrap;list-style:none}
summary::after{content:"";display:inline-block;width:5px;height:5px;border:1px solid currentColor;border-width:0 1px 1px 0;transform:rotate(45deg);margin:0 2px 3px 7px}
summary::-webkit-details-marker{display:none}
summary:hover{text-decoration:underline}
details[open]{flex:1 0 100%}
details[open] summary::after{transform:rotate(225deg);margin-bottom:0}
details>div{display:flex;gap:3px 12px;flex-wrap:wrap;padding:6px 0;border-top:1px solid #e0e7e3}
.el-button.is-text{margin:0;padding:2px;height:auto;min-height:24px;white-space:normal;line-height:1.4;font-size:12px}
details .el-button--warning{color:#8c5317}
details .el-button--danger{color:#ac3a2d}
@media(max-width:850px){summary{padding:8px 3px;font-size:13px}.el-button.is-text{min-height:34px;font-size:13px}}
</style>
