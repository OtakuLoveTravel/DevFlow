import {locale,t} from './i18n'
import {onScopeDispose, ref, shallowRef, watch} from 'vue'
import {api} from './api/client'
import type {Row} from './domain'

export const phaseNames:Record<string,string> = {
  get ready(){return t('可执行')}, get missing(){return t('缺条件')}, get claimed(){return t('已领取')}, get running(){return t('执行中')},
  get blocked(){return t('受阻')}, get review(){return t('待验收')}, get peer(){return t('他人已领取')},
}

// 只解析平台生成的缺口。任务正文、退回原因和交付证据原样展示。
export function gapLabel(value:string) {
  const prefix='单个凭证还需授权'
  if(locale.value==='en-US' && value.startsWith(prefix)){
    const permissions=value.slice(prefix.length).split('、').map(item=>t(item)).join(', ')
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

export const clients = {codex:'Codex', claude:'Claude Code', codebuddy:'CodeBuddy'} as const
export type Client = keyof typeof clients

export function subscriptionPrompt(url:string|null, client:Client='codex') {
  if (!url) return ''
  const setup = client==='codex'
    ? t('绑定 Codex 项目 ID，复用一个不归属项目的调度会话。请引导我在固定调度会话中单独授权验收退回后向原开发会话发送返工要求。')
    : t('使用独立目录 --home {v0}，核对 CLI 登录和权限，按 schedule.json 配置单个常驻监督进程。',{v0:'~/.'+client+'/skills'})
  return t('请订阅 {v0}，校验来源和安装包，使用本人账号和安全文件中的个人 Key 接入。核对授权项目和本机目录，已有订阅请更新并保留启停状态。首次订阅直接启用，自动注册本机服务，执行并核验首轮扫描。',{v0:url}) + ' ' + clients[client] + ' (--client ' + client + ') · ' + setup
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
