import {ref} from 'vue'
import {api,download} from '../api/client'
import {newRequestId,sha256Hex} from '../browserCrypto'
import {broadcastChange} from '../workspaceBoundary'
import {tr} from '../personal'
import type {Goal,Evidence} from './desk'
import type {SpecialCheck,SpecialReview} from './plan'

export type Output={id:string;filename:string;sha256:string;kind:string;attempt_id:string}
export type Verdict={passed:boolean;evidence:string}
export type Result={special_review?:SpecialReview[];summary?:string;version_from?:string;version_to?:string;verdicts?:Record<string,Verdict>}
export type Attempt={id:string;plan_id:string;generation:number;state:string;mode:string;input_digest:string;result:Result;opinion:string;files:Output[]}
export type Step={id:string;state:string;actions:string[];attempt:Attempt|null;history:Attempt[];enabled:boolean;waiting_for:string[];
 missing_inputs:boolean;required_files:string[]}
export type Manifest={special_checks?:SpecialCheck[];special_review?:SpecialReview[];files:Output[];materials:Evidence[];criteria:Record<string,Verdict>;versions:Result;review_disclosure:string}
export type Execution={state:string;steps:Step[];manifest:Manifest|null}
export type Submission={
 delivery_id:string;delivery_version:number;round:number;fingerprint:string;summary:string
 criteria_map:Record<string,string>;opinion:string|null;criteria:string[]|null;decision:'accept'|'reject'|null
 manifest:Manifest;plan_version:number;changed_files:string[];origin:string;created_at:string
 evidence_index?:Record<string,{steps:string[];kinds:string[];sources:boolean}>
 authorization_version?:number;unperformed?:string[]
}
export type Business={goals:number;accepted:number;deliveries:number;items:{goal_id:string;title:string;round:number}[]}
export function phase(v:string){
 return ({planned:tr('计划已保存','Plan saved'),published:tr('待开工','Ready to start'),working:tr('办理中','In progress'),
  ready_to_submit:tr('已生成清单','Manifest ready'),ready:tr('可办理','Ready'),waiting:tr('等待条件','Waiting'),
  invalid:tr('输入已变化','Inputs changed'),reported:tr('待核验','Check result'),passed:tr('核验通过','Verified'),
  running:tr('办理中','Running'),returned:tr('已退回','Returned'),failed:tr('失败','Failed'),paused:tr('暂停','Paused'),
  accepted:tr('已验收','Accepted'),pending_review:tr('待验收','In review'),cancelled:tr('已终止','Cancelled')
 } as Record<string,string>)[v]||v
}
export function useOperation(props:{goal:Goal;locked:boolean},refresh:()=>void){
 const writing=ref(false),problem=ref('')
 let last={key:'',id:''}
 const path=()=>'/opc/goals/'+props.goal.id+'/'
 async function write(suffix:string,body:Record<string,unknown>,file?:File){
  if(writing.value||props.locked)return false
  writing.value=true;problem.value=''
  try{
   const g=props.goal
   const fields={expected_version:g.version,task_version:g.task.version,plan_version:g.plan?.version,...body}
   const key=JSON.stringify([g.id,suffix,fields,file&&file.name,file&&await sha256Hex(await file.arrayBuffer())])
   if(g!==props.goal||props.locked)return false
   if(last.key!==key)last={key,id:newRequestId()}
   const payload={...fields,request_id:last.id}
   if(file){
    const form=new FormData()
    form.append('meta',JSON.stringify(payload));form.append('file',file)
    await api(path()+suffix,'POST',form)
   }else await api(path()+suffix,'POST',payload)
   refresh()
   broadcastChange('personal')
   return true
  }catch(e){if((e as Error).name!=='AbortError')problem.value=(e as Error).message;return false}
  finally{writing.value=false}
 }
 async function getFile(file:Output){
  try{await download(path()+'files/'+file.id,file.filename)}
  catch(e){problem.value=(e as Error).message}
 }
 return {write,getFile,writing,problem}
}
