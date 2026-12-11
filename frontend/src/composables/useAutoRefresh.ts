import {onMounted,onUnmounted,ref} from 'vue'
export function useAutoRefresh(refresh:()=>Promise<unknown>){
 const autoRefresh=ref(true);let timer:ReturnType<typeof setInterval>|undefined,running=false,alive=false
 async function tick(){if(!alive||!autoRefresh.value||document.hidden||running)return;running=true;try{await refresh()}finally{running=false}}
 onMounted(()=>{alive=true;timer=setInterval(tick,30000)})
 onUnmounted(()=>{alive=false;if(timer)clearInterval(timer)})
 return {autoRefresh}
}
