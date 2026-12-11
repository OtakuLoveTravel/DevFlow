import {describe,it,expect} from 'vitest'
import {readFileSync,readdirSync} from 'node:fs'
import {resolve} from 'node:path'
function files(path:string):string[]{return readdirSync(path,{withFileTypes:true}).flatMap(entry=>entry.isDirectory()?files(resolve(path,entry.name)):[resolve(path,entry.name)])}
describe('网页只按用户操作更新数据',()=>{
 it('全部业务源码不注册循环刷新定时器，也不展示自动刷新开关',()=>{
  const source=files(resolve(__dirname,'../src')).filter(file=>/\.(vue|ts)$/.test(file)).map(file=>readFileSync(file,'utf8')).join('\n')
  expect(source).not.toMatch(/\bsetInterval\s*\(/)
  expect(source).not.toContain('useAutoRefresh')
  expect(source).not.toContain('30秒自动刷新')
  expect(source).not.toContain('每30秒刷新状态和趋势')
 })
})
