import {beforeEach, expect, it} from 'vitest'
import {createPinia,setActivePinia} from 'pinia'
import {agenda,forFriday,instant,matchCustomer,useDesk,type Entry} from '../src/opc/desk'

beforeEach(()=>setActivePinia(createPinia()))
it('根据工作室时区确定未到的周五，夏令时跳过的时刻不能静默偏移',()=>{
 const when=new Date('2030-05-03T10:00:00Z')
 expect(forFriday('Asia/Shanghai',when)).toBe('2030-05-10T17:00')
 expect(forFriday('America/New_York',when)).toBe('2030-05-03T17:00')
 expect(instant('2030-05-03T17:00','Asia/Shanghai')).toBe('2030-05-03T09:00:00.000Z')
 expect(instant('2030-05-03T17:00','America/New_York')).toBe('2030-05-03T21:00:00.000Z')
 expect(instant('2026-03-08T02:30','America/New_York')).toBeNull()
})
it('同名客户、提及多名客户都不代选',()=>{
 const a={id:'1',name:'客户甲'},b={id:'2',name:'客户甲'},c={id:'3',name:'客户乙'}
 expect(matchCustomer('按客户甲资料做升级包',[a,b,c])).toBe('')
 expect(matchCustomer('客户甲和客户乙',[a,c])).toBe('')
 expect(matchCustomer('客户甲升级资料',[a,c])).toBe('1')
})
it('按逾期、影响数、等待时间、编号稳定排序，分组可单独显示完成项',()=>{
 const row=(id:string,impact:number,day:number,late=true,group='decision')=>({
  id,impact,group,waiting_since:'2026-01-0'+day+'T00:00:00Z',due_at:late?'2025-01-01T00:00:00Z':'2030-01-01T00:00:00Z'
 } as Entry)
 const source=[row('f',20,2,false),row('b',2,1),row('z',1,4),row('a',2,1),row('d',2,3),row('x',3,2,true,'review')]
 const groups=agenda(source,Date.parse('2026-06-01T00:00:00Z'))
 expect(groups.decision.map(r=>r.id)).toEqual(['a','b','d','z','f'])
 expect(groups.review.map(r=>r.id)).toEqual(['x'])
 expect(source[0]!.id).toBe('f')
})
it('同一个人同一个空间断网恢复时保留输入，换号、换空间或归档时清空',()=>{
 const store=useDesk()
 store.bind('alice','one','active')
 store.draft.title='未提交的意见'
 store.notes['g']='草稿'
 store.bind('alice','one','active')
 expect(store.draft.title).toBe('未提交的意见')
 store.bind('alice','two','active')
 expect(store.draft.title).toBe('')
 expect(store.notes).toEqual({})
 store.draft.title='临时稿'
 store.bind('bob','two','active')
 expect(store.draft.title).toBe('')
 store.draft.title='临时稿'
 store.bind('bob','two','archived')
 expect(store.draft.title).toBe('')
})
