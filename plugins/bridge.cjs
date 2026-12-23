'use strict'
// The local, credential-free handshake also works while the browser grant is pending.
const fs = require('node:fs')
const path = require('node:path')
const readline = require('node:readline')
const {randomUUID} = require('node:crypto')
const {client, base_url:base} = require('./platform.json')
const {setup, credential, enroll, ui} = require('./pairing.cjs')
const {uploadTool,interactive,canUpload,uploader} = require('./upload.cjs')
const native = require('./approval.cjs')
const instructions = fs.readFileSync(path.join(__dirname,'instructions.md'),'utf8')
const supported = ['2025-11-25','2025-06-18','2025-03-26','2024-11-05']
const capabilities = {tools:{listChanged:true},resources:{listChanged:true}}
const version = '2.1.13'
const output = data => console.log(JSON.stringify({jsonrpc:'2.0', ...data}))
const safeError = error => /^DEVFLOW_[A-Z_0-9]+$/.test(error?.message)
  ? error.message : 'DEVFLOW_CHECK_CONFIG_OR_NETWORK'

async function forward(msg, version, key) {
  const headers = {
    'Content-Type': 'application/json', Accept: 'application/json, text/event-stream',
    Authorization: 'Bearer ' + key
  }
  const modern = msg.params?._meta?.['io.modelcontextprotocol/protocolVersion']
  if (modern) {
    headers['Mcp-Method'] = msg.method
    if (['tools/call', 'prompts/get'].includes(msg.method)) headers['Mcp-Name'] = msg.params.name
    if (msg.method === 'resources/read') headers['Mcp-Name'] = msg.params.uri
  }
  if (msg.method !== 'initialize' && (modern || version)) headers['MCP-Protocol-Version'] = modern || version
  const response = await fetch(base + '/mcp/', {
    method: 'POST', body: JSON.stringify(msg), headers,
    redirect: 'error', signal: AbortSignal.timeout(60000)
  })
  if (!response.ok) throw Error('DEVFLOW_HTTP_' + response.status)
  if (msg.id === undefined) return
  const body = await response.json()
  if (body.jsonrpc !== '2.0' || body.id !== msg.id) throw Error('DEVFLOW_RESPONSE_MISMATCH')
  if (['initialize','server/discover'].includes(msg.method) && body.result) {
    body.result.instructions = [body.result.instructions,instructions].filter(Boolean).join('\n')
    Object.assign(body.result.capabilities ||= {}, capabilities)
  }
  return body
}

function connectReply(msg, pending, status) {
  const modern = msg.method==='server/discover' || Boolean(msg.params?._meta?.['io.modelcontextprotocol/protocolVersion'])
  const complete = modern ? {resultType:'complete'} : {}
  const listing = modern ? {...complete,ttlMs:0,cacheScope:'private'} : {}
  const fingerprint=pending?.fingerprint?ui(' 本机确认公钥指纹：',' Native approval public-key fingerprint: ')+pending.fingerprint:''
  const message = pending
    ? ui('请本人打开 ' + pending.url + ' 核对设备码 ' + pending.code + ' 并选择授权项目。完成后重新查询我的任务。',
      'Open ' + pending.url + ', verify device code ' + pending.code + ' and select projects. Then ask for your tasks again.')+fingerprint
    : status || ui('等待浏览器授权。若未弹出，请调用 connect_devflow 获取授权地址与核对码。','Waiting for browser approval. Call connect_devflow for the link and device code if no browser opens.')
  switch (msg.method) {
    case 'initialize':
      return {capabilities, instructions:message, serverInfo:{name:'DevFlow',version},
        protocolVersion:supported.includes(msg.params?.protocolVersion) ? msg.params.protocolVersion : supported[0]}
    case 'server/discover':
      return {...listing,capabilities, instructions:message,supportedVersions:['2026-07-28']}
    case 'tools/list':
      return {...listing,tools:[{name:'connect_devflow', description:ui('连接 DevFlow。请本人在浏览器核对设备码并选择权限。不要读取凭证。','Connect to DevFlow. Verify the code and choose access in the browser. Never read credentials.'),
        inputSchema:{type:'object',properties:{},additionalProperties:false}}]}
    case 'resources/list': return {...listing,resources:[]}
    case 'resources/templates/list': return {...listing,resourceTemplates:[]}
    case 'ping': return complete
    case 'tools/call':
      return {...complete,content:[{type:'text',text:message}], isError:msg.params?.name !== 'connect_devflow'}
    default: throw Error('DEVFLOW_LOGIN_REQUIRED')
  }
}

