import {describe,it,expect} from 'vitest'
import {effortSourceLabel,effortEntries,effortBreakdown,effortIssueLabel,effortEntryDescription} from '../src/domain'
describe('实际投入来源',()=>{
 it('计划日期推算明确是预计投入，不冒充实际登记',()=>{expect(effortSourceLabel('plan_derived')).toBe('计划日期推算');expect(effortEntryDescription({source:'plan_derived',start_date:'2026-12-07',end_date:'2026-12-11',minutes:120})).toContain('预计投入');expect(effortEntryDescription({source:'plan_derived',work_date:'2026-12-07',minutes:120})).toContain('去重')})
 it('日期推算和手工登记明确区分，未知来源不冒充手工',()=>{expect(effortSourceLabel('date_derived')).toBe('日期推算');expect(effortSourceLabel('manual')).toBe('手工登记');expect(effortSourceLabel('other')).toBe('来源待核对')})
 it('有效投入优先于旧手工列表且不双计',()=>{const manual={id:'m',minutes:60};expect(effortEntries({effort_entries:[{id:'d',source:'date_derived',minutes:480}],worklogs:[manual]})).toEqual([{id:'d',source:'date_derived',minutes:480}]);expect(effortEntries({worklogs:[manual]})).toEqual([{...manual,source:'manual'}])})
 it('来源分项取后端汇总；无汇总的旧快照仅使用实际返回日志',()=>{expect(effortBreakdown({manual_minutes:60,date_derived_minutes:480,actual_minutes:540})).toEqual({manual:60,derived:480,total:540});expect(effortBreakdown({worklogs:[{minutes:30}]})).toEqual({manual:30,derived:0,total:30})})
 it('日期异常提示待核对，绝不自行反转日期或计算工时',()=>{expect(effortIssueLabel({reason:'end_before_start'})).toContain('待核对');expect(effortBreakdown({effort_issues:[{reason:'end_before_start'}]}).total).toBe(0)})
})
