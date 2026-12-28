<script setup lang="ts" generic="T">
import {computed,ref} from 'vue'
import {tr,taskPage} from '../execution05'
const props=defineProps<{items:T[];empty:string}>()
const page=ref(1)
const visible=computed(()=>taskPage(props.items,page.value,10))
</script>
<template>
 <p v-if="!items.length" class="empty" role="status">{{empty}}</p>
 <template v-else>
  <div class="pages">
   <span role="status">{{tr('共 ','Total ')}}{{items.length}}{{tr(' 条','')}}</span>
   <template v-if="visible.pages>1">
    <button type="button" :disabled="visible.index===1" @click="page=visible.index-1">{{tr('上一页','Previous')}}</button>
    {{visible.index}} / {{visible.pages}}
    <button type="button" :disabled="visible.index===visible.pages" @click="page=visible.index+1">{{tr('下一页','Next')}}</button>
   </template>
  </div>
  <slot :rows="visible.rows"/>
 </template>
</template>
<style scoped>
.pages{display:flex;align-items:center;gap:8px;flex-wrap:wrap;color:#52675f;font-size:12px;font-variant-numeric:tabular-nums;min-height:34px}
.pages span{margin-inline-end:auto}
button{font:inherit;color:#136958;background:white;border:1px solid #dfe7e4;border-radius:6px;padding:6px 10px}
button:disabled{opacity:.5;cursor:default}
.empty{font-size:14px;color:#5b7068;text-align:center;margin:28px 0}
</style>
