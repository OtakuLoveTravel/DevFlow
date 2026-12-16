import {afterEach,expect,it} from 'vitest'
import {planDate,planRows,planTabs} from '../src/planList'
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
 expect(planTabs(plan).map(t=>t.label)).toEqual(['待办','等待','已完成'])
 locale.value='en-US'
 expect(planTabs({...plan,later:[{}],review:[{}]}).map(t=>t.label)).toEqual(['To do','To review','Waiting','Deferred','Done'])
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
})
