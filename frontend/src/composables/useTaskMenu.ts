import {onUnmounted,ref} from 'vue'

/** 用鼠标打开菜单时，焦点可能仍在触发器。Esc 只收起最上层的菜单，保留详情。 */
export function useTaskMenu(){
 const menu=ref<{handleClose:()=>void}>()
 let listening=false
 function dismiss(event:KeyboardEvent){
  if(event.key!=='Escape'||event.isComposing)return
  event.stopPropagation()
  menu.value?.handleClose()
 }
 function visibility(open:boolean){
  if(open===listening)return
  listening=open
  if(open)document.addEventListener('keydown',dismiss,true)
  else document.removeEventListener('keydown',dismiss,true)
 }
 onUnmounted(()=>visibility(false))
 return {menu,visibility}
}
