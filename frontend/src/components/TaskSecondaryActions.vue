<script setup lang="ts">
import {computed} from 'vue'
import {t} from '../i18n'

const props=defineProps<{
 actions:string[]
 label:(name:string)=>string
 tone:(name:string)=>'danger'|'warning'|'primary'
 expanded:boolean
}>()
const emit=defineEmits<{select:[name:string]}>()
const direct=computed(()=>props.expanded?props.actions:props.actions.filter(action=>
 ['submit_own','publish','reject','return_accepted','discard_draft','discard_task'].includes(action)
))
const more=computed(()=>props.actions.filter(a=>!direct.value.includes(a)))
</script>

<template>
 <el-button v-for="name in direct" :key="name" text :type="tone(name)" @click.stop="emit('select',name)">{{label(name)}}</el-button>
 <details v-if="more.length" class="row-disclosure" @click.stop>
  <summary :aria-label="t('更多操作')" :title="t('更多操作')"><span aria-hidden="true">•••</span></summary>
  <div>
   <el-button v-for="name in more" :key="name" text :type="tone(name)" @click.stop="emit('select',name)">{{label(name)}}</el-button>
  </div>
 </details>
</template>

<style scoped>
.row-disclosure{font-size:12px;color:#46635a;white-space:normal;min-width:0}
summary{display:grid;place-items:center;width:32px;min-height:28px;cursor:pointer;color:#48625b;list-style:none;letter-spacing:1px;border-radius:4px}
summary:hover,summary:focus-visible,details[open] summary{background:#eef4f1;color:#185a48}
summary::-webkit-details-marker{display:none}
details[open]{flex:1 0 100%}
details>div{display:flex;gap:3px 12px;flex-wrap:wrap;padding:6px 0;border-top:1px solid #e0e7e3}
.el-button.is-text{margin:0;padding:2px;height:auto;min-height:24px;white-space:normal;line-height:1.4;font-size:12px}
details .el-button--warning{color:#8c5317}
details .el-button--danger{color:#ac3a2d}
@media(max-width:850px){summary{width:38px;min-height:38px;font-size:13px}.el-button.is-text{min-height:38px;font-size:13px}}
</style>
