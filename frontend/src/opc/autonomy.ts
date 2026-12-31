import {tr} from '../personal'

export type Autonomy={
 enabled:boolean;maximum:string;approved:string;pinned:string;live:string;effective:string
 alternates:{version:number;minutes:number}[]
 history:{
  at:string;source:string;outcome:string;reason:string
  details:{before_version?:number;after_version?:number;affected?:string[];added?:string[]
   writer_before?:number;writer_after?:number;optional_minutes?:number;before_minutes?:number
   after_minutes?:number;step?:string;device?:string;waiting_stop?:boolean;attempt?:number}
 }[]
}

export function levelLabel(k='suggest'){
 return ({suggest:tr('仅给建议','Suggestions only'),fixed:tr('按批准计划执行','Approved plans only'),
  bounded:tr('限定调整','Bounded adjustments')} as Record<string,string>)[k]||k
}

export const fields=['customer','recipient','sources','directory','criteria','deadline','budget','permissions']
export function reasonLabel(k:string){
 return ({
  customer:tr('客户','Customer'),recipient:tr('接收方','Recipient'),sources:tr('来源','Sources'),
  directory:tr('写入目录','Output directory'),criteria:tr('验收标准','Criteria'),deadline:tr('期限','Deadline'),
  budget:tr('额度','Budget'),permissions:tr('新增权限','More permissions'),
  backup_device:tr('改用授权内的其他设备','Using another approved device'),
  generic_first:tr('先写通用骨架','Prepare the generic outline first'),
  multiple_consistent_sources:tr('多份来源一致，按预先批准的选项调整','Consistent sources, approved options applied'),
  unclear_sources:tr('来源未能逐一确认，保留原计划','Sources not individually verified. Original plan retained.'),
  preview_changed:tr('调整与预览不符，保留原计划','Adjustment differs from preview. Original plan retained.'),
  insufficient_limit:tr('剩余额度不足，保留原计划','Insufficient allowance. Original plan retained.')
 } as Record<string,string>)[k]||k
}
