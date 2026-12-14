import {onScopeDispose, ref, shallowRef, watch} from 'vue'
import {api} from './api/client'
import type {Row} from './domain'

export const phaseNames:Record<string,string> = {
  ready:'可执行', missing:'缺条件', claimed:'已领取', running:'执行中',
  blocked:'受阻', review:'待验收', peer:'他人已领取',
}

export function clientSummary(tasks:Row[]) {
  const active = tasks.filter(t => Date.parse(t.lease_expires_at) > Date.now())
  const running = active.filter(t => t.phase === 'running').length
  const claimed = active.filter(t => t.phase === 'claimed').length
  return [running && `${running} 项执行中`, claimed && `${claimed} 项已领取`].filter(Boolean).join(' · ')
    || '当前执行情况未知'
}

export function dispatchLabel(note:Row) {
  if (note.status === 'preview') {
    if (note.error?.includes('未配置')) return '未配置'
    if (note.error?.includes('未验证')) return '未验证'
  }
  const names:Record<string,string> = {
    preview:'未投递', pending:'排队中', sending:'发送中', retry:'等待重试',
    failed:'发送失败', uncertain:'待核对', needs_attention:'需处理', sent:'已发送', blocked:'待处理',
  }
  return names[note.status] || '状态未知'
}

export function subscriptionPrompt(url:string|null) {
  if (!url) return ''
  return `请订阅 ${url}，校验来源和安装包，使用本人账号和安全文件中的个人 Key 接入。核对授权项目和本机目录，已有订阅请更新并保留启停状态。首次安装保持暂停，等我明确启用。`
}

// 账号、任务版本或全局范围切换时作废上次响应，包括不支持取消请求的传输层。
export function useAutomationData<T>(path:()=>string, identity:()=>string|undefined) {
  const value = shallowRef<T|null>(null), loading = ref(false), error = ref('')
  let controller:AbortController|undefined
  async function refresh() {
    controller?.abort()
    const request = controller = new AbortController()
    value.value = null
    error.value = ''
    loading.value = !!identity() && !!path()
    if (!loading.value) return
    try {
      const response = await api(path(), 'GET', undefined, {signal:request.signal})
      if (!request.signal.aborted) value.value = response
    } catch (e) {
      if (!request.signal.aborted) error.value = (e as Error).message
    } finally {
      if (!request.signal.aborted) loading.value = false
    }
  }
  watch([path, identity], refresh, {immediate:true})
  onScopeDispose(() => controller?.abort())
  return {value, loading, error, refresh}
}
