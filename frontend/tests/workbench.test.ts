import { describe, expect, it } from 'vitest'
import * as board from '../src/workbench'
import type {Row} from '../src/domain'
const day='2026-12-14'
const member={id:'me', role:'member'}
const projects=[{id:'p',manager_ids:['other']},{id:'s',status:'paused'}]
const teams=[{id:'team',manager_id:'other'}]
const base={assignee_id:'me',status:'in_progress',owner_team_id:'team',project_id:'p'}
const task=(id:string,extra:Row={})=>({...base,id,...extra})
it('F08 受阻交付仍可查阅但不计入可验收或再次送验',()=>{
 const item=task('coord',{status:'pending_review',delivery_count:2,acceptor_id:'me',
  needs_coordination:true,allowed_actions:['reject']})
 const queue=board.focusQueue([item],'review',day)
 expect(queue.groups.filter(g=>g.rows.length).map(g=>g.label)).toEqual(['待协调'])
 expect(board.waitLabel(item,new Date())).toBe('待协调')
 expect(board.personalGroup(item,'me')).toBe('waiting')
 expect(queue.rows).toEqual([item])
})
const list=[
 task('today',{due_date:day}),task('late',{due_date:'2026-12-10',blocked_reason:'等待联调'}),
 task('blocked',{blocked_reason:'等待回复'}),task('returned',{returned_for_changes:true}),
 task('review',{status:'pending_review',acceptor_id:'me',owner_ids:['me'],delivery_count:2}),
 task('draft',{status:'draft',created_by:'me'}),task('void',{status:'cancelled'}),
 task('done',{status:'accepted',accepted_at:'2026-12-14T00:10:00+08:00'}),
 task('other',{assignee_id:'other'}),task('shared',{collaborator_ids:['me'],assignee_id:'other'}),
 task('paused',{project_id:'s'}),task('alien',{project_id:'hidden'}),task('unassigned',{status:'todo',assignee_id:null})
]
const ids=(rows:Row[])=>rows.map(row=>row.id)
const scope=board.scopeFor
describe('角色任务范围',()=>{
 it('普通成员不能靠切换视角看到项目管理数据',()=>{
   const data=scope(member,projects,teams)
   expect(data.views.map(v=>v.id)).toEqual(['mine','owned','review'])
   expect(board.viewTasks(list,'project',data)).toEqual([])
   expect(board.viewTasks(list,'organization',data)).toEqual([])
   expect(board.viewTasks(list,'team',data)).toEqual([])
 })
 it('多角色、重复任务、暂停项目和无权项目不重复或越界',()=>{
   const data=scope({...member,managed_project_ids:['p']},projects,teams)
   const visible=board.viewTasks([...list,list[4]!],'mine',data)
   expect(ids(visible)).toEqual(['today','late','blocked','returned','review','done','shared'])
   expect(ids(board.viewTasks(list,'owned',data))).toEqual(['review','draft'])
   expect(ids(board.viewTasks(list,'review',data))).toEqual(['review'])
   expect(ids(board.viewTasks(list,'project',data))).toContain('other')
   expect(ids(board.viewTasks(list,'project',data))).not.toContain('alien')
 })
 it('团队仅按主责团队过滤，任务负责人不能冒充团队主管',()=>{
   const data=scope(member,projects,[{id:'team',manager_id:'me'}])
   expect(ids(board.viewTasks([task('a'),task('b',{owner_team_id:'another'})],'team',data))).toEqual(['a'])
   expect(board.viewTasks(list,'project',data)).toEqual([])
 })
 it('无项目用户不会看见缓存中的任务',()=>expect(board.viewTasks(list,'mine',scope(member,[],teams))).toEqual([]))
})
describe('待办和操作',()=>{
 it('排队时逾期优先于受阻，受阻优先于当天，输入保持不变',()=>{
   expect(ids(board.riskOrder(list.slice(0,3),day))).toEqual(['late','blocked','today'])
   expect(list[0]?.id).toBe('today')
 })
 it('计数与可处理明细同源，受阻和逾期只在合计中计一次',()=>{
   const data=scope(member,projects,teams)
   const view=board.focusQueue(board.viewTasks(list,'mine',data),'mine',day)
   expect(view.rows).toHaveLength(6)
   expect(view.groups.map(g=>g.rows.length)).toEqual([1,1,2,1])
   expect(ids(view.groups[0]!.rows)).toEqual(['returned'])
 })
 it('复验与无时间戳的历史送验有明确区分',()=>{
   const date=new Date('2026-12-14T04:00:00Z')
   expect(board.waitLabel({status:'pending_review'},date)).toBe('待验收')
   expect(board.waitLabel({status:'pending_review',delivery_count:2,latest_delivery_at:'2026-12-14T01:00:00Z'},date)).toBe('再次送验 · 2026-12-14 09:00')
 })
 it('仅使用实际授权动作，受阻时优先更新进展',()=>{
   expect(board.nextStep(task('a',{allowed_actions:[]})).action).toBe('')
   expect(board.nextStep({...list[1],allowed_actions:['submit','progress']}).action).toBe('progress')
   expect(board.nextStep({...list[4],allowed_actions:['accept']}).action).toBe('accept')
   expect(board.nextStep({...list[4],allowed_actions:['worklog']}).action).toBe('')
 })
 it('同一人主执行和协作不重复计算，团队看任务和验收数',()=>{
   const rows=board.teamLoad([task('a',{collaborator_ids:['me','b']}),task('b',{status:'accepted'})],[{id:'me',name:'本人'},{id:'b',name:'乙'}])
   expect(rows[0]).toMatchObject({id:'me',blocked:0,review:0})
   expect(rows[0]).not.toHaveProperty('planned')
   expect(ids(rows[0]!.tasks)).toEqual(['a'])
   expect(ids(rows[1]!.tasks)).toEqual(['a'])
 })
})

describe('未来七天的到期安排',()=>{
 it('跨年按北京时间自然日分栏，暂停、草稿、终态及无截止日任务不参与',()=>{
  const sample=[task('last',{due_date:'2026-12-31'}),task('new',{due_date:'2027-01-01'}),
    task('edge',{status:'pending_review',due_date:'2027-01-06'}),task('next',{due_date:'2027-01-07'}),
    ...['draft','paused','cancelled','accepted'].map(status=>task(status,{status,due_date:'2027-01-01'})),
    task('p',{project_status:'paused',due_date:'2027-01-01'}),task('later')]
  const days=board.deadlineWeek(sample,'2026-12-31')
  expect(days).toHaveLength(7)
  expect(days.map(d=>ids(d.rows))).toEqual([['last'],['new'],[],[],[],[],['edge']])
  expect(days[1]).toMatchObject({date:'2027-01-01',weekday:'五'})
  expect(board.deadlineWeek([], '2028-02-28')[1]?.date).toBe('2028-02-29')
 })
 it('相对期限保留逾期天数，旧年份显示完整日期，草稿和暂停不能当逾期',()=>{
  expect(board.deadlineLabel(task('late',{due_date:'2026-12-11'}),day)).toBe('逾期 3 天')
  expect(board.deadlineLabel(task('today',{due_date:day}),day)).toBe('今天到期')
  expect(board.deadlineLabel(task('urgent',{due_date:'2026-12-15'}),day)).toBe('明天到期')
  expect(board.deadlineLabel(task('old',{status:'draft',due_date:'2024-01-02'}),day)).toBe('2024-01-02')
  expect(board.deadlineLabel(task('stop',{status:'paused',due_date:'2026-12-11'}),day)).not.toContain('逾期')
 })
})
