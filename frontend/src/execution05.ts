import { locale } from './i18n'

export const tr = (zh:string, en:string) => locale.value === 'en-US' ? en : zh
const terms:Record<string,[string,string]> = {
  save_handoff:['发起交接','Started handoff'],receive_handoff:['已接手','Received handoff'],
  project_paused:['项目已暂停','Project paused'],device_disabled:['已暂停或未启用定向执行','Dispatch paused or disabled'],
  device_offline:['设备离线','Offline'],missing_capability:['缺少执行能力','Missing capability'],
  task_type_restricted:['任务类型未授权','Task type not authorized'],device_busy:['已有租约或正在排队','Leased or queued'],
  authorized_online_available:['项目已授权，能力匹配，在线空闲','Authorized, capable, online and free'],
  flow_retry:['确认下一次重试','Approve retry'],flow_return:['退回前置成果','Return upstream work'],
  flow_reset:['人工复核后恢复','Resume after manual review'],verify_stop:['人工核实停机','Verify shutdown'],
  timeout:['步骤超时','Timed out'],manual:['人工处理','Manual review'],return:['退回前置','Return upstream'],
  unknown:['未知','Unknown'], inactive:['已释放','Inactive'], invalid:['已失效','Invalid'],
  expired:['已超时','Expired'], revoked:['授权失效','Revoked'], leased:['持有租约','Leased'],
  pending:['等待领取','Queued'], failed:['失败','Failed'], running:['运行中','Running'],
  waiting:['等待','Waiting'], starting:['启动中','Starting'], stopping:['停止中','Stopping'],
  stopped:['已停止','Stopped'], succeeded:['步骤成功','Step succeeded'], frozen:['写入冻结','Writes frozen'],
  aborted:['已终止交接','Handoff aborted'], abort_handoff:['终止交接并保留证据','Abort handoff and keep evidence'],
  ready:['等待接收','Ready to receive'], received:['已接收','Received'], draft:['草稿','Draft'],
  todo:['待开始','To do'], in_progress:['进行中','In progress'], pending_review:['待验收','In review'],
  accepted:['已验收','Accepted'], cancelled:['已取消','Cancelled'], paused:['已暂停','Paused'],
  dispatch:['指定设备','Dispatch'], cancel_run:['取消排队','Cancel reservation'],
  suggest_flow:['建议拆解并保存模板','Suggest and save a template'],
  instantiate:['按模板创建子任务','Create tasks from template'], advance:['发布就绪步骤','Publish ready steps'],
  remind:['催办','Remind'], materials:['请求补材料','Request materials'], stop:['请求停止','Request stop'],
  takeover:['请求人工接管','Request takeover'], retry:['请求重试','Request retry'],
  recover:['人工确认停机和同步','Verify stop and sync'], pause:['暂停任务','Pause task'],
  resume:['继续任务','Resume task'], reassign:['改派','Reassign'], reject:['退回','Return for changes'],
  return_accepted:['验收后退回','Reopen accepted work'], cancel:['终止任务','Cancel task'],
  stop_and_sync_required:['待停机与同步','Stop and sync required'], version_changed:['版本已变','Version changed'],
  already_received:['已被接收','Already received'], goal:['目标','Goal'], done:['已完成','Completed'],
  remaining:['待完成','Remaining'], branch:['分支','Branch'], commit:['提交','Commit'], files:['文件','Files'],
  tests:['测试','Tests'], risks:['风险','Risks'], materials_ref:['材料','Materials'], next:['下一步','Next'],
  human:['人工','Human'], hybrid:['协作','Hybrid'], ai:['AI','AI'], automatic:['自动订阅','Automatic'],
  REQUEST_EXPIRED:['派单请求已过期','Dispatch request expired'],VERSION_CONFLICT:['任务版本已更改','Task version changed'],
  WORKSPACE_NOT_CONFIGURED:['未配置工作区','Workspace not configured'],CLI_UNAVAILABLE:['命令行工具不可用','CLI unavailable'],
  WORKSPACE_DIRTY:['工作区有未提交改动','Uncommitted workspace changes'],WORKSPACE_PROJECT_MISMATCH:['工作区与项目不匹配','Workspace and project do not match'],
  GIT_BRANCH_MISMATCH:['Git 分支不匹配','Git branch mismatch'],WORKSPACE_MISSING:['找不到工作区','Workspace not found'],
  CUSTOMER_BRANCH_MISSING:['缺少客户分支','Customer branch missing'],GIT_URL_MISSING:['未配置 Git 地址','Git URL missing'],
  PREFLIGHT_FAILED:['执行前检查失败','Preflight check failed'],
  directed:['定向派单','Directed'], interactive:['交互会话','Interactive']
}
export const label = (key:string) => Object.hasOwn(terms,key) ? tr(...terms[key]) : key
export interface Snapshot {
  handoff_id:string; state:string; version:number; created_at:string; evidence:Record<string,string>
}
export function actions(view:any):string[] {
  const {phase} = view.status
  const items:string[] = []
  const policy=view.status.policy
  if(policy?.route && !view.frozen) {
    if(policy.stop_requested && (view.own||view.can_plan)) items.push('verify_stop')
    if(policy.acknowledged && view.can_plan) items.push(policy.route==='return'?'flow_return':policy.route==='retry'?'flow_retry':'flow_reset')
  }
  if(view.own && view.reservation) items.push('cancel_run')
  const pending=view.pending_handoff
  const mine=view.own && pending && view.handoff?.snapshot?.handoff_id===pending.id
  if(mine && phase==='in_progress' && (pending.state==='frozen'||pending.version!==view.status.version)) items.push('recover')
  if(pending && (mine||view.can_plan)) items.push('abort_handoff')
  if(view.own && !policy?.route && !view.frozen && !view.reservation && view.agents.length && ['todo','in_progress'].includes(phase)) items.push('dispatch')
  if((view.manager || view.own)&&!['accepted','cancelled'].includes(phase)) {
    items.push('remind','materials')
    if(!view.frozen && !policy?.route && phase==='in_progress') items.push('stop','takeover')
    if(!policy?.route && !view.frozen) items.push('retry')
  }
  if(view.manager && !view.frozen && !view.reservation && !policy?.route) {
    if(view.can_plan && !view.child && ['todo','in_progress'].includes(phase)) {
      if(view.flow) items.push('advance')
      else { items.push('suggest_flow'); if(view.templates.length) items.push('instantiate') }
    }
    if(phase==='paused') items.push('resume')
    if(['todo','in_progress','pending_review'].includes(phase)) items.push('pause')
    if(!['accepted','cancelled'].includes(phase)) items.push('reassign','cancel')
    if(phase==='pending_review'&&view.status.delivery&&view.progress?.assignee!==view.approver) items.push('reject')
    if(phase==='accepted'&&view.status.delivery&&view.progress?.assignee!==view.approver) items.push('return_accepted')
  }
  return items
}

