<script setup lang="ts">
defineProps<{title?:string;description?:string}>()
</script>

<template>
 <header class="list-page-header">
  <div class="list-page-toolbar">
   <slot name="intro">
    <div class="list-page-intro">
     <h3 v-if="title">{{title}}</h3>
     <p v-if="description" class="muted">{{description}}</p>
    </div>
   </slot>
   <div class="list-page-actions"><slot name="actions"/></div>
  </div>
  <slot/>
 </header>
</template>

<style scoped>
.list-page-header{
 container-type:inline-size;
 display:flex;flex-direction:column;flex:none;min-width:0;
 gap:10px;padding:12px 10px 10px;
}
.list-page-toolbar,.list-page-actions{display:flex;align-items:center;flex-wrap:wrap;min-width:0;gap:8px}
.list-page-toolbar{justify-content:space-between;column-gap:16px}
.list-page-intro{display:grid;gap:4px;min-width:0}
.list-page-intro h3,.list-page-intro p{margin:0}
.list-page-intro h3{font-size:14px;line-height:20px}
.list-page-intro p{font-size:12px;line-height:18px}
.list-page-intro p,.list-page-header :deep(.quick-label){color:#5f736a}
.list-page-actions{max-width:100%}
.list-page-actions :deep(.list-keyword-input){width:260px;max-width:100%;min-width:0;flex:1 1 260px}
.list-page-actions :deep(.el-button){margin-left:0;flex:none}
.list-page-header :deep(.quick-filters){padding:0;gap:6px}
@container (max-width:760px){
 .list-page-actions{flex:1 1 100%}
 .list-page-actions :deep(.list-keyword-input){flex-basis:180px}
}
</style>
