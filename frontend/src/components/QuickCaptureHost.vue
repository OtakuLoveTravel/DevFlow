<script setup lang="ts">
import {nextTick,onBeforeUnmount,onMounted,ref,watch,computed} from 'vue'
import {useRouter} from 'vue-router'
import {tr} from '../personal'
import QuickDraft from './QuickDraft.vue'

const dialog=ref<HTMLDialogElement>()
const draft=ref<InstanceType<typeof QuickDraft>>()
const visible=ref(false)
const dirty=computed(()=>!!draft.value?.dirty)
const router=useRouter()
function checkDiscard(){
 return !draft.value?.busy&&(!dirty.value||window.confirm(tr('关闭会丢弃未保存的任务内容。确定关闭？','Close and discard unsaved task details?')))
}
function close(){
 dialog.value?.close()
 visible.value=false
}
function cancel(){if(checkDiscard())close()}
function beforeUnload(e:BeforeUnloadEvent){
 if(!dirty.value)return
 e.preventDefault()
 e.returnValue=true
}
const removeGuard=router.beforeEach(()=>!visible.value||checkDiscard())
const removeAfter=router.afterEach((_to,_from,failure)=>{if(!failure&&visible.value)close()})
async function open(){
 if(visible.value||!dialog.value)return
 const existing=document.querySelector<HTMLElement>('.inline-capture')
 if(existing){
   existing.querySelector<HTMLElement>('textarea,input:not([disabled]),button')?.focus()
   return
 }
 visible.value=true
 await nextTick()
 if(!dialog.value||!visible.value)return
 dialog.value.showModal()
 dialog.value.querySelector('textarea')?.focus()
}
function hotkey(e:KeyboardEvent){
 if(e.defaultPrevented||e.repeat||e.isComposing||!e.altKey||e.ctrlKey||e.metaKey||e.shiftKey||e.code!=='KeyN')return
 e.preventDefault()
 void open()
}
watch(dirty,value=>{
 if(value)window.addEventListener('beforeunload',beforeUnload)
 else window.removeEventListener('beforeunload',beforeUnload)
},{flush:'sync'})
onMounted(()=>window.addEventListener('keydown',hotkey))
onBeforeUnmount(()=>{
 window.removeEventListener('keydown',hotkey)
 window.removeEventListener('beforeunload',beforeUnload)
 dialog.value?.close()
 removeGuard()
 removeAfter()
})
defineExpose({open})
</script>
<template>
 <dialog ref="dialog" class="capture-dialog" :aria-label="tr('快速建单','Quick draft')" @cancel.prevent="cancel">
   <div class="personal-plan"><QuickDraft v-if="visible" ref="draft" @close="close"/></div>
 </dialog>
</template>
<style src="../personal.css"></style>
<style scoped>
.capture-dialog{box-sizing:border-box;width:min(620px,calc(100vw - 24px));max-width:100%;max-height:calc(100dvh - 36px);margin:auto;padding:20px 24px;border:1px solid #d4dfd9;border-radius:8px;background:white;color:var(--ink);overflow:auto;overscroll-behavior:contain;scrollbar-gutter:stable;font-size:14px;line-height:1.6}
.capture-dialog::backdrop{background:rgba(24,33,30,.24)}
.capture-dialog :deep(.paper){margin:0;padding:0;border:0}
.capture-dialog :deep(.paper > .bar:first-child){position:sticky;top:-20px;z-index:1;background:white;padding:8px 0;border-bottom:1px solid var(--line)}
.capture-dialog :deep(:is(input,select,textarea,button)){scroll-margin-top:65px}
.capture-dialog :deep(.paper .bar:first-child h3){font-size:16px;flex-basis:130px}
@media (max-width:480px){.capture-dialog{padding:12px}.capture-dialog :deep(.paper > .bar:first-child){top:-12px}}
</style>
