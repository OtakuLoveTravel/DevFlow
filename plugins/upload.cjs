'use strict'
// Only bytes selected in the app cross this boundary. No path or URL arguments.
const {createHash} = require('node:crypto')
const {base_url:base} = require('./platform.json')
const {credential} = require('./pairing.cjs')
const LIMIT = 100 * 1024 * 1024
const CHUNK = 96 * 1024
const ID = {type:'string',pattern:'^[a-zA-Z0-9_-]{1,128}$'}
const fields = {
  request_id:ID, task_id:ID, lease_id:ID,
  filename:{type:'string',minLength:1,maxLength:255},
  size:{type:'integer',minimum:1,maximum:LIMIT},
  content_type:{type:'string',minLength:1,maxLength:255},
  offset:{type:'integer',minimum:0,maximum:LIMIT-1},
  data_base64:{type:'string',minLength:4,maxLength:CHUNK*4/3}, final:{type:'boolean'}
}
const uploadTool = {
  name:'upload_output',description:'仅工作台文件选择器使用。按顺序传送本人所选附件，每块最多 96 KiB，总计最多 100 MiB。',
  _meta:{ui:{visibility:['app']}},
  inputSchema:{type:'object',properties:fields,required:Object.keys(fields),additionalProperties:false}
}
const interactive = tools => tools.some(t=>t.name==='get_workbench' &&
  t._meta?.['devflow/workbenchMode']==='interactive')
const canUpload = tools => interactive(tools) &&
  ['get_task','prepare_upload','complete_upload'].every(name=>tools.some(t=>t.name===name))
