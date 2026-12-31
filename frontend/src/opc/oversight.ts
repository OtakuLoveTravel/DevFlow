import {tr} from '../personal'

export type Gate='dispatch'|'adjustments'
export type Metric='decisions'|'oldest_seconds'|'backlog'|'active'|'expired'|'denied'|'duplicates'|'pending_costs'|'unpriced'|'waiting_stop'
export type Switches={version:number;scheduler:boolean;configured:Record<Gate|'entry',boolean>;effective:Record<Gate|'entry',boolean>;paused:Record<Gate,boolean>}
export type Overview={
 switches:Switches;metrics:Record<Metric,number>;fingerprint:string;impact:Record<Gate,number>
 alerts:{number:string;reason:string}[]
 history:{version:number;at:string;channel:Gate;interrupted:number;waiting:number;paused:boolean}[]
}
export type Line={
 at:string;kind:string;id:string;status:string;code?:string;count?:number;reason?:string;version?:number;round?:number;generation?:number
 calls?:number;steps?:{code:string;requires:string[]}[];errors?:string[];actual?:Record<string,number>;settled?:boolean
 currency?:string;quote_micros?:number|null;reserved_micros?:number;micros?:number|null
}
export type Trace={number:string;status:string;timeline:Line[];metrics:Record<Metric,number>}
export const metrics:Metric[]=['decisions','oldest_seconds','backlog','active','waiting_stop','expired','denied','duplicates','pending_costs','unpriced']
export function describe(k:string):string {
 return ({
  entry:tr('空间入口','Workspace'),dispatch:tr('自动派发','Dispatch'),adjustments:tr('自主调整','Adjustments'),
  decisions:tr('待决','Open decisions'),oldest_seconds:tr('最长待决','Oldest'),backlog:tr('排队目标','Queued goals'),
  active:tr('在途执行','In flight'),waiting_stop:tr('待核实停机','Awaiting stop'),expired:tr('过期租约','Expired leases'),
  denied:tr('失效回报','Denied writes'),duplicates:tr('重复请求','Replays'),pending_costs:tr('费用待结','Unsettled'),
  unpriced:tr('报价未知','Unpriced'),goal:tr('目标','Goal'),model:tr('模型建议','Model advice'),plan:tr('计划','Plan'),
  adjustment:tr('调整记录','Adjustment'),grant:tr('授权','Grant'),decision:tr('待决问题','Decision'),
  decision_closed:tr('问题关闭','Decision closed'),answer:tr('本人答复','Owner answer'),
  reservation:tr('执行预约','Reservation'),release:tr('释放占用','Released'),attempt:tr('办理尝试','Attempt'),
  execution:tr('设备领取','Claim'),result:tr('步骤结果','Result'),receipt:tr('结果回执','Receipt'),
  checkpoint:tr('本地登记','Checkpoint'),denial:tr('隔离审计','Denied action'),stop:tr('原端停机','Stopped'),
  control:tr('控制请求','Request'),applied:tr('控制生效','Applied'),limit:tr('空间限制','Limit'),
  rework:tr('返工','Rework'),delivery:tr('送验','Submitted'),review:tr('验收','Review'),
  cost:tr('费用调用','Usage'),bill:tr('账单','Bill'),duplicate:tr('重放计数','Replays'),
  authorized:tr('已授权','Authorized'),approved:tr('已批准','Approved'),revoked:tr('已撤回','Revoked'),
  saved:tr('已保存','Saved'),pending_review:tr('待本人验收','Awaiting owner review'),accepted:tr('已验收','Accepted'),
  accept:tr('通过','Accepted'),reject:tr('退回','Returned'),received:tr('已收到','Received'),paused:tr('已暂停','Paused'),
  auto:tr('自动','Automatic'),manual:tr('手动','Manual'),created:tr('已创建','Created'),done:tr('已结束','Done'),
  version_conflict:tr('版本冲突','Version conflict'),reserved:tr('已预约','Reserved'),registered:tr('已登记','Registered'),
  passed:tr('已通过','Passed'),claimed:tr('已领取','Claimed'),takeover:tr('本人接管','Takeover'),
  evidence:tr('补充证据','Evidence'),propose:tr('建议','Proposed'),replanned:tr('已调整','Replanned'),
  draft:tr('草稿','Draft'),todo:tr('待开始','Published'),in_progress:tr('办理中','In progress'),cancelled:tr('已终止','Ended'),
  step:tr('步骤操作','Step action'),event:tr('业务事件','Business event'),planning:tr('规划','Planning'),
  budget:tr('额度','Budget'),decision_read:tr('阅读问题','Read decision'),superseded:tr('已替代','Superseded'),
  pause:tr('暂停','Pause'),resume:tr('恢复','Resume'),cancel:tr('终止','End'),evidence_changed:tr('依据变化','Evidence changed'),
  running:tr('执行中','Running'),reported:tr('已回报','Reported'),stopped:tr('已停止','Stopped'),
  held_result:tr('保留未采纳结果','Result held'),returned:tr('已退回','Returned'),failed:tr('未通过','Failed'),
  withdrawn:tr('已撤销','Withdrawn'),stopping:tr('待核实停机','Stopping'),stop_unknown:tr('尚未核实停机','Stop unverified'),
  increment:tr('增量','Increment'),cumulative:tr('累计','Cumulative'),reverse:tr('冲正','Reversal'),
  previous:tr('上版','Previous'),next:tr('新版','Next'),call:tr('调用','Call'),answered:tr('已答复','Answered'),
  claim_opc_step:tr('领取步骤','Claim step'),renew_opc_step:tr('续租','Renew'),stop_opc_step:tr('确认停机','Confirm stop'),
  put_opc_output:tr('登记文件','Register file'),report_opc_step:tr('回报步骤','Report result'),
  record_opc_checkpoint:tr('登记本地清单','Register checkpoint'),change:tr('更改范围','Change scope'),
  generic:tr('继续通用部分','Proceed with outline'),quality:tr('质量问题','Quality issue'),scheduled:tr('已排队','Queued'),
  invalid:tr('未采纳','Invalid'),declined:tr('未授权','Declined'),unavailable:tr('不可用','Unavailable'),
  multiple_consistent_sources:tr('多份材料一致','Sources agree'),approval_required:tr('等待审批','Approval required'),
  PROPOSAL_INVALID:tr('建议不符合计划契约','Invalid proposal'),STOP_REQUIRED:tr('需要原端停机证明','Stop proof required'),
  LEASE_CONFLICT:tr('租约或代次不符','Lease or generation changed'),GRANT_CHANGED:tr('授权已变更','Grant changed'),
  other:tr('其他原因，请核对原步骤','Check original step')
 } as Record<string,string>)[k]||k
}
export const gateAction=(key:Gate,paused:boolean)=>(paused?tr('恢复','Resume '):tr('暂停','Pause '))+describe(key)
export function waitingTime(t:number){
 if(t<60)return t+tr(' 秒','s')
 if(t<3600)return Math.floor(t/60)+tr(' 分','m')
 return Math.floor(t/3600)+tr(' 小时','h')+' '+Math.floor(t%3600/60)+tr(' 分','m')
}
