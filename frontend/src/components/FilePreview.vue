<script setup lang="ts">
import { t as tr } from '../i18n'

import {computed,ref,watch,onUnmounted} from 'vue'
import {api,download,query} from '../api/client'
import type {Row} from '../domain'
const props=defineProps<{file:Row|null}>(),emit=defineEmits(['close'])
const info=ref<Row|null>(null),loading=ref(false),error=ref(''),sheet=ref(0),page=ref(1)
let generation=0,controller:AbortController|undefined
const contentUrl=computed(()=>props.file&&info.value?'/api/v1/files/'+encodeURIComponent(props.file.id)+'/preview/content'+query({sheet:sheet.value,page:page.value}):'')
async function load(){if(!props.file)return;const current=++generation,id=props.file.id;controller?.abort();controller=new AbortController();loading.value=true;info.value=null;error.value='';try{const result=await api('/files/'+encodeURIComponent(id)+'/preview'+query({sheet:sheet.value}),'GET',undefined,{signal:controller.signal});if(current===generation&&props.file?.id===id)info.value=result}catch(e){if(current===generation&&(e as Error).name!=='AbortError')error.value=(e as Error).message}finally{if(current===generation)loading.value=false}}
watch(()=>props.file?.id,()=>{generation++;controller?.abort();info.value=null;error.value='';sheet.value=0;page.value=1;if(props.file)load()},{immediate:true})
watch(sheet,()=>{page.value=1;load()})
async function original(){if(!props.file)return;try{await download('/files/'+encodeURIComponent(props.file.id)+'/download',props.file.filename)}catch(e){error.value=(e as Error).message}}
onUnmounted(()=>{generation++;controller?.abort()})
</script>
<template><el-dialog :model-value="!!file" :title="info?.filename||file?.filename||tr('附件在线预览')" width="min(1180px,96vw)" align-center destroy-on-close class="file-preview-dialog" @close="emit('close')"><div class="preview-toolbar"><span class="muted small">{{ tr('在线预览 · 原文件保留，可下载核对完整格式') }}</span><div><el-button @click="load" :loading="loading">{{ tr('重新加载') }}</el-button><el-button @click="original">{{ tr('下载原件') }}</el-button></div></div><div v-if="info?.kind==='spreadsheet'" class="preview-sheet-controls"><el-select v-model="sheet" filterable :aria-label="tr('选择预览工作表')" style="width:220px"><el-option v-for="(name,index) in info.sheets" :key="index" :label="name" :value="index"/></el-select><el-button :disabled="page<=1" @click="page--">{{ tr('上一页') }}</el-button><span>{{page}} / {{info.pages}} {{ tr('页') }}</span><el-button :disabled="page>=info.pages" @click="page++">{{ tr('下一页') }}</el-button><span class="muted small">{{ tr('每页50行，最多2000行、30列') }}</span></div><el-alert v-if="error" :title="error" type="error" :closable="false" show-icon/><div class="preview-stage" v-loading="loading"><img v-if="info?.kind==='image'" :src="contentUrl" :alt="file?.filename"/><iframe v-else-if="info" :key="contentUrl" :src="contentUrl" :title="tr('附件在线预览内容')" sandbox="allow-same-origin" referrerpolicy="no-referrer"/><el-empty v-else-if="!loading" :description="tr('暂时无法预览，可重新加载或下载原件')" :image-size="70"/></div></el-dialog></template>
<style scoped>
.preview-toolbar,.preview-sheet-controls{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:10px}.preview-sheet-controls{justify-content:flex-start;font-size:12px}.preview-toolbar .el-button{margin-left:6px}.preview-stage{height:min(72dvh,780px);min-height:240px;overflow:auto;background:#f5f7f3;border:1px solid #e1e7de;border-radius:6px}.preview-stage iframe{width:100%;height:100%;border:0;background:#fff}.preview-stage>img{display:block;max-width:100%;max-height:100%;object-fit:contain;margin:auto}.preview-toolbar>span{max-width:100%;overflow-wrap:anywhere}
</style>
