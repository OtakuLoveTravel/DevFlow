import {describe,expect,it} from 'vitest'
import {amount,decimal,money,amounts} from '../src/opc/budget'

describe('OPC 原币计量与显示',()=>{
 it.each(['0','0.000001','1.000002','0.1','1.005','100','99501.993115','100000'])('可精确往返 %s',text=>{
  expect(decimal(amount(text))).toBe(text)
 })
 it.each(['-1','0.0000001','1e-4','100000.000001','1,200','NaN','3.4.2'])('拒绝越界 %s',text=>expect(()=>amount(text)).toThrow())
 it('不把未知当作零，不合并币种',()=>{
  expect(amount(' ')).toBeNull()
  expect(money(0,'CNY')).toBe('CNY 0')
  expect(money(null,'CNY')).not.toBe(money(0,'CNY'))
  expect(amounts({CNY:100001,USD:500000})).toBe('CNY 0.100001 · USD 0.5')
 })
})
