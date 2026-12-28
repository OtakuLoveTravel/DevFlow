import {describe,it,expect,afterEach} from 'vitest'
import {planBrief} from '../src/planBrief'
import {locale} from '../src/i18n'

const now=Date.parse('2026-12-28T08:00:00Z')
const p={today:'2026-12-28',day:'2026-12-28',focus:['laterDue'],running:[
 {id:'due',due_date:'2026-12-28'},{id:'laterDue',due_date:'2026-12-28'},
 {id:'over',due_date:'2026-12-23'},{id:'fixed',due_date:'2026-12-26',returned_for_changes:true}],
 notes:[{id:'private',text:'日常速记'}],review:[
 {id:'just',latest_delivery_at:'2026-12-27T08:00:01Z'},{id:'long',latest_delivery_at:'2026-12-27T08:00Z'},
 {id:'unknown'}],waiting:[
 {id:'dependency',dependency_blocked:true,blocked_reason:'多种原因'},{id:'client',blocked_reason:'等样表'},
 {id:'assigned',execution_reserved:true},{id:'old',status:'pending_review',latest_delivery_at:'2026-12-26T02:00Z'},
 {id:'stale',status:'pending_review',latest_delivery_at:'2026-12-24T00:00Z',stage_stale:true},
 {id:'hold',waiting:'私人标注'},{id:'late',status:'pending_review',latest_delivery_at:'2026-12-27T04:00Z'},
 {id:'paused',project_status:'paused',status:'pending_review',latest_delivery_at:'2026-12-23T06:00Z'}],
 later:[{id:'pushed',day:'2026-12-29'}],
 done:[{id:'fact',number:'1',recorded_by_self:true},{id:'reviewed',number:'2',review_confirmed:true},{id:'note',text:'私事'}]}
const sections=()=>planBrief(p,now)
const ids=(key:string)=>sections().flatMap(group=>group.items).find(item=>item.key===key)?.rows.map(r=>r.id)
afterEach(()=>{locale.value='zh-CN'})
describe('简报可追到清单',()=>{
 it('每项只按主要原因计一次，不把今日重点或多重阻塞重复计数',()=>{
  const entries=sections().flatMap(group=>group.items)
  const all=entries.flatMap(item=>item.rows.map(r=>r.id))
  expect(all).toHaveLength(20)
  expect(new Set(all).size).toBe(20)
  expect(ids('stale')).toEqual(['stale'])
  expect(ids('dependency')).toEqual(['dependency'])
  expect(ids('blocked')).toEqual(['client'])
  expect(ids('deferred')).toEqual(['pushed'])
  expect(ids('paused')).toEqual(['paused'])
  expect(entries.every(item=>item.rows.length>0)).toBe(true)
 })
 it('按最近一次送验计算 24 小时，区分等我和我等别人，最久未处理的排在前面',()=>{
  expect(ids('myLateReviews')).toEqual(['long'])
  expect(ids('myReviews')).toEqual(['just','unknown'])
  expect(ids('theirLateReviews')).toEqual(['old','late'])
 })
 it('保留本人重点顺序，退回优先于逾期，补录、验收和私人完成分别计数',()=>{
  expect(ids('due')).toEqual(['laterDue','due'])
  expect(ids('returned')).toEqual(['fixed'])
  expect(ids('late')).toEqual(['over'])
  expect(ids('recorded')).toEqual(['fact'])
  expect(ids('accepted')).toEqual(['reviewed'])
  expect(ids('completedNotes')).toEqual(['note'])
 })
 it('没有验收时间的历史完成项单列，不给它加上验收结论',()=>{
  const groups=planBrief({...p,done:[{id:'historical',number:'3',status:'accepted',review_confirmed:false}]},now)
  const done=groups.find(group=>group.key==='done')!
  expect(done.items.map(item=>item.key)).toEqual(['unconfirmed'])
 })
 it('无数据时不展示空指标，切换语言不丢失筛选',()=>{
  const empty={...p,waiting:[],review:[],done:[],later:[],notes:[],running:[]}
  expect(planBrief(empty,now)).toEqual([])
  locale.value='en-US'
  expect(ids('stale')).toEqual(['stale'])
  expect(ids('dependency')).toEqual(['dependency'])
  expect(sections().every(section=>/^[A-Za-z]/.test(section.label))).toBe(true)
 })
})
