'use strict'
// Runs only in the UI extension host. No workspace APIs, local resources or command bridge.
const vscode = require('vscode')
const {randomBytes,randomUUID} = require('node:crypto')
const path = require('node:path')
const fs = require('node:fs')
const {base_url:base,paths} = require('./platform.json')
const {credential} = require('./pairing.cjs')
const {uploadTool,interactive,canUpload,uploader} = require('./upload.cjs')
const english = /^en(?:-|$)/i.test(vscode.env.language || '')
const ui = (zh,en) => english ? en : zh
const workTools = new Set(['get_task','update_progress','review_delivery','submit_result','renew_claim','release_claim'])
const template = fs.readFileSync(path.join(__dirname,'workbench.html'),'utf8')
const allowed = new Set(['get_workbench','get_task_form_options','list_projects','list_task_events',
  'create_task','draft_tasks','create_task_intent','list_devices','request_run','cancel_run',
  'get_today_plan','get_notifications','get_handoff','get_execution_status','extract_material',
  'get_daily_report','get_integration_capabilities'])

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

// The sidebar can browse the catalog and page through the signed-in user's tasks.
function ownTasks(args) {
  return args?.action==='tasks.list' && args.limit===10 && Number.isSafeInteger(args.offset) && args.offset>=0 &&
    Object.keys(args).length===4 && ['pending','completed'].includes(args.query?.mine_view) &&
    Object.keys(args.query).length===1
}

function page(tools,work,account) {
  const nonce = randomBytes(20).toString('hex')
  const policy = "default-src 'none'; script-src 'nonce-"+nonce+"'; style-src 'nonce-"+nonce+
    "'; base-uri 'none'; form-action 'none'; frame-src 'none'; connect-src 'none';"
  const config = {base,paths,work,sidebarTools:true,tools:[...tools],locale:english?'en-US':'zh-CN',
    create:tools.has('create_task')&&tools.has('get_task_form_options'),projects:tools.has('list_projects'),
    dispatch:tools.has('request_run') && tools.has('list_devices')}
  // The app expects an MCP Apps iframe. Replace only the transport with a private VS Code API.
  const card = account ? fs.readFileSync(path.join(__dirname,'platform.html'),'utf8') : template
  const source = card.replace('__DEVFLOW_HOST__', JSON.stringify(config).replaceAll('<','\\u003c'))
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
    ui('<h3>工作台尚未连接</h3><p>请在 CodeBuddy IDE 中刷新工具列表并询问“我的任务”。如提示连接，请调用 connect_devflow 核对设备码和项目。检查网络和读取权限后，点击侧栏顶部刷新。</p>',
       '<h3>Workbench unavailable</h3><p>Refresh tools in CodeBuddy IDE and ask for your tasks. If prompted, call connect_devflow and verify the device code and projects. Check your connection and read access, then refresh this sidebar.</p>')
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
      const account = !tools.has('get_workbench') && listed.tools.some(t=>t.name==='platform_catalog')
      if (account) {
        tools.clear()
        tools.add('platform_catalog')
        if (listed.tools.some(t=>t.name==='platform_query')) tools.add('platform_query')
      } else if (!tools.has('get_workbench')) throw Error('missing workbench permission')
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
            const result = account ? await call('platform_catalog',{}) : await call('get_workbench',{view:'execute',limit:20})
            return send({method:'ui/notifications/tool-result',params:result})
          }
          if (!Number.isSafeInteger(id) && typeof id!=='string') return
          if (method==='ui/initialize') {
            ready = false
            return send({id,result:{protocolVersion:'2026-01-26',
              hostInfo:{name:'DevFlow CodeBuddy',version:context.extension.packageJSON.version},
              hostCapabilities:{serverTools:{},openLinks:{}},hostContext:{displayMode:'inline',locale:english?'en-US':'zh-CN'}}})
          }
          if (method==='tools/call' && tools.has(params?.name)) {
            const args = params.arguments || {}
            if ((params.name==='platform_query' && !ownTasks(args)) ||
                (params.name==='create_task_intent' && args.action==='authorize_relay'))
              return send({id,error:{code:-32601,message:ui('此操作未开放。','This operation is unavailable.')}})
            if (typeof args!=='object' || Array.isArray(args) || JSON.stringify(args).length>262144)
              throw Error('invalid')
            const result = params.name===uploadTool.name ? await files.upload(args,key,call) : await call(params.name,args)
            return send({id,result})
          }
          if (method==='ui/open-link' && typeof params?.url==='string') {
            const url = params.url
            const support = base+'/api/v1/integrations/help?lang='
            const accountPage = account && url.startsWith(base+'/') &&
              (paths.includes(url.slice(base.length)) || /^\/tasks\/[A-Za-z0-9_-]{1,128}$/.test(url.slice(base.length)))
            if (accountPage || url===base+'/automation' || url===base+'/feature-01' ||
                ['zh-CN','en-US','zh-CN#feedback','en-US#feedback'].some(value=>url===support+value) ||
                (url.startsWith(base+'/office?task=') &&
                 /^[A-Za-z0-9_-]{1,128}$/.test(url.slice((base+'/office?task=').length))) ||
                (url.startsWith(base+'/automation?intent=') &&
                 /^[a-f0-9]{64}$/.test(url.slice((base+'/automation?intent=').length)))) {
              const ok = await vscode.env.openExternal(vscode.Uri.parse(url))
              return send({id,result:{isError:!ok}})
            }
          }
          send({id,error:{code:-32601,message:ui('此操作未开放。','This operation is unavailable.')}})
        } catch {
          if (method==='ui/notifications/initialized' && !signal.aborted) web.html=fallback()
          else send({id,error:{code:-32000,message:ui('请求失败，请核对连接和权限后刷新。','Request failed. Check connection and permissions, then refresh.')}})
        }
      })
      signal.addEventListener('abort',()=>handler.dispose(),{once:true})
      web.html = page(tools,work,account)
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
