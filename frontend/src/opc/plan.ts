import {tr} from '../personal'
import type {Evidence} from './desk'

export type PlanNode={
 id:string;role:string;requires:string[];criteria:string[];outputs:string[];materials:string[]
 timeout:number;manual:boolean;retries:number;on_failure:string;condition:string;check:string
}
export type SpecialCheck={id:string;subject:string;action:string;sources:string[];line:string}
export type CheckAnalysis={
 rule_count:number;withheld:number;review:string[];excluded:string[];background:string[];context_refs?:string[]
 lines?:Record<string,number>
 evidence:{id:string;ref:string;kind:string;topic:string;topic_ref?:string}[]
}
export type SpecialReview={id:string;passed:boolean;location:string;sha256:string}
export type Plan={
 special_checks?:SpecialCheck[]
 check_analysis?:CheckAnalysis
 context_refs?:string[]
 source_recheck?:boolean
 template:string;proposal_id?:string;affected?:string[];cost:{max_minutes:number;model_calls:number;planning_tokens?:number}
 authorization_diff?:{added:string[];removed:string[];changed:string[]}
 verification?:Record<string,{step:string;outputs:string[];method:string}[]>
 id?:string;version?:number;goal_version:number;previous_version:number;fingerprint:string;reason?:string
 nodes:PlanNode[];criteria:Record<string,string>;materials:Evidence[];review_disclosure:string
 roles:Record<string,{name:string;version:number;skill_version:number;profile:string;limit_minutes:number}>
 policy:{max_minutes:number;work_start:string;work_end:string;ceiling:string}
 changes:{target:string;before:unknown;after:unknown}[];gaps:{step:string;reason:string}[];ready:string[]
}
export function roleLabel(k:string){
 return ({special_checks:tr('客户专项核查','Customer checks'),manager:tr('总经理','GM'),checker:tr('资料核对员','Checker'),writer:tr('文档员','Writer'),reviewer:tr('复核员','Reviewer')} as Record<string,string>)[k]||k
}
export function artifact(k:string){
 return ({document:tr('单份文档','Single document'),source_check:tr('只读交叉核对','Read-only cross-check'),version_evidence:tr('版本依据表','Version evidence'),skeleton:tr('无版本骨架','Checklist outline'),
  checklist:tr('升级检查表','Upgrade checklist'),rollback:tr('回退说明','Rollback notes'),reply_draft:tr('回复草稿','Reply draft'),
  verification:tr('逐项复核表','Review by criterion'),manifest:tr('交付清单','Delivery manifest')} as Record<string,string>)[k]||k
}
