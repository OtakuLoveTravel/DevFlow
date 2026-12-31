import {tr} from '../personal'

export type Mode='package'|'strict'
export type PriceList={currency:string;max_micros:number|null;planning:number|null;execution:number|null;review:number|null}
export type Policy=PriceList & {mode:Mode;version:number}
export type Bill={reference:string;sequence:number;currency:string;micros:number|null;kind:string;final:boolean;reverses?:string;at:string}
export type Call={
 id:string;code:string;source:string;kind:string;status:string;retry:number;currency:string;policy_version:number
 quote_micros:number|null;reserved_micros:number;actual:Record<string,number>;settled:boolean
 seconds:number;elapsed:number;created_at:string;records:Bill[]
}
export type Budget={
 policy:Policy;calls:Call[];goal_version:number;task_version:number;ledger_version:number
 revisions:(Policy&{at:string})[];pending:number;unknown:number;actual:Record<string,number>
 estimates:Record<string,number>;commitments:Record<string,number>;attempts:number;reserved_attempts:number
 max_attempts:number;seconds:number;max_minutes:number;reserved_seconds:number;max_steps:number
 max_quality_rounds:number;model_calls:number;max_model_calls:number;used_tokens:number
 unmeasured_tokens:number;reserved_tokens:number;next_code?:string;reason:string
 next_seconds:number;needed_micros:number|null;needed_seconds:number;needed_attempts:number
}
export const currencies=['CNY','USD','EUR','HKD','JPY','GBP']
export function amount(raw:string){
 const input=raw.trim()
 if(!input)return null
 if(!/^(0|[1-9]\d{0,5})(\.\d{1,6})?$/.test(input))throw Error(tr('请输入非负金额，最多六位小数。','Use a non-negative amount with up to six decimal places.'))
 const [whole,fraction='']=input.split('.')
 const micros=Number(whole)*1000000+Number(fraction.padEnd(6,'0'))
 if(micros>100000000000)throw Error(tr('金额超过 100000，请核对单位。','Check the units. Limit 100000.'))
 return micros
}
export const decimal=(n:number|null)=>n===null?'':(n/1000000).toFixed(6).replace(/\.?0+$/,'')
export const money=(n:number|null,currency:string)=>n===null?tr('未知','Unknown'):currency+' '+decimal(n)
export const amounts=(rows:Record<string,number>,empty=tr('暂无','None'))=>Object.entries(rows).map(([k,v])=>money(v,k)).join(' · ')||empty
export function costReason(k:string){
 return ({
  quote_missing:tr('严格限额下缺少单次费用上界，已暂停。','Missing a charge bound. Strict limit paused.'),
  money_limit:tr('剩余额度不足，已暂停新调用。','Insufficient budget. New calls paused.'),
  currency_mismatch:tr('有其他币种费用，需本人核对，不自动换算。','Review other currencies. No automatic conversion.'),
  settlement_required:tr('请先核对未结清的账单。','Resolve unsettled charges first.'),
  model_busy:tr('上次规划尚未结束。','Planning is still active.'),
  budget_changed:tr('额度已变化，需重新批准。','Budget changed. Approve again.'),
  cost_changed:tr('原预留已变化，请刷新核对。','Reservation changed. Refresh and check.'),
  budget:tr('剩余时间不足。','Insufficient time.'),
  model_limit:tr('规划次数已达上限。','Planning call limit reached.'),
  token_limit:tr('规划用量不足。','Planning token limit reached.'),
  attempt_limit:tr('已达到岗位尝试上限。','Role attempt limit reached.')
 } as Record<string,string>)[k]||k
}
export function kind(k:string){
 return ({planning:tr('规划','Planning'),review:tr('复核','Review'),execution:tr('执行','Execution'),
  cumulative:tr('累计','Cumulative'),increment:tr('增量','Increment'),reverse:tr('冲正','Reversal'),
  strict:tr('严格金额','Strict cap'),package:tr('套餐','Plan allowance'),
  withdrawn:tr('已释放','Released'),done:tr('已结束','Ended'),reserved:tr('已预留','Reserved'),
  running:tr('运行中','Running'),failed:tr('失败','Failed'),held_result:tr('结果待核对','Held result')
 } as Record<string,string>)[k]||k
}
