import {api} from './api/client'
import type {Row} from './domain'

export function testingMembers(people:Row[],project?:Row){
 const ids=new Set((project?.members||[]).map((m:Row)=>m.user_id))
 return people.filter(p=>p.role!=='viewer'&&ids.has(p.id))
}

export function dispatchTest(task:Row,assignee?:string,due?:string):Promise<{ticket:Row,reused:boolean}>{
 return api('/tasks/'+task.id+'/dispatch-test','POST',{
  expected_version:task.version,assignee_id:assignee||undefined,due_date:due||undefined
 })
}
