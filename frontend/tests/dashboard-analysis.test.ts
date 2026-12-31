import {describe,it,expect} from 'vitest'
import {handoffMetrics} from '../src/workbench'
import {businessDate,isOverdue,taskNextStep} from '../src/domain'

it.each(['2020-12-31','20201231','2020-W53-4','2020-12-30T16:00:00Z'])('G10 历史日期 %s 按北京日筛选',raw=>{
 expect(businessDate(raw)).toBe('2020-12-31')
 expect(isOverdue({status:'todo',due_date:raw},'2020-12-31')).toBe(false)
 expect(isOverdue({status:'todo',due_date:raw},'2021-01-01')).toBe(true)
})
it.each(['2020-02-30','2021-W53-1','2020-13-40',''])('G10 无效日期 %s 不算逾期',raw=>{
 expect(businessDate(raw)).toBe('')
 expect(isOverdue({status:'todo',due_date:raw},'2021-01-01')).toBe(false)
})

it.each([{dependency_blocked:true},{dependency_round_blocked:true},{assignment_blocked:true},{stage_stale:true},{}])(
 'G08 待协调保留交付核对入口，不提示催审或计入超时 %o',fields=>{
 const now=new Date('2026-12-28T04:00:00+08:00')
 const row={id:'ready',status:'pending_review',latest_delivery_at:'2026-12-27T04:00:00+08:00',allowed_actions:['accept','reject']}
 const held={...row,...fields,id:'held',needs_coordination:true,allowed_actions:['reject']}
 expect(taskNextStep(held,null)).toMatchObject({action:'deliveries',label:expect.stringContaining('待协调')})
 expect(taskNextStep(row,null).label).toContain('核对交付并验收')
 const paused={...row,id:'paused',project_status:'paused'}
 const phase={...row,id:'phase',phase:'coordination'}
 expect(handoffMetrics([row,held,paused,phase,row],now)[2].rows.map(t=>t.id)).toEqual(['ready'])
})

