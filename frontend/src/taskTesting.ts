import {api} from './api/client'
import type {Row} from './domain'
import {t} from './i18n'

export type Stage='development'|'test'|'operations'

export function personalStage(task:Row,stage:Stage,memberId?:string):boolean{
 return !!memberId&&task.assignee_id===memberId&&task.acceptor_id===memberId&&
  task.status==='accepted'&&!task.stage_stale&&task.project_status!=='paused'&&
  !task[stage+'_dispatched']&&!!task.allowed_actions?.includes('dispatch_'+stage)
}

export function testingMembers(people:Row[],project?:Row){
 const ids=new Set((project?.members||[]).map((m:Row)=>m.user_id))
 return people.filter(p=>p.role!=='viewer'&&p.active!==false&&ids.has(p.id))
}

export function dispatchTest(task:Row,assignee?:string,due?:string):Promise<{ticket:Row,reused:boolean}>{
 return dispatchStage(task,'test',assignee,due)
}

export async function dispatchStage(task:Row,stage:Stage,assignee?:string,due?:string,passed=false):Promise<{ticket:Row,reused:boolean}>{
 if(stage==='operations'&&!passed)throw new Error(t('请确认本轮测试通过'))
 return api('/tasks/'+task.id+'/dispatch-'+stage,'POST',{
  expected_version:task.version,assignee_id:assignee||undefined,due_date:due||undefined,
  test_passed:stage==='operations'?true:undefined
 })
}
