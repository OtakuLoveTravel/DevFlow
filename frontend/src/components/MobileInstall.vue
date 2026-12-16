<script setup lang="ts">
import {onBeforeUnmount,shallowRef,ref} from 'vue'
import {t} from '../i18n'
type InstallEvent=Event&{prompt:()=>Promise<unknown>,userChoice?:Promise<{outcome:string}>}
const offered=shallowRef<InstallEvent>(),visible=ref(false),prompting=ref(false),failed=ref(false)
const ua=typeof navigator==='undefined'?'':navigator.userAgent||''
const apple=/iPhone|iPod/i.test(ua)
const phone=(apple&&/Safari/i.test(ua)||/Android.*Mobile/i.test(ua))&&
 !/DevFlowDesktop|; wv\)|MicroMessenger|FBAN|FBAV|Instagram/i.test(ua)
// 仅记录这个标签页收到的安装信号，不记录账号、站点地址或浏览器信息。
const installedKey='devflow.install-complete'
let installed=false
function hide(){
 installed=true
 try{window.sessionStorage.setItem(installedKey,'1')}catch{/* 存储不可用时只在当前页面生效 */}
 visible.value=false
 offered.value=undefined
}
function offer(event:Event){
 if(!visible.value||typeof (event as InstallEvent).prompt!=='function')return
 event.preventDefault()
 offered.value=event as InstallEvent
 failed.value=false
}
async function install(){
 const prompt=offered.value
 if(!prompt||!visible.value||prompting.value)return
 offered.value=undefined
 prompting.value=true
 try{
  await prompt.prompt()
  if((await prompt.userChoice)?.outcome==='accepted')hide()
 }catch{failed.value=true}
 finally{prompting.value=false}
}
if(phone&&typeof window!=='undefined'&&window.matchMedia){
 try{installed=window.sessionStorage.getItem(installedKey)==='1'}catch{/* 忽略不可用的会话存储 */}
 const small=window.matchMedia('(max-width: 735px)')
 const touch=window.matchMedia('(pointer: coarse)')
 const standalone=window.matchMedia('(display-mode: standalone)')
 function update(){
  visible.value=!installed&&small.matches&&touch.matches&&!standalone.matches&&
    !(navigator as Navigator&{standalone?:boolean}).standalone
 }
 update()
 const media=[small,touch,standalone]
 for(const query of media)query.addEventListener?.('change',update)
 window.addEventListener('beforeinstallprompt',offer)
 window.addEventListener('appinstalled',hide)
 onBeforeUnmount(()=>{
  for(const query of media)query.removeEventListener?.('change',update)
  window.removeEventListener('beforeinstallprompt',offer)
  window.removeEventListener('appinstalled',hide)
 })
}
</script>
<template>
 <div v-if="visible&&!prompting" class="mobile-install">
  <button type="button" v-if="offered" @click="install">{{t('将 DevFlow 添加到主屏幕')}}</button>
  <details v-else :open="failed">
   <summary>{{t('如何添加到主屏幕')}}</summary>
   <p>{{apple?t('在 Safari 中轻点「分享」，如有「添加到主屏幕」，请选择它。'):t('打开浏览器菜单，如有「添加到主屏幕」或「安装应用」，请选择其中一项。')}}</p>
  </details>
 </div>
</template>
<style scoped>
.mobile-install{flex:none;margin-top:8px;padding:4px 12px;border-top:1px solid var(--line,#dfe7e4);font-size:13px;line-height:1.55;overflow-wrap:anywhere}
button,summary{font:inherit;color:var(--accent,#166553);background:transparent;border:0;padding:11px 0;text-align:left;cursor:pointer}
p{color:#536c61;margin:0 0 6px}
</style>
