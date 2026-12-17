'use strict'
const fs=require('node:fs')
const os=require('node:os')
const path=require('node:path')
const {createHash}=require('node:crypto')
const {spawn}=require('node:child_process')
const {base_url:base,client}=require('./platform.json')
function approvalOrigin(value){
  try{
    const u=new URL(value)
    if(u.username||u.password||u.pathname!=='/'||u.search||u.hash)return false
    if(u.protocol==='https:')return true
    if(u.protocol!=='http:')return false
    if(['localhost','[::1]'].includes(u.hostname))return true
    if(!/^(?:\d{1,3}\.){3}\d{1,3}$/.test(u.hostname))return false
    const [a,b]=u.hostname.split('.').map(Number)
    return a===10||a===127||(a===172&&b>=16&&b<=31)||(a===192&&b===168)
  }catch{return false}
}
const supported=client==='codex'&&process.platform==='darwin'&&approvalOrigin(base)
const helper=path.join(__dirname,'NativeApproval.swift')
const home=path.join(os.homedir(),'.devflow','plugins','native-approval')
const keyFile=path.join(home,createHash('sha256').update(base).digest('hex')+'.sealed')

function invoke(op,message,timeout){
  return new Promise((resolve,reject)=>{
    let out=''
    const env={PATH:'/usr/bin:/bin',HOME:os.homedir(),TMPDIR:os.tmpdir(),LANG:'en_US.UTF-8'}
    const child=spawn('/usr/bin/swift',[helper,op,keyFile,base],{env,stdio:['pipe','pipe','ignore']})
    const fail=()=>reject(Error('DEVFLOW_NATIVE_CONFIRMATION_UNAVAILABLE'))
    const timer=setTimeout(()=>{child.kill();fail()},timeout)
    child.once('error',()=>{clearTimeout(timer);fail()})
    child.stdout.on('data',data=>{out+=data.toString();if(out.length>600)child.kill()})
    child.stdin.on('error',()=>{})
    child.once('close',code=>{
      clearTimeout(timer)
      if(code!==0)return fail()
      resolve(out.trim())
    })
    child.stdin.end(message||'')
  })
}

async function enrollmentKey(){
  if(!supported)return undefined
  try{
    fs.mkdirSync(home,{mode:0o700,recursive:true})
    const dir=fs.lstatSync(home)
    if(!dir.isDirectory()||(dir.mode&0o077)!==0)return undefined
    const v=await invoke('public','',30000)
    return /^04[a-f0-9]{128}$/.test(v)?v:undefined
  }catch{return undefined}
}

async function post(endpoint,bearer,body){
  const res=await fetch(base+'/api/v1/plugin-approval/'+endpoint,{method:'POST',redirect:'error',
    signal:AbortSignal.timeout(10000),headers:{'Content-Type':'application/json',Authorization:'Bearer '+bearer},
    body:JSON.stringify(body)})
  if(!res.ok){
    const data=await res.json().catch(()=>null)
    const code=typeof data?.code==='string'&&/^[A-Z_]{1,40}$/.test(data.code)?data.code:'REQUEST_FAILED'
    throw Error('DEVFLOW_'+code)
  }
  return res.json()
}

let busy=false
async function confirm(key,args){
  if(!supported||busy||!['task','batch','workspace'].includes(args?.kind)||!/^[a-f0-9]{64}$/.test(args?.intent_id))
    throw Error('DEVFLOW_NATIVE_CONFIRMATION_UNAVAILABLE')
  busy=true
  try{
    const body={kind:args.kind,intent_id:args.intent_id,decision:args.decision||{}}
    const challenge=await post('challenge',key,body)
    const payload=JSON.parse(challenge.message)
    if(payload.site!==base||payload.kind!==body.kind||payload.intent_id!==body.intent_id||
      payload.nonce!==challenge.nonce||!/^([a-f0-9]{64})$/.test(challenge.nonce)||challenge.message.length>16384)
      throw Error('DEVFLOW_NATIVE_CONFIRMATION_UNAVAILABLE')
    const signature=await invoke('sign',challenge.message,90000)
    if(!/^[a-f0-9]{128,160}$/.test(signature))throw Error('DEVFLOW_NATIVE_CONFIRMATION_UNAVAILABLE')
    return await post('confirm',key,{...body,nonce:challenge.nonce,signature})
  }finally{busy=false}
}
module.exports={approvalOrigin,supported,enrollmentKey,confirm}
