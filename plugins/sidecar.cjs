'use strict'
// Runs only in the UI extension host. No workspace APIs, local resources or command bridge.
const vscode = require('vscode')
const {randomBytes,randomUUID} = require('node:crypto')
const path = require('node:path')
const fs = require('node:fs')
const {base_url:base} = require('./platform.json')
const {credential} = require('./pairing.cjs')
const {uploadTool,interactive,canUpload,uploader} = require('./upload.cjs')
const workTools = new Set(['get_task','update_progress','review_delivery','submit_result','renew_claim','release_claim'])
const template = fs.readFileSync(path.join(__dirname,'workbench.html'),'utf8')
const allowed = new Set(['get_workbench','get_task_form_options','list_projects','list_task_events',
  'create_task','draft_tasks','create_task_intent','list_devices','request_run','cancel_run'])

async function rpc(method,params,signal,key) {
  if (signal.aborted || !key || key !== credential()) throw Error('unavailable')
  const id = randomUUID()
  const timeout = AbortSignal.timeout(25000)
  const response = await fetch(base+'/mcp/', {
    method:'POST',redirect:'error',signal:AbortSignal.any([signal,timeout]),
    headers:{'Content-Type':'application/json',Accept:'application/json, text/event-stream',
      'MCP-Protocol-Version':'2025-11-25',Authorization:'Bearer '+key},
    body:JSON.stringify({jsonrpc:'2.0',id,method,params})
  })
  if (!response.ok) throw Error('access')
  const body = await response.json()
  if (body.id!==id || body.jsonrpc!=='2.0' || !body.result || signal.aborted) throw Error('invalid')
  return body.result
}

function page(tools,work) {
  const nonce = randomBytes(20).toString('hex')
  const policy = "default-src 'none'; script-src 'nonce-"+nonce+"'; style-src 'nonce-"+nonce+
    "'; base-uri 'none'; form-action 'none'; frame-src 'none'; connect-src 'none';"
  const config = {base,work,create:tools.has('create_task'),projects:tools.has('list_projects'),
    dispatch:tools.has('request_run') && tools.has('list_devices')}
  // The app expects an MCP Apps iframe. Replace only the transport with a private VS Code API.
  const source = template.replace('__DEVFLOW_HOST__', JSON.stringify(config))
    .replace(/parent\.postMessage\(/g,'vscodeTransport.postMessage(')
    .replace('a.href=url', "a.setAttribute('role','link');a.tabIndex=0;a.onkeydown=e=>{if(e.key==='Enter')a.click()}")
    .replace(/(\w+)\.source\s*!==\s*parent/g, '($1.source!==null&&$1.source!==window)')
    .replace('<style>', '<style nonce="'+nonce+'">')
    .replace('<script>', '<script nonce="'+nonce+'">\n;(()=>{\nconst vscodeTransport=acquireVsCodeApi();\n')
    .replace('</script>','\n})();</script>')
  if (!source.includes('</script>') || !source.includes('acquireVsCodeApi()') ||
      !source.includes('<meta charset="utf-8">') || source.includes('parent.postMessage(')) return fallback()
  return source.replace(/<meta charset="utf-8"\s*\/?\s*>/i, m =>
    m+'<meta http-equiv="Content-Security-Policy" content="'+policy+'">')
}

function fallback() {
  return '<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'">'+
    '<h3>工作台尚未连接</h3><p>请先在本机完成 CodeBuddy IDE 插件授权，确认平台在线并允许读取工作台，再点击侧栏顶部的刷新按钮。</p>'
}

function activate(context) {
  let view, current
  async function reload() {
    current?.abort()
    if (!view) return
    current = new AbortController()
    const {signal} = current
    const web = view.webview
    web.options = {enableScripts:true,enableCommandUris:false,localResourceRoots:[]}
    try {
      const key = credential()
      const listed = await rpc('tools/list',{},signal,key)
      const work = interactive(listed.tools)
      const tools = new Set(listed.tools.map(t=>t.name).filter(n=>allowed.has(n) || (work && workTools.has(n))))
      const files = uploader(signal)
      if (canUpload(listed.tools)) tools.add(uploadTool.name)
      if (!tools.has('get_workbench')) throw Error('missing workbench permission')
      const call = (name,args)=>rpc('tools/call',{name,arguments:args},signal,key)
      let ready = false
      const handler = web.onDidReceiveMessage(async msg=>{
        if (signal.aborted || msg?.jsonrpc!=='2.0' || typeof msg.method!=='string') return
        const {id,method,params} = msg
        const send = packet => !signal.aborted && web.postMessage({jsonrpc:'2.0',...packet})
        try {
          if (method==='ui/notifications/initialized') {
            if (ready) return
            ready = true
            const result = await call('get_workbench',{view:'execute',limit:20})
            return send({method:'ui/notifications/tool-result',params:result})
          }
          if (!Number.isSafeInteger(id) && typeof id!=='string') return
          if (method==='ui/initialize') {
            ready = false
            return send({id,result:{protocolVersion:'2026-01-26',
              hostInfo:{name:'DevFlow CodeBuddy',version:context.extension.packageJSON.version},
              hostCapabilities:{serverTools:{},openLinks:{}},hostContext:{displayMode:'inline'}}})
          }
          if (method==='tools/call' && tools.has(params?.name)) {
            const args = params.arguments || {}
            if (typeof args!=='object' || Array.isArray(args) || JSON.stringify(args).length>262144)
              throw Error('invalid')
            const result = params.name===uploadTool.name ? await files.upload(args,key,call) : await call(params.name,args)
            return send({id,result})
          }
          if (method==='ui/open-link' && typeof params?.url==='string') {
            const url = params.url
            if (url===base+'/automation' ||
                (url.startsWith(base+'/office?task=') &&
                 /^[A-Za-z0-9_-]{1,128}$/.test(url.slice((base+'/office?task=').length))) ||
                (url.startsWith(base+'/automation?intent=') &&
                 /^[a-f0-9]{64}$/.test(url.slice((base+'/automation?intent=').length)))) {
              const ok = await vscode.env.openExternal(vscode.Uri.parse(url))
              return send({id,result:{isError:!ok}})
            }
          }
          send({id,error:{code:-32601,message:'此操作未开放。'}})
        } catch {
          if (method==='ui/notifications/initialized' && !signal.aborted) web.html=fallback()
          else send({id,error:{code:-32000,message:'请求失败，请核对连接和权限后刷新。'}})
        }
      })
      signal.addEventListener('abort',()=>handler.dispose(),{once:true})
      web.html = page(tools,work)
    } catch {
      if (!signal.aborted) web.html=fallback()
    }
  }
  context.subscriptions.push(vscode.window.registerWebviewViewProvider('devflow.tasks',{
    resolveWebviewView(next) {
      view=next
      next.onDidDispose(()=>{if (view===next) {current?.abort(); view=undefined}})
      return reload()
    }
  }),vscode.commands.registerCommand('devflow.refresh',reload),{dispose:()=>current?.abort()})
}
module.exports = {activate}
