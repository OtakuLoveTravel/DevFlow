import {describe,it,expect} from 'vitest'
import {isManager,editableTaskPatch,workspaceChecklist,clampPage,fmtDate} from '../src/domain'
describe('项目工作流',()=>{
 it('时间固定北京时间并补0到秒，日期字段维持年月日',()=>{expect(fmtDate('2026-01-02T19:04:05Z')).toBe('2026-01-03 03:04:05');expect(fmtDate('2026-01-03')).toBe('2026-01-03');expect(fmtDate('')).toBe('—')})
 it('普通成员管理项目不提升全局角色',()=>{expect(isManager({role:'member',managed_project_ids:['p']})).toBe(true);expect(isManager({role:'member'})).toBe(false)})
 it('任务多负责人可编辑且不改执行人',()=>{expect(editableTaskPatch({owner_ids:['a'],assignee_id:'b'},{owner_ids:['a','c'],assignee_id:'b'})).toEqual({owner_ids:['a','c']})})
 it('客户专用目录计入项目已配置，但不会被当成可批量保存的默认目录',()=>{
  const projects=[{id:'p'},{id:'q'}]
  const rows=[{id:'one',project_id:'p',customer_id:'a',local_directory:'/a'},{id:'two',project_id:'p',customer_id:'b',local_directory:'/b'}]
  const checklist=workspaceChecklist(projects,rows)
  expect(checklist.map(x=>x.configured)).toEqual([true,false])
  expect(checklist[0]).toMatchObject({local_directory:'',workspace_id:undefined,customerDirectories:rows})
  const base={id:'default',project_id:'p',local_directory:'/default'}
  expect(workspaceChecklist(projects,[...rows,base])[0]).toMatchObject({workspace_id:'default',local_directory:'/default',configured:true})
  expect(workspaceChecklist(projects,[])[0]?.configured).toBe(false)
 })
 it('总数变化夹限分页',()=>{expect(clampPage(5,21,20)).toBe(2);expect(clampPage(2,0,20)).toBe(1)})
 it('任务编辑保留远程人工处理模式',()=>{expect(editableTaskPatch({execution_mode:'standard'},{execution_mode:'remote'})).toEqual({execution_mode:'remote'})})
})
