import {afterEach,it,expect,vi} from 'vitest'
import {executionRows} from '../src/components/subscriptionState'
import {clientSummary} from '../src/automation'
import {relayLabel,relayPhase} from '../src/desktop'
import {locale} from '../src/i18n'

afterEach(()=>{locale.value='zh-CN';vi.useRealTimers()})
it.each(['zh-CN','en-US'] as const)('领取后等待、当前执行、信号失效、停机分别计数 %s',lang=>{
 locale.value=lang
 vi.useFakeTimers()
 const now=Date.now(),expires_at=new Date(now+900000).toISOString()
 const task={id:'r',phase:'claimed',version:4,lease_expires_at:expires_at}
 const relay={task_id:'r',version:4,state:'running',lease_expires_at:expires_at,expires_at}
 const row=(updates:object,at=now)=>executionRows([task],[],[],[{...relay,...updates}],at)[0]
 const claimed=row({execution_phase:'claimed'})
 expect(claimed.phase).toBe('claimed')
 expect(clientSummary([claimed])).toBe(clientSummary([task]))
 const signal={execution_phase:'running',signal_valid_until:new Date(now+90000).toISOString()}
 expect(row(signal).phase).toBe('running')
 expect(row(signal,now+90000).phase).toBe('relay')
 expect(row(signal,now+900000).phase).toBe('stale')
 expect(row({state:'frozen'}).phase).toBe('relay')
 expect(row({execution_phase:'stopped'}).phase).toBe('relay')
 expect(relayPhase({...relay,...signal},now+90000)).toBe('unknown')
 if(lang==='en-US')expect(claimed.relayLabel+row(signal).relayLabel+relayLabel('unknown')).not.toMatch(/[一-龥]/)
})

it.each(['frozen','ready'])('交接 %s 优先保留当前 Codex 接力，忽略旧版本接力与过期派发',state=>{
 const now=Date.now(),expires_at=new Date(now+900000).toISOString()
 const task={id:'r',phase:'handoff',version:4,handoff_state:state}
 const requests=[{task_id:'r',status:'expired'}]
 const row=(version:number)=>executionRows([task],[],requests,[{task_id:'r',state,version,expires_at}],now)[0]
 expect(row(4).phase).toBe('relay')
 expect(row(3).phase).toBe('handoff')
 expect(row(3).request).toBeUndefined()
})