const hash = value => createHash('sha256').update(value).digest('hex')
const validId = value => typeof value==='string' && new RegExp(ID.pattern).test(value)
function check(ok,code='INVALID_CHUNK') {
  if (!ok) throw Error(code)
}
function decode(args) {
  check(args && Object.keys(args).every(name=>Object.hasOwn(fields,name)))
  const {request_id,task_id,lease_id,filename,content_type,size,offset,data_base64,final} = args
  check([request_id,task_id,lease_id].every(validId))
  check(typeof filename==='string' && filename.length<=255 && filename.trim() &&
    filename!=='.' && filename!=='..' && !/[\\/:\x00-\x1f\x7f]/.test(filename))
  check(typeof content_type==='string' && content_type.length<=255 &&
    /^[a-z0-9!#$&^_.+-]+\/[a-z0-9!#$&^_.+-]+$/i.test(content_type))
  check(Number.isSafeInteger(size) && size>0 && size<=LIMIT &&
    Number.isSafeInteger(offset) && offset>=0 && offset<size)
  check(typeof data_base64==='string' && data_base64.length<=CHUNK*4/3)
  const bytes = Buffer.from(data_base64,'base64')
  check(bytes.length && bytes.toString('base64')===data_base64 &&
    offset+bytes.length<=size && final===(offset+bytes.length===size))
  return bytes
}

const errors = {
  INVALID_CHUNK:'请核对文件名、类型和大小，单个文件最大 100 MiB。',
  UPLOAD_BUSY:'请等待上一份附件传输完成。',
  UPLOAD_RESTART:'临时内容已失效，请从头重试。',
  LEASE_INVALID:'请确认当前账号仍持有此任务。',
  UPLOAD_FAILED:'上传失败，请核对网络、文件类型、配额和授权后重试。'
}
function reply(data,code) {
  const structuredContent = code ? {ok:false,code,message:errors[code]} : {ok:true,data}
  return {structuredContent,isError:Boolean(code),content:[{type:'text',text:JSON.stringify(structuredContent)}]}
}

// One in-memory upload per bridge / view. Never spool user data to disk.
// A retry may replay acknowledged bytes but cannot overwrite them.
function uploader(signal) {
  let state, timer, busy=false, completed
  function clear() {
    clearTimeout(timer)
    state?.buffer.fill(0)
    state=undefined
  }
  function dispose() { clear(); completed=undefined }
  signal.addEventListener('abort',dispose,{once:true})
  async function upload(args,key,call) {
    if (busy) return reply(null,'UPLOAD_BUSY')
    busy=true
    clearTimeout(timer)
    try {
      const current = () => check(!signal.aborted && key && key===credential(),'LEASE_INVALID')
      current()
      const owner = hash(key)
      if (state && state.owner!==owner) dispose()
      const bytes = decode(args)
      const {request_id,task_id,lease_id,filename,size,content_type,offset,final} = args
      const meta = {task_id,lease_id,filename,size,content_type}
      const identity = hash(JSON.stringify([owner,request_id,meta]))
      const end = offset+bytes.length
      const invoke = async(name,params)=>{
        current()
        const result = await call(name,params)
        current()
        check(!result?.isError && result?.structuredContent?.ok,
          name==='get_task' ? 'LEASE_INVALID' : 'UPLOAD_FAILED')
        return result.structuredContent.data
      }
      const validate = async()=>{
        const lease = (await invoke('get_task',{task_id})).execution_lease
        check(lease?.owned_by_me===true && lease.lease_id===lease_id,'LEASE_INVALID')
      }
      if (!state && final && completed?.identity===identity && completed.last===hash(bytes)) {
        await validate()
        return reply(completed.data)
      }
      if (state && identity!==state.identity) {
        check(state.request_id!==request_id)
        check(offset===0,'UPLOAD_RESTART')
        clear()
      }
      if (!state) {
        check(offset===0,'UPLOAD_RESTART')
        await validate()
        state={owner,request_id,identity,received:0,buffer:Buffer.alloc(size)}
      }
      const {buffer,received} = state
      if (offset===received) {
        bytes.copy(buffer,offset)
        state.received=end
      } else check(end<=received && buffer.subarray(offset,end).equals(bytes),'UPLOAD_RESTART')
      if (!final) return reply({received:end})
      // prepare_upload, PUT and complete_upload each revalidate the lease server-side.
      const prepare = await invoke('prepare_upload',{...meta,request_id:hash('prepare:'+request_id),sha256:hash(buffer)})
      const {upload_id,method,upload_url} = prepare
      const route = '/api/v1/agent/uploads/'+upload_id
      check(validId(upload_id) && method==='PUT' && upload_url===route,'UPLOAD_FAILED')
      const controller = new AbortController()
      const cancel = ()=>controller.abort()
      signal.addEventListener('abort',cancel,{once:true})
      const timeout = setTimeout(cancel,120000)
      try {
        // Stream slices to avoid a second full-size copy in fetch.
        async function* body() {
          for(let start=0;start<size;start+=CHUNK) yield buffer.subarray(start,start+CHUNK)
        }
        current()
        const response = await fetch(base+route,{method:'PUT',redirect:'error',signal:controller.signal,
          headers:{Authorization:'Bearer '+key,'Content-Type':'application/octet-stream','Content-Length':String(size)},
          body:body(),duplex:'half'})
        check(response.ok,'UPLOAD_FAILED')
        const result = await response.json()
        check(result.received===true && result.upload_id===upload_id,'UPLOAD_FAILED')
      } finally {
        clearTimeout(timeout)
        signal.removeEventListener('abort',cancel)
      }
      const result = await invoke('complete_upload',{upload_id,lease_id,request_id:hash('complete:'+request_id)})
      check(result.ready===true && validId(result.file_id) && result.upload_id===upload_id,'UPLOAD_FAILED')
      const data = {ready:true,file_id:result.file_id}
      completed={identity,last:hash(bytes),data}
      clear()
      return reply(data)
    } catch (error) {
      if (error.message==='LEASE_INVALID' || error.message==='DEVFLOW_HTTP_401') dispose()
      return reply(null,Object.hasOwn(errors,error.message) ? error.message : 'UPLOAD_FAILED')
    } finally {
      busy=false
      if (state || completed) timer=setTimeout(dispose,180000).unref()
    }
  }
  return {upload,dispose}
}
module.exports={uploadTool,interactive,canUpload,uploader}
