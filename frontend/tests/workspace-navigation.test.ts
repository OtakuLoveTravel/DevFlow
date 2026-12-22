import {expect,it} from 'vitest'
import {workspaceSection} from '../src/workspaceNavigation'

it.each([
 ['/feature-01','/automation'],['/feature-02','/mine'],['/feature-03','/mine'],
 ['/feature-05','/tasks'],['/feature-06','/tasks']
])('旧地址 %s 和主页面使用同一组页内入口', (path,parent)=>{
 const section=workspaceSection(path,false,false)
 expect(section.parent).toBe(parent)
 expect(section.links).toEqual(workspaceSection(parent,false,false).links)
 expect(section.links.map(link=>link[0])).toContain(path)
})
it('计划看板和只读设备入口不混入通知或可写订阅',()=>{
 expect(workspaceSection('/feature-03',true,false)).toEqual({parent:'/timeline',links:[]})
 for(const url of ['/tasks','/feature-05','/feature-06']){
  const section=workspaceSection(url,false,true)
  expect(section.parent).toBe('/tasks')
  expect(section.links.map(link=>link[0])).toEqual(['/tasks','/feature-05'])
 }
 expect(workspaceSection('/feature-01',false,true)).toEqual({parent:'/feature-01',links:[]})
})

it('任务订阅、插件和单任务接力各自有直接入口',()=>{
 expect(workspaceSection('/automation',false,false).links.map(([url])=>url))
  .toEqual(['/automation','/feature-01','/automation?relay=1'])
})
