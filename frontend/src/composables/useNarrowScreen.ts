import {onMounted,onUnmounted,ref} from 'vue'

/** 与任务列表桌面表格和移动卡片的断点保持一致。 */
export function useNarrowScreen(){
 const media=typeof window==='undefined'?undefined:window.matchMedia?.('(max-width: 850px)')
 const narrow=ref(!!media?.matches)
 const sync=()=>{narrow.value=!!media?.matches}
 onMounted(()=>media?.addEventListener?.('change',sync))
 onUnmounted(()=>media?.removeEventListener?.('change',sync))
 return narrow
}
