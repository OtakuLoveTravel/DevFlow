import {locale,t} from './i18n'
import {onScopeDispose, ref, shallowRef, watch} from 'vue'
import {api} from './api/client'
import type {Row} from './domain'

export const phaseNames:Record<string,string> = {
  get ready(){return t('待领取')}, get missing(){return t('待补充')}, get claimed(){return t('已领取')}, get running(){return t('执行中')},
  get blocked(){return t('受阻')}, get review(){return t('待验收')}, get peer(){return t('他人已领取')},
}

// 只解析平台生成的缺口。任务正文、退回原因和交付证据原样展示。
const scopeGapPrefix='单个凭证还需授权'
export const isScopeGap=(value:string)=>value.startsWith(scopeGapPrefix)
export function gapLabel(value:string) {
  if(locale.value==='en-US' && isScopeGap(value)){
    const permissions=value.slice(scopeGapPrefix.length).split('、').map(item=>t(item)).join(', ')
    return t('单个凭证还需授权{permissions}',{permissions})
  }
  return t(value)
}

export function clientSummary(tasks:Row[]) {
  const active = tasks.filter(t => Date.parse(t.lease_expires_at) > Date.now())
  const running = active.filter(t => t.phase === 'running').length
  const claimed = active.filter(t => t.phase === 'claimed').length
  return [running && t('{v0} 项执行中',{v0:running}), claimed && t('{v0} 项已领取',{v0:claimed})].filter(Boolean).join(' · ')
    || t('当前执行情况未知')
}

export function dispatchLabel(note:Row) {
  if (note.status === 'preview') {
    if (note.error?.includes('未配置')) return t('未配置')
    if (note.error?.includes('未验证')) return t('未验证')
  }
  const names:Record<string,string> = {
    get preview(){return t('未投递')}, get pending(){return t('排队中')}, get sending(){return t('发送中')}, get retry(){return t('等待重试')},
    get failed(){return t('发送失败')}, get uncertain(){return t('待核对')}, get needs_attention(){return t('需处理')}, get sent(){return t('已发送')}, get blocked(){return t('待处理')},
  }
  return names[note.status] || t('状态未知')
}

export const clients = {codex:'Codex', claude:'Claude Code', codebuddy:'CodeBuddy Code CLI'} as const
export type Client = keyof typeof clients

export function subscriptionPrompt(url:string|null, client:Client='codex') {
  if (!url) return ''
  const setup = client==='codex'
    ? t('复用调度会话，按个人工作区自动匹配项目 ID。未导入的目录先打开并核对，再创建任务会话。退回后自动返工。')
    : t('使用独立目录 --home {v0}，核对 CLI 登录和权限，按 schedule.json 配置单个常驻监督进程。',{v0:'~/.'+client+'/skills'})
  return [
    t('请用 {client}（--client {id}）订阅 {url}。校验来源和安装包，按本人账号和凭证授权范围扫描，无需逐个绑定项目。使用独立的个人凭证文件，不要在对话中发送密钥。',{client:clients[client],id:client,url}),
    t('首次订阅直接启用，注册本机服务并核验首轮扫描。已有订阅用原目录和 --update 更新，保留启停状态。'),
    setup
  ].join('\n')
}

// 账号、任务版本或全局范围切换时作废上次响应，包括不支持取消请求的传输层。
export function useAutomationData<T>(path:()=>string, identity:()=>string|undefined) {
  const value = shallowRef<T|null>(null), loading = ref(false), error = ref('')
  let controller:AbortController|undefined
  async function load(keepVisible:boolean) {
    controller?.abort()
    const request = controller = new AbortController()
    const ready=!!identity()&&!!path()
    if (!keepVisible||!ready) value.value = null
    error.value = ''
    loading.value = ready&&value.value===null
    if (!ready) return
    try {
      const response = await api(path(), 'GET', undefined, {signal:request.signal})
      if (!request.signal.aborted) value.value = response
    } catch (e) {
      if (!request.signal.aborted) {value.value=null;error.value = (e as Error).message}
    } finally {
      if (!request.signal.aborted){loading.value=false;controller=undefined}
    }
  }
  const refresh=()=>load(false)
  const revalidate=()=>controller?undefined:load(true)
  watch([path, identity], refresh, {immediate:true})
  onScopeDispose(() => controller?.abort())
  return {value, loading, error, refresh, revalidate}
}
