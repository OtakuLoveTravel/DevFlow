import type {Output} from './work'
import type {SpecialCheck,SpecialReview} from './plan'
import {tr} from '../personal'
import {costReason} from './budget'

export type Issue={
 special_checks?:SpecialCheck[];special_review?:SpecialReview[]
 criterion:string;kind:string;filename:string;sha256:string;location:string;expected:string;target:string
}
type Generation={generation:number;input_digest:string;result_digest:string;files:Output[];call_id?:string}
export type Quality={
 maximum:number;used:number
 history:{
  id:string;mode:string;reason:string;at:string;note:string;targets:string[];kept:string[];affected:string[]
  plan_version:number;issue?:Issue;estimate?:{seconds:number;attempts:number;currency:string;max_micros:number|null}
  before:Record<string,Generation>;after:Record<string,Generation>
 }[]
}
export function qualityText(k:string){
 return ({
  owner:tr('转本人决定','Owner decision'),auto:tr('自动返工','Automated rework'),
  manual:tr('手动退回','Manual return'),owner_return:tr('验收退回','Returned in review'),
  sources:tr('来源换版','Sources revised'),sources_changed:tr('核对新来源','Check new evidence'),
  verified_defect:tr('已核对文件差异','File difference verified'),
  manual_return:tr('本人要求重做','Requested by owner'),
  delivery_rejected:tr('本轮授权已结束','New approval required'),
  quality_limit:tr('已用完一次自动返工','One automated rework already used'),
  approval_required:tr('本轮未批准自动返工','No approval for automated rework'),
  quality_decision:tr('复核未通过，等本人决定','Review failed. Awaiting decision.')
 } as Record<string,string>)[k]||costReason(k)
}
