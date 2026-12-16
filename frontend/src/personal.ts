import {locale} from './i18n'
import type {Row} from './domain'

export const tr=(zh:string,en:string)=>locale.value==='en-US'?en:zh
export function entryState(purpose:string,count:number,projects:number,viewer:boolean) {
  if(viewer)return 'readOnly'
  if(!projects)return 'noProject'
  return purpose || (count?'existing':'new')
}

export function draftPreset(purpose:string|undefined,types:Row[]){
  const kind=purpose==='development'?'development':purpose==='delivery'?'ticket':''
  return types.some(t=>t.id===kind)?kind:''
}

export function projectMatch(projects:Row[],text:string,fallback='') {
  const normalized=text.toLowerCase()
  const matches=projects.filter(p=>p.name && normalized.includes(p.name.toLowerCase()))
  return matches.length===1 ? matches[0].id : matches.length ? '' : fallback
}

export function shiftDay(day:string,delta:number) {
  const d=new Date(day+'T00:00:00Z')
  d.setUTCDate(d.getUTCDate()+delta)
  return d.toISOString().slice(0,10)
}

export function moveFocus(ids:string[],id:string,index:number) {
  if(!ids.includes(id)||index<0||index>=ids.length)return ids
  const result=ids.filter(i=>i!==id)
  result.splice(index,0,id)
  return result
}

export function safeIntent(value:string,origin:string,expires=Infinity) {
  try {
    const url=new URL(value,origin)
    const id=url.searchParams.get('intent')||''
    if(url.origin===origin && url.pathname==='/automation' && /^[A-Za-z0-9_-]{1,160}$/.test(id) && expires>Date.now())
      return '/automation?intent='+id
  } catch { /* malformed link */ }
  return ''
}

export const draftKey='devflow.local-note.v1'
type StorageLike=Pick<Storage,'getItem'|'setItem'>
async function sessionKey(secret:string) {
  if(!secret)throw new Error(tr('请联网重新登录','Reconnect and sign in'))
  const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode('personal-note/'+secret))
  return crypto.subtle.importKey('raw',hash,'AES-GCM',false,['encrypt','decrypt'])
}
export async function saveLocal(storage:StorageLike,secret:string,value:string,isCurrent=()=>true) {
  const iv=crypto.getRandomValues(new Uint8Array(12))
  const bytes=await crypto.subtle.encrypt({name:'AES-GCM',iv},await sessionKey(secret),new TextEncoder().encode(value))
  if(!isCurrent())return
  storage.setItem(draftKey,JSON.stringify([[...iv],[...new Uint8Array(bytes)]]))
}
export async function restoreLocal(storage:StorageLike,secret:string) {
  try {
    const [iv,bytes]=JSON.parse(storage.getItem(draftKey)||'[]')
    if(!iv || !bytes)return ''
    const text=await crypto.subtle.decrypt({name:'AES-GCM',iv:new Uint8Array(iv)},await sessionKey(secret),new Uint8Array(bytes))
    return new TextDecoder().decode(text)
  } catch { return '' }
}

export function recognize(host:Row,lang:string,append:(value:string)=>void,fail:()=>void) {
  try {
    const Engine=host.SpeechRecognition||host.webkitSpeechRecognition
    if(!Engine){fail();return undefined}
    const mic=new Engine()
    if(!('processLocally' in mic)){fail();return undefined}
    mic.processLocally=true
    mic.lang=lang
    if(mic.processLocally!==true){fail();return undefined}
    let active=true
    mic.onresult=(e:Row)=>{if(active)append(e.results[0][0].transcript)}
    mic.onerror=()=>{if(active)fail();active=false}
    mic.onend=()=>{active=false}
    mic.start()
    return {abort(){if(active){active=false;mic.abort?.()}}}
  } catch { fail() }
}
