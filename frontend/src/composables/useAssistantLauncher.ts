import {ref,watch,nextTick} from 'vue'
import type {Row} from '../domain'
export function useAssistantLauncher(user:()=>Row|null,path:()=>string,replace:(path:string)=>unknown){
 const assistantOpen=ref(false),assistantVisited=ref(false)
 function openAssistant(){if(!user()||user()?.must_change_password||user()?.role==='viewer')return;assistantVisited.value=true;assistantOpen.value=true}
 function closeAssistant(){assistantOpen.value=false}
 watch(()=>user()?.id,()=>{assistantOpen.value=false;assistantVisited.value=false})
 watch([path,()=>user()?.id,()=>user()?.must_change_password],async()=>{if(path()==='/assistant'&&user()&&!user()?.must_change_password){await nextTick();if(path()!=='/assistant'||!user()||user()?.must_change_password)return;openAssistant();replace('/')}},{immediate:true})
 return {assistantOpen,assistantVisited,openAssistant,closeAssistant}
}
