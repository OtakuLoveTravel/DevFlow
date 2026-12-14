import {describe,it,expect} from 'vitest'
import {taskClosure} from '../src/taskClosure'
describe('闭环统计与可下钻明细',()=>{
 it('闭环分母排除草稿取消暂停，暂停项目不计入，待验收按负责人和验收人去重',()=>{
  const rows=[{id:'done',status:'accepted',accepted_at:'2026-12-14T02:00:00Z',due_date:'2026-12-14'},{id:'late',status:'accepted',completed_at:'2026-12-13',due_date:'2026-12-12'},{id:'unknown',status:'accepted'},{id:'future',status:'accepted',completed_at:'2026-12-15'},{id:'open',status:'in_progress',due_date:'2026-12-13',blocked_reason:'依赖接口'},{id:'review',status:'pending_review',owner_ids:['me'],acceptor_id:'me'},{id:'paused',status:'paused'},{id:'paused-project',status:'accepted',project_id:'p'},{id:'draft',status:'draft'},{id:'cancel',status:'cancelled'}]
  const before=JSON.stringify(rows);const data=taskClosure(rows,'me',new Date('2026-12-14T04:00:00Z'),[{id:'p',status:'paused'}])
  expect(data.totals).toMatchObject({closed_count:4,effective_count:6,closure_rate:66.7,open_count:2,pending_acceptance_count:1,week_closed_count:1,overdue_open_count:1,on_time_closure_rate:50})
  expect(data.rows.pending_acceptance.map(t=>t.id)).toEqual(['review']);expect(data.rows.open).toHaveLength(2);expect(JSON.stringify(rows)).toBe(before)
 })
 it('空集不产生NaN，按期率未知且周边界使用北京时间',()=>{
  expect(taskClosure([],'me').totals).toMatchObject({closure_rate:0,on_time_closure_rate:null})
  expect(taskClosure([{id:'b',status:'accepted',completed_at:'2026-12-13T16:00:00Z'}],'me',new Date('2026-12-14T00:00:00Z')).totals.week_closed_count).toBe(1)
 })
})

describe('统计四舍五入口径',()=>{it('1/16显示6.3%，与API一致',()=>{const rows=Array.from({length:16},(_,i)=>({id:String(i),status:i===0?'accepted':'todo'}));expect(taskClosure(rows).totals.closure_rate).toBe(6.3)})})
