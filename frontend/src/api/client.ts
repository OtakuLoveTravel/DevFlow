import {locale,t} from '../i18n'
import {requestBoundary} from '../workspaceBoundary'
let csrfToken = ''
export function setCsrfToken(value: string) { csrfToken = value || '' }
export class ApiError extends Error {
 constructor(public code: string, message: string, public status: number, public details?: unknown) { super(message); this.name = 'ApiError' }
}
export async function api(path: string, method = 'GET', body?: unknown, options: RequestInit = {}): Promise<any> {
 const headers = new Headers(options.headers)
 const current = requestBoundary(path,headers)
 headers.set('Accept-Language',locale.value)
 if (method !== 'GET' && csrfToken) headers.set('X-CSRF-Token',csrfToken)
 if (body !== undefined && !(body instanceof FormData)) headers.set('Content-Type','application/json')
 let response: Response
 try { response = await fetch(`/api/v1${path}`, {credentials:'include', ...options, method, headers, body:body === undefined ? undefined : body instanceof FormData ? body : JSON.stringify(body)}) }
 catch(error) { current();if ((error as Error).name === 'AbortError') throw error; throw new ApiError('NETWORK_ERROR',t('无法连接服务，请检查网络后重试'),0) }
 const content = await response.text()
 current()
 let data: any
 try { data = content ? JSON.parse(content) : null } catch { data = null }
 if (!response.ok) throw new ApiError(data?.code || `HTTP_${response.status}`, data?.message || data?.detail || t('请求失败（{status}），请稍后重试',{status:response.status}), response.status, data?.details)
 return data
}
export function query(values: Record<string, unknown>) {
 const params = new URLSearchParams()
 Object.entries(values).forEach(([key,value])=>{if(value!=='' && value!==undefined && value!==null && value!==false) params.set(key,String(value))})
 return params.toString() ? `?${params}` : ''
}
export async function download(path: string, fallback = t('任务中心导出')) {
 const headers=new Headers({'Accept-Language':locale.value})
 const current=requestBoundary(path,headers)
 const response = await fetch(`/api/v1${path}`,{credentials:'include',headers})
 current()
 if (!response.ok) { let err: any = {}; try {err=await response.json()} catch {} throw new ApiError(err.code||'EXPORT_FAILED',err.message||t('下载失败'),response.status) }
 const blob = await response.blob()
 current()
 const header = response.headers.get('Content-Disposition') || ''
 const filename = header.match(/filename\*=UTF-8''([^;]+)/i)?.[1] || header.match(/filename="?([^";]+)/i)?.[1]
 const url=URL.createObjectURL(blob), a=document.createElement('a')
 a.href=url; a.download=filename ? decodeURIComponent(filename) : fallback; a.click(); setTimeout(()=>URL.revokeObjectURL(url),1000)
}
export interface StreamEvent {event: string;data: any;id?: string}
export async function consumeSSE(response: Response, callback: (event: StreamEvent)=>void) {
 if (!response.ok || !response.body) throw new ApiError('STREAM_FAILED',t('无法读取生成结果'),response.status)
 const reader=response.body.getReader(), decoder=new TextDecoder()
 let pending=''
 const dispatch=(block:string)=>{
  let event='message', id: string|undefined, data:string[]=[]
  block.split('\n').forEach(line=>{if(line.startsWith('event:'))event=line.slice(6).trim();else if(line.startsWith('data:'))data.push(line.slice(5).trimStart());else if(line.startsWith('id:'))id=line.slice(3).trim()})
  if(!data.length)return
  const raw=data.join('\n');let value:any;try{value=JSON.parse(raw)}catch{value={text:raw}}
  callback({event,data:value,id})
 }
 while(true){const {value,done}=await reader.read();pending+=(done?decoder.decode():decoder.decode(value,{stream:true})).replace(/\r\n/g,'\n');let i:number;while((i=pending.indexOf('\n\n'))>=0){dispatch(pending.slice(0,i));pending=pending.slice(i+2)}if(done)break}
 if(pending.trim())dispatch(pending)
}
export async function stream(path: string, callback:(event:StreamEvent)=>void, signal?:AbortSignal) {
 const headers=new Headers({'Accept-Language':locale.value,Accept:'text/event-stream'})
 const current=requestBoundary(path,headers)
 return consumeSSE(await fetch(`/api/v1${path}`,{credentials:'include',signal,headers}),event=>{current();callback(event)})
}
