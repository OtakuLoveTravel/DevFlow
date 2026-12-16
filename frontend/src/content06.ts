import {ref} from 'vue'
import {api} from './api/client'
import {locale} from './i18n'
import {newRequestId} from './browserCrypto'

export type Item = {id:string,name:string}
export type MaterialPolicy={revision:string|null;allow_sharing:boolean;retention_days:number|null}
export type MaterialBatch={id:string;at:string;own?:boolean;shared?:boolean}
export type Context = {
  project_id:string,actor_id:string,manager:boolean,teams:Item[],customers:Item[],members:Item[],
  recognition?:{audio?:boolean,screenshot?:boolean},
  material_policy?:MaterialPolicy,
  batches:MaterialBatch[]
}
export const tr = (zh:string,en:string) => locale.value==='en-US'?en:zh

// 网络中断后原样重试使用相同请求号，成功后再次操作是新请求。
export function useContent() {
  const busy = ref(false), error = ref('')
  let pending = '', key = ''
  async function run(job:()=>Promise<void>) {
    if (busy.value) return
    busy.value=true
    error.value=''
    try { await job() }
    catch (e) { error.value=(e as Error).message }
    finally { busy.value=false }
  }
  async function call(name:string,body:object,write=false) {
    const signature = name+JSON.stringify(body)
    if (write && signature!==pending) {
      key=newRequestId()
      pending=signature
    }
    const result=await api('/feature-06/'+name,'POST',write?{...body,request_id:key}:body)
    if(write) pending=''
    return result
  }
  return {run,call,busy,error}
}