export function inputStatus(node:{received:string[],missing:string[],join:string},nodes:{node_id:string,number:string,title:string}[]){
  const names=(keys:string[])=>keys.map(k=>{
    const upstream=nodes.find(n=>n.node_id===k)
    return upstream ? upstream.number+' '+upstream.title : tr('未知','Unknown')
  }).join(' / ')
  const result=[node.join==='any'?tr('任一汇合','Any branch'):tr('全部汇合','All branches'),
    tr('已收','Received')+' '+node.received.length]
  if(node.received.length)result.push(names(node.received))
  if(node.missing.length)result.push(tr('待验收或复核','Awaiting acceptance or review')+' '+names(node.missing))
  else if(!node.received.length)result.push(tr('无有效输入，需人工协调','No valid input. Manual intervention required.'))
  return result.join(' · ')
}

const stepNames:Record<string,[string,string]>={
 'claim-and-expiry':['核验并发领取与授权到期','Concurrent claims and authorization expiry'],
 'round-trip':['领取到送验回归','Claim-to-submission regression'],
 'verify-baseline':['核验基线','Verify baseline'],
 'verify-regression':['回归验证','Regression checks'],
 baseline:['基线检查','Baseline check'],audit:['审计','Audit'],worker:['任务执行','Task execution'],
 build:['构建','Build'],test:['测试','Testing'],review:['评审','Review'],deploy:['部署','Deployment'],
 regression:['回归测试','Regression tests'],analysis:['需求分析','Requirements analysis'],
 frontend:['前端开发','Frontend development'],backend:['后端开发','Backend development'],
 docs:['文档整理','Documentation'],data:['数据准备','Data preparation']
}
export function stepName(id:string){
 return Object.hasOwn(stepNames,id)?tr(...stepNames[id]):tr('执行步骤','Execution step')
}
export function taskPage<T>(items:T[],page:number,size=7){
 const pages=Math.max(1,Math.ceil(items.length/size))
 const index=Math.max(1,Math.min(page,pages))
 return {pages,index,rows:items.slice((index-1)*size,index*size)}
}

export function progressRows(view:any) {
  const sessions=view.status.sessions.map((s:any)=>({...s,key:'s'+s.cursor,at:s.received_at||s.occurred_at}))
  const transfers=(view.progress?.transfers||[]).map((t:any,i:number)=>({...t,key:'t'+i}))
  return [...sessions,...transfers].sort((a,b)=>Date.parse(a.at)-Date.parse(b.at)||(a.cursor||0)-(b.cursor||0))
}
