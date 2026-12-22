import type {OfficeDesk} from './office'
import {deskState} from './officeMotion'

export type DeskMood='idle'|'thinking'|'frustrated'|'smoking'|'normal'

// 动画只表达任务状态，不推断人员情绪。未知状态和停用账号不播放。
export function deskMood(d:OfficeDesk):DeskMood {
 const state=deskState(d)
 if(d.profile?.active===false||state==='unknown')return 'normal'
 if(d.current?.blocked||d.parallel?.some(t=>t.blocked)||d.waiting.some(t=>t.blocked)||d.queue.some(t=>t.blocked))return 'frustrated'
 if(state==='waiting'||state==='review'||d.waiting.some(t=>t.role==='review'))return 'thinking'
 if(state==='typing'&&(d.parallel?.length||d.queue.length>=3))return 'smoking'
 return state==='idle'?'idle':'normal'
}
