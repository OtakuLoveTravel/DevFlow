// 每个标签页以地址确定工作空间。跨页仅广播失效信号，不发送业务对象和登录信息。
export type WorkspaceMode='team'|'opc'
export const modeFor=(path:string):WorkspaceMode=>/^\/opc\/?$/.test(path)?'opc':'team'
let sequence=0, active:WorkspaceMode|null='team', account=''

export function beginPage(mode:WorkspaceMode, userId=''){
 sequence++
 active=mode
 account=userId
}
export function retirePage(){
 sequence++
 active=null
 account=''
}
function cancelled():never{
 throw new DOMException('Workspace changed','AbortError')
}

export function requestBoundary(path:string,headers:Headers){
 const generation=sequence
 const route=path.split('?')[0]!
 const common=route.startsWith('/auth/')||route==='/demo/availability'
 const personal=route.startsWith('/opc/')&&!route.startsWith('/opc/pilots/')
 if(!active||(!common&&personal!==(active==='opc')))cancelled()
 if(account&&!['/auth/login','/demo/availability'].includes(route)){
  headers.set('X-DevFlow-Account',encodeURIComponent(account))
 }
 return ()=>{if(sequence!==generation)cancelled()}
}

type Signal='account'|'access'|'personal'
const channel='devflow.workspace.change.v1'
let personalListener:BroadcastChannel|undefined
export function broadcastChange(kind:Signal){
 if(typeof window==='undefined')return
 try{
  // 已保存本人修改的页面已自行重读。复用接收端，只让其他标签页失效。
  if(kind==='personal'&&active==='opc'&&personalListener){
   personalListener.postMessage(kind)
   return
  }
  const bus=new window.BroadcastChannel(channel)
  bus.postMessage(kind)
  bus.close()
 }catch{
  try{window.localStorage.setItem(channel,kind+':'+Date.now())}catch{/* 聚焦时仍复核 */}
 }
}
export function listenForChange(handle:(kind:Signal)=>void){
 const receive=(value:unknown)=>{
  if(value==='account'||value==='access'||value==='personal')handle(value)
 }
 try{
  const bus=new window.BroadcastChannel(channel)
  bus.onmessage=event=>receive(event.data)
  personalListener=bus
  return ()=>{if(personalListener===bus)personalListener=undefined;bus.close()}
 }catch{
  const listener=(event:StorageEvent)=>{if(event.key===channel)receive(event.newValue?.split(':')[0])}
  window.addEventListener('storage',listener)
  return ()=>window.removeEventListener('storage',listener)
 }
}
