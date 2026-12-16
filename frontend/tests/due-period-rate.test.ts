import {it,expect} from 'vitest'
import {taskClosure} from '../src/taskClosure'

it('按北京时间截止日结束计入未完成，零样本与零按期率分开',()=>{
 const due_date='2026-12-01'
 const pending=Array.from({length:9},(_,i)=>({id:String(i),due_date,status:'todo'}))
 const asOf=new Date('2026-12-01T16:00:00Z')
 const check=(accepted_at:string)=>taskClosure([...pending,{id:'met',due_date,status:'accepted',accepted_at},
  {id:'paused',status:'paused',due_date},{id:'future',status:'todo',due_date:'2026-12-02'}],undefined,asOf)
 expect(taskClosure(pending,undefined,new Date('2026-12-01T15:59:59Z')).totals.due_rate).toBeNull()
 expect(taskClosure(pending,undefined,asOf).totals).toMatchObject({due_tasks_count:9,due_rate:0})
 const report=check('2026-12-01T15:59:59Z')
 expect(report.totals).toMatchObject({due_tasks_count:10,due_met_count:1,due_rate:10})
 expect(report.rows.due_tasks?.map(t=>t.id)).toEqual([...pending.map(t=>t.id),'met'])
 expect(check('2026-12-01T16:00:00Z').totals.due_rate).toBe(0)
})
