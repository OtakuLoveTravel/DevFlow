import {t, type Locale} from './i18n'

// UA 只选择布局。登录、任务操作和确认始终由服务端检查。
export const desktop = typeof navigator!=='undefined' && /\bDevFlowDesktop\/1\b/.test(navigator.userAgent)

type LocalePort={postMessage:(language:Locale)=>void}
export function syncDesktopLanguage(language:Locale){
 if(!desktop || typeof window==='undefined')return
 const host=window as Window & {webkit?:{messageHandlers?:{devFlowLocale?:LocalePort}},chrome?:{webview?:LocalePort}}
 const port=host.webkit?.messageHandlers?.devFlowLocale??host.chrome?.webview
 port?.postMessage(language)
}

// Navigation from outside Vue (native sidebar, window close) needs only a dirty bit.
// Never send user input, account information or executable commands to the host.
const unsaved=new Set<symbol>()
export const hasUnsavedDraft=()=>unsaved.size>0
export function syncDesktopDraft(editor:symbol,dirty:boolean){
 if(typeof window==='undefined')return
 const previous=unsaved.size>0
 if(dirty)unsaved.add(editor)
 else unsaved.delete(editor)
 if(!desktop||previous===(unsaved.size>0))return
 type DraftPort={postMessage:(value:'draft:edited'|'draft:clean')=>void}
 const host=window as Window & {webkit?:{messageHandlers?:{devFlowDraft?:DraftPort}},chrome?:{webview?:DraftPort}}
 const port=host.webkit?.messageHandlers?.devFlowDraft??host.chrome?.webview
 port?.postMessage(unsaved.size?'draft:edited':'draft:clean')
}

export function relayReviewEndpoint(id:string){
 return /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(id)?'/workbench/relays/'+id+'/review':''
}

export const activeRelayStates=['authorized','running','frozen','ready','launching']
// A relay can hold a lease before the first report, or after its last signal went stale.
export function relayPhase(row:Record<string,any>,now=Date.now()){
 if(row.state!=='running')return row.state
 if(Date.parse(row.lease_expires_at)<=now||Date.parse(row.expires_at)<=now)return 'expired'
 if(Date.parse(row.signal_valid_until)<=now)return 'unknown'
 return row.execution_phase||'unknown'
}
export function relayNext(state:string,status?:string){
 if(state==='submitted'){
  if(status==='accepted')return t('已验收')
  if(status==='pending_review')return t('等待验收人核对交付')
  return t('接力已结束，请查看任务最新状态')
 }
 const next:Record<string,string>={
  authorized:t('等待发起会话领取'),claimed:t('等待执行会话上报进度'),running:t('已收到本次执行的进展。'),frozen:t('等待原会话停止并同步'),
  ready:t('等待原会话启动接力'),launching:t('等待后继会话核对并领取'),
 }
 if(['unknown','waiting','stopping','starting','stopped','failed','succeeded'].includes(state))return t('请在执行进度中核对最近一步。')
 return Object.hasOwn(next,state)?next[state]:t('本次接力已结束')
}

export function relayPrompt(number:string){
 if(!/^[A-Za-z0-9_-]{1,100}$/.test(number))return ''
 return t('用 DevFlow 无人值守接力处理任务 {number}。先核对本机项目、分支和工作区，发起一次授权。确认后自动领取、执行，在交接点新建一个同项目的 Codex 会话接力，复核后送验。不要推送、部署或自动验收。',{number})
}

export function relayLabel(state:string,status?:string){
 if(state==='pending')return t('等你确认')
 if(state==='submitted'&&status==='accepted')return t('已验收')
 if(state==='submitted'&&status==='pending_review')return t('待验收')
 const states:Record<string,string>={
  authorized:t('等待自动领取'),claimed:t('已领取'),running:t('执行中'),unknown:t('信号未知'),waiting:t('等待中'),
  stopped:t('已停止'),starting:t('会话启动中'),stopping:t('会话停止中'),succeeded:t('本步已完成'),failed:t('本步失败'),frozen:t('等待停机'),ready:t('等待接力'),
  launching:t('等待后继会话领取'),submitted:t('已送验'),released:t('已释放'),expired:t('已过期'),
  stale:t('任务已变更'),revoked:t('已撤销')
 }
 return Object.hasOwn(states,state)?states[state]:t('状态未知')
}
