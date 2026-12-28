import {describe, expect, it} from 'vitest'
import {nextPersonalItem, personalGroup, waitReason} from '../src/workbench'
import {reviewAge, reviewTarget, canClearWait} from '../src/planList'
import {personalStage} from '../src/taskTesting'

describe('上一单卡住以后',()=>{
 const ready={status:'todo',id:'new',assignee_id:'me',allowed_actions:['start','submit_own']}
 it('上游变更后，验收人也能在等待清单找到旧交付，不能继续验收',()=>{
  const reviewing={status:'pending_review',assignee_id:'them',acceptor_id:'me',allowed_actions:['accept','reject']}
  expect(personalGroup(reviewing,'me')).toBe('review')
  expect(personalGroup({...reviewing,stage_stale:true,allowed_actions:['reject']},'me')).toBe('waiting')
  expect(personalGroup({...reviewing,dependency_blocked:true},'me')).toBe('waiting')
  expect(personalGroup({...reviewing,project_status:'paused'},'me')).toBe('waiting')
  expect(personalGroup({...reviewing,stage_stale:true},'other')).toBe('')
 })
 it('等前置、已派单、主动推迟、权限不明都不能排在独立任务前',()=>{
  const unsafe=[
   {id:'current'},{assignee_id:'other'},{assignee_id:null,allowed_actions:['claim_start','submit_own']},
   {dependency_blocked:true},{stage_stale:true},{project_status:'paused'},{execution_reserved:true},
   {blocked_reason:'等样表'},{waiting:'明天回电话'},{plan_hold:true},{status:'pending_review'},
   {status:'paused'},{phase:'peer'},{allowed_actions:[]},{allowed_actions:['start']},
  ].map((r,i)=>({...ready,id:'s'+i,...r}))
  expect(nextPersonalItem(unsafe,'me','current')).toBeUndefined()
  expect(nextPersonalItem([...unsafe,ready],'me','current')).toBe(ready)
  expect(nextPersonalItem([ready],'','')).toBeUndefined()
  expect(personalGroup({...ready,plan_hold:true},'me')).toBe('waiting')
  expect(waitReason({...ready,plan_hold:true})).toContain('今日计划')
 })
 it('今日计划可沿用已有顺序和操作权限，不能把私人速记或仅可查看的任务误作下一项',()=>{
  const row={id:'priority',status:'in_progress',can_submit_own:true,number:'T01'}
  const rows=[{text:'private'},{...row,id:'busy',phase:'blocked'},{...row,id:'not-allowed',can_submit_own:false},row,ready]
  expect(nextPersonalItem(rows,'me','')).toBe(row)
  expect(nextPersonalItem(rows,'me','priority')).toBe(ready)
 })
 it('只能取消自己的等待标注，真实阻塞仍需处理',()=>{
  expect(canClearWait({waiting:'客户回复'})).toBe(true)
  for(const other of [{dependency_blocked:true},{execution_reserved:true},{stage_stale:true},{blocked_reason:'样表'},{phase:'blocked'},{status:'paused'}]){
   expect(canClearWait({waiting:'客户回复',...other})).toBe(false)
  }
 })
})
it('按最近一次送验时间显示实际等候时长，隐藏不可靠时间和未知人员编号',()=>{
 const now=Date.parse('2026-12-28T08:00:00Z')
 expect(reviewAge('2026-12-26T08:00:00Z',now)).toBe('已等 2 天')
 expect(reviewAge('2026-12-28T06:10:00Z',now)).toBe('已等 1 小时')
 expect(reviewAge('2026-12-28T07:51:00Z',now)).toBe('已等 9 分钟')
 for(const stamp of [undefined,'bad','2026-12-28T09:00:00Z'])expect(reviewAge(stamp,now)).toBe('')
 expect(reviewTarget({acceptor_id:'u'},[])).toBe('等待验收')
 expect(reviewTarget({acceptor_id:'u'},[{id:'u',name:'小王'}])).toBe('等小王验收')
})
it('自办的下一阶段需要本人的项目成员资格、实际交接权限和未派发标记',()=>{
 const task={status:'accepted',assignee_id:'me',acceptor_id:'me',allowed_actions:['dispatch_test']}
 expect(personalStage(task,'test','me')).toBe(true)
 expect(personalStage(task,'test',undefined)).toBe(false)
 expect(personalStage(task,'development','me')).toBe(false)
 for(const changes of [{test_dispatched:true},{assignee_id:'other'},{acceptor_id:'other'},{stage_stale:true},{project_status:'paused'},{status:'todo'}]){
  expect(personalStage({...task,...changes},'test','me')).toBe(false)
 }
})
