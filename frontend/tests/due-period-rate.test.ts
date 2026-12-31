import {it,expect} from 'vitest'
import {taskClosure} from '../src/taskClosure'
import {businessDate,isOverdue,selectMetricTasks} from '../src/domain'
import {deadlineLabel,deadlineWeek,focusQueue} from '../src/workbench'

it.each([
 ['2020-12-31',1,0],['20201231',1,0],['2020-W53-4',1,0],['2020-12-30T16:00:00Z',1,0],
 ['2020-12-30T16:00:01Z',0,1],['2020-02-30T16:00:00Z',0,0]
] as const)('G10 北京零点区分已完成、未来和错误时间 %s',(completed_at,closed,future)=>{
 const row={id:'a',status:'accepted',completed_at,due_date:'20201231'}
 const data=taskClosure([row],undefined,new Date('2020-12-30T16:00:00Z'))
 expect(data.totals).toMatchObject({week_closed_count:closed,on_time_closed_count:closed,
  future_completion_count:future,unknown_completion_count:1-closed-future})
})

it.each(['2020-12-31','20201231','2020-W53-4','2020W534','2020-12-30T16:00:00Z',
 '2020-12-30 16:00:00','2020-12-31T23:59:59+08:00'])('G10 列表、工作台、闭环卡片同一天 %s',due_date=>{
 const day='2020-12-31'
 const task={id:'open',status:'todo',due_date}
 const done={id:'closed',status:'accepted',due_date,accepted_at:'2020-12-31T15:59:59Z'}
 const data=taskClosure([task,done],undefined,new Date('2020-12-31T16:00:00Z'))
 expect(data.totals).toMatchObject({due_tasks_count:2,due_met_count:1,overdue_open_count:1,on_time_closure_rate:100})
 expect(data.rows.overdue_open).toEqual([task])
 expect(selectMetricTasks([done],'on_time')).toEqual([done])
 expect(deadlineWeek([task],day)[0]?.rows).toEqual([task])
 expect(deadlineLabel(task,day)).toBe('今天到期')
 expect(focusQueue([task],'mine',day).groups.at(-1)?.rows).toEqual([task])
 expect(businessDate(due_date)).toBe(day)
 expect(task.due_date).toBe(due_date)
})

it.each(['2020-02-30T16:00:00Z','2020/12/30','2020-W53-8','2021-W53-1','2020-12-30T24:00:00Z',
 '9999-12-31T23:59:59Z','2020',''])('G10 异常日期不自动改日或扩大分母 %s',due_date=>{
 const task={id:'bad',status:'todo',due_date}
 expect(businessDate(due_date)).toBe('')
 expect(isOverdue(task,'2021-12-31')).toBe(false)
 expect(taskClosure([task],undefined,new Date('2021-12-31T16:00:00Z')).totals).toMatchObject({
  due_tasks_count:0,invalid_due_date_count:due_date?1:0,missing_due_date_count:due_date?0:1
 })
 expect(selectMetricTasks([{...task,status:'accepted',completed_at:'2020-12-01'}],'on_time_denominator')).toEqual([])
})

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