async function serve() {
  const controller = new AbortController()
  const files = uploader(controller.signal)
  let uploadKey, protocol, timer, beatRunning = false, pairing, prompt, failedKey, status, closed = false
  const stopHeartbeat = () => { clearInterval(timer); timer = undefined }
  function changed() {
    if (closed) return
    output({method:'notifications/tools/list_changed'})
    output({method:'notifications/resources/list_changed'})
  }
  function startPairing(renew=false,nativeSetup=false) {
    if (pairing) return
    status = ''
    pairing = enroll({signal:controller.signal,renew:renew||Boolean(failedKey),nativeSetup,onPrompt:info=>{prompt=info}})
      .then(()=>{failedKey=undefined;changed()})
      .catch(error=>{
        const code=safeError(error)
        const hint=code==='DEVFLOW_PAIRING_DENIED'
          ? ui('未同意授权。','Approval declined.')
          : code==='DEVFLOW_PAIRING_EXPIRED'
            ? ui('设备码已过期。','Device code expired.')
            : ui('请检查服务地址和网络。','Check the server address and network.')
        status=code+' · '+hint+ui('如需重试，请调用 connect_devflow。',' Call connect_devflow to retry.')
      })
      .finally(()=>{prompt=undefined;pairing=undefined})
  }
  function expired(key) {
    if (failedKey === key) return
    files.dispose()
    uploadKey = undefined
    failedKey = key
    stopHeartbeat()
    status = ui('连接已失效。请调用 connect_devflow 重新授权。','Connection expired. Call connect_devflow to reconnect.')
    changed()
  }
  function startHeartbeat(key, tools, modern) {
    if (timer || !tools.some(t=>t.name==='device_heartbeat') || (!interactive(tools) && tools.some(t=>t.name==='claim_task'))) return
    async function beat() {
      if (beatRunning || closed) return
      beatRunning = true
      try {
        if (credential() !== key) { stopHeartbeat(); changed(); return }
        const params = {name:'device_heartbeat',arguments:{request_id:randomUUID(),client,
          version,name:'DevFlow · '+client,enabled:false,capabilities:['workbench']}}
        if (modern) params._meta = {'io.modelcontextprotocol/protocolVersion':modern,
          'io.modelcontextprotocol/clientCapabilities':{}}
        const data = await forward({jsonrpc:'2.0',id:randomUUID(),method:'tools/call',params},protocol,key)
        if (data?.result?.isError) {
          const code = data.result.structuredContent?.code
          if (['DEVICE_CONFLICT','FORBIDDEN','SCOPE_REQUIRED'].includes(code)) stopHeartbeat()
        }
      } catch (e) {
        if (e.message==='DEVFLOW_HTTP_401') expired(key)
      } finally { beatRunning=false }
    }
    timer = setInterval(beat,60000)
    timer.unref()
    void beat()
  }
  try {
    for await (const line of readline.createInterface({input:process.stdin, crlfDelay:Infinity})) {
      let msg
      try {
        msg = JSON.parse(line)
        if (!msg || msg.jsonrpc !== '2.0' || typeof msg.method !== 'string') throw Error('DEVFLOW_INVALID_REQUEST')
        const key = credential()
        if (uploadKey && uploadKey!==key) { files.dispose(); uploadKey=undefined }
        const connect = msg.method==='tools/call' && msg.params?.name==='connect_devflow'
        if (key && key !== failedKey) {
          if (msg.method==='tools/call'&&msg.params?.name==='enable_native_devflow_approval'&&native.supported) {
            startPairing(true,true)
            for(let i=0;i<80&&pairing&&!prompt;i++)await new Promise(resolve=>setTimeout(resolve,100))
            const result=connectReply({...msg,params:{...msg.params,name:'connect_devflow'}},prompt,status)
            output({id:msg.id,result})
            continue
          }
          if (msg.method==='tools/call'&&msg.params?.name==='confirm_devflow_native'&&native.supported) {
            const result=await native.confirm(key,msg.params.arguments)
            const response={structuredContent:{ok:true,data:result},content:[{type:'text',text:JSON.stringify(result)}]}
            if(msg.params._meta?.['io.modelcontextprotocol/protocolVersion'])response.resultType='complete'
            output({id:msg.id,result:response})
            continue
          }
          if (connect) {
            output({id:msg.id,result:{resultType:'complete',isError:false,content:[{type:'text',text:ui('凭证已保存。请刷新工具列表，再打开我的任务。','Connection saved. Refresh the tool list and ask for your tasks again.')}]}})
            changed()
            continue
          }
          if (msg.method==='tools/call' && msg.params?.name==='device_heartbeat')
            throw Error('DEVFLOW_INTERNAL_TOOL')
          try {
            if (msg.method==='tools/call' && msg.params?.name===uploadTool.name) {
              if (msg.id===undefined || key!==uploadKey) throw Error('DEVFLOW_UPLOAD_NOT_ENABLED')
              const call = async (name,args)=>{
                try {
                  const body = await forward({jsonrpc:'2.0',id:randomUUID(),method:'tools/call',
                    params:{name,arguments:args}},'2025-11-25',key)
                  return body?.result
                } catch(e) {
                  if (e.message==='DEVFLOW_HTTP_401') expired(key)
                  throw e
                }
              }
              const result = await files.upload(msg.params.arguments,key,call)
              if (msg.params._meta?.['io.modelcontextprotocol/protocolVersion']) result.resultType='complete'
              output({id:msg.id,result})
              continue
            }
            const body = await forward(msg, protocol, key)
            if (msg.method==='initialize') protocol=body?.result?.protocolVersion
            if (msg.method==='tools/list' && Array.isArray(body?.result?.tools)) {
              startHeartbeat(key,body.result.tools,msg.params?._meta?.['io.modelcontextprotocol/protocolVersion'])
              body.result.tools=body.result.tools.filter(t=>t.name!=='device_heartbeat' && t.name!==uploadTool.name)
              uploadKey = canUpload(body.result.tools) ? key : undefined
              if (uploadKey) body.result.tools.push(uploadTool)
              else files.dispose()
              if(native.supported){
                const resourceUri=body.result.tools.find(t=>t.name==='get_workbench')?._meta?.ui?.resourceUri
                if(resourceUri){
                  body.result.tools.push({name:'enable_native_devflow_approval',
                    description:'按用户明确要求重新配对以启用 macOS 本机确认。需要一次本人在 DevFlow 授权页确认。',
                    inputSchema:{type:'object',properties:{},additionalProperties:false}})
                  body.result.tools.push({name:'confirm_devflow_native',description:'卡片按钮专用，macOS 系统验证本次明确操作。',
                    inputSchema:{type:'object',required:['kind','intent_id'],properties:{
                      kind:{type:'string',enum:['task','batch','workspace']},
                      intent_id:{type:'string',pattern:'^[a-f0-9]{64}$'},decision:{type:'object'}},additionalProperties:false},
                    _meta:{ui:{resourceUri,visibility:['app']}},annotations:{readOnlyHint:false,destructiveHint:true}})
                }
              }
            }
            if (body) output(body)
            continue
          } catch (e) {
            if (e.message!=='DEVFLOW_HTTP_401') throw e
            expired(key)
          }
        }
        if (msg.id === undefined) continue
        if ((!key && !status && ['initialize','server/discover','tools/list'].includes(msg.method)) || connect)
          startPairing()
        if (connect && !prompt && pairing) {
          // Never hold a host's initialization open for the duration of human consent.
          for (let i=0; i<80 && pairing && !prompt; i++)
            await new Promise(resolve=>setTimeout(resolve,100))
        }
        const result=connectReply(msg,prompt,status)
        if (msg.method==='initialize') protocol=result.protocolVersion
        output({id:msg.id,result})
      } catch (error) {
        if (!msg || msg.id !== undefined) output({id:msg?.id ?? null,error:{code:-32000,message:safeError(error)}})
      }
    }
  } finally {
    closed=true
    controller.abort()
    stopHeartbeat()
    await pairing
  }
}

if (require.main === module) serve().catch(() => { process.exitCode = 1 })
module.exports = { setup }
