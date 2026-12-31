import {afterEach,expect,it} from 'vitest'
import {planDate,planRows,planTabs,defaultPlanTab,myReviews} from '../src/planList'
import {locale} from '../src/i18n'

const plan={today:'2026-12-16',notes:[{id:'note',day:'2026-12-16'}],
 running:[{id:'late',due_date:'2026-12-15'},{id:'next',due_date:'2026-12-17'},{id:'none'}],
 waiting:[{id:'wait'}],review:[],done:[{id:'done'}],later:[],focus:['next','wait']}
afterEach(()=>{locale.value='zh-CN'})

it('待办只列当前工作，重点在前，其他按日期排列，不复制等待或已完成',()=>{
 expect(planRows(plan,'open').map(r=>r.id)).toEqual(['next','late','note','none'])
 expect(planRows(plan,'waiting').map(r=>r.id)).toEqual(['wait'])
 expect(planRows(plan,'done').map(r=>r.id)).toEqual(['done'])
 expect(planRows(plan,'focus').map(r=>r.id)).toEqual(['next','wait'])
 expect(plan.running.map(r=>r.id)).toEqual(['late','next','none'])
})
it('列表切换语言时保留标签标识，空组隐藏，验收和延期有内容时恢复',()=>{
 locale.value='zh-CN'
 expect(planTabs(plan).map(t=>t.label)).toEqual(['现在能做','我在等','已完成'])
 locale.value='en-US'
 expect(planTabs({...plan,later:[{}],review:[{}]}).map(t=>t.label)).toEqual(['Ready','To review','Waiting','Deferred','Done'])
 expect(planTabs(plan).map(t=>t.key)).toEqual(['open','waiting','done'])
})
it('已完成不再显示逾期，私人速记日期不当成截止日，延期使用计划日期',()=>{
 const r={due_date:'2026-12-15',day:'2026-12-17'}
 expect(planDate(r,'open',plan.today)).toMatchObject({late:true})
 expect(planDate(r,'done',plan.today)).toEqual({text:'',late:false})
 expect(planDate(plan.notes[0],'open',plan.today).text).toBe('')
 locale.value='en-US'
 expect(planDate(r,'later',plan.today)).toEqual({text:'Until Tomorrow',late:false})
 expect(planDate({due_date:'2026-12-16'},'open',plan.today).text).toBe('Today')
 expect(planDate({due_date:'2026-12-16'},'open',plan.today,'2026-12-17').text).toBe('Dec 16')
})
it('首次进入看星标，未星标且无待办时显示待本人验收或等待，送验人不被误算为验收人',()=>{
 const review={id:'r',status:'pending_review'},waiting={id:'w',status:'pending_review'}
 const empty={...plan,focus:[],notes:[],running:[],waiting:[]}
 const submitted={...empty,review:[review],waiting:[waiting]}
 expect(defaultPlanTab(plan)).toBe('focus')
 expect(defaultPlanTab({...plan,focus:[]})).toBe('open')
 expect(defaultPlanTab(submitted)).toBe('review')
 expect(defaultPlanTab({...submitted,review:[]})).toBe('waiting')
 expect(defaultPlanTab(empty)).toBe('open')
 expect(defaultPlanTab({...submitted,focus:['w','r']})).toBe('focus')
 expect([...myReviews(submitted)]).toEqual(['r'])
})

it('异常日期独立提示，正常项按业务日判断逾期',()=>{
 const dates=['20261220','2026-W52-1','2026-02-29','0000-01-01','2028-02-29','2028-03-01',null]
 const rows=dates.map(due_date=>planDate({due_date},'open','2028-03-01'))
 expect(rows.slice(0,4)).toEqual(Array(4).fill({text:'日期异常',late:false}))
 expect(rows.slice(4).map(r=>r.late)).toEqual([true,false,false])
 expect(rows[5].text).toBe('今天')
 expect(rows[6].text).toBe('')
 locale.value='en-US'
 expect(planDate({day:'2026-W01-1'},'later',plan.today)).toEqual({text:'Invalid date',late:false})
})

it('暂停工作在等待和重点中不标逾期，延后时仍按计划日展示',()=>{
 for(const row of [{status:'paused'},{status:'todo',project_status:'paused'}]){
   const task={...row,due_date:'2026-12-12',day:'2026-12-17'}
   for(const tab of ['waiting','focus'] as const)expect(planDate(task,tab,plan.today)).toEqual({text:'',late:false})
   expect(planDate(task,'later',plan.today)).toEqual({text:'延至 明天',late:false})
 }
})
