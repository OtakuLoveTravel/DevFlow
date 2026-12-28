import {locale} from './i18n'
import type {Row} from './domain'

export const tr=(zh:string,en:string)=>locale.value==='en-US'?en:zh

export function personalSetup(user:Row|null,projects:Row[]){
  if(!user||user.agent_id||user.delegated_by||user.role==='viewer')return 'readonly'
  if(!projects.length)return 'project'
  const active=projects.filter(p=>!p.status||p.status==='active')
  if(!active.length)return 'paused'
  if(!active.some(p=>p.team_ids?.length))return 'team'
  return 'ready'
}
export function draftPreset(purpose:string|undefined,types:Row[]){
  const kind=purpose==='development'?'development':purpose==='delivery'?'ticket':''
  return types.some(t=>t.id===kind)?kind:''
}

// 仅识别本人明确的单条补录指令。已有单、提问或计划仍留在原来的对话中。
export function completionIntent(input:string):string|undefined {
  const text=input.trim().replace(/[。！!]$/u,'')
  if(text.length>360)return
  if(/[\r\n?？]|如何|什么|哪些|怎么|吗|(?:未|没有|还没)(?:完成|做完)|明天|后天|下周|下月|计划要|提醒我|\bTC-[0-9a-z]+\b/iu.test(text))return
  // 同一条要求里既要有补录动作，也要明确说明已完成，不把普通任务交给快捷办理。
  const before=/^(?:请)?(?:帮我)?补(?:录(?:一下)?(?:任务)?|(?:一?个)?任务|一?个(?=已(?:经)?(?:完成|做完)的任务))[，,：:\s]*(.*)$/u.exec(text)
  const after=/^(.+?)[，,：:\s]+(?:请)?(?:帮我)?补(?:录(?:一下)?(?:任务)?|(?:一?个)?任务)$/u.exec(text)
  const content=before?.[1]??after?.[1]
  if(!content)return
  const first=/^(?:我)?(今天|昨天|前天|\d{4}-\d{2}-\d{2})?[，,：:\s]*(?:我)?(?:已(?:经)?(?:完成|做完)了?|(?:完成|做完)了)(?:的任务)?[，,：:\s]*(.*)$/u.exec(content)
  if(first)return [first[1],first[2]?.trim()].filter(Boolean).join(' ')
  const last=/^(.+?)[，,：:\s]+(今天|昨天|前天|\d{4}-\d{2}-\d{2})?(?:我)?(?:已(?:经)?(?:完成|做完)了?|(?:完成|做完)了)$/u.exec(content)
  if(last)return [last[2],last[1]?.trim()].filter(Boolean).join(' ')
}

export function projectMatch(projects:Row[],text:string,fallback='') {
  const normalized=text.toLowerCase()
  const matches=projects.filter(p=>p.name && normalized.includes(p.name.toLowerCase()))
  return matches.length===1 ? matches[0].id : matches.length ? '' : fallback
}

// 仅建议独立的末尾日期指令，避免把文件名、版本、客户原话中的日期当成排期。
export function todoDateSuggestion(input:string,today:string) {
  if(/[\r\n?？]/.test(input))return
  const match=/^(.+?)[，,\s]+(?:(?:@|due\s+|截止[：:\s]*)(\S+?)|(今天|明天|后天|\d{4}-\d{2}-\d{2})\s*截止)[。.]?$/iu.exec(input.trim())
  if(!match||/截止|(?:^|\s)(?:@|due\s)/iu.test(match[1]!))return
  const token=(match[2]||match[3])!.toLowerCase()
  const offset=[['今天','today'],['明天','tomorrow'],['后天']].findIndex(words=>words.includes(token))
  const day=offset>=0?shiftDay(today,offset):token
  if(!/^\d{4}-\d{2}-\d{2}$/.test(day)||day<today||!Number.isFinite(Date.parse(day))||
     new Date(day).toISOString().slice(0,10)!==day)return
  return {title:match[1]!.trim(),day}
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
