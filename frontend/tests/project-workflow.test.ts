import {describe,it,expect} from 'vitest'
import {isManager,editableTaskPatch,workspaceChecklist,clampPage,fmtDate} from '../src/domain'
describe('项目工作流',()=>{
 it('时间固定北京时间并补0到秒，日期字段维持年月日',()=>{expect(fmtDate('2026-01-02T19:04:05Z')).toBe('2026-01-03 03:04:05');expect(fmtDate('2026-01-03')).toBe('2026-01-03');expect(fmtDate('')).toBe('—')})
 it('普通成员管理项目不提升全局角色',()=>{expect(isManager({role:'member',managed_project_ids:['p']})).toBe(true);expect(isManager({role:'member'})).toBe(false)})
 it('任务多负责人可编辑且不改执行人',()=>{expect(editableTaskPatch({owner_ids:['a'],assignee_id:'b'},{owner_ids:['a','c'],assignee_id:'b'})).toEqual({owner_ids:['a','c']})})
 it('目录清单包含全部授权项目且客户覆盖不代替项目目录',()=>{expect(workspaceChecklist([{id:'p'},{id:'q'}],[{project_id:'p',customer_id:'c',local_directory:'/private'}]).map(x=>x.configured)).toEqual([false,false])})
 it('总数变化夹限分页',()=>{expect(clampPage(5,21,20)).toBe(2);expect(clampPage(2,0,20)).toBe(1)})
 it('任务编辑保留远程人工处理模式',()=>{expect(editableTaskPatch({execution_mode:'standard'},{execution_mode:'remote'})).toEqual({execution_mode:'remote'})})
})
