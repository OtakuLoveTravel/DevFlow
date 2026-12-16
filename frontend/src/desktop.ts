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

export function desktopConfirmation(input:string,origin:string){
 const raw=input.trim()
 if(!raw.startsWith(origin+'/automation?')||raw.length>origin.length+96)return
 const value=raw.slice(origin.length)
 if(/^\/automation\?(?:intent=[a-f0-9]{64}|device=[A-Za-z0-9_-]{32})$/.test(value))return value
}

export const activeRelayStates=['authorized','running','frozen','ready','launching']
export function relayNext(state:string,status?:string){
 if(state==='submitted'){
  if(status==='accepted')return t('已验收')
  if(status==='pending_review')return t('等待验收人核对交付')
  return t('接力已结束，请查看任务最新状态')
 }
 const next:Record<string,string>={
  authorized:t('等待发起会话领取'),running:t('等待执行会话上报进度'),frozen:t('等待原会话停止并同步'),
  ready:t('等待原会话启动接力'),launching:t('等待后继会话核对并领取'),
 }
 return Object.hasOwn(next,state)?next[state]:t('本次接力已结束')
}

export function relayPrompt(number:string){
 if(!/^[A-Za-z0-9_-]{1,100}$/.test(number))return ''
 return t('用 DevFlow 无人值守接力处理任务 {number}。先核对本机项目、分支和工作区，发起一次授权。确认后自动领取、执行，在交接点新建一个同项目的 Codex 会话接力，复核后送验。不要推送、部署或自动验收。',{number})
}

export function relayLabel(state:string){
 const states:Record<string,string>={
  authorized:t('等待自动领取'),running:t('执行中'),frozen:t('等待停机'),ready:t('等待接力'),
  launching:t('等待后继会话领取'),submitted:t('已送验'),released:t('已释放'),expired:t('已过期'),
  stale:t('任务已变更'),revoked:t('已撤销')
 }
 return Object.hasOwn(states,state)?states[state]:t('状态未知')
}