it('交接分析以真实交接和送验时间为准，区分未领、受阻、等验收与补录',()=>{
 const now=new Date('2026-12-28T04:00:00+08:00')
 const dispatch={id:'available',status:'todo',workflow_stage:'test'}
 const review={id:'waiting',status:'pending_review',latest_delivery_at:'2026-12-27T04:00:00+08:00'}
 const recorded={id:'recorded',status:'accepted',recorded_by_self:true,completed_at:'2026-12-28'}
 const rows=[dispatch,dispatch,{...dispatch,id:'paused',project_status:'paused'},
  {...dispatch,id:'blocked',stage_stale:true},{...dispatch,id:'owned',assignee_id:'worker'},
  {...dispatch,id:'ordinary',workflow_stage:undefined},review,{...review,id:'recent',latest_delivery_at:'2026-12-27T21:00:00Z'},
  {...review,id:'unknown',latest_delivery_at:null},recorded,{...recorded,id:'history',completed_at:'2026-12-27'}]
 const groups=handoffMetrics(rows,now)
 expect(groups.map(item=>item.rows.map(row=>row.id))).toEqual([['available'],['blocked'],['waiting'],['recorded']])
})
import {taskStatusSummary,weeklyTaskTrend,periodComparison,readableDeploymentSource,selectMetricTasks,weekRangeLabel,statisticalTasks} from '../src/domain'
describe('总览状态和趋势',()=>{
 it('下钻只操作传入授权数据，项目客户边界明确且0可返回空表',()=>{const rows=[{id:'allowed',project_id:'p',customer_id:'c',status:'accepted',accepted_at:'2026-12-07',due_date:'2026-12-08'},{id:'unknown',project_id:'p',customer_id:'c',status:'accepted',due_date:'2026-12-08'},{id:'other',project_id:'q',customer_id:'c',status:'todo'}];expect(selectMetricTasks(rows,'total',{project_id:'p',customer_id:'c'}).map(t=>t.id)).toEqual(['allowed','unknown']);expect(selectMetricTasks(rows,'on_time_denominator',{start:'2026-12-07',end:'2026-12-14'}).map(t=>t.id)).toEqual(['allowed']);expect(selectMetricTasks([],'total')).toEqual([]);expect(selectMetricTasks(rows,'paused')).toEqual([])})
 it('总任务包含草稿取消，有效任务排除两者，待认领仅未分配todo',()=>{expect(taskStatusSummary([{status:'draft'},{status:'cancelled'},{status:'todo'},{status:'todo',assignee_id:'u'},{status:'paused'},{status:'accepted'}])).toMatchObject({total:6,effective:4,todo:2,unassigned:1,paused:1,accepted:1,draft:1,cancelled:1})})
 it('八周固定零填充，星期一按北京时间分组，不包含未来完成和过早数据',()=>{
  const rows=[{created_at:'2026-12-06T16:00:00Z',accepted_at:'2026-12-07T00:00:00+08:00'},{created_at:'2026-12-06T15:59:59Z',completed_at:'2026-12-06'},{created_at:'2026-10-01',completed_at:'2026-12-20'},{completed_at:'2026-12-11T20:00:00+08:00'},{completed_at:'invalid'}]
  const trend=weeklyTaskTrend(rows,new Date('2026-12-11T12:00:00+08:00'));expect(trend).toHaveLength(8);expect(trend.at(-1)).toEqual({week_start:'2026-12-07',created:1,completed:1});expect(trend.at(-2)).toEqual({week_start:'2026-11-30',created:1,completed:1});expect(trend[0]!.week_start).toBe('2026-10-19');expect(weeklyTaskTrend([],new Date('2026-12-11T12:00:00+08:00')).every(x=>!x.created&&!x.completed)).toBe(true)
 })
 it('完成优先实际验收日期，纯日期与跨年周正确',()=>{const trend=weeklyTaskTrend([{accepted_at:'2026-01-01',completed_at:'2025-12-01'},{completed_at:'2025-12-28'}],new Date('2026-01-02T12:00:00+08:00'));expect(trend.at(-1)).toMatchObject({week_start:'2025-12-29',completed:1});expect(trend.at(-2)!.completed).toBe(1)})
 it('周报任意日期均呈现完整周一到周日范围，不合并多周',()=>{expect(weekRangeLabel('2026-12-11')).toBe('2026-12-07～2026-12-13（周一至周日）');expect(weekRangeLabel('2026-01-01')).toBe('2025-12-29～2026-01-04（周一至周日）')})
 it('零基线比较显示新增/持平，无无穷值',()=>{expect(periodComparison(3,0)).toBe('新增 3 项');expect(periodComparison(0,0)).toBe('持平');expect(periodComparison(3,2)).toContain('+50.0%');expect(periodComparison(0,2)).toContain('-100.0%')})
})
describe('部署原始说明',()=>{
 it('保留原始行说明但排除所有层级base64附件',()=>{const text=readableDeploymentSource(JSON.stringify({file_name:'部署.xlsx',columns:{说明:'重启服务'},original_file_base64:'SECRET_BASE64',raw_rows:[{步骤:'备份',image_base64:'IMAGE_DATA'}]}));expect(text).toContain('重启服务');expect(text).toContain('备份');expect(text).not.toContain('SECRET_BASE64');expect(text).not.toContain('IMAGE_DATA');expect(text).toContain('附件内容已省略')})
})

describe('暂停统计边界',()=>{it('暂停任务及暂停项目任务退出业务统计，但不更改任务原始状态',()=>{const rows=[{id:'paused',status:'paused',project_id:'active'},{id:'project-paused',status:'accepted',project_id:'paused'},{id:'normal',status:'todo',project_id:'active'}];expect(statisticalTasks(rows,[{id:'paused',status:'paused'},{id:'active',status:'active'}]).map(t=>t.id)).toEqual(['normal']);expect(rows[1]!.status).toBe('accepted')})})
