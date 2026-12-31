import {describe,expect,it} from 'vitest'
import {describe as label,metrics,waitingTime,gateAction} from '../src/opc/oversight'

describe('个人运行审计',()=>{
 it.each([[0,'0 秒'],[59,'59 秒'],[60,'1 分'],[3599,'59 分'],[3660,'1 小时 1 分'],[86400,'24 小时 0 分']] as const)(
  '按实际待决时长显示 %i', (seconds,result)=>expect(waitingTime(seconds)).toBe(result)
 )
 it('开关有不同的生效范围与方向',()=>{
  expect(gateAction('dispatch',false)).toBe('暂停自动派发')
  expect(gateAction('adjustments',true)).toBe('恢复自主调整')
 })
 it('积压、停机、费用和失效回报不合并计数',()=>{
  expect(new Set(metrics.map(label)).size).toBe(10)
  expect(label('denied')).not.toBe(label('duplicates'))
  expect(label('unpriced')).not.toBe(label('pending_costs'))
 })
})
